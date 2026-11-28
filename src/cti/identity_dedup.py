"""投稿直前 dedup ゲート (2026-08-19 統合)。

``run_pipeline`` (``src/pipeline/orchestrator.py``) の投稿ループが記事ごとに順に
呼んでいた 4 層の dedup チェックを 1 つのゲート関数 ``check_pre_post_dedup`` に集約する:

1. dedup_key 完全一致 (in-run + 48h 履歴、Phase 5L-4) — ``check_dedup_key_duplicate``
2. CVE-ID 正規化 (in-run + 48h 履歴、Phase 5T-V-2) — ``check_cve_duplicate``
3. content 署名 Jaccard (24h/72h、Phase B) — ``check_content_duplicate``
4. victim_org 完全一致 (24h、Step 3 2026-08-19) — ``check_victim_org_duplicate``

呼出順序・失敗理由文言・ログイベント名は統合前 (orchestrator.py) と同一に保つ
(1-3 は機械的な抽出であり挙動不変、4 のみ新規)。各層のアルゴリズム自体は元の実装
(dedup_key/CVE 正規化はここに移設、content は ``src.cti.content_dedup``、victim_org は
``src.cti.entity_dedup``) のまま変更していない — 混ぜない。

層 1-3 (URL 既読 / embedding、``src/pipeline/filters.py``) はここに含まれない — 生
Article 段階・LLM 呼出前の早期 skip であり、本ゲート (LLM 生成後・投稿直前) とは別の
関心事 (LLM コスト回避) を持つため意図的に対象外。

2026-11-28 に 2 つの再設計が入り、旗を組み合わせたときの順序をここで決める
(どの旗も 0 なら判定は統合前と同一):

- 層の順: dedup_key → CVE → content → CVE 群 (``DEDUP_CVE_SET``) → victim_org。
  最初に一致した層で返す。
- ``DEDUP_ROOT_DELIVERED`` (``src/cti/dedup_strict.py``) は**根の候補の集合**を絞る旗で、
  全層の DB 照会 (CVE 群・正規化 victim_org を含む) に ``delivered_only`` として効く。
  同じ run の記憶 (鍵・CVE・被害組織・CVE 群) からは、呼び出し側 (orchestrator) が抑止した
  記事の登録を外す (``forget_roots`` / ``forget_set_roots``)。
- ``DEDUP_VICTIM_PRIMARY`` は victim_org 層の**一致の条件**を絞る旗で、そのとき有効な照合器
  (``DEDUP_VICTIM_ORG_V2`` が 1 なら正規化した鍵 + 同じ run の記憶、それ以外は従来の
  完全一致) が見つけた候補に対して「主たる被害組織どうしの一致・一覧の規模でない・根が
  roundup/stats でない」を当てる。正規化の側では主たる被害組織の比較も正規化した鍵で行う。
  同じ run の記憶では、記事ごとに主たる被害組織の鍵を ``_PRIMARY_PREFIX`` 付きで別に持つ
  (同じ run の根の種別は未分類のため種別の免除は当てない)。
- ``shadow``: ``DEDUP_VICTIM_ORG_V2`` / ``DEDUP_CVE_SET`` の影の記録は本番の組
  (``options``) の上で計算する。``DEDUP_ROOT_DELIVERED`` / ``DEDUP_VICTIM_PRIMARY`` の影は
  ``src/pipeline/dedup_strict_shadow.py`` がゲート全体を厳格な組で当て直し (v2 / CVE 群の旗は
  本番と同じ値のまま)、その間の各層のログは ``quiet_dedup_logs`` で出さない。
"""

from __future__ import annotations

from dataclasses import dataclass

from src.cti.content_dedup import find_recent_content_duplicate
from src.cti.dedup_key import extract_cve_id
from src.cti.dedup_strict import (
    VICTIM_LISTING_MIN,
    DedupStrictOptions,
    clean_victims,
    dedup_logs_quiet,
    is_listing,
    primary_victims_match,
)
from src.cti.dedup_v2 import (
    CVE_SET_MIN_COUNT,
    IN_RUN_MAX_ORGS,
    cve_set_mode,
    cve_sets_match,
    extract_cve_set,
    find_recent_cve_set_match,
    find_recent_org_match,
    org_keys,
    victim_org_v2_mode,
)
from src.cti.entity_dedup import find_recent_victim_org_duplicate, victim_org_dedup_enabled
from src.cti.victim_org_filter import PROTECTED_CATEGORIES
from src.logging_config import get_logger
from src.storage.run_history import ArticleRecord, RunHistoryRepository
from src.tools.article_model import Article
from src.tools.discord_publisher import BriefingMessage

_log = get_logger(__name__)

# Step 3: victim_org × 日付の dedup 窓。ransomware_ingest の ±60日窓 (続報許容の設計)
# とは別 — ニュースの続報 (24h 超) は正当な情報のため、24h 以内のみ強制 skip する
# (memory [[dedup_window_48h_design_intent]] / layer4-5 の 48h 窓と同じ思想)。
_VICTIM_ORG_DEDUP_WITHIN_HOURS = 24
#: 主たる被害組織の照合で見る根の候補の数 (同じ名前の配信が 24h にこれ以上並ぶことはまず無い)
_VICTIM_PRIMARY_CANDIDATES = 20
_DEFAULT_OPTIONS = DedupStrictOptions()
#: 同じ run の被害組織の記憶で、主たる被害組織の鍵に付ける接頭辞。正規化した鍵は空白類
#: (``\x1f`` を含む) を除くので、通常の鍵と衝突しない
_PRIMARY_PREFIX = "primary\x1f"


def _info(event: str, **kw: object) -> None:
    """層のログ。重複判定の影の計算の中 (``quiet_dedup_logs``) では出さない。"""
    if not dedup_logs_quiet():
        _log.info(event, **kw)


@dataclass(frozen=True)
class DedupGateResult:
    """gate が重複を判定したときの結果 (ログは各層内で完結)。

    ``prior_article_id`` は一致先の記事 id (同一 run 内の一致など特定できなければ None)。
    一致先自体が重複なら、その重複元 (根) を指す — 重複の連鎖を 1 段にたたむ。
    """

    failure_reason: str
    prior_article_id: str | None = None


#: 同じ run の中で見た鍵 → 最初に配信した記事 id (2026-11-20、11-19 監査 D3 I-1)。
#: set でも受ける (後方互換) が、その場合は根の id を記録できない。
SeenRoots = set[str] | dict[str, str]


def _seen_root(seen: SeenRoots, key: str) -> tuple[bool, str | None]:
    if isinstance(seen, dict):
        return (key in seen, seen.get(key))
    return (key in seen, None)


def _remember(seen: SeenRoots, key: str, art_id: str) -> None:
    if isinstance(seen, dict):
        seen.setdefault(key, art_id)
    else:
        seen.add(key)


def _root_id(prior: object) -> str | None:
    """一致先レコードから重複元の根の id を取る (一致先が重複なら、その duplicate_of)。"""
    root = getattr(prior, "duplicate_of", None) or getattr(prior, "article_id", None)
    return str(root) if root else None


def check_dedup_key_duplicate(
    *,
    msg: BriefingMessage,
    art_id: str,
    channel: str,
    dedup_repo: RunHistoryRepository | None,
    cross_channel_seen_keys: SeenRoots,
    options: DedupStrictOptions = _DEFAULT_OPTIONS,
) -> DedupGateResult | None:
    """Phase 5L-4: dedup_key 完全一致 (in-run + 48h 履歴) の ch 横断 dedup。

    ``src/pipeline/orchestrator.py`` から機械的に抽出 (Step 1, 挙動不変)。skip 不要
    なら ``cross_channel_seen_keys`` に ``dedup_key`` を追加する副作用を持つ (元実装の
    まま — 同一 run 内の後続記事が同 key を検出できるようにするため)。
    """
    msg_dedup_key = msg.metadata.get("dedup_key")
    if not (isinstance(msg_dedup_key, str) and msg_dedup_key):
        return None
    seen_key, root = _seen_root(cross_channel_seen_keys, msg_dedup_key)
    if seen_key:
        _info(
            "cross_channel_dedup_skipped",
            article_id=art_id,
            requested_channel=channel,
            dedup_key=msg_dedup_key,
            reason="same_run_higher_priority_already_posted",
        )
        return DedupGateResult(
            f"cross-ch dedup: same key in this run ({msg_dedup_key})", prior_article_id=root
        )
    if dedup_repo is not None:
        prior = dedup_repo.find_recent_article_by_dedup_key(
            msg_dedup_key, within_hours=48, delivered_only=options.root_delivered
        )
        if prior is not None:
            _info(
                "cross_channel_dedup_skipped",
                article_id=art_id,
                requested_channel=channel,
                dedup_key=msg_dedup_key,
                reason="prior_post_within_48h",
                prior_channel=prior.posted_channel,
            )
            return DedupGateResult(
                f"cross-ch dedup: prior post 48h ({prior.posted_channel})",
                prior_article_id=_root_id(prior),
            )
    _remember(cross_channel_seen_keys, msg_dedup_key, art_id)
    return None


def check_cve_duplicate(
    *,
    msg: BriefingMessage,
    art_id: str,
    channel: str,
    dedup_repo: RunHistoryRepository | None,
    cross_channel_seen_cves: SeenRoots,
    options: DedupStrictOptions = _DEFAULT_OPTIONS,
) -> DedupGateResult | None:
    """Phase 5T-V-2: 正規化 CVE-ID による 48h 以内の強制 skip。

    ``src/pipeline/orchestrator.py`` から機械的に抽出 (Step 1, 挙動不変)。同 CVE で
    別 dedup_key になる LLM 出力のばらつきを吸収する。48h 超は続報として許容
    (memory [[dedup_window_48h_design_intent]])。
    """
    if dedup_repo is None:
        return None
    msg_dedup_key = msg.metadata.get("dedup_key")
    cve_id = extract_cve_id(
        dedup_key=msg_dedup_key if isinstance(msg_dedup_key, str) else None,
        title=msg.title,
    )
    seen_cve, cve_root = _seen_root(cross_channel_seen_cves, cve_id) if cve_id else (False, None)
    if cve_id and seen_cve:
        _info(
            "cve_normalized_dedup_skipped",
            article_id=art_id,
            requested_channel=channel,
            cve_id=cve_id,
            reason="same_cve_in_this_run",
        )
        return DedupGateResult(
            f"cve dedup: same CVE in this run ({cve_id})", prior_article_id=cve_root
        )
    if cve_id:
        prior_cve = dedup_repo.find_recent_post_by_cve(
            cve_id, within_hours=48, delivered_only=options.root_delivered
        )
        if prior_cve is not None:
            _info(
                "cve_normalized_dedup_skipped",
                article_id=art_id,
                requested_channel=channel,
                cve_id=cve_id,
                reason="prior_post_within_48h",
                prior_channel=prior_cve.posted_channel,
                prior_dedup_key=prior_cve.dedup_key,
            )
            return DedupGateResult(
                f"cve dedup: prior post 48h "
                f"({prior_cve.posted_channel}, key={prior_cve.dedup_key})",
                prior_article_id=_root_id(prior_cve),
            )
        _remember(cross_channel_seen_cves, cve_id, art_id)
    return None


def check_content_duplicate(
    *,
    msg: BriefingMessage,
    art_id: str,
    channel: str,
    dedup_repo: RunHistoryRepository | None,
    article: Article | None,
    options: DedupStrictOptions = _DEFAULT_OPTIONS,
) -> DedupGateResult | None:
    """Phase B-content-dedup: cross-source 同 advisory dedup (title signature Jaccard)。

    ``src/pipeline/orchestrator.py`` から呼出制御 (skip 判定 / ログ) のみを集約
    (Step 2)。アルゴリズム自体は ``src.cti.content_dedup.find_recent_content_duplicate``
    のまま変更していない。
    """
    if dedup_repo is None:
        return None
    try:
        content_dup = find_recent_content_duplicate(
            repo=dedup_repo,
            title=msg.title or "",
            summary=msg.summary or "",
            # URL 中の advisory id (JVNVU 等) が唯一の決定論的同一性キーになるケース
            # (JVN 日英別タイトル) があるため URL も渡す
            url=(article.url if article is not None else ""),
            candidate_article_id=art_id,
            delivered_only=options.root_delivered,
        )
    except Exception as e:  # noqa: BLE001
        _log.warning(
            "content_dedup_lookup_failed",
            article_id=art_id,
            error=f"{type(e).__name__}: {e}",
        )
        return None
    if content_dup is None:
        return None
    _info(
        "content_dedup_skipped",
        article_id=art_id,
        requested_channel=channel,
        prior_article_id=content_dup.article_id,
        prior_feed=content_dup.feed_title,
    )
    return DedupGateResult(
        f"content_dedup: cross-source match "
        f"(prior={content_dup.feed_title}, key={content_dup.dedup_key})",
        prior_article_id=_root_id(content_dup),
    )


def check_victim_org_duplicate(
    *,
    msg: BriefingMessage,
    art_id: str,
    channel: str,
    dedup_repo: RunHistoryRepository | None,
    seen_victim_orgs: SeenRoots | None = None,
    options: DedupStrictOptions = _DEFAULT_OPTIONS,
) -> DedupGateResult | None:
    """Step 3 (2026-08-19): victim_org × 24h の双方向 dedup。

    ``src/sources/ransomware_ingest.py`` の「ニュースが同一 victim_org を扱っていれば
    ransomware.live 側を重複扱いする」一方向チェックの逆方向を埋める — RSS/Grok の
    breach/incident 記事から「同一 victim_org が直近で既に posted 済みか」(ransomware.live
    含む全 source) を能動的に確認する。

    対象は category が breach/incident の記事のみ (``src.cti.victim_org_filter.
    PROTECTED_CATEGORIES`` — victim_org のベンダ誤混入対策で使う「実被害カテゴリ」の
    既存境界をそのまま再利用し、複製定義を避ける)。窓は 24h 限定 (ransomware_ingest
    の ±60日窓とは別物) — 24h 超の続報は正当な情報のため殺さない。victim_org は完全
    一致 (lower/trim) のみで判定し、部分一致・fuzzy はしない (誤爆で別組織の事案を
    潰す方が害が大きい)。``VICTIM_ORG_DEDUP=0`` で無効化できる (既定 ON)。

    ``options.victim_primary`` (``DEDUP_VICTIM_PRIMARY``) なら、有効な照合器 (v2 の正規化 /
    従来の完全一致) が見つけた候補のうち主たる被害組織どうしが一致するものだけを根にする。
    """
    if dedup_repo is None or not victim_org_dedup_enabled():
        return None
    if msg.category not in PROTECTED_CATEGORIES:
        return None
    victim_orgs = msg.metadata.get("victim_orgs") or []
    if not isinstance(victim_orgs, list):
        return None
    v2_mode = victim_org_v2_mode()
    if v2_mode == "1":
        return _victim_org_v2_gate(
            art_id,
            channel,
            victim_orgs,
            dedup_repo,
            seen_victim_orgs,
            record_only=False,
            options=options,
        )
    try:
        if options.victim_primary:
            match = _find_primary_victim_match(
                dedup_repo, victim_orgs, art_id=art_id, delivered_only=options.root_delivered
            )
        else:
            match = find_recent_victim_org_duplicate(
                dedup_repo,
                victim_orgs,
                within_hours=_VICTIM_ORG_DEDUP_WITHIN_HOURS,
                exclude_article_id=art_id,
                delivered_only=options.root_delivered,
            )
    except Exception as e:  # noqa: BLE001 — DB 障害等でも投稿ループ自体は継続する
        _log.warning(
            "victim_org_dedup_lookup_failed",
            article_id=art_id,
            error=f"{type(e).__name__}: {e}",
        )
        return None
    if match is None:
        if v2_mode == "shadow":
            _victim_org_v2_gate(
                art_id,
                channel,
                victim_orgs,
                dedup_repo,
                seen_victim_orgs,
                record_only=True,
                options=options,
            )
        return None
    matched_org, prior = match
    _info(
        "victim_org_dedup_skipped",
        article_id=art_id,
        requested_channel=channel,
        victim_org=matched_org,
        prior_article_id=prior.article_id,
        prior_channel=prior.posted_channel,
    )
    return DedupGateResult(
        f"victim_org dedup: prior post {_VICTIM_ORG_DEDUP_WITHIN_HOURS}h "
        f"(org={matched_org}, article={prior.article_id})",
        prior_article_id=_root_id(prior),
    )


def _find_primary_victim_match(
    repo: RunHistoryRepository, victim_orgs: list[object], *, art_id: str, delivered_only: bool
) -> tuple[str, ArticleRecord] | None:
    """主たる被害組織どうしの一致 (``DEDUP_VICTIM_PRIMARY``、従来の完全一致の照合器の上)。

    一覧の記事は照合しない。
    """
    victims = clean_victims(victim_orgs)
    if not victims or is_listing(victims):
        return None
    primary = victims[0]
    candidates = repo.recent_posted_articles_by_victim_org(
        primary,
        within_hours=_VICTIM_ORG_DEDUP_WITHIN_HOURS,
        exclude_article_id=art_id,
        delivered_only=delivered_only,
        limit=_VICTIM_PRIMARY_CANDIDATES,
    )
    if not candidates:
        return None
    kinds = repo.get_article_kinds([c.article_id for c in candidates])
    for prior in candidates:
        root_victims = repo.get_victim_orgs_ordered(prior.article_id)
        if primary_victims_match(victims, root_victims, kinds.get(prior.article_id)):
            return primary, prior
    return None


def _in_run_org_match(
    keys: list[str], seen: SeenRoots, *, primary_only: bool
) -> tuple[str, str | None] | None:
    """同じ run の記憶の一致 (理由, 根)。``primary_only`` は主たる被害組織の鍵どうしだけ。"""
    if primary_only:
        if not keys or len(keys) >= VICTIM_LISTING_MIN:
            return None
        hit, root = _seen_root(seen, _PRIMARY_PREFIX + keys[0])
        if hit:
            return f"victim_org dedup: same org in this run (org={keys[0]})", root
        return None
    for key in keys:
        hit, root = _seen_root(seen, key)
        if hit:
            return f"victim_org dedup: same org in this run (org={key})", root
    return None


def _remember_orgs(keys: list[str], seen: SeenRoots, art_id: str) -> None:
    """通った記事の被害組織を同じ run の記憶に載せる (一覧・まとめ記事は載せない)。

    主たる被害組織の鍵 (``_PRIMARY_PREFIX``) は旗に関わらず載せる — 本番が
    ``DEDUP_VICTIM_PRIMARY=0`` でも、影の計算 (同じ記憶の写し) が主たる被害組織で照合できる
    ように。この鍵は ``primary_only`` の照合でしか読まないので、旗が 0 の判定は変わらない。
    """
    if not 0 < len(keys) <= IN_RUN_MAX_ORGS:
        return
    for key in keys:
        _remember(seen, key, art_id)
    if len(keys) < VICTIM_LISTING_MIN:
        _remember(seen, _PRIMARY_PREFIX + keys[0], art_id)


def _victim_org_v2_gate(
    art_id: str,
    channel: str,
    victim_orgs: list[object],
    dedup_repo: RunHistoryRepository,
    seen_victim_orgs: SeenRoots | None,
    *,
    record_only: bool,
    options: DedupStrictOptions = _DEFAULT_OPTIONS,
) -> DedupGateResult | None:
    """``DEDUP_VICTIM_ORG_V2``: 法人格の正規化 + 同じ run の先行記事 + まとめ記事を根にしない。

    ``record_only`` (shadow) は一致をログ ``victim_org_dedup_v2_shadow`` に出すだけで None。
    同じ run の記憶は、被害組織が ``IN_RUN_MAX_ORGS`` 件以下の記事だけが載る (リーク一覧を除く)。
    ``options`` の厳格化 (根を配信済みに限る・主たる被害組織どうし) はこの照合器の上に当てる。
    """
    orgs = [str(o) for o in victim_orgs]
    keys = org_keys(orgs)
    reason: str | None = None
    root: str | None = None
    if seen_victim_orgs is not None:
        in_run = _in_run_org_match(keys, seen_victim_orgs, primary_only=options.victim_primary)
        if in_run is not None:
            reason, root = in_run
    if reason is None:
        try:
            match = find_recent_org_match(
                dedup_repo,
                orgs,
                within_hours=_VICTIM_ORG_DEDUP_WITHIN_HOURS,
                exclude_article_id=art_id,
                delivered_only=options.root_delivered,
                primary_only=options.victim_primary,
            )
        except Exception as e:  # noqa: BLE001 — DB 障害等でも投稿ループ自体は継続する
            _log.warning(
                "victim_org_dedup_lookup_failed",
                article_id=art_id,
                error=f"{type(e).__name__}: {e}",
            )
            return None
        if match is not None:
            org, prior = match
            reason = (
                f"victim_org dedup: prior post {_VICTIM_ORG_DEDUP_WITHIN_HOURS}h "
                f"(org={org}, article={prior.article_id})"
            )
            root = _root_id(prior)
    if reason is None:
        if seen_victim_orgs is not None:
            _remember_orgs(keys, seen_victim_orgs, art_id)
        return None
    _info(
        "victim_org_dedup_v2_shadow" if record_only else "victim_org_dedup_skipped",
        article_id=art_id,
        requested_channel=channel,
        prior_article_id=root,
        reason=reason,
    )
    return None if record_only else DedupGateResult(reason, prior_article_id=root)


def check_cve_set_duplicate(
    *,
    msg: BriefingMessage,
    art_id: str,
    channel: str,
    dedup_repo: RunHistoryRepository | None,
    seen_cve_sets: list[tuple[str, frozenset[str]]] | None = None,
    options: DedupStrictOptions = _DEFAULT_OPTIONS,
) -> DedupGateResult | None:
    """``DEDUP_CVE_SET``: CVE 群が同じ記事 (KEV 追加の告知等) の重複を止める (2026-11-28)。

    見出し・要約に CVE が書かれない告知は content 層が一致を見られず、別媒体の同じ告知が
    3 本届いた。記事の IOC から取った CVE 群を、同じ run の先行記事 (``seen_cve_sets``) と
    直近 48h に配信済みの記事の CVE 群 (article_entities) に Jaccard で照合する。
    """
    mode = cve_set_mode()
    if mode == "0" or dedup_repo is None:
        return None
    cves = extract_cve_set(msg.iocs)
    if len(cves) < CVE_SET_MIN_COUNT:
        return None
    reason: str | None = None
    root: str | None = None
    for prior_id, prior_cves in seen_cve_sets or []:
        if cve_sets_match(cves, prior_cves):
            reason, root = "cve_set dedup: same CVE set in this run", prior_id
            break
    if reason is None:
        try:
            prior = find_recent_cve_set_match(
                dedup_repo, cves, exclude_article_id=art_id, delivered_only=options.root_delivered
            )
        except Exception as e:  # noqa: BLE001 — DB 障害等でも投稿ループ自体は継続する
            _log.warning(
                "cve_set_dedup_lookup_failed", article_id=art_id, error=f"{type(e).__name__}: {e}"
            )
            return None
        if prior is not None:
            reason = (
                f"cve_set dedup: prior post 48h "
                f"({prior.posted_channel}, article={prior.article_id})"
            )
            root = _root_id(prior)
    if reason is None:
        if seen_cve_sets is not None:
            seen_cve_sets.append((art_id, cves))
        return None
    _info(
        "cve_set_dedup_shadow" if mode == "shadow" else "cve_set_dedup_skipped",
        article_id=art_id,
        requested_channel=channel,
        prior_article_id=root,
        cve_count=len(cves),
        reason=reason,
    )
    return None if mode == "shadow" else DedupGateResult(reason, prior_article_id=root)


def check_pre_post_dedup(
    *,
    msg: BriefingMessage,
    art_id: str,
    channel: str,
    dedup_repo: RunHistoryRepository | None,
    article: Article | None,
    cross_channel_seen_keys: SeenRoots,
    cross_channel_seen_cves: SeenRoots,
    seen_victim_orgs: SeenRoots | None = None,
    seen_cve_sets: list[tuple[str, frozenset[str]]] | None = None,
    options: DedupStrictOptions = _DEFAULT_OPTIONS,
) -> DedupGateResult | None:
    """投稿直前 dedup 4 層を順に評価する統合ゲート (Step 2)。

    最初に一致した層で即座に skip 判定を返す (short-circuit、統合前と同じ順序:
    dedup_key → CVE → content → victim_org)。呼び出し側 (orchestrator) は結果が
    非 None なら outcome を ``skipped_duplicate`` にし、``skipped_for_mark_read`` へ
    追加して continue する。
    """
    dedup_key_result = check_dedup_key_duplicate(
        msg=msg,
        art_id=art_id,
        channel=channel,
        dedup_repo=dedup_repo,
        cross_channel_seen_keys=cross_channel_seen_keys,
        options=options,
    )
    if dedup_key_result is not None:
        return dedup_key_result

    cve_result = check_cve_duplicate(
        msg=msg,
        art_id=art_id,
        channel=channel,
        dedup_repo=dedup_repo,
        cross_channel_seen_cves=cross_channel_seen_cves,
        options=options,
    )
    if cve_result is not None:
        return cve_result

    content_result = check_content_duplicate(
        msg=msg,
        art_id=art_id,
        channel=channel,
        dedup_repo=dedup_repo,
        article=article,
        options=options,
    )
    if content_result is not None:
        return content_result

    cve_set_result = check_cve_set_duplicate(
        msg=msg,
        art_id=art_id,
        channel=channel,
        dedup_repo=dedup_repo,
        seen_cve_sets=seen_cve_sets,
        options=options,
    )
    if cve_set_result is not None:
        return cve_set_result

    return check_victim_org_duplicate(
        msg=msg,
        art_id=art_id,
        channel=channel,
        dedup_repo=dedup_repo,
        seen_victim_orgs=seen_victim_orgs,
        options=options,
    )


__all__ = [
    "DedupGateResult",
    "check_content_duplicate",
    "check_cve_duplicate",
    "check_cve_set_duplicate",
    "check_dedup_key_duplicate",
    "check_pre_post_dedup",
    "check_victim_org_duplicate",
]
