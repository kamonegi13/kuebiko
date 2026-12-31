"""注目すべき脆弱性の判定 — 純ロジックの SSoT。

事前登録: docs/replay_prereg/vuln_notability_1213.md。
ダッシュボードの「重要脆弱性」(と将来の KPI「要対応」) が共有する定義。
DB・KEV cache に依存せず、呼び出し側 (``src/ui/services/vuln_notability_query``) が
証拠 (``CveEvidence``) を組んで渡す。

設計の要点:
- 単位は「主題としての CVE」。記事が触れるだけの CVE (まとめ記事・列挙) は数えない
  (``is_subject``)。
- 順位は**階層 (T0〜T3) の辞書式**で、重み付きの合算はしない (較正格子の前例)。
  T0 日本関連の悪用 / T1 悪用 ∧ 状態が 7 日以内に変わった / T2 悪用 (継続) /
  T3 悪用なし ∧ PoC・CVSS critical。
- **報じた記事の量は順位に使わない** (CLAUDE.md §7「収集量を重要性の代理にしない」)。
- 悪用の根拠は ``importance_v2`` の severity_basis (exploited / exploited_product) と、
  KEV 掲載日との差 (``kev_client`` と同じ根拠窓)。古い CVE の再報は根拠にしない。
- 最後の主題記事から 14 日で退出する (CVSS が高いだけでは居座らない)。
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Final

from src.tools.kev_client import KEV_EVIDENCE_LEAD_SLACK_DAYS, KEV_EVIDENCE_WINDOW_DAYS

#: 状態が変わった (KEV 入り・悪用の最初の根拠) とみなす新しさ。
NEW_STATE_DAYS: Final = 7
#: 最後の主題記事からこの日数で一覧から外れる。
RETENTION_DAYS: Final = 14

#: 記事ごとの悪用の確認とみなす importance_v2 の根拠。``kev`` は掲載日の窓を見られないので使わず、
#: KEV は ``kev_added`` との差で判定する。
EXPLOITED_BASES: Final = frozenset({"exploited", "exploited_product"})
#: 悪用の確認がない CVE を T3 (備える) に載せる根拠。
PREPARE_BASES: Final = frozenset({"poc", "cvss_critical"})

_JP_AFFECTED: Final = frozenset({"targeted", "affected"})
_SEVERITY_RANK: Final = {"S3": 3, "S2": 2, "S1": 1}
_TIER_RANK: Final = {"T0": 0, "T1": 1, "T2": 2, "T3": 3}


@dataclass(frozen=True)
class SubjectArticle:
    """CVE を主題とする記事 1 本 (事象時刻 ``ts`` は錨の値、aware)。"""

    article_id: str
    title: str
    url: str
    ts: datetime
    severity: str | None
    basis: str
    jp: str


@dataclass(frozen=True)
class CveEvidence:
    """1 つの CVE の判定材料。``kev_added`` は KEV 掲載日 (KEV に無い・日付不明は None)。"""

    cve: str
    kev_added: date | None
    articles: tuple[SubjectArticle, ...]
    #: 同じ事象の他の記事 (見出しに CVE が無い被害報告など) が示す日本関連。判定の補助にだけ使う。
    context_jp: str = "none"


@dataclass(frozen=True)
class NotableVuln:
    cve: str
    tier: str
    reasons: tuple[str, ...]
    jp: str
    severity: str | None
    kev_added: date | None
    first_exploit_at: datetime | None
    onset_at: datetime  # 状態が変わった時刻 (KEV 掲載日・悪用の最初の根拠)。階層内の並びに使う
    last_seen_at: datetime
    article_id: str
    title: str
    url: str


@dataclass(frozen=True)
class NotableCard:
    """同じ事象に属する CVE を束ねた表示単位。代表は最も上位のメンバー。"""

    tier: str
    cves: tuple[str, ...]
    headline: str | None
    reasons: tuple[str, ...]
    jp: str
    severity: str | None
    last_seen_at: datetime
    article_id: str
    title: str
    url: str


_TITLE_CVE_RE = re.compile(r"CVE-\d{4}-\d{4,7}", re.IGNORECASE)
_TITLE_MULTI_VULN_RE = re.compile(
    r"(?:複数(?:の)?脆弱性|脆弱性\s*\d+\s*件|\d+\s*件の脆弱性|まとめ|一覧|"
    r"multiple\s+vulnerabilit|several\s+vulnerabilit|\d+\s+(?:flaws|vulnerabilities|cves)\b|"
    r"patch\s+tuesday|monthly\s+rollup|security\s+updates?\s+for\s+multiple)",
    re.IGNORECASE,
)


def is_subject(
    cve: str,
    title: str,
    *,
    n_cves: int,
    is_roundup: bool,
    scope: str | None = None,
    summary: str = "",
) -> bool:
    """記事が ``cve`` を主題としているか。

    ``scope`` (``article_scope`` 共有判定: ``single`` / ``bulletin`` / ``multi`` / ``none``) を
    渡すと、``none`` は主題外とし、``multi`` は原則除外しつつ、Opus P1-10 監査提言に基づき
    「表題に単独 CVE のみが明記され複数脆弱性表現や roundup でない記事」の表題 CVE に限り
    主題として保護する (併記された本文 CVE のみ降格)。
    """
    cve_u = cve.upper()
    if scope == "none":
        return False
    if scope == "multi":
        if not is_roundup and not _TITLE_MULTI_VULN_RE.search(title):
            title_cves = {m.group(0).upper() for m in _TITLE_CVE_RE.finditer(title)}
            if len(title_cves) == 1 and cve_u in title_cves:
                return True
        return False
    if scope in (None, "unknown") and is_roundup:
        return False
    if cve_u in title.upper():
        return True
    if n_cves == 1:
        return True
    return scope == "single" and bool(summary) and cve_u in summary.upper()


def _kev_evidence(kev_added: date | None, article_ts: datetime) -> bool:
    """記事の時点で KEV 掲載が悪用の根拠になるか (``kev_client.any_cve_on_kev_at`` と同じ窓)。"""
    if kev_added is None:
        return False
    lag_days = (article_ts.date() - kev_added).days
    return -KEV_EVIDENCE_LEAD_SLACK_DAYS <= lag_days <= KEV_EVIDENCE_WINDOW_DAYS


def _is_exploited(article: SubjectArticle, kev_added: date | None) -> bool:
    return article.basis in EXPLOITED_BASES or _kev_evidence(kev_added, article.ts)


def _first_exploit_at(ev: CveEvidence) -> datetime | None:
    times = [a.ts for a in ev.articles if _is_exploited(a, ev.kev_added)]
    return min(times) if times else None


def _kev_now(kev_added: date | None, now: datetime) -> bool:
    """今 KEV に載っていて掲載から根拠窓以内か (一覧は「今の状態」を見る。記事の時点は問わない)。"""
    if kev_added is None:
        return False
    return 0 <= (now.date() - kev_added).days <= KEV_EVIDENCE_WINDOW_DAYS


def _kev_is_new(kev_added: date | None, now: datetime) -> bool:
    return kev_added is not None and 0 <= (now.date() - kev_added).days <= NEW_STATE_DAYS


def _tier(*, exploited: bool, jp_hit: bool, is_new: bool, prepare: bool) -> str | None:
    if exploited:
        if jp_hit:
            return "T0"
        return "T1" if is_new else "T2"
    return "T3" if prepare else None


def _reasons(
    ev: CveEvidence,
    live: tuple[SubjectArticle, ...],
    *,
    exploited: bool,
    is_new: bool,
    kev_now: bool,
) -> tuple[str, ...]:
    out: list[str] = []
    if ev.kev_added is not None and kev_now:
        out.append(f"KEV {ev.kev_added.month}/{ev.kev_added.day} 追加")
    if exploited:
        out.append("悪用確認")
    if is_new:
        out.append("新規")
    if any(a.jp in _JP_AFFECTED for a in live):
        out.append("日本で被害報告")
    elif ev.context_jp in _JP_AFFECTED:
        out.append("日本で被害報告 (同一事象)")
    if not exploited:
        out.append("PoC 公開" if any(a.basis == "poc" for a in live) else "CVSS critical")
    return tuple(dict.fromkeys(out))


def classify(ev: CveEvidence, now: datetime) -> NotableVuln | None:
    """1 つの CVE を階層に分ける。主題記事が無い・退出済み・根拠なしなら None。"""
    cutoff = now - timedelta(days=RETENTION_DAYS)
    live = tuple(a for a in ev.articles if a.ts >= cutoff)
    if not live:
        return None
    kev_now = _kev_now(ev.kev_added, now)
    exploited = kev_now or any(_is_exploited(a, ev.kev_added) for a in live)
    first = _first_exploit_at(ev)
    is_new = exploited and (
        _kev_is_new(ev.kev_added, now)
        or (first is not None and now - first <= timedelta(days=NEW_STATE_DAYS))
    )
    prepare = any(a.basis in PREPARE_BASES for a in live)
    jp_hit = any(a.jp in _JP_AFFECTED for a in live) or ev.context_jp in _JP_AFFECTED
    tier = _tier(exploited=exploited, jp_hit=jp_hit, is_new=is_new, prepare=prepare)
    if tier is None:
        return None
    latest = max(live, key=lambda a: a.ts)
    severity = max((a.severity for a in live if a.severity), key=_sev_rank, default=None)
    return NotableVuln(
        cve=ev.cve.upper(),
        tier=tier,
        reasons=_reasons(ev, live, exploited=exploited, is_new=is_new, kev_now=kev_now),
        jp=max((_best_jp(live), ev.context_jp), key=_jp_rank),
        severity=severity,
        kev_added=ev.kev_added,
        first_exploit_at=first,
        onset_at=_onset(ev, live, first=first, kev_now=kev_now, exploited=exploited),
        last_seen_at=latest.ts,
        article_id=latest.article_id,
        title=latest.title,
        url=latest.url,
    )


def _onset(
    ev: CveEvidence,
    live: tuple[SubjectArticle, ...],
    *,
    first: datetime | None,
    kev_now: bool,
    exploited: bool,
) -> datetime:
    """状態が変わった (注目になった) 時刻。並びの安定のため、続報の到着では動かさない。"""
    if not exploited:
        return min(a.ts for a in live)
    marks = [t for t in (first,) if t is not None]
    if kev_now and ev.kev_added is not None:
        marks.append(datetime(*ev.kev_added.timetuple()[:3], tzinfo=UTC))
    return min(marks) if marks else min(a.ts for a in live)


def _sev_rank(sev: str | None) -> int:
    return _SEVERITY_RANK.get(sev or "", 0)


def _jp_rank(jp: str) -> int:
    if jp in _JP_AFFECTED:
        return 2
    return 1 if jp == "mentioned" else 0


def _best_jp(live: Iterable[SubjectArticle]) -> str:
    return max((a.jp for a in live), key=_jp_rank, default="none")


def rank(
    evidences: Iterable[CveEvidence],
    now: datetime,
    *,
    cvss: Mapping[str, float] | None = None,
) -> list[NotableVuln]:
    """階層 → 日本関連 → 深刻度 → 状態が変わった時刻 → CVSS の順。記事の量・続報は見ない。"""
    scores = cvss or {}
    found = [v for ev in evidences if (v := classify(ev, now)) is not None]

    def key(v: NotableVuln) -> tuple[int, int, int, float, float, str]:
        return (
            _TIER_RANK[v.tier],
            -_jp_rank(v.jp),
            -_sev_rank(v.severity),
            -v.onset_at.timestamp(),
            -scores.get(v.cve, 0.0),
            v.cve,
        )

    return sorted(found, key=key)


def bundle_by_event(
    vulns: Iterable[NotableVuln],
    *,
    root_by_cve: Mapping[str, str],
    headline_by_root: Mapping[str, str],
) -> list[NotableCard]:
    """同じ事象の根に属する CVE を 1 枚にする。入力の順 (= 順位) を保つ。"""
    groups: dict[str, list[NotableVuln]] = {}
    for v in vulns:
        groups.setdefault(root_by_cve.get(v.cve) or f"cve:{v.cve}", []).append(v)
    cards: list[NotableCard] = []
    for root, members in groups.items():
        head = min(members, key=lambda m: _TIER_RANK[m.tier])
        cards.append(
            NotableCard(
                tier=head.tier,
                cves=tuple(m.cve for m in members),
                headline=headline_by_root.get(root),
                reasons=tuple(dict.fromkeys(r for m in members for r in m.reasons)),
                jp=_best_jp_of(members),
                severity=max((m.severity for m in members), key=_sev_rank, default=None),
                last_seen_at=max(m.last_seen_at for m in members),
                article_id=head.article_id,
                title=head.title,
                url=head.url,
            )
        )
    return sorted(cards, key=lambda c: _TIER_RANK[c.tier])


def _best_jp_of(members: Iterable[NotableVuln]) -> str:
    return max((m.jp for m in members), key=_jp_rank, default="none")


# aware な UTC を保証するための補助 (loader が DB の時刻文字列を変換するときに使う)。
def as_utc(ts: datetime) -> datetime:
    return ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts.astimezone(UTC)
