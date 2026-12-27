"""DB (app_config_versions) と seed YAML の比較・書き出し (FL-12 / W-2-1-12)。

``scripts/export_config_seeds.py`` (--check / 書き出し) と
``src/ops/monitors/config_seeds.py`` (M3 所見 ``config.seed_stale``) の両方が
本モジュールの比較関数を共有する。DB は読み取り専用で参照する。
"""

from __future__ import annotations

import os
import tempfile
from collections.abc import Collection
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Literal

import yaml

from src.cti.routing_rules import DEFAULT_RULES_PATH, validate_routing_rules
from src.pir.loader import DEFAULT_PIR_YAML_PATH, strip_legacy_pir_keys
from src.pir.models import PirConfig
from src.prompts.registry import all_specs as all_prompt_specs
from src.prompts.rubric_model import SummarizerRubric
from src.storage.config_store import get_config, list_history

SeedKind = Literal["source_list", "routing_rules", "pir", "rubric"]

LOCAL_PIR_YAML_PATH = Path("config/local/pir.yaml")


@dataclass(frozen=True)
class SeedTarget:
    """1 つの config_store key と seed YAML の対応。"""

    key: str
    rel_path: Path
    kind: SeedKind
    root_key: str | None = None


@dataclass(frozen=True)
class SeedDiff:
    """1 つの key に対する DB と seed YAML の比較結果。"""

    key: str
    rel_path: Path
    db_version: int | None
    diff_count: int
    status: Literal["ok", "diff", "missing_seed", "missing_db"]


@dataclass(frozen=True)
class ExportReport:
    """書き出し実行の集計。"""

    written: tuple[str, ...]
    unchanged: tuple[str, ...]
    skipped_missing_db: tuple[str, ...]
    errors: dict[str, list[str]]


def all_seed_targets(
    project_root: Path,
    *,
    pir_to_local: bool | None = None,
) -> list[SeedTarget]:
    """対象 20 key (feeds/watchers/scrapers/routing_rules/pir + rubric 15 key) を返す。"""
    use_local_pir = (
        pir_to_local if pir_to_local is not None else (project_root / LOCAL_PIR_YAML_PATH).exists()
    )
    pir_rel = LOCAL_PIR_YAML_PATH if use_local_pir else DEFAULT_PIR_YAML_PATH
    targets: list[SeedTarget] = [
        SeedTarget("feeds", Path("config/sources/feeds.yaml"), "source_list", "feeds"),
        SeedTarget("watchers", Path("config/sources/watchers.yaml"), "source_list", "watchers"),
        SeedTarget("scrapers", Path("config/sources/scrapers.yaml"), "source_list", "scrapers"),
        SeedTarget("routing_rules", DEFAULT_RULES_PATH, "routing_rules"),
        SeedTarget("pir", pir_rel, "pir"),
    ]
    for spec in all_prompt_specs():
        targets.append(SeedTarget(spec.config_key, spec.seed_path, "rubric"))
    return targets


def validate_seed_value(target: SeedTarget, value: Any) -> list[str]:
    """書き出し前検証。エラー文字列の list を返す (空 = OK)。"""
    if target.kind == "source_list":
        if not isinstance(value, list):
            return [f"{target.key}: list が必要 (got {type(value).__name__})"]
        bad = [i for i, item in enumerate(value) if not isinstance(item, dict)]
        if bad:
            return [f"{target.key}: dict 以外の要素があります (index={bad[:5]})"]
        return []
    if target.kind == "routing_rules":
        if not isinstance(value, list):
            return [f"routing_rules: list が必要 (got {type(value).__name__})"]
        return validate_routing_rules(value)
    if target.kind == "pir":
        if not isinstance(value, dict):
            return [f"pir: dict が必要 (got {type(value).__name__})"]
        try:
            PirConfig.model_validate(strip_legacy_pir_keys(value))
        except Exception as exc:  # noqa: BLE001
            return [f"pir: スキーマ検証失敗 ({type(exc).__name__})"]
        return []
    if target.kind == "rubric":
        if not isinstance(value, dict):
            return [f"{target.key}: dict が必要 (got {type(value).__name__})"]
        try:
            SummarizerRubric.model_validate(value)
        except Exception as exc:  # noqa: BLE001
            return [f"{target.key}: スキーマ検証失敗 ({type(exc).__name__})"]
        return []
    return [f"{target.key}: 未知の種別 {target.kind}"]


def wrap_for_yaml(target: SeedTarget, value: Any) -> dict[str, Any]:
    """DB 値を seed YAML のルート dict 形式に包む。"""
    if target.kind == "source_list":
        assert target.root_key is not None
        return {target.root_key: list(value)}
    if target.kind == "routing_rules":
        return {"version": 2, "rules": list(value)}
    return dict(value)


def unwrap_from_yaml(target: SeedTarget, raw: Any) -> Any:
    """seed YAML の読み込み結果から DB 値と同型のデータを取り出す。"""
    if not isinstance(raw, dict):
        return None
    if target.kind == "source_list":
        assert target.root_key is not None
        items = raw.get(target.root_key)
        return items if isinstance(items, list) else None
    if target.kind == "routing_rules":
        rules = raw.get("rules")
        return rules if isinstance(rules, list) else None
    return raw


def _normalize_for_compare(target: SeedTarget, value: Any) -> Any:
    if target.kind == "pir" and isinstance(value, dict):
        return strip_legacy_pir_keys(value)
    return value


def _count_list_diffs(a: list[Any], b: list[Any]) -> int:
    if a == b:
        return 0
    # id / field_id / url / name のキーがあれば要素単位で差分を数える
    key_name: str | None = None
    for cand in ("id", "field_id", "url", "name"):
        if a and isinstance(a[0], dict) and cand in a[0]:
            key_name = cand
            break
    if key_name is not None:
        map_a = {
            str(item.get(key_name, f"#{i}")): item
            for i, item in enumerate(a)
            if isinstance(item, dict)
        }
        map_b = {
            str(item.get(key_name, f"#{i}")): item
            for i, item in enumerate(b)
            if isinstance(item, dict)
        }
        keys = set(map_a) | set(map_b)
        n = sum(1 for k in keys if map_a.get(k) != map_b.get(k))
        return max(1, n)
    common = min(len(a), len(b))
    n = sum(1 for i in range(common) if a[i] != b[i]) + abs(len(a) - len(b))
    return max(1, n)


def count_value_diffs(target: SeedTarget, db_val: Any, seed_val: Any) -> int:
    """DB 値と seed 値の差分件数を返す (0 = 一致)。"""
    norm_db = _normalize_for_compare(target, db_val)
    norm_seed = _normalize_for_compare(target, seed_val)
    if norm_db == norm_seed:
        return 0
    if isinstance(norm_db, list) and isinstance(norm_seed, list):
        return _count_list_diffs(norm_db, norm_seed)
    if isinstance(norm_db, dict) and isinstance(norm_seed, dict):
        # rubric の sections / blocks や pir の priorities は内部の差分件数を数える
        for sub_key in ("sections", "blocks", "priorities"):
            if isinstance(norm_db.get(sub_key), list) and isinstance(norm_seed.get(sub_key), list):
                list_diff = _count_list_diffs(norm_db[sub_key], norm_seed[sub_key])
                other_diff = sum(
                    1
                    for k in (set(norm_db) | set(norm_seed)) - {sub_key}
                    if norm_db.get(k) != norm_seed.get(k)
                )
                return max(1, list_diff + other_diff)
        all_keys = set(norm_db) | set(norm_seed)
        return max(1, sum(1 for k in all_keys if norm_db.get(k) != norm_seed.get(k)))
    return 1


def _latest_version(key: str, *, db_path: Path | None) -> int | None:
    hist = list_history(key, limit=1, db_path=db_path)
    return hist[0].version if hist else None


def _read_seed_file(target: SeedTarget, path: Path) -> Any | None:
    if not path.exists():
        return None
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    return unwrap_from_yaml(target, raw)


def compare_db_and_seeds(
    project_root: Path,
    *,
    db_path: Path | None = None,
    only: Collection[str] | None = None,
    pir_to_local: bool | None = None,
) -> list[SeedDiff]:
    """DB の現行設定と seed YAML を比較し、key ごとの差分を返す (DB 読取専用)。"""
    only_set = set(only) if only else None
    diffs: list[SeedDiff] = []
    for target in all_seed_targets(project_root, pir_to_local=pir_to_local):
        if only_set is not None and target.key not in only_set:
            continue
        db_val = get_config(target.key, db_path=db_path)
        if db_val is None:
            diffs.append(SeedDiff(target.key, target.rel_path, None, 0, "missing_db"))
            continue
        ver = _latest_version(target.key, db_path=db_path)
        seed_path = project_root / target.rel_path
        if not seed_path.exists():
            diffs.append(SeedDiff(target.key, target.rel_path, ver, 1, "missing_seed"))
            continue
        seed_val = _read_seed_file(target, seed_path)
        n = count_value_diffs(target, db_val, seed_val)
        diffs.append(
            SeedDiff(
                key=target.key,
                rel_path=target.rel_path,
                db_version=ver,
                diff_count=n,
                status="ok" if n == 0 else "diff",
            )
        )
    return diffs


def _render_yaml(target: SeedTarget, value: Any, *, version: int, today: date) -> str:
    header = f"# export_config_seeds.py が DB の版 {version} から生成 ({today.isoformat()})\n"
    dumped = yaml.safe_dump(
        wrap_for_yaml(target, value),
        allow_unicode=True,
        sort_keys=False,
        width=120,
    )
    return header + dumped


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def export_seeds(
    project_root: Path,
    *,
    db_path: Path | None = None,
    only: Collection[str] | None = None,
    pir_to_local: bool | None = None,
    today: date | None = None,
) -> ExportReport:
    """DB の現行設定を検証してから seed YAML へ書き出す (DB 読取専用)。"""
    only_set = set(only) if only else None
    as_of = today or datetime.now(UTC).date()
    written: list[str] = []
    unchanged: list[str] = []
    skipped_missing_db: list[str] = []
    errors: dict[str, list[str]] = {}

    for target in all_seed_targets(project_root, pir_to_local=pir_to_local):
        if only_set is not None and target.key not in only_set:
            continue
        db_val = get_config(target.key, db_path=db_path)
        if db_val is None:
            skipped_missing_db.append(target.key)
            continue
        errs = validate_seed_value(target, db_val)
        if errs:
            errors[target.key] = errs
            continue
        seed_path = project_root / target.rel_path
        seed_val = _read_seed_file(target, seed_path) if seed_path.exists() else None
        if seed_path.exists() and count_value_diffs(target, db_val, seed_val) == 0:
            unchanged.append(target.key)
            continue
        ver = _latest_version(target.key, db_path=db_path) or 1
        _atomic_write_text(seed_path, _render_yaml(target, db_val, version=ver, today=as_of))
        written.append(target.key)

    return ExportReport(
        written=tuple(written),
        unchanged=tuple(unchanged),
        skipped_missing_db=tuple(skipped_missing_db),
        errors=errors,
    )
