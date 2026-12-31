// P4-07: 戦域別 ±14 日並列相関パネル (海外軍事・地政学動向 × サイバー事案)。
// EVENT_TS_EXPR 錨 + 90 日週平均ベースライン + 実カバー日数 + 因果断定禁止の注記を明示する。

import { useQuery } from "@tanstack/react-query";
import { fetchTheatreCorrelation, type TheatreCorrelationRow } from "../../api/geo";
import { QueryError } from "../../components/QueryState";
import { useCapability } from "../../hooks/useCapability";

function SparkBars({
  counts,
  toneClass,
  label,
}: {
  counts: number[];
  toneClass: string;
  label: string;
}) {
  const maxVal = Math.max(1, ...counts);
  return (
    <div className="flex items-end gap-0.5 h-6" aria-label={label}>
      {counts.map((c, idx) => {
        const pct = c > 0 ? Math.max(18, Math.round((c / maxVal) * 100)) : 8;
        return (
          <span
            key={idx}
            title={`${c} 件`}
            className={`flex-1 rounded-t-sm ${c > 0 ? toneClass : "bg-border-subtle/50"}`}
            style={{ height: `${pct}%` }}
          />
        );
      })}
    </div>
  );
}

function TheatreCard({ row, windowDays }: { row: TheatreCorrelationRow; windowDays: number }) {
  return (
    <div className="bg-surface-1 border border-border-subtle rounded-lg p-3.5 space-y-2.5">
      <div className="flex items-baseline justify-between gap-2">
        <h4 className="m-0 text-[13px] font-semibold text-fg">{row.label}</h4>
        <span className="text-[11px] text-fg-subtle">{row.isos.join(" / ")}</span>
      </div>

      <div className="space-y-1">
        <div className="flex items-baseline justify-between text-[12px]">
          <span className="text-fg-muted">軍事・地政学 ({windowDays}日)</span>
          <span className="tnum text-fg">
            <strong>{row.military_geo_count}</strong> 件{" "}
            <span className="text-fg-subtle">
              (週平均 {row.military_geo_weekly_rate.toFixed(1)} / 90日基準{" "}
              {row.military_geo_weekly_baseline.toFixed(1)})
            </span>
          </span>
        </div>
        <SparkBars
          counts={row.military_geo_daily}
          toneClass="bg-warning"
          label={`${row.label} 軍事・地政学日次推移`}
        />
      </div>

      <div className="space-y-1">
        <div className="flex items-baseline justify-between text-[12px]">
          <span className="text-fg-muted">サイバー事案 ({windowDays}日)</span>
          <span className="tnum text-fg">
            <strong>{row.cyber_count}</strong> 件{" "}
            <span className="text-fg-subtle">
              (週平均 {row.cyber_weekly_rate.toFixed(1)} / 90日基準{" "}
              {row.cyber_weekly_baseline.toFixed(1)})
            </span>
          </span>
        </div>
        <SparkBars
          counts={row.cyber_daily}
          toneClass="bg-accent"
          label={`${row.label} サイバー事案日次推移`}
        />
      </div>
    </div>
  );
}

export function TheatreCorrelationPanel() {
  const cap = useCapability();
  const isStatic = cap.mode === "static";
  const q = useQuery({
    queryKey: ["geo-theatre-correlation", 14, 90],
    queryFn: () => fetchTheatreCorrelation(14, 90),
    enabled: !isStatic,
    staleTime: 300_000,
  });

  if (isStatic) return null;
  if (q.isLoading) {
    return <div className="text-[12.5px] text-fg-subtle">戦域別並列相関を読み込み中…</div>;
  }
  if (q.error || !q.data) {
    return (
      <QueryError
        what="戦域別並列相関"
        error={q.error}
        onRetry={() => void q.refetch()}
      />
    );
  }
  const d = q.data;
  return (
    <div className="space-y-3" data-testid="theatre-correlation-panel">
      <div className="flex flex-wrap items-center justify-between gap-2 text-[12px] text-fg-subtle">
        <span className="tnum">
          直近 {d.window_days} 日推移 vs 過去 {d.baseline_days} 日週平均 (実カバー日数:{" "}
          {d.coverage_days}/{d.baseline_days} 日 / 錨: 報道時刻)
        </span>
        <a href="/app/map" className="text-accent hover:underline">
          脅威マップで詳細を見る →
        </a>
      </div>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        {d.theatres.map((row) => (
          <TheatreCard key={row.id} row={row} windowDays={d.window_days} />
        ))}
      </div>
      <p className="m-0 text-[11.5px] text-fg-subtle leading-relaxed">{d.disclaimer}</p>
    </div>
  );
}
