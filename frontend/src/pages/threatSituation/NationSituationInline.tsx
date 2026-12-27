// 国家情勢相関ビュー (折りたたみなし・常時表示)。
// 他の画面 (PMESIITab) と全く同じ TrendChart + FacePanel を再利用してデザインと情報を統一。
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";
import type { TrendResponse } from "../../api/geo";
import { Seg } from "../../components/Shell";
import { TrendChart } from "../../components/geo/TrendChart";
import { FacePanel } from "../../components/tabs/PMESIITab";
import { QueryError } from "../../components/QueryState";
import { goToActor } from "../../utils/intelNav";
import { OCCURRED_MODE_LABEL, TIME_VOCAB, formatTimeCoverage } from "../../utils/timeVocab";

const WINDOWS: { v: string; label: string }[] = [
  { v: "7", label: "7d" },
  { v: "30", label: "30d" },
  { v: "90", label: "90d" },
  { v: "365", label: "1y" },
];

interface NationSituationInlineProps {
  readonly iso: string;
}

export function NationSituationInline({ iso }: NationSituationInlineProps) {
  const [days, setDays] = useState<string>("30");
  const [basis, setBasis] = useState<"report" | "event">("report");

  const sitQ = useQuery({
    queryKey: ["situation", iso, days],
    queryFn: () => api.situation(iso, days),
  });
  const { data, isLoading } = sitQ;

  const isEvent = basis === "event";
  const tempo: TrendResponse | null = data
    ? {
        group_by: "country",
        buckets: data.tempo.buckets,
        series: [
          {
            key: "cyber",
            label: "サイバー(攻撃者)",
            counts: isEvent ? data.tempo.cyber_event : data.tempo.cyber,
          },
          {
            key: "geopol",
            label: "地政学(当事国)",
            counts: isEvent ? data.tempo.geopol_event : data.tempo.geopol,
          },
        ],
      }
    : null;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="text-[13px] font-semibold text-fg-muted">
          国家情勢の相関 — テンポ推移・アクター・標的分野・動機 (過去 {days} 日)
        </div>
        <Seg items={WINDOWS} value={days} onChange={setDays} />
      </div>

      {isLoading ? (
        <div className="text-fg-muted text-sm py-8 text-center">読み込み中…</div>
      ) : sitQ.error && !data ? (
        <QueryError what="国家情勢" error={sitQ.error} onRetry={() => void sitQ.refetch()} />
      ) : !data ? (
        <div className="text-fg-subtle text-sm py-6 text-center">国家情勢データがありません。</div>
      ) : (
        <>
          {tempo && (
            <div className="bg-surface-1 border border-border-subtle rounded-lg px-3.5 py-2.5">
              <div className="flex items-center justify-between gap-2 mb-1 flex-wrap">
                <div className="text-[13px] font-medium text-fg-muted">
                  テンポ — {data.label} の日次活動 ({isEvent ? OCCURRED_MODE_LABEL : TIME_VOCAB.reported})
                </div>
                <div className="inline-flex rounded border border-border-subtle overflow-hidden text-[12px]">
                  <button
                    type="button"
                    onClick={() => setBasis("report")}
                    className={`px-2 py-0.5 transition-colors cursor-pointer ${
                      !isEvent ? "bg-accent-soft text-accent-hover" : "text-fg-subtle hover:text-fg"
                    }`}
                  >
                    {TIME_VOCAB.reported}
                  </button>
                  <button
                    type="button"
                    onClick={() => setBasis("event")}
                    className={`px-2 py-0.5 transition-colors cursor-pointer ${
                      isEvent ? "bg-accent-soft text-accent-hover" : "text-fg-subtle hover:text-fg"
                    }`}
                  >
                    {OCCURRED_MODE_LABEL}
                  </button>
                </div>
              </div>
              <TrendChart data={tempo} mode="line" />
              {isEvent && data.tempo.coverage && (
                <div className="mt-1 text-[12px] leading-snug text-fg-subtle">
                  {formatTimeCoverage(data.tempo.coverage)} 件 (期間内{" "}
                  {data.tempo.coverage.event_in_window})。不明は非表示 ={" "}
                  <span className="text-warning">不明 (≠無し)</span>。
                </div>
              )}
            </div>
          )}

          <div className="flex flex-wrap items-center gap-3 px-1 text-[12px] text-fg-subtle">
            <span className="inline-flex items-center gap-1">
              <span className="w-2 h-2 rounded-full bg-accent" />
              攻撃者=帰属済み攻勢
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="w-2 h-2 rounded-full bg-violet-400" />
              言及=帰属なし政策/態勢
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="w-2 h-2 rounded-full bg-cyan-400" />
              標的=被弾/標的
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="w-2 h-2 rounded-full bg-warning" />
              地政学=当事国事象
            </span>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-3">
            <FacePanel
              title="サイバー攻撃者面"
              tone="accent"
              face={data.cyber}
              actorsLabel="攻撃主体"
              emptyHint={
                (data.cyber?.tracked_actor_count ?? 0) > 0
                  ? "この期間に攻撃主体として帰属された攻勢記事なし"
                  : "追跡対象アクターが辞書に無い"
              }
              onActor={goToActor}
            />
            <FacePanel
              title="サイバー言及面 (帰属なし)"
              tone="muted"
              face={data.cyber_mention}
              note="政策・態勢中心"
              emptyHint="この期間のサイバー言及なし"
            />
            <FacePanel
              title="サイバー標的面 (被害)"
              tone="info"
              face={data.cyber_target}
              actorsLabel="攻撃元"
              emptyHint="この期間の被害事案なし"
              onActor={goToActor}
            />
            <FacePanel
              title="地政学面 (当事国)"
              tone="warning"
              face={data.geopolitical}
              emptyHint="この期間の地政学事象なし"
            />
          </div>
        </>
      )}
    </div>
  );
}
