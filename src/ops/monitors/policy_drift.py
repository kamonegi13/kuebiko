"""学習時ポリシー SHA と稼働中 DB ポリシーの乖離監視 (M3 Monitor / WF-3-00b2)。

稼働中 ``release_manifest.trained_policy_shas`` に登録された ``prompt_id`` の期待 SHA と、
DB (``config_store``) の現行ポリシーの SHA-256 を比較し、不一致があれば
``Finding(key="prompt.policy_drift:<prompt_id>", severity="warn")`` を発報する (B-3)。
v1 manifest (``trained_policy_shas`` が空) では常に空リストを返し誤報しない。
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from src.ops.findings import Finding
from src.prompts.envelope import get_envelope_spec
from src.prompts.v2_policy import compute_policy_sha, register_db_envelope_specs
from src.storage import config_store
from src.tools.release_manifest import active_release_manifest

if TYPE_CHECKING:
    from src.storage.run_history import RunHistoryRepository


def check_policy_drift(
    repo: RunHistoryRepository,
    now: datetime,
) -> list[Finding] | None:
    """``release_manifest.trained_policy_shas`` と現行 DB ポリシーの SHA 不一致を検知する。"""
    del repo, now
    try:
        register_db_envelope_specs()
        manifest = active_release_manifest()
        if not manifest.trained_policy_shas:
            return []
        schema_ver = manifest.policy_schema_version
        findings: list[Finding] = []
        for prompt_id, expected_sha in sorted(manifest.trained_policy_shas.items()):
            spec = get_envelope_spec(prompt_id)
            config_key = spec.policy_config_key if spec is not None else prompt_id
            if not config_key:
                continue
            live = config_store.get_config(config_key, schema_version=schema_ver)
            if live is None:
                findings.append(
                    Finding(
                        key=f"prompt.policy_drift:{prompt_id}",
                        severity="warn",
                        title=(f"学習済みポリシー ({prompt_id}) の DB v{schema_ver} 行が欠落"),
                        detail={
                            "prompt_id": prompt_id,
                            "config_key": config_key,
                            "expected_sha": expected_sha,
                            "actual_sha": "",
                            "schema_version": schema_ver,
                        },
                    )
                )
                continue
            actual_sha = compute_policy_sha(live)
            if actual_sha != expected_sha:
                findings.append(
                    Finding(
                        key=f"prompt.policy_drift:{prompt_id}",
                        severity="warn",
                        title=(
                            f"ポリシー乖離 ({prompt_id}): DB 現行版が学習時 SHA "
                            f"({expected_sha[:8]}) と不一致 ({actual_sha[:8]})"
                        ),
                        detail={
                            "prompt_id": prompt_id,
                            "config_key": config_key,
                            "expected_sha": expected_sha,
                            "actual_sha": actual_sha,
                            "schema_version": schema_ver,
                        },
                    )
                )
        return findings
    except Exception:  # noqa: BLE001 — DB 未到達時は判定保留
        return None
