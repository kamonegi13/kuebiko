import { useQuery } from "@tanstack/react-query";
import { morningTriageApi } from "../../../api/morningTriage";
import { Loading, WidgetCard, WidgetError, type WidgetProps } from "../shared";

const LANE_LABELS: Record<"A1" | "A2" | "A3" | "A4", string> = {
  A1: "A1 国内実害・波及",
  A2: "A2 KEV・悪用中脆弱性",
  A3: "A3 海外軍事・地政学",
  A4: "A4 海外大規模・新TTP",
};

export function MorningTriageWidget({ config }: WidgetProps) {
  const hours = Number(config?.hours ?? 24) || 24;
  const { data, isLoading, isError } = useQuery({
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
        <WidgetError />
      </WidgetCard>
    );
  }

  return (
    <WidgetCard title={`今日の必読トリアージ (直近 ${data.window_hours}h)`}>
      <div className="space-y-3 text-xs">
        <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
          {(["A1", "A2", "A3", "A4"] as const).map((ln) => {
            const bucket = data.today_must_read[ln];
            return (
              <div key={ln} className="rounded border border-slate-700/60 bg-slate-900/40 p-2">
                <div className="mb-1 flex items-center justify-between font-medium text-slate-200">
                  <span>{LANE_LABELS[ln]}</span>
                  <span className="text-[11px] text-slate-400">
                    {bucket.items.length}/{bucket.total}
                    {bucket.overflow > 0 ? ` (+${bucket.overflow} 折畳)` : ""}
                  </span>
                </div>
                {bucket.items.length === 0 ? (
                  <p className="text-[11px] text-slate-500">該当なし</p>
                ) : (
                  <ul className="space-y-1">
                    {bucket.items.slice(0, 5).map((item) => (
                      <li key={item.article_id} className="truncate">
                        <a
                          href={`/app/article/${encodeURIComponent(item.article_id)}`}
                          className="text-sky-300 hover:underline"
                          title={item.title}
                        >
                          {item.title}
                        </a>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            );
          })}
        </div>

        <div className="rounded border border-slate-700/60 bg-slate-900/40 p-2">
          <div className="mb-1 flex items-center justify-between font-medium text-slate-200">
            <span>Lane B: PIR/SIR 注目</span>
            <span className="text-[11px] text-slate-400">
              {data.pir_highlights.items.length}/{data.pir_highlights.total}
            </span>
          </div>
          {data.pir_highlights.items.length === 0 ? (
            <p className="text-[11px] text-slate-500">該当なし</p>
          ) : (
            <ul className="space-y-1">
              {data.pir_highlights.items.slice(0, 5).map((item) => (
                <li key={item.article_id} className="truncate">
                  <a
                    href={`/app/article/${encodeURIComponent(item.article_id)}`}
                    className="text-emerald-300 hover:underline"
                    title={item.title}
                  >
                    {item.title}
                  </a>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="rounded border border-slate-700/60 bg-slate-900/40 p-2">
          <div className="mb-1 flex items-center justify-between font-medium text-slate-200">
            <span>戦域別ウォッチャー (平常時 90 日週平均比)</span>
            <span className="text-[10px] text-slate-400">{data.note}</span>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {data.theatre_watch
              .filter((t) => t.recent_count > 0 || t.baseline_90d_weekly_avg > 0)
              .slice(0, 9)
              .map((t) => (
                <span
                  key={t.theatre}
                  className="rounded bg-slate-800 px-2 py-0.5 text-[11px] text-slate-200"
                >
                  {t.label_ja}: <b>{t.recent_count}</b> (週平均 {t.baseline_90d_weekly_avg})
                </span>
              ))}
          </div>
        </div>
      </div>
    </WidgetCard>
  );
}
