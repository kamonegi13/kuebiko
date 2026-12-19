// 国家情勢ボードのインライン統合部品 (4 KPI + 展開式のテンポ折れ線・アクター・分野・最新記事)。
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ChevronDown, ChevronRight } from "lucide-react";
import { api } from "../../api/client";
import type { TrendResponse } from "../../api/geo";
import type { SituationFace } from "../../api/types";
import { TrendChart } from "../../components/geo/TrendChart";
import { formatJstDate } from "../../utils/date";
import { goToActor } from "../../utils/intelNav";
import { intentLabel } from "../../utils/diamond";
import { TOGGLE_BTN_CLS } from "./styles";

const WINDOWS = [
  { value: "7", label: "7日" },
  { value: "30", label: "30日" },
  { value: "90", label: "90日" },
  { value: "365", label: "1年" },
] as const;

function FaceSummary({
  title,
  face,
  actorsLabel,
}: {
  title: string;
  face: SituationFace | null;
  actorsLabel: string;
}) {
  if (!face || face.total === 0) return null;
  return (
    <div className="rounded-md border border-border-subtle bg-bg/40 p-3 space-y-2">
      <div className="flex items-baseline justify-between">
        <span className="text-[12.5px] font-semibold text-fg">{title}</span>
        <span className="text-[12px] text-fg-muted tnum">{face.total} 件</span>
      </div>
      {face.actors && face.actors.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-[11px] text-fg-subtle">{actorsLabel}</span>
          {face.actors.slice(0, 6).map((a) => (
            <button
              key={a.actor_id}
              type="button"
              onClick={() => goToActor(a.actor_id)}
              className="rounded border border-accent/30 bg-accent-soft px-1.5 py-0.5 text-[11.5px] text-accent-hover hover:bg-accent/25 cursor-pointer"
            >
              {a.label} <span className="text-fg-subtle tnum">{a.count}</span>
            </button>
          ))}
        </div>
      )}
      {face.sectors && face.sectors.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-[11px] text-fg-subtle">標的分野</span>
          {face.sectors.slice(0, 6).map((s) => (
            <span
              key={s.sector}
              className="rounded border border-border-default bg-surface-2 px-1.5 py-0.5 text-[11.5px] text-fg-muted"
            >
              {s.label} <span className="text-fg-subtle tnum">{s.count}</span>
            </span>
          ))}
        </div>
      )}
      {face.intents.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-[11px] text-fg-subtle">動機</span>
          {face.intents.slice(0, 5).map((it) => (
            <span
              key={it.intent}
              className="rounded bg-surface-2 px-1.5 py-0.5 text-[11px] text-fg-muted"
            >
              {intentLabel(it.intent) || it.intent} {it.count}
            </span>
          ))}
        </div>
      )}
      {face.recent.length > 0 && (
        <ul className="m-0 p-0 list-none space-y-1 border-t border-border-subtle pt-2">
          {face.recent.slice(0, 4).map((r) => (
            <li key={r.article_id} className="text-[12px] flex items-baseline gap-2">
              <span className="text-[11px] font-mono text-fg-subtle shrink-0">
                {r.date ? formatJstDate(r.date) : "—"}
              </span>
              <a
                href={`/app/article/${encodeURIComponent(r.article_id)}`}
                className="text-fg hover:text-accent no-underline truncate"
              >
                {r.title}
              </a>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

interface NationSituationInlineProps {
  readonly iso: string;
}

export function NationSituationInline({ iso }: NationSituationInlineProps) {
  const [days, setDays] = useState<string>("30");
  const [expanded, setExpanded] = useState(false);
  const [basis, setBasis] = useState<"report" | "event">("report");

  const { data: sitData, isLoading } = useQuery({
    queryKey: ["situation", iso, days],
    queryFn: () => api.situation(iso, days),
  });

  const isEvent = basis === "event";
  const tempo: TrendResponse | null = sitData
    ? {
        group_by: "country",
        buckets: sitData.tempo.buckets,
        series: [
          {
            key: "cyber",
            label: "サイバー(攻撃者)",
            counts: isEvent ? sitData.tempo.cyber_event : sitData.tempo.cyber,
          },
          {
            key: "geopol",
            label: "地政学(当事国)",
            counts: isEvent ? sitData.tempo.geopol_event : sitData.tempo.geopol,
          },
        ],
      }
    : null;

  return (
    <div className="space-y-2.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="m-0 text-[12.5px] font-semibold tracking-wide text-fg-muted">
          国家情勢 (過去 {days} 日)
        </h4>
        <div className="inline-flex rounded-md border border-border-default overflow-hidden text-[11px]">
          {WINDOWS.map((w, idx) => (
            <button
              key={w.value}
              type="button"
              onClick={() => setDays(w.value)}
              className={`px-2 py-0.5 cursor-pointer ${idx > 0 ? "border-l border-border-default" : ""} ${
                days === w.value
                  ? "bg-accent-soft text-accent-hover font-semibold"
                  : "bg-surface-2 text-fg-muted hover:text-fg"
              }`}
            >
              {w.label}
            </button>
          ))}
        </div>
      </div>

      {isLoading ? (
        <p className="m-0 text-[12px] text-fg-subtle">読み込み中…</p>
      ) : sitData ? (
        <>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-2.5 text-[12px]">
            <div className="rounded-md border border-critical/25 bg-critical-soft px-3 py-2">
              <div className="text-critical/90 text-[11px] font-medium">攻撃者 (帰属)</div>
              <div className="text-[18px] font-bold text-fg tnum">{sitData.cyber?.total ?? 0}</div>
            </div>
            <div className="rounded-md border border-warning/25 bg-warning-soft px-3 py-2">
              <div className="text-warning/90 text-[11px] font-medium">標的 (被害)</div>
              <div className="text-[18px] font-bold text-fg tnum">
                {sitData.cyber_target?.total ?? 0}
              </div>
            </div>
            <div className="rounded-md border border-accent/25 bg-accent-subtle px-3 py-2">
              <div className="text-accent-hover text-[11px] font-medium">言及 (政策・態勢)</div>
              <div className="text-[18px] font-bold text-fg tnum">
                {sitData.cyber_mention?.total ?? 0}
              </div>
            </div>
            <div className="rounded-md border border-border-default bg-surface-2 px-3 py-2">
              <div className="text-fg-muted text-[11px] font-medium">地政学 (当事国)</div>
              <div className="text-[18px] font-bold text-fg tnum">
                {sitData.geopolitical?.total ?? 0}
              </div>
            </div>
          </div>

          <button
            type="button"
            onClick={() => setExpanded((v) => !v)}
            className={TOGGLE_BTN_CLS}
          >
            {expanded ? <ChevronDown className="size-3.5" /> : <ChevronRight className="size-3.5" />}
            {expanded ? "テンポ・内訳を閉じる" : "テンポ推移・アクター/分野の内訳を展開"}
          </button>

          {expanded && (
            <div className="space-y-3 pt-1">
              {tempo && tempo.buckets.length > 0 && (
                <div className="rounded-md border border-border-subtle bg-bg/40 p-3 space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[12px] font-semibold text-fg-muted">テンポ推移</span>
                    <div className="inline-flex rounded border border-border-default overflow-hidden text-[11px]">
                      <button
                        type="button"
                        onClick={() => setBasis("report")}
                        className={`px-2 py-0.5 cursor-pointer ${
                          !isEvent
                            ? "bg-accent-soft text-accent-hover font-semibold"
                            : "bg-surface-2 text-fg-muted"
                        }`}
                      >
                        報道日
                      </button>
                      <button
                        type="button"
                        onClick={() => setBasis("event")}
                        className={`px-2 py-0.5 border-l border-border-default cursor-pointer ${
                          isEvent
                            ? "bg-accent-soft text-accent-hover font-semibold"
                            : "bg-surface-2 text-fg-muted"
                        }`}
                      >
                        発生日
                      </button>
                    </div>
                  </div>
                  <TrendChart data={tempo} />
                </div>
              )}

              <div className="grid grid-cols-1 lg:grid-cols-2 gap-2.5">
                <FaceSummary title="攻撃者面 (帰属)" face={sitData.cyber} actorsLabel="攻撃主体" />
                <FaceSummary title="標的面 (被害)" face={sitData.cyber_target} actorsLabel="攻撃元" />
                <FaceSummary
                  title="言及面 (政策・態勢)"
                  face={sitData.cyber_mention}
                  actorsLabel="関連主体"
                />
                <FaceSummary
                  title="地政学面 (当事国)"
                  face={sitData.geopolitical}
                  actorsLabel="関連主体"
                />
              </div>
            </div>
          )}
        </>
      ) : (
        <p className="m-0 text-[12px] text-fg-subtle">国家情勢データがありません。</p>
      )}
    </div>
  );
}
