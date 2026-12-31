"""Phase 1-02: L2 同一性永続キャッシュ 2 表 & Morning Triage API 単体テスト。"""

from __future__ import annotations

from pathlib import Path

from src.storage.identity_cache import (
    compute_pair_input_sha,
    get_event_pair_cache,
    get_org_identity_cache,
    put_event_pair_cache,
    put_org_identity_cache,
)
from src.storage.run_history import RunHistoryRepository


def test_org_identity_cache_canonical_order_and_kb_invalidation(tmp_path: Path) -> None:
    repo = RunHistoryRepository(tmp_path / "id_cache.db")
    put_org_identity_cache(
        repo,
        "z_corp",
        "a_corp",
        kb_snapshot_id="kb-v1",
        judge_version="s27",
        verdict="different",
        score=0.08,
        source="llm_probe",
    )
    # 逆順でもヒット
    hit = get_org_identity_cache(
        repo, "a_corp", "z_corp", kb_snapshot_id="kb-v1", judge_version="s27"
    )
    assert hit is not None
    assert hit.norm_a == "a_corp"
    assert hit.norm_b == "z_corp"
    assert hit.verdict == "different"

    # KB スナップショット更新時は自動失効 (キャッシュミス)
    miss = get_org_identity_cache(
        repo, "a_corp", "z_corp", kb_snapshot_id="kb-v2", judge_version="s27"
    )
    assert miss is None


def test_event_pair_cache_shares_probabilities_and_invalidates_on_kind_model(
    tmp_path: Path,
) -> None:
    repo = RunHistoryRepository(tmp_path / "ep_cache.db")
    sha1 = compute_pair_input_sha(
        article_a="art2",
        title_a="T2",
        summary_a="S2",
        kind_a="incident",
        kind_model_a="s27det28c",
        article_b="art1",
        title_b="T1",
        summary_b="S1",
        kind_b="incident",
        kind_model_b="s27det28c",
    )
    sha1_rev = compute_pair_input_sha(
        article_a="art1",
        title_a="T1",
        summary_a="S1",
        kind_a="incident",
        kind_model_a="s27det28c",
        article_b="art2",
        title_b="T2",
        summary_b="S2",
        kind_b="incident",
        kind_model_b="s27det28c",
    )
    assert sha1 == sha1_rev

    # event_kind モデル版が変われば SHA も変わりキャッシュ自動失効
    sha2 = compute_pair_input_sha(
        article_a="art1",
        title_a="T1",
        summary_a="S1",
        kind_a="incident",
        kind_model_a="gemma4:26b",
        article_b="art2",
        title_b="T2",
        summary_b="S2",
        kind_b="incident",
        kind_model_b="gemma4:26b",
    )
    assert sha1 != sha2

    put_event_pair_cache(
        repo,
        "art2",
        "art1",
        input_sha=sha1,
        judge_version="v3",
        p_same=0.82,
        p_contain=0.15,
        verdict="same",
    )
    hit = get_event_pair_cache(repo, "art1", "art2", input_sha=sha1, judge_version="v3")
    assert hit is not None
    assert hit.p_same == 0.82
    assert hit.p_contain == 0.15
    assert get_event_pair_cache(repo, "art1", "art2", input_sha=sha2, judge_version="v3") is None
