import { describe, expect, it } from "vitest";
import type { FeedStats } from "../../api/pages";
import { classifyFeed } from "./classify";

const ok = { consecutive_failures: 0, last_ok_at: "2026-12-18T00:00:00Z" } as never;

function stats(over: Partial<FeedStats>): FeedStats {
  return {
    feed_title: "t", posted_count: 0, dup_skipped: 0, alert_count: 0, brief_count: 0, watch_count: 0,
    high_count: 0, medium_count: 0, low_count: 0, first_seen_at: null, ...over,
  } as FeedStats;
}

describe("classifyFeed", () => {
  it("連続取得失敗 3 回以上は取得エラー", () => {
    expect(classifyFeed(stats({ posted_count: 20 }), { consecutive_failures: 3 } as never)).toBe("fetch_error");
  });
  it("本文抽出の失敗が 1 件だけなら本文取得エラーにしない (偶発)", () => {
    expect(classifyFeed(stats({ extract_failed_count: 1, triage_rejected: 1 }), ok)).toBe("triaged_out");
  });
  it("本文抽出の失敗が 3 件以上で記事化ゼロなら本文取得エラー", () => {
    expect(classifyFeed(stats({ extract_failed_count: 3 }), ok)).toBe("body_error");
  });
  it("記事化ゼロでも triage で落選した記録があれば要対処にしない", () => {
    expect(classifyFeed(stats({ triage_rejected: 8 }), ok)).toBe("triaged_out");
  });
  it("分析専用で取り込まれた媒体は静観", () => {
    expect(classifyFeed(stats({ analysis_only_count: 5 }), ok)).toBe("quiet");
  });
  it("理由の記録が何も無い記事化ゼロだけが要対処", () => {
    expect(classifyFeed(stats({}), ok)).toBe("warn");
  });
  it("投稿 10 件以上は正常・重要度 high 5 件以上は高貢献", () => {
    expect(classifyFeed(stats({ posted_count: 12 }), ok)).toBe("normal");
    expect(classifyFeed(stats({ posted_count: 12, high_count: 6 }), ok)).toBe("high_value");
  });
});
