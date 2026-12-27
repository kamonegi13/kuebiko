// 過去参照 (retrospection) + 運用 (ops) 系 widget。
// DailyPostsTrend / Health / RecentRuns。

import { useQuery } from "@tanstack/react-query";
import { dashboardApi } from "../../../api/runs";
import { pagesApi } from "../../../api/pages";
import { formatJst, formatJstCompact } from "../../../utils/date";
import {
  WidgetCard, Loading, Empty, WidgetError, StatusBadge, cfgNum, type WidgetProps,
} from "../shared";

// ── 日次投稿推移 (棒グラフ) ──
export function DailyPostsTrendWidget({ config }: WidgetProps) {
  const days = cfgNum(config, "days", 14);
  const { data, isError } = useQuery({ queryKey: ["dashboard-trend", days], queryFn: () => dashboardApi.summary(days), refetchInterval: 60_000 });
  const series = data?.summary.daily_posts ?? [];
  const max = Math.max(...series.map(([, n]) => n), 1);
  const total = series.reduce((s, [, n]) => s + n, 0);
  return (
    <WidgetCard title="日次投稿推移" href="/app/history" linkLabel="履歴 →">
      {isError ? <WidgetError /> : !data ? <Loading /> : series.length === 0 ? <Empty>投稿データなし。</Empty> : (
        <div className="space-y-1">
          <div className="flex items-end gap-px h-24">
            {series.map(([date, n]) => (
              <div key={date} className="flex-1 flex flex-col justify-end items-center group" title={`${date}: ${n}件`}>
                <span className="text-[11.5px] text-fg-subtle tnum opacity-0 group-hover:opacity-100">{n}</span>
                <div className="w-full bg-accent/60 hover:bg-accent rounded-sm" style={{ height: `${Math.max(2, (n / max) * 88)}px` }} />
              </div>
            ))}
          </div>
          <div className="text-[12px] text-fg-subtle text-right">直近{days}日 · 計 {total} 件</div>
        </div>
      )}
    </WidgetCard>
  );
}

// ── 死活監視 (Ollama / Discord / IMAP 疎通) ──
export function HealthWidget() {
  const { data, isError } = useQuery({ queryKey: ["dash-health"], queryFn: () => pagesApi.healthStatus(), refetchInterval: 2 * 60_000 });
  const checks = data?.checks ?? [];
  const order: Record<string, number> = { error: 0, warning: 1, ok: 2 };
  const sorted = [...checks].sort((a, b) => (order[a.status] ?? 9) - (order[b.status] ?? 9));
  return (
    <WidgetCard title="死活監視">
      {isError ? <WidgetError /> : !data ? <Loading /> : data.load_error ? (
        <Empty>設定読込エラー: {data.load_error}</Empty>
      ) : sorted.length === 0 ? <Empty>チェック項目なし。</Empty> : (
        <ul className="space-y-1">
          {sorted.map((c) => {
            const detail = c.detail;
            return (
              <li key={c.name} className="flex items-center gap-2 text-xs">
                <span className="font-semibold text-fg w-24 shrink-0 truncate" title={c.name}>{c.name}</span>
                <StatusBadge status={c.status} />
                <span className="text-fg-subtle truncate flex-1 min-w-0" title={detail}>{detail}</span>
              </li>
            );
          })}
        </ul>
      )}
    </WidgetCard>
  );
}

// ── 直近の実行 (run 一覧) ──
export function RecentRunsWidget({ config }: WidgetProps) {
  const per = cfgNum(config, "per", 6);
  const { data, isError } = useQuery({ queryKey: ["dashboard"], queryFn: () => dashboardApi.summary(7), refetchInterval: 30_000 });
  const runs = (data?.recent_runs ?? []).slice(0, per);
  return (
    <WidgetCard title="直近の実行" href="/app/schedule" linkLabel="実行管理 →">
      {isError ? <WidgetError /> : !data ? <Loading /> : runs.length === 0 ? <Empty>実行履歴なし。</Empty> : (
        <ul className="space-y-1">
          {runs.map((r) => (
            <li key={r.id} className="flex items-center gap-2 text-xs">
              <a href={`/app/run/${r.id}`} className="text-accent hover:underline tnum shrink-0">#{r.id}</a>
              <span className="text-fg font-mono truncate flex-1 min-w-0" title={r.pipeline}>{r.pipeline}</span>
              {r.posted > 0 && <span className="text-success tnum shrink-0" title="投稿">+{r.posted}</span>}
              <StatusBadge status={r.status} />
              <span className="text-fg-subtle shrink-0 w-16 text-right" title={formatJst(r.started_at)}>{formatJstCompact(r.started_at)}</span>
            </li>
          ))}
        </ul>
      )}
    </WidgetCard>
  );
}
