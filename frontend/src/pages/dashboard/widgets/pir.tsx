// SIR (収集要求) 系 widget。
// PirCoverage (充足/ギャップ) / PirSpotlight (縦断 narrative)。

import { useQuery } from "@tanstack/react-query";
import { pirApi } from "../../../api/pir";
import { spotlightApi, type SpotlightPeriod, SPOTLIGHT_DEFAULT_PERIOD } from "../../../api/spotlight";
import { formatJstCompact } from "../../../utils/date";
import { vocabLabel } from "../../../hooks/useVocab";
import { sirHref, sirListHref } from "../../../utils/intelNav";
import { WidgetCard, Loading, Empty, WidgetError, type WidgetProps } from "../shared";

export function PirCoverageWidget() {
  const { data, isError } = useQuery({ queryKey: ["pir-dashboard"], queryFn: () => pirApi.dashboardOverview(), refetchInterval: 60_000 });
  const items = data?.items ?? [];
  const sorted = [...items].sort((a, b) => {
    if (a.match_count_7d === 0 && b.match_count_7d !== 0) return -1;
    if (b.match_count_7d === 0 && a.match_count_7d !== 0) return 1;
    return b.match_count_7d - a.match_count_7d;
  });
  return (
    <WidgetCard title="SIR 充足 / ギャップ" href={sirListHref()} linkLabel="SIR →">
      {isError ? <WidgetError /> : !data ? <Loading /> : sorted.length === 0 ? <Empty>SIR データなし。</Empty> : (
        <div className="space-y-0.5">
          {sorted.map((it) => {
            const maxSpark = Math.max(...it.sparkline_7d, 1);
            const status = it.match_count_7d === 0 ? "zero" : it.match_count_7d < 3 ? "low" : "active";
            const dotColor = status === "zero" ? "bg-warning" : status === "low" ? "bg-fg-subtle" : "bg-accent";
            return (
              <a key={it.pir_id} href={sirHref(it.pir_id)}
                className="flex items-center gap-2 px-1 py-0.5 rounded hover:bg-surface-2 no-underline group" title={it.title}>
                <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${dotColor}`} aria-label={status} />
                <span className="flex-1 min-w-0 truncate text-sm text-fg group-hover:text-accent-hover">{it.title}</span>
                <div className="inline-flex items-end gap-px h-4 w-10 shrink-0" aria-label="7-day sparkline">
                  {it.sparkline_7d.map((n, i) => (
                    <div key={i} className={`w-1 rounded-sm ${n === 0 ? "bg-surface-3" : "bg-accent/60"}`}
                      style={{ height: `${Math.max(2, (n / maxSpark) * 16)}px` }} />
                  ))}
                </div>
                <span className={`tnum text-sm font-semibold w-7 text-right ${status === "zero" ? "text-warning" : "text-fg"}`}>{it.match_count_7d}</span>
              </a>
            );
          })}
          <div className="mt-1 text-[12px] text-fg-subtle text-right">直近7日の該当件数 · 0件=収集の空白</div>
        </div>
      )}
    </WidgetCard>
  );
}

// ── SIR Spotlight: spotlight 有効な SIR の縦断 narrative ──
// 可読性: 展開式にせず「見えたまま読める」。冗長を削り (headline/outlook を各2行に
// バウンド)、SIR 名をラベル化 + 件数を右肩へ、アイテム境界を強めて塊で見えるように。
// 全文は Synthesis ドリルに委ねる (per-item 展開の手間を排除)。
export function PirSpotlightWidget({ mobile }: WidgetProps) {
  // ⚠ かつて "weekly" 固定だった。2026-08-29 の日次化で生成は rolling7 に移ったのに
  // ここが取り残され、**18 日前の内容を出していた** (2026-09-16 実測: weekly の最終生成
  // 08-29 / rolling7 は当日)。既定 (rolling7) が決定を持つので上書きしない。
  const period: SpotlightPeriod = SPOTLIGHT_DEFAULT_PERIOD;
  const { data, isError } = useQuery({
    queryKey: ["dash-spotlight", period],
    queryFn: () => spotlightApi.list(period),
    refetchInterval: 10 * 60_000,
  });
  const items = data?.items ?? [];
  return (
    <WidgetCard title={`SIR Spotlight (${vocabLabel("period_type", period)})`} href={sirListHref()} linkLabel="SIR →">
      {isError ? <WidgetError /> : !data ? <Loading /> : items.length === 0 ? (
        <Empty>{vocabLabel("period_type", period)} の Spotlight はまだありません。</Empty>
      ) : (
        <div className="divide-y divide-border-subtle">
          {items.map((sp) => (
            <div key={sp.pir_id} className="py-3 first:pt-0 last:pb-0">
              {/* L1 SIR ラベル + 件数 (走査アンカー)。accent バーで「見出し」を明示 */}
              <div className="flex items-baseline gap-2 mb-1">
                <span className="w-0.5 h-3.5 rounded-full bg-accent/60 shrink-0" aria-hidden />
                <span className="flex-1 min-w-0 truncate text-[13.5px] font-semibold text-accent-hover" title={sp.pir_title}>
                  {sp.pir_title}
                </span>
                <span className="shrink-0 text-[13px] text-fg-subtle tnum" title="該当件数">{sp.article_count} 件</span>
              </div>
              {/* L2 BLUF (主役): 少し大きく濃く、2 行でバウンド */}
              <div className="text-fg font-medium text-[14px] leading-snug line-clamp-2">{sp.headline}</div>
              {/* L3 分析 (補助): 淡く小さく、mobile は省略 / desktop は 2 行 */}
              {!mobile && sp.outlook && (
                <div className="text-[13.5px] text-fg-muted leading-relaxed line-clamp-2 mt-1">{sp.outlook}</div>
              )}
              {/* L4 メタ (最弱) */}
              <div className="text-[12px] text-fg-subtle mt-1.5">{formatJstCompact(sp.generated_at)}</div>
            </div>
          ))}
        </div>
      )}
    </WidgetCard>
  );
}
