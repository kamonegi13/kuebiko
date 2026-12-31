import { useQuery } from "@tanstack/react-query";
import { morningTriageApi } from "../../../api/morningTriage";
import { useOverviewWindow } from "../overviewWindow";
import { Loading, WidgetCard, WidgetError, type WidgetProps } from "../shared";

const LANE_LABELS: Record<"A1" | "A2" | "A3" | "A4", string> = {
  A1: "A1 国内実害・波及",
  A2: "A2 KEV・悪用中脆弱性",
  A3: "A3 海外軍事・地政学",
  A4: "A4 海外大規模・新TTP",
};

const MAX_TRIAGE_HOURS = 168;

export function MorningTriageWidget({ config }: WidgetProps) {
  const globalDays = useOverviewWindow();
  const explicitHours = Number(config?.hours ?? 0);
  const hours =
    explicitHours > 0
      ? Math.max(1, Math.min(MAX_TRIAGE_HOURS, explicitHours))
      : Math.max(24, Math.min(MAX_TRIAGE_HOURS, globalDays * 24));
  const clampedByMax = explicitHours <= 0 && globalDays * 24 > MAX_TRIAGE_HOURS;

  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: ["morning-triage", hours],
    queryFn: () => morningTriageApi.get(hours),
    staleTime: 60_000,
  });

  if (isLoading) {
    return (
      <WidgetCard title="今日の必読トリアージ (Lane A / B)">
        <Loading />
      </WidgetCard>
    );
  }
  if (isError || !data) {
    return (
      <WidgetCard title="今日の必読トリアージ (Lane A / B)">
        <WidgetError what="今日の必読トリアージ" onRetry={() => void refetch()} />
      </WidgetCard>
    );
  }

  return (
    <WidgetCard
      title={`今日の必読トリアージ (直近 ${data.window_hours}h${clampedByMax ? "・上限7日" : ""})`}
    >
      <div className="space-y-3 text-xs">
        <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
          {(["A1", "A2", "A3", "A4"] as const).map((ln) => {
            const bucket = data.today_must_read[ln];
            return (
              <div
                key={ln}
                className="rounded border border-border-subtle bg-surface-2 p-2.5"
              >
                <div className="mb-1.5 flex items-center justify-between font-medium text-fg">
                  <span>{LANE_LABELS[ln]}</span>
                  <span className="text-[11px] text-fg-subtle tnum">
                    {bucket.items.length}/{bucket.total}
                    {bucket.overflow > 0 ? ` (+${bucket.overflow} 折畳)` : ""}
                  </span>
                </div>
                {bucket.items.length === 0 ? (
                  <p className="m-0 text-[11px] text-fg-subtle">該当なし</p>
                ) : (
                  <ul className="space-y-1.5">
                    {bucket.items.slice(0, 5).map((item) => (
                      <li key={item.article_id} className="space-y-0.5">
                        <a
                          href={`/app/article/${encodeURIComponent(item.article_id)}`}
                          className="block truncate text-accent hover:underline"
                          title={item.title}
                        >
                          {item.title}
                        </a>
                        {item.reason_tags.length > 0 && (
                          <div className="flex flex-wrap gap-1">
                            {item.reason_tags.slice(0, 2).map((tag) => (
                              <span
                                key={tag}
                                className="rounded bg-surface-3 px-1.5 py-0.5 text-[10px] text-fg-muted"
                              >
                                {tag}
                              </span>
                            ))}
                          </div>
                        )}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            );
          })}
        </div>

        <div className="rounded border border-border-subtle bg-surface-2 p-2.5">
          <div className="mb-1.5 flex items-center justify-between font-medium text-fg">
            <span>Lane B: PIR/SIR 注目</span>
            <span className="text-[11px] text-fg-subtle tnum">
              {data.pir_highlights.items.length}/{data.pir_highlights.total}
            </span>
          </div>
          {data.pir_highlights.items.length === 0 ? (
            <p className="m-0 text-[11px] text-fg-subtle">該当なし</p>
          ) : (
            <ul className="space-y-1">
              {data.pir_highlights.items.slice(0, 5).map((item) => (
                <li key={item.article_id} className="flex items-center justify-between gap-2">
                  <a
                    href={`/app/article/${encodeURIComponent(item.article_id)}`}
                    className="truncate text-accent hover:underline"
                    title={item.title}
                  >
                    {item.title}
                  </a>
                  {item.reason_tags[0] && (
                    <span className="shrink-0 rounded bg-surface-3 px-1.5 py-0.5 text-[10px] text-fg-muted">
                      {item.reason_tags[0]}
                    </span>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="rounded border border-border-subtle bg-surface-2 p-2.5">
          <div className="mb-1.5 flex flex-wrap items-center justify-between gap-1 font-medium text-fg">
            <span>戦域別ウォッチャー (平常時 90 日週平均比)</span>
            <a href="/app/threat-situation" className="text-[11px] text-accent hover:underline">
              脅威状況で詳細 →
            </a>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {data.theatre_watch
              .filter((t) => t.recent_count > 0 || t.baseline_90d_weekly_avg > 0)
              .slice(0, 9)
              .map((t) => (
                <span
                  key={t.theatre}
                  className="rounded border border-border-subtle bg-surface-1 px-2 py-0.5 text-[11px] text-fg tnum"
                  title={`90日基準 実カバー日数: ${t.baseline_coverage_days}日`}
                >
                  {t.label_ja}: <b>{t.recent_count}</b>{" "}
                  <span className="text-fg-subtle">
                    (週平均 {t.baseline_90d_weekly_avg} / {t.baseline_coverage_days}d)
                  </span>
                </span>
              ))}
          </div>
          {data.note && <p className="m-0 mt-1.5 text-[10px] text-fg-subtle">{data.note}</p>}
        </div>
      </div>
    </WidgetCard>
  );
}
