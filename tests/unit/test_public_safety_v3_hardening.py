"""PR-1 (Track 1B v3): 公開安全フィルタ & マスク根治 (Opus F1/F3-F8/M1-M4) の回帰テスト。"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from src.cti.source_basis import classify_source_tier, load_reliability_patterns
from src.export.public_safety_filter import (
    MASK_PLACEHOLDER,
    VictimConfirmation,
    is_non_org_victim_name,
    is_public_confirmed_victim,
    is_unresolved_victim_incident,
    scrub_unconfirmed_names,
)
from src.export.public_safety_query import (
    allowed_public_article_ids,
    filter_articles_payload_public_safe,
    is_article_public_safe,
    is_event_public_safe,
    normalize_gate_since,
    public_mask_specs_for_articles,
    public_mask_specs_for_events,
)
from src.storage.article_victims_store import ArticleVictimRow, upsert_article_victims
from src.storage.run_history import RunHistoryRepository


def _seed_run(repo: RunHistoryRepository, ts: str) -> None:
    with repo._connect() as conn:  # noqa: SLF001
        conn.execute(
            "INSERT INTO runs (id, pipeline, started_at, status) VALUES (1, 'test', ?, 'done')",
            (ts,),
        )


def test_f1_ascii_name_matches_japanese_adjacent_and_punctuation_suffix() -> None:
    """F1: 英字名が日本語隣接 (`Acmeが`) や記号末尾 (`Acme Inc.`) でも確実にマスクされる。"""
    out1, n1 = scrub_unconfirmed_names("Acmeが被害を受け、AcmeCoは無関係", ["Acme"])
    assert out1 == f"{MASK_PLACEHOLDER}が被害を受け、AcmeCoは無関係"
    assert n1 == 1

    out2, n2 = scrub_unconfirmed_names("Acme Inc. was breached; Acme Inc.が公表", ["Acme Inc."])
    assert out2 == f"{MASK_PLACEHOLDER} was breached; {MASK_PLACEHOLDER}が公表"
    assert n2 == 2


def test_f7_single_pass_protects_confirmed_names_and_placeholder() -> None:
    """F7: 1 パス最長一致で confirmed 保護語と `[未確認組織]` 自身の破壊を防ぐ。"""
    out, n = scrub_unconfirmed_names(
        "Acme Corp は確定被害、Acme と組織は未確認",
        ["Acme", "組織"],
        protected_names=["Acme Corp"],
    )
    assert out == f"Acme Corp は確定被害、{MASK_PLACEHOLDER} と{MASK_PLACEHOLDER}は未確認"
    assert n == 2


def test_m3_non_org_exact_match_and_upstream_upsert_guard(tmp_path: Path) -> None:
    """M3: 国名・汎用プレースホルダ完全一致のみ除外し、`の` 含む実在組織名は保持する。"""
    assert is_non_org_victim_name("日本") is True
    assert is_non_org_victim_name("Japan") is True
    assert is_non_org_victim_name("名前の無い組織") is True
    assert is_non_org_victim_name("兵庫県立人と自然の博物館") is False
    assert is_non_org_victim_name("日本デジタル庁") is False
    assert is_non_org_victim_name("日本KFC") is False

    repo = RunHistoryRepository(tmp_path / "m3.db")
    ts = datetime.now(UTC).isoformat()
    _seed_run(repo, ts)
    with repo._connect() as conn:  # noqa: SLF001
        conn.execute(
            "INSERT INTO articles (run_id, article_id, url, title, feed_title, category, "
            "published_at, created_at, status, summary, public_suppressed) "
            "VALUES (1, 'a1', 'https://ex.test/1', 't', 'CISA', 'incident', "
            "?, ?, 'posted', 's', 0)",
            (ts, ts),
        )
    saved = upsert_article_victims(
        repo,
        "a1",
        [
            ArticleVictimRow(article_id="a1", row_idx=0, name="日本", confirmation="possible"),
            ArticleVictimRow(
                article_id="a1", row_idx=1, name="名前の無い組織", confirmation="possible"
            ),
            ArticleVictimRow(
                article_id="a1",
                row_idx=2,
                name="兵庫県立人と自然の博物館",
                confirmation="confirmed",
            ),
            ArticleVictimRow(
                article_id="a1", row_idx=3, name="日本デジタル庁", confirmation="confirmed"
            ),
        ],
    )
    assert saved == 2
    with repo._connect() as conn:  # noqa: SLF001
        names = [r["name"] for r in conn.execute("SELECT name FROM article_victims").fetchall()]
    assert names == ["兵庫県立人と自然の博物館", "日本デジタル庁"]


def test_f3_m4_possible_access_confirmed_uses_source_reliability_ssot(tmp_path: Path) -> None:
    """F3/M4: 信頼ソースの possible+access_confirmed=1+subject のみ許容し social 系は遮断。"""
    load_reliability_patterns(force_reload=True)
    assert classify_source_tier("Dark Web Informer", "https://darkwebinformer.com/rss/") == "social"
    assert classify_source_tier("ransomware.live", "https://ransomware.live/rss") == "social"
    assert classify_source_tier("@Ransom_DB", "https://x.com/Ransom_DB/status/1") == "social"

    assert (
        is_public_confirmed_victim(
            VictimConfirmation(
                org_name="WADAX",
                confirmation="possible",
                access_confirmed=True,
                role="subject",
                trusted_source=True,
            )
        )
        is True
    )
    assert (
        is_public_confirmed_victim(
            VictimConfirmation(
                org_name="Rogers",
                confirmation="possible",
                access_confirmed=True,
                role="subject",
                trusted_source=False,
            )
        )
        is False
    )
    assert (
        is_public_confirmed_victim(
            VictimConfirmation(
                org_name="CollateralOrg",
                confirmation="possible",
                access_confirmed=True,
                role="other",
                trusted_source=True,
            )
        )
        is False
    )
    assert (
        is_public_confirmed_victim(
            VictimConfirmation(
                org_name="BlankConfOrg",
                confirmation="",
                access_confirmed=True,
                role="subject",
                trusted_source=True,
            )
        )
        is False
    )

    repo = RunHistoryRepository(tmp_path / "m4.db")
    ts = datetime.now(UTC).isoformat()
    _seed_run(repo, ts)
    with repo._connect() as conn:  # noqa: SLF001
        conn.execute(
            "INSERT INTO articles (run_id, article_id, url, title, feed_title, category, "
            "published_at, created_at, status, summary, public_suppressed) VALUES "
            "(1, 'a-wadax', 'https://rocket-boys.co.jp/1', 'GMO WADAX 不正アクセス', "
            "'セキュリティニュース', 'incident', ?, ?, 'posted', 's', 0),"
            "(1, 'a-dwi', 'https://darkwebinformer.com/1', 'フランス国民議会', "
            "'Dark Web Informer', 'incident', ?, ?, 'posted', 's', 0),"
            "(1, 'a-ransomdb', 'https://x.com/Ransom_DB/1', 'Rogers 掲載', "
            "'@Ransom_DB', 'incident', ?, ?, 'posted', 's', 0),"
            "(1, 'a-other', 'https://news.example/2', '付随言及', "
            "'ITmedia', 'incident', ?, ?, 'posted', 's', 0)",
            (ts, ts, ts, ts, ts, ts, ts, ts),
        )
        conn.execute(
            "INSERT INTO article_victims (article_id, row_idx, name, role, impact, confirmation, "
            "count_scope, size, access_confirmed, resolution_source, created_at) VALUES "
            "('a-wadax', 0, 'WADAX', 'subject', 'unauthorized_access', 'possible', 'own', "
            "'large', 1, 'kb_exact', ?),"
            "('a-dwi', 0, 'フランス国民議会', 'subject', 'data_exposure', 'possible', 'own', "
            "'large', 1, 'article', ?),"
            "('a-ransomdb', 0, 'Rogers', 'subject', 'data_exposure', 'possible', 'own', "
            "'large', 1, 'article', ?),"
            "('a-other', 0, 'CollateralOrg', 'other', 'data_exposure', 'possible', 'own', "
            "'large', 1, 'article', ?)",
            (ts, ts, ts, ts),
        )

    assert is_article_public_safe(repo, "a-wadax") is True
    assert is_article_public_safe(repo, "a-dwi") is False
    assert is_article_public_safe(repo, "a-ransomdb") is False
    assert is_article_public_safe(repo, "a-other") is False
    specs = public_mask_specs_for_articles(repo, ["a-wadax"])
    assert specs["a-wadax"].forbidden == ()
    assert "WADAX" in specs["a-wadax"].protected


def test_m1_m2_f4_event_scoped_masking_without_cross_event_leak(tmp_path: Path) -> None:
    """M1/M2/F4: 別事象汚染ゼロ・遮断兄弟から未確認名継承・公開兄弟の confirmed で控除。"""
    repo = RunHistoryRepository(tmp_path / "m124.db")
    ts = datetime.now(UTC).isoformat()
    _seed_run(repo, ts)
    with repo._connect() as conn:  # noqa: SLF001
        conn.execute(
            "INSERT INTO articles (run_id, article_id, url, title, feed_title, category, "
            "published_at, created_at, status, summary, public_suppressed) VALUES "
            "(1, 'a-e1-pub', 'https://ex.test/1', 'Event1 続報 SecretClaimCo と Xchanging Italy', "
            "'ITmedia', 'incident', ?, ?, 'posted', 's', 0),"
            "(1, 'a-e1-sup', 'https://ex.test/2', 'Event1 遮断記事', "
            "'ITmedia', 'incident', ?, ?, 'posted', 's', 1),"
            "(1, 'a-e1-ok2', 'https://ex.test/3', 'Event1 確定記事', "
            "'ITmedia', 'incident', ?, ?, 'posted', 's', 0),"
            "(1, 'a-e2-pub', 'https://ex.test/4', 'Event2 日本KFC 無関係記事', "
            "'ITmedia', 'incident', ?, ?, 'posted', 's', 0)",
            (ts, ts, ts, ts, ts, ts, ts, ts),
        )
        # a-e1-sup (遮断記事) が SecretClaimCo (claimed_only) と HiddenConfirmed (confirmed) を持つ
        # a-e1-ok2 (公開記事) が Xchanging Italy (confirmed) を持つ
        # a-e1-pub は未検査 (victim行 0) だが、同一事象 a-e1-sup の SecretClaimCo を継承する (F4)
        # かつ a-e1-sup の confirmed は非公開記事なので控除に使えない (M2)
        conn.execute(
            "INSERT INTO article_victims (article_id, row_idx, name, role, impact, confirmation, "
            "count_scope, size, access_confirmed, resolution_source, created_at) VALUES "
            "('a-e1-sup', 0, 'SecretClaimCo', 'subject', 'data_exposure', 'claimed_only', 'own', "
            "'unknown', 0, 'article', ?),"
            "('a-e1-sup', 1, 'HiddenConfirmed', 'subject', 'data_exposure', 'confirmed', 'own', "
            "'unknown', 1, 'article', ?),"
            "('a-e1-ok2', 0, 'Xchanging Italy', 'subject', 'data_exposure', 'confirmed', 'own', "
            "'large', 1, 'article', ?),"
            "('a-e1-ok2', 1, 'Xchanging Italy', 'supplier', 'data_exposure', 'possible', 'own', "
            "'large', 0, 'article', ?),"
            "('a-e1-ok2', 2, 'HiddenConfirmed', 'other', 'data_exposure', 'possible', 'own', "
            "'unknown', 0, 'article', ?)",
            (ts, ts, ts, ts, ts),
        )
        conn.execute(
            "INSERT INTO event_items (id, status, importance, first_reported_at, last_reported_at, "
            "origin, current_version, public_suppressed, created_at, updated_at) VALUES "
            "('ev-1', 'open', 8, ?, ?, 'live', 0, 0, ?, ?),"
            "('ev-2', 'open', 8, ?, ?, 'live', 0, 0, ?, ?)",
            (ts, ts, ts, ts, ts, ts, ts, ts),
        )
        conn.execute(
            "INSERT INTO event_item_members (item_id, article_id, joined_at) VALUES "
            "('ev-1', 'a-e1-pub', ?), ('ev-1', 'a-e1-sup', ?), ('ev-1', 'a-e1-ok2', ?),"
            "('ev-2', 'a-e2-pub', ?)",
            (ts, ts, ts, ts),
        )

    art_specs = public_mask_specs_for_articles(repo, ["a-e1-pub", "a-e2-pub"])
    # F4: a-e1-pub は未検査でも遮断兄弟 a-e1-sup の SecretClaimCo を継承
    assert "SecretClaimCo" in art_specs["a-e1-pub"].forbidden
    # M2: 非公開兄弟 a-e1-sup の confirmed は控除に使われず HiddenConfirmed はマスクのまま
    assert "HiddenConfirmed" in art_specs["a-e1-pub"].forbidden
    # M2: 公開兄弟 a-e1-ok2 の confirmed で Xchanging Italy は控除され保護語に入る
    assert "Xchanging Italy" not in art_specs["a-e1-pub"].forbidden
    assert "Xchanging Italy" in art_specs["a-e1-pub"].protected
    # M1: 無関係な別事象 a-e2-pub には一切波及しない
    assert art_specs["a-e2-pub"].forbidden == ()

    ev_specs = public_mask_specs_for_events(
        repo, {"ev-1": ["a-e1-pub", "a-e1-sup", "a-e1-ok2"], "ev-2": ["a-e2-pub"]}
    )
    assert "SecretClaimCo" in ev_specs["ev-1"].forbidden
    assert ev_specs["ev-2"].forbidden == ()


def test_f5_fail_closed_on_non_connectable_repo_and_bad_payload(tmp_path: Path) -> None:
    """F5: `_connect` なしの repo や非 list の payload['articles'] を fail-open させない。"""
    dummy = SimpleNamespace()
    with pytest.raises(TypeError):
        is_article_public_safe(dummy, "a1")
    with pytest.raises(TypeError):
        is_event_public_safe(dummy, "ev1")
    with pytest.raises(TypeError):
        allowed_public_article_ids(dummy, ["a1"])
    with pytest.raises(TypeError):
        public_mask_specs_for_articles(dummy, ["a1"])

    repo = RunHistoryRepository(tmp_path / "f5.db")
    with pytest.raises(TypeError):
        filter_articles_payload_public_safe(repo, {"articles": "not-a-list"})


def test_f6_gate_since_validation_and_space_vs_t_timestamp_comparison(tmp_path: Path) -> None:
    """F6: 不正な切替時刻は fail-closed に倒れ、空白区切り created_at でも同日素通りしない。"""
    assert normalize_gate_since("") == ""
    assert normalize_gate_since("2027-01-01T00:00:00Z") == "2027-01-01T00:00:00+00:00"
    assert normalize_gate_since("not-a-timestamp") == "9999-12-31T23:59:59+00:00"

    repo = RunHistoryRepository(tmp_path / "f6.db")
    _seed_run(repo, "2027-01-01T00:00:00+00:00")
    with repo._connect() as conn:  # noqa: SLF001
        # 空白区切りの created_at (T より ASCII が小さい ' ') でもゲート以後と正しく判定される
        conn.execute(
            "INSERT INTO articles (run_id, article_id, url, title, feed_title, category, "
            "published_at, created_at, status, summary, public_suppressed) "
            "VALUES (1, 'a-space', 'https://ex.test/sp', '未検査事案', 'CISA', 'incident', "
            "'2027-01-01 00:10:00', '2027-01-01 00:10:00', 'posted', 's', 0)"
        )
    # ゲート時刻 00:00:00Z より後なので、未検査インシデント記事は遮断される (同日素通りゼロ)
    assert is_article_public_safe(repo, "a-space", gate_since="2027-01-01T00:00:00Z") is False
    # ゲート時刻より前なら移行前扱いとして通過
    assert is_article_public_safe(repo, "a-space", gate_since="2027-01-01T01:00:00Z") is True


def test_f8_python_and_sql_agree_on_checked_zero_victim_incident() -> None:
    """F8: 検査済みの 0 被害インシデント記事は Python 側でも SQL 側と同じく公開許容。"""
    assert is_unresolved_victim_incident("breach", [], checked=False) is True
    assert is_unresolved_victim_incident("breach", [], checked=True) is False
    assert is_unresolved_victim_incident("breach", [], checked=False, no_victim_scope=True) is False


def test_public_news_list_uses_per_event_masking_no_cross_contamination(tmp_path: Path) -> None:
    """M1 実統合: public_news.list_public_news で事象 A の未確認名が事象 B を壊さない。"""
    from src.ui.api import public_news

    repo = RunHistoryRepository(tmp_path / "pn.db")
    ts = datetime.now(UTC).isoformat()
    _seed_run(repo, ts)
    with repo._connect() as conn:  # noqa: SLF001
        conn.execute(
            "INSERT INTO articles (run_id, article_id, url, title, feed_title, category, "
            "published_at, created_at, status, importance, summary, public_suppressed) VALUES "
            "(1, 'a1', 'https://ex.test/1', 'ConfirmedCo と SharedWord被害', 'CISA', 'incident', "
            "?, ?, 'posted', 'high', 's1', 0),"
            "(1, 'a2', 'https://ex.test/2', '別事象の SharedWord 解説', 'CISA', 'vulnerability', "
            "?, ?, 'posted', 'high', 's2', 0)",
            (ts, ts, ts, ts),
        )
        conn.execute(
            "INSERT INTO article_victims (article_id, row_idx, name, role, impact, confirmation, "
            "count_scope, size, access_confirmed, resolution_source, created_at) VALUES "
            "('a1', 0, 'ConfirmedCo', 'subject', 'data_exposure', 'confirmed', 'own', "
            "'large', 1, 'article', ?),"
            "('a1', 1, 'SharedWord', 'other', 'data_exposure', 'claimed_only', 'own', "
            "'unknown', 0, 'article', ?)",
            (ts, ts),
        )
        conn.execute(
            "INSERT INTO event_items (id, status, importance, first_reported_at, last_reported_at, "
            "origin, current_version, public_suppressed, created_at, updated_at) VALUES "
            "('ev-a', 'open', 'high', ?, ?, 'live', 0, 0, ?, ?),"
            "('ev-b', 'open', 'high', ?, ?, 'live', 0, 0, ?, ?)",
            (ts, ts, ts, ts, ts, ts, ts, ts),
        )
        conn.execute(
            "INSERT INTO event_item_members (item_id, article_id, joined_at) VALUES "
            "('ev-a', 'a1', ?), ('ev-b', 'a2', ?)",
            (ts, ts),
        )
    with patch.object(public_news, "_repo", return_value=repo):
        res = public_news.list_public_news(limit=10)
    by_id = {it["id"]: it["headline"] for it in res["items"]}
    assert MASK_PLACEHOLDER in by_id["ev-a"]
    assert "SharedWord" not in by_id["ev-a"]
    assert "SharedWord" in by_id["ev-b"]
    assert MASK_PLACEHOLDER not in by_id["ev-b"]
