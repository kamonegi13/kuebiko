// 購読ソース一覧の健全性の分類 (層別に壊れた場所を名指しする)。
// SubscriptionsPage.tsx から分離してテストできるようにした (2026-12-18)。
import type { FeedStats, Subscription } from "../../api/pages";
import type { GroupKey } from "./shared";

/** 連続取得失敗がこの回数以上 = 取得系の異常 (要対処)。毎時 fetch なので 3 ≈ 3 時間分。 */
export const FETCH_ERROR_THRESHOLD = 3;
/** 本文抽出の失敗がこの件数以上で「本文取得エラー」。1〜2 件は偶発で、全滅とは言えない。 */
export const BODY_ERROR_MIN_FAILURES = 3;

export function classifyFeed(s: FeedStats | undefined, health?: Subscription["health"]): GroupKey {
  // ① feed 取得層: 連続失敗中は stats の有無に関係なく「取得エラー」
  if (health && health.consecutive_failures >= FETCH_ERROR_THRESHOLD) return "fetch_error";
  if (!s) {
    // stats なし ≠ 異常とは限らない: 取得 OK なら「30日 記事化なし」(低頻度/全落ち) として静観側へ
    return health?.last_ok_at ? "quiet" : "no_data";
  }
  const total = s.posted_count + s.dup_skipped;
  // ② 本文取得層: feed は取れて記事レコードは届くが、本文抽出が (ほぼ) 全滅している
  if (total === 0 && (s.extract_failed_count ?? 0) >= BODY_ERROR_MIN_FAILURES) return "body_error";
  if (total === 0) {
    // 取得も本文も正常で記事化ゼロの理由が分かるものは「要対処」にしない:
    //  - 全件が triage で落選 (取得・本文は正常。落選の中身は詳細の「triage で不採用」で見る)
    //  - 分析専用 (配信しない) として取り込まれた
    if ((s.triage_rejected ?? 0) > 0) return "triaged_out";
    if ((s.analysis_only_count ?? 0) > 0) return "quiet";
    // ③ 理由の記録が何も無いのに 30 日 記事化ゼロ: 要対処 (feed 側が枯れた等)
    return "warn";
  }
  // high-importance 5+ 件: 高貢献
  if (s.high_count >= 5) return "high_value";
  // 投稿 10+ 件: 正常
  if (s.posted_count >= 10) return "normal";
  return "quiet";
}
