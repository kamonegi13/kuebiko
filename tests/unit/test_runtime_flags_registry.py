"""runtime flag registry (config/runtime_flags.yaml) と生成物・コードの整合 (M1)。"""

from __future__ import annotations

import ast
import importlib.util
import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from src.ops.shadow_event_sink import SHADOW_EVENT_ALLOWLIST
from src.prompts.registry import all_specs
from src.semantic_gates.registry import GATES

ROOT = Path(__file__).resolve().parents[2]
_STATES = {"final", "shadow", "off", "judging"}
_PENDING = {"shadow", "judging"}
_COMPOSE_RE = re.compile(r"\$\{[^:}]+:?-(.*)\}")
_HELPER_CALL_NAMES = frozenset({"_flag", "_env_number", "_resolve_timeout_seconds"})


def _load_gen_module() -> Any:
    path = ROOT / "scripts" / "gen_compose_env.py"
    spec = importlib.util.spec_from_file_location("gen_compose_env", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _collect_code_flag_names(src_root: Path) -> set[str]:
    """src/ 配下の *_ENV / *_FLAG / ENV_* 定数・env.flag("X")・PromptSpec・GateSpec。"""
    names: set[str] = set()
    names.update(s.env_flag for s in all_specs())
    names.update(g.mode_env for g in GATES)

    for path in sorted(src_root.rglob("*.py")):
        if path.name == "env_registry.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        consts: dict[str, str] = {}
        for stmt in tree.body:
            if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
                target, value = stmt.targets[0], stmt.value
            elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
                target, value = stmt.target, stmt.value
            else:
                continue
            if (
                isinstance(target, ast.Name)
                and isinstance(value, ast.Constant)
                and isinstance(value.value, str)
            ):
                consts[target.id] = value.value
                if target.id.endswith(("_ENV", "_FLAG")) or target.id.startswith("ENV_"):
                    names.add(value.value)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not node.args:
                continue
            first = node.args[0]
            resolved: str | None = None
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                resolved = first.value
            elif isinstance(first, ast.Name):
                resolved = consts.get(first.id)
            if not resolved:
                continue
            fn = node.func
            if isinstance(fn, ast.Attribute) and fn.attr in {"flag", "is_set", "set_runtime"}:
                if isinstance(fn.value, ast.Name) and fn.value.id == "env":
                    names.add(resolved)
            elif isinstance(fn, ast.Name) and fn.id in _HELPER_CALL_NAMES:
                names.add(resolved)
    return names


@pytest.fixture(scope="module")
def registry() -> dict[str, Any]:
    data = yaml.safe_load((ROOT / "config" / "runtime_flags.yaml").read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


@pytest.fixture(scope="module")
def src_flags() -> set[str]:
    return _collect_code_flag_names(ROOT / "src")


@pytest.fixture(scope="module")
def compose_env() -> dict[str, str | None]:
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    env = compose["services"]["kuebiko"]["environment"]
    out: dict[str, str | None] = {}
    for key, value in env.items():
        m = _COMPOSE_RE.fullmatch(str(value))
        if m:
            out[key] = m.group(1)
        elif re.fullmatch(r"\$\{[^}]+\}", str(value)):
            out[key] = None
        else:
            out[key] = str(value)
    return out


def test_env_registry_is_generated() -> None:
    gen = _load_gen_module()
    assert gen.run(check=True, registry_only=True) == 0


def test_every_env_constant_is_registered(registry: dict[str, Any], src_flags: set[str]) -> None:
    known = {f["name"] for f in registry["flags"]} | set(registry["excluded"])
    prefixes = tuple(str(p)[:-1] for p in (registry.get("patterns") or []) if str(p).endswith("*"))
    missing = [
        name
        for name in sorted(src_flags)
        if name not in known and not any(name.startswith(p) for p in prefixes)
    ]
    assert missing == []


def test_no_stale_registry_entries(registry: dict[str, Any], src_flags: set[str]) -> None:
    registered = {f["name"] for f in registry["flags"]}
    assert sorted(registered - src_flags) == []


def test_registry_has_no_duplicates_or_excluded_overlap(registry: dict[str, Any]) -> None:
    names = [f["name"] for f in registry["flags"]]
    assert len(names) == len(set(names))
    assert set(names).isdisjoint(registry["excluded"])


def test_compose_default_matches_docker_compose(
    registry: dict[str, Any], compose_env: dict[str, str | None]
) -> None:
    mismatches = [
        (f["name"], f["compose_default"], compose_env.get(f["name"]))
        for f in registry["flags"]
        if f.get("compose_default") != compose_env.get(f["name"])
    ]
    assert mismatches == []


def test_states_are_valid_and_pending_entries_have_decide_by(registry: dict[str, Any]) -> None:
    bad_state = [f["name"] for f in registry["flags"] if f["state"] not in _STATES]
    no_date = [
        f["name"] for f in registry["flags"] if f["state"] in _PENDING and not f["decide_by"]
    ]
    assert bad_state == []
    assert no_date == []


def test_pending_flags_declare_evidence_and_judge(registry: dict[str, Any]) -> None:
    """shadow / judging は evidence_source と judge_cmd が必須。shadow_event は allowlist 必須。"""
    allow = set(SHADOW_EVENT_ALLOWLIST)
    missing_fields: list[str] = []
    bad_shadow: list[str] = []
    for f in registry["flags"]:
        if f["state"] not in _PENDING:
            continue
        ev = (f.get("evidence_source") or "").strip()
        jc = (f.get("judge_cmd") or "").strip()
        if not ev or not jc:
            missing_fields.append(f["name"])
            continue
        if ev.startswith("shadow_event:"):
            ev_name = ev.split(":", 1)[1].strip()
            if ev_name not in allow:
                bad_shadow.append(f"{f['name']}->{ev_name}")
    assert missing_fields == []
    assert bad_shadow == []


def test_prod_expected_set_when_compose_default_set(registry: dict[str, Any]) -> None:
    """FL-05: compose_default が設定された旗は prod_expected も null にしない。"""
    missing = [
        f["name"]
        for f in registry["flags"]
        if f.get("compose_default") is not None and f.get("prod_expected") is None
    ]
    assert missing == []


def test_code_default_equals_prod_expected(registry: dict[str, Any]) -> None:
    """M1 / FL-09: host_override が無い旗は code_default == prod_expected であること。"""
    mismatches = [
        (f["name"], f.get("code_default"), f.get("prod_expected"))
        for f in registry["flags"]
        if not f.get("host_override") and f.get("code_default") != f.get("prod_expected")
    ]
    assert mismatches == []


def test_code_default_matches_runtime(
    registry: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """M1: env を空にしたときの主要 accessor の戻り値が registry の code_default と一致する。"""
    from collections.abc import Callable

    from src.assessment import ledger as assessment_ledger
    from src.cti import (
        body_translator,
        jp_victim_floor,
        publication_event,
        recap_event_date,
        severity_axes,
        translate_retain_rules,
    )
    from src.digest import claim_support_form, pir_daily_focus
    from src.eventnews import org_identity, stale_regen
    from src.grok import link_fetch
    from src.pipeline import briefing, dedup_pair_probe, filters, title_translation
    from src.scheduler import job_recovery
    from src.semantic_gates import registry as sg_registry
    from src.semantic_gates import spec as sg_spec
    from src.spotlight import tail_gate as spotlight_tail_gate
    from src.storage import event_time
    from src.synthesis.grounded import overall_render
    from src.synthesis.grounded import pipeline as grounded_pipeline
    from src.tools import content_extractor, host_wait, hostile_fetch, n20_flags, probe_format
    from src.ui.services import eventnews_merge_flags, sleep_aware_timeout

    for entry in registry["flags"]:
        monkeypatch.delenv(entry["name"], raising=False)

    by_name = {entry["name"]: str(entry["code_default"]) for entry in registry["flags"]}

    def _b(flag_val: bool) -> str:
        return "1" if flag_val else "0"

    accessors: dict[str, Callable[[], str]] = {
        "AXES_FROM_BODY": lambda: _b(severity_axes.axes_from_body_enabled()),
        "DECISION_PROBE_GEMMA4_FORMAT": lambda: _b(probe_format.gemma4_format_enabled()),
        "DEDUP_CLUSTER_SKIP": lambda: _b(filters.cluster_skip_enabled()),
        "DEDUP_PAIR_PROBE_QUESTION": dedup_pair_probe.question_version,
        "DNS_ERROR_SPLIT": lambda: (
            "1"
            if content_extractor._dns_reason("https://example.invalid", "unsafe_url") == "dns_error"
            else "0"
        ),
        "EVENTNEWS_ENTITY_GATE": lambda: (
            "1"
            if n20_flags.eventnews_entity_gate_mode() == "on"
            else ("0" if n20_flags.eventnews_entity_gate_mode() == "off" else "shadow")
        ),
        "EVENTNEWS_MERGE_CLOSURE_RECHECK": eventnews_merge_flags.closure_recheck_mode,
        "EVENTNEWS_MERGE_FREQUENT_RECENT_GAP_HOURS": lambda: str(
            int(eventnews_merge_flags.frequent_recent_gap().total_seconds() // 3600)
        ),
        "EVENTNEWS_ORG_IDENTITY": lambda: (
            "1"
            if org_identity.org_identity_mode() == "on"
            else ("0" if org_identity.org_identity_mode() == "off" else "shadow")
        ),
        "EVENTNEWS_SPLIT_DISCREPANCY": lambda: _b(n20_flags.eventnews_split_discrepancy_on()),
        "EVENTNEWS_STALE_REGEN": stale_regen.mode,
        "EVENTNEWS_SUBJECT_SCHEMA": lambda: _b(n20_flags.eventnews_subject_schema_on()),
        "EVENT_DATE_SOURCE_RULE_ONLY": publication_event.source_rule_mode,
        "GEO_RESCUE_MODE": filters.geo_rescue_mode,
        "GROK_LINK_FETCH": link_fetch.link_fetch_mode,
        "HOSTILE_FETCH_PAUSE": lambda: _b(hostile_fetch.is_paused()),
        "HOSTILE_FETCH_POLICY": lambda: (
            "1"
            if hostile_fetch.policy_mode() == "on"
            else ("0" if hostile_fetch.policy_mode() == "off" else "shadow")
        ),
        "HOST_WAIT": host_wait.wait_mode,
        "JOB_RECOVERY_TIMEOUT_RETRY": job_recovery._timeout_retry_mode,
        "JP_VICTIM_IMPORTANCE_FLOOR": jp_victim_floor.mode,
        "LLM_REPORT_DATE_TZ": lambda: (
            "jst" if event_time.llm_report_date("2026-01-01T16:00:00Z") == "2026-01-02" else "utc"
        ),
        "PIPELINE_TIMEOUT_SLEEP_AWARE": sleep_aware_timeout.resolve_mode,
        "PIR_FOCUS_CLAIM_FORM": claim_support_form.claim_form,
        "PIR_FOCUS_CLAIM_GATE": pir_daily_focus.claim_gate_mode,
        "RECAP_EVENT_DATE_NULL": recap_event_date.recap_gate_mode,
        "SPOTLIGHT_STAGED_TIMEOUT_SECONDS": lambda: str(
            int(n20_flags.spotlight_staged_timeout_seconds())
        ),
        "SPOTLIGHT_TAIL_V2": spotlight_tail_gate.tail_v2_mode,
        "SUBJECT_HARM_GATE": lambda: sg_spec.gate_mode(sg_registry.GATES[0].mode_env),
        "SUMMARY_ANALYST_NOTE": lambda: _b(briefing.summary_analyst_note_enabled()),
        "SYNTHESIS_GROUNDED": lambda: (
            "1"
            if grounded_pipeline.grounded_mode() == "on"
            else ("0" if grounded_pipeline.grounded_mode() == "off" else "shadow")
        ),
        "SYNTHESIS_OVERALL_ASSESSMENT": overall_render.overall_mode,
        "SYNTHESIS_STATE": lambda: (
            "1"
            if assessment_ledger.ledger_mode() == "on"
            else ("0" if assessment_ledger.ledger_mode() == "off" else "shadow")
        ),
        "TITLE_TRANSLATE_VIA_N": title_translation._via_n_mode,
        "TITLE_ZH_RETRY": title_translation._mode,
        "TRANSLATE_FIDELITY_GATE": body_translator.fidelity_gate_mode,
        "TRANSLATE_RETAIN_LINES_V2": translate_retain_rules.retain_lines_v2_mode,
    }
    mismatches = [
        (name, fn(), by_name[name]) for name, fn in accessors.items() if fn() != by_name[name]
    ]
    assert mismatches == []
