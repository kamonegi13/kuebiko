"""判定モデル成果物の出どころ (学習時モデル) と現行割当の照合 (M10 モデル成果物の部)。

読み取りのみ (LLM は一切呼ばない)。``config/models/*.json`` の各成果物がどの LLM の出力特徴で
学習されたかを、現行の割当 (または常駐スロット) と照合する。
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Final

from src.tools import env
from src.tools.model_tiers import Step, resolve_embedding_model, resolve_step_model
from src.tools.probe_format import format_key, probe_format_for
from src.tools.probe_thresholds import active_probe_questions, load_thresholds

DEFAULT_MODELS_DIR: Final[Path] = Path(__file__).resolve().parents[2] / "config" / "models"


@dataclass(frozen=True)
class ArtifactSpec:
    """1 つの成果物ファイル × 1 つのモデル出どころキーの照合仕様。"""

    file: str
    key: str
    step: Step | None  # None = embedding_model (resolve_embedding_model と照合)


@dataclass(frozen=True)
class ArtifactMismatch:
    """成果物の学習時モデルと割当モデルの不一致 (または適用中 probe のしきい値欠落)。"""

    file: str
    key: str
    built_for: str  # 無いときは ""
    assigned: str
    allowed_until: date | None

    def is_allowed(self, today: date) -> bool:
        return self.allowed_until is not None and today <= self.allowed_until

    def as_dict(self) -> dict[str, Any]:
        return {
            "file": self.file,
            "key": self.key,
            "built_for": self.built_for,
            "assigned": self.assigned,
            "allowed_until": self.allowed_until.isoformat() if self.allowed_until else None,
        }


#: 照合対象外 (LLM 由来特徴なし・または別規則で検査) の config/models/*.json ファイル
EXCLUDED: Final[frozenset[str]] = frozenset(
    {
        "assign_model.json",
        "deep_dive_model.json",
        "probe_thresholds.json",
    }
)

#: 照合する成果物とキー・対応 step の一覧 (SSoT)
ARTIFACT_SPECS: Final[tuple[ArtifactSpec, ...]] = (
    ArtifactSpec("detect_model.json", "axes_model", Step.SEVERITY_AXES),
    ArtifactSpec("detect_model.json", "kinds_model", Step.EVENT_KIND),
    ArtifactSpec("relation_model.json", "kinds_model", Step.EVENT_KIND),
    # severity_s3 は停止中の経路のため kinds_model のみ照合 (models.md M10)
    ArtifactSpec("severity_s3_model.json", "kinds_model", Step.EVENT_KIND),
    ArtifactSpec("pair_model.json", "trained_llm_models", Step.PAIR_JUDGE),
    ArtifactSpec("pair_model.json", "kinds_model", Step.EVENT_KIND),
    ArtifactSpec("pair_judge_v3.json", "probe_model", Step.PAIR_JUDGE),
    ArtifactSpec("pair_judge_v3.json", "kinds_model", Step.EVENT_KIND),
    ArtifactSpec("pair_judge_v2.json", "probe_model", Step.PAIR_JUDGE),
    ArtifactSpec("pair_judge_v2.json", "kinds_model", Step.EVENT_KIND),
    ArtifactSpec("geo_rescue_model_gemma4.json", "probe_model", Step.GEO_RESCUE_JUDGE),
    ArtifactSpec("geo_rescue_model_gemma4.json", "embedding_model", None),
    ArtifactSpec("geo_rescue_model.json", "probe_model", Step.GEO_RESCUE_JUDGE),
    ArtifactSpec("geo_rescue_model.json", "embedding_model", None),
    ArtifactSpec("relevance_jp_model.json", "embedding_model", None),
    ArtifactSpec("assign_model_probe.json", "probe_model", Step.ASSIGN_EVIDENCE_JUDGE),
)

#: 期限付きで不一致を許可する成果物 (停止中 / 戻し先 / 次回切替待ち)。期限超過後は未許可扱いになる
ALLOWED: Final[dict[tuple[str, str], date]] = {
    # 2026-12-28 s27det28c 再学習が recall 0.7670 (< 0.85) で不合格のため現行維持 (次回 S 切替待ち)
    ("pair_judge_v3.json", "kinds_model"): date(2027, 1, 31),
    ("pair_judge_v2.json", "probe_model"): date(2027, 2, 28),
    ("pair_judge_v2.json", "kinds_model"): date(2027, 2, 28),
    ("geo_rescue_model.json", "probe_model"): date(2027, 2, 28),
    # 本番は ASSIGN_EVIDENCE_JUDGE の step 上書きを持たず assign_model.json にフォールバック済み
    ("assign_model_probe.json", "probe_model"): date(2027, 2, 28),
}


def _enforced_probe_steps() -> tuple[Step, ...]:
    """shadow ではなく本番適用 (旗=1 または常時 ON) 中の probe step を返す。"""
    active: list[Step] = [Step.THIN_BODY_JUDGE]
    if env.flag("PIR_FOCUS_CLAIM_GATE", "shadow").strip().lower() in ("1", "true", "on"):
        active.append(Step.PIR_FOCUS_CLAIM_JUDGE)
    if env.flag("EVENTNEWS_ORG_IDENTITY", "shadow").strip().lower() == "1":
        active.append(Step.ORG_IDENTITY_JUDGE)
    return tuple(active)


def _check_probe_thresholds(
    resolve: Callable[[Step], str],
    *,
    models_dir: Path,
) -> list[ArtifactMismatch]:
    path = models_dir / "probe_thresholds.json"
    if not path.exists():
        return []
    table = load_thresholds(path)
    out: list[ArtifactMismatch] = []

    for step in _enforced_probe_steps():
        assigned = resolve(step).strip()
        key_model = format_key(assigned, probe_format_for(step.value))
        step_table = table.get(key_model, {}).get(step.value, {})
        for question in active_probe_questions(step):
            if question not in step_table:
                out.append(
                    ArtifactMismatch(
                        file="probe_thresholds.json",
                        key=f"{step.value}/{question}",
                        built_for="",
                        assigned=key_model,
                        allowed_until=None,
                    )
                )

    from src.semantic_gates.registry import GATES
    from src.semantic_gates.spec import THRESHOLD_QUESTION

    for gate in GATES:
        if gate.mode() != "1":
            continue
        assigned = resolve(gate.step).strip()
        key_model = format_key(assigned, probe_format_for(gate.step.value))
        step_table = table.get(key_model, {}).get(gate.step.value, {})
        if THRESHOLD_QUESTION not in step_table:
            out.append(
                ArtifactMismatch(
                    file="probe_thresholds.json",
                    key=f"{gate.step.value}/{THRESHOLD_QUESTION}",
                    built_for="",
                    assigned=key_model,
                    allowed_until=None,
                )
            )
    return out


def _matches_spec(raw: dict[str, Any], key: str, assigned: str) -> tuple[bool, str]:
    val = raw.get(key)
    if val is None:
        return False, ""
    if key == "trained_llm_models" and isinstance(val, list):
        items = [str(v).strip() for v in val if isinstance(v, str) and v.strip()]
        return assigned in items, ",".join(items)
    if isinstance(val, str):
        cleaned = val.strip()
        return cleaned == assigned, cleaned
    return False, str(val)


def find_artifact_mismatches(
    resolve: Callable[[Step], str],
    *,
    resolve_embedding: Callable[[], str] | None = None,
    models_dir: Path = DEFAULT_MODELS_DIR,
    today: date | None = None,
    allowed: dict[tuple[str, str], date] | None = None,
) -> list[ArtifactMismatch]:
    """全成果物 JSON と適用中 probe_thresholds の不一致を返す。"""
    ref_today = today or datetime.now(UTC).date()
    allow_map = ALLOWED if allowed is None else allowed
    embed_fn = resolve_embedding or resolve_embedding_model
    cache: dict[str, dict[str, Any] | None] = {}
    mismatches: list[ArtifactMismatch] = []

    for spec in ARTIFACT_SPECS:
        if spec.file not in cache:
            target = models_dir / spec.file
            if not target.exists():
                cache[spec.file] = None
            else:
                parsed = json.loads(target.read_text(encoding="utf-8"))
                cache[spec.file] = parsed if isinstance(parsed, dict) else {}
        raw = cache[spec.file]
        if raw is None:
            continue
        assigned = (embed_fn() if spec.step is None else resolve(spec.step)).strip()
        ok, built_for = _matches_spec(raw, spec.key, assigned)
        if not ok:
            exp = allow_map.get((spec.file, spec.key))
            eff_allowed = exp if (exp is not None and ref_today <= exp) else None
            mismatches.append(
                ArtifactMismatch(
                    file=spec.file,
                    key=spec.key,
                    built_for=built_for,
                    assigned=assigned,
                    allowed_until=eff_allowed,
                )
            )

    mismatches.extend(_check_probe_thresholds(resolve, models_dir=models_dir))
    return mismatches


def check_live_artifact_mismatches(
    *,
    models_dir: Path = DEFAULT_MODELS_DIR,
    today: date | None = None,
) -> list[ArtifactMismatch]:
    """本番の runtime 割当 (DB / builtin) に対して成果物の不一致を検査する。"""
    return find_artifact_mismatches(
        resolve_step_model,
        resolve_embedding=resolve_embedding_model,
        models_dir=models_dir,
        today=today,
    )


__all__ = [
    "ALLOWED",
    "ARTIFACT_SPECS",
    "DEFAULT_MODELS_DIR",
    "EXCLUDED",
    "ArtifactMismatch",
    "ArtifactSpec",
    "check_live_artifact_mismatches",
    "find_artifact_mismatches",
]
