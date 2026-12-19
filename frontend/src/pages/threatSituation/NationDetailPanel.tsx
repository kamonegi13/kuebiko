// ④ 国別の相関パネル (重点 4 カ国 + 「他国…」で選んだ任意の ISO 国コード)。
// 折りたたみを開かず相関できるよう:
//   上段: 常設の問い (答え + 指標) × Spotlight 要旨 (7日 + 主要事象)
//   中段: テンポ折れ線 + 4 面 FacePanel (アクター / 標的分野 / 動機 / 最新記事) — 常時展開
//   下段: 現況の判定 (主張 + 確度 + 根拠件数 + 次に見る指標) — 詳細は右ドロワー
import { useEffect, useState } from "react";
import type { PostureCard } from "../../api/jpci";
import type { SpotlightSummary } from "../../api/spotlight";
import type { SynthesisByNationBucket, SynthesisByNationJudgment } from "../../api/types";
import { Seg } from "../../components/Shell";
import { POSTURE_CONF_TONE } from "../../components/jpci/Badges";
import { vocabLabel } from "../../hooks/useVocab";
import {
  FOCUS_NATIONS,
  countJudgmentsByConfidence,
  questionsForNation,
  resolveCountrySpotlight,
  sortJudgmentsByPriority,
  type FocusNation,
} from "./model";
import { NationSituationInline } from "./NationSituationInline";

const DEFAULT_JUDGMENTS_SHOWN = 6;

const FILTER_ITEMS: { v: "all" | "priority"; label: string }[] = [
  { v: "all", label: "すべて" },
  { v: "priority", label: "高・中のみ" },
];

interface NationDetailPanelProps {
  readonly iso: string;
  readonly label: string;
  readonly questions: readonly PostureCard[];
  readonly movedIds: ReadonlySet<string>;
  readonly spotlightItems: readonly SpotlightSummary[];
  readonly bucket: SynthesisByNationBucket | undefined;
  readonly onOpenQuestion: (card: PostureCard, moved: boolean) => void;
  readonly onOpenSpotlight: (item: SpotlightSummary, note: string) => void;
  readonly onOpenJudgment: (judgment: SynthesisByNationJudgment) => void;
}

function QuestionCard({
  q,
  moved,
  onOpen,
}: {
  q: PostureCard;
  moved: boolean;
  onOpen: () => void;
}) {
  const openInds = q.indicators.filter((i) => i.status === "open").slice(0, 2);
  return (
    <div className="bg-surface-1 border border-border-subtle rounded-lg p-3.5 space-y-2">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="text-[12px] text-fg-subtle leading-snug flex-1 min-w-0">{q.question}</div>
        <button
          type="button"
          onClick={onOpen}
          className="text-[12px] text-accent hover:text-accent-hover shrink-0 cursor-pointer"
        >
          詳細・推移 →
        </button>
      </div>
      <div className="flex flex-wrap items-center gap-1.5 text-[11.5px]">
        <span
          className={`px-1.5 py-px rounded border font-semibold ${
            q.assessed
              ? (POSTURE_CONF_TONE[q.confidence] ?? "border-border-subtle text-fg-subtle")
              : "border-border-subtle text-fg-subtle bg-surface-2"
          }`}
        >
          {q.assessed ? vocabLabel("confidence", q.confidence) : "未評価"}
        </span>
        {moved && (
          <span className="px-1.5 py-px rounded bg-warning-soft text-warning font-semibold">
            24h 変化
          </span>
        )}
        <span className="text-fg-subtle tnum">評価根拠 {q.evidence_counted_30d} 件 (30日)</span>
      </div>
      <div className="text-[14px] font-bold text-fg leading-snug">
        {q.assessed ? (q.leading_label || q.claim) : "帰属済みの証拠が無く未評価"}
      </div>
      {q.assessed && q.claim && (
        <p className="m-0 text-[12.5px] leading-relaxed text-fg-muted line-clamp-2">{q.claim}</p>
      )}
      {(q.fired_indicators.length > 0 || openInds.length > 0) && (
        <div className="pt-1.5 border-t border-border-subtle space-y-1 text-[12px]">
          {q.fired_indicators.slice(0, 2).map((f) => (
            <div key={f} className="flex items-baseline gap-1.5 text-fg">
              <span className="px-1 rounded bg-warning-soft text-warning text-[10.5px] font-semibold shrink-0">
                発火
              </span>
              <span className="truncate">{f}</span>
            </div>
          ))}
          {openInds.map((ind) => (
            <div key={ind.indicator} className="flex items-baseline gap-1.5 text-fg-muted">
              <span className="px-1 rounded border border-border-subtle text-fg-subtle text-[10.5px] shrink-0">
                監視
              </span>
              <span className="truncate">{ind.indicator}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function JudgmentItem({
  j,
  onOpen,
}: {
  j: SynthesisByNationJudgment;
  onOpen: () => void;
}) {
  return (
    <li className="bg-surface-1 border border-border-subtle rounded-lg px-3.5 py-2.5 space-y-1.5">
      <div className="flex flex-wrap items-center justify-between gap-2 text-[11.5px]">
        <div className="flex flex-wrap items-center gap-1.5">
          <span
            className={`px-1.5 py-px rounded border font-semibold ${
              POSTURE_CONF_TONE[j.confidence] ?? "border-border-subtle text-fg-subtle"
            }`}
          >
            {vocabLabel("confidence", j.confidence)}
          </span>
          <span className="text-fg-subtle tnum">根拠 {j.evidence_count} 件</span>
          {j.ledger_now?.differs && (
            <span className="px-1.5 py-px rounded bg-warning-soft text-warning font-semibold">
              台帳で更新あり
            </span>
          )}
        </div>
        <button
          type="button"
          onClick={onOpen}
          className="text-[12px] text-accent hover:text-accent-hover cursor-pointer"
        >
          詳細 →
        </button>
      </div>
      <p className="m-0 text-[13px] leading-relaxed text-fg">{j.claim}</p>
      {j.indicators.length > 0 && (
        <div className="text-[12px] text-fg-subtle flex flex-wrap items-baseline gap-x-2 gap-y-0.5 pt-1 border-t border-border-subtle">
          <span className="font-semibold text-fg-muted">次に見る指標:</span>
          {j.indicators.slice(0, 2).map((ind) => (
            <span key={ind} className="text-fg-muted">
              ・{ind}
            </span>
          ))}
        </div>
      )}
    </li>
  );
}

export function NationDetailPanel({
  iso,
  label,
  questions,
  movedIds,
  spotlightItems,
  bucket,
  onOpenQuestion,
  onOpenSpotlight,
  onOpenJudgment,
}: NationDetailPanelProps) {
  const focusNation: FocusNation | undefined = FOCUS_NATIONS.find((n) => n.iso === iso);
  const nationQs = focusNation ? questionsForNation(questions, focusNation.code) : [];
  const spotlight = focusNation ? resolveCountrySpotlight(focusNation.code, spotlightItems) : null;
  const sortedJudgments = sortJudgmentsByPriority(bucket?.judgments ?? []);
  const confCounts = countJudgmentsByConfidence(sortedJudgments);
  const related = bucket?.events ?? [];

  const [filterMode, setFilterMode] = useState<"all" | "priority">("all");
  const [showAllJudgments, setShowAllJudgments] = useState(false);

  useEffect(() => {
    setFilterMode("all");
    setShowAllJudgments(false);
  }, [iso]);

  const filteredJudgments =
    filterMode === "priority"
      ? sortedJudgments.filter((j) => j.confidence === "high" || j.confidence === "moderate")
      : sortedJudgments;
  const visibleJudgments = showAllJudgments
    ? filteredJudgments
    : filteredJudgments.slice(0, DEFAULT_JUDGMENTS_SHOWN);
  const hiddenCount = Math.max(0, filteredJudgments.length - visibleJudgments.length);

  return (
    <div className="space-y-4">
      {!focusNation && (
        <div className="rounded-lg border border-border-subtle bg-surface-1 px-3.5 py-2.5 text-[12.5px] text-fg-muted">
          {label} ({iso}) は重点 4 カ国 (中国・北朝鮮・ロシア・イラン) 外のため、国家情勢データのみ表示しています。
        </div>
      )}

      {/* 上段: 姿勢の結論 × Spotlight 要旨 (並べて相関) */}
      {focusNation && (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-3">
          <div className="lg:col-span-2 grid grid-cols-1 md:grid-cols-2 gap-3">
            {nationQs.length === 0 ? (
              <div className="md:col-span-2 bg-surface-1 border border-border-subtle rounded-lg p-4 text-[13px] text-fg-subtle">
                この国に紐づく常設の問いはありません。
              </div>
            ) : (
              nationQs.map((q) => (
                <QuestionCard
                  key={q.situation_id}
                  q={q}
                  moved={movedIds.has(q.situation_id)}
                  onOpen={() => onOpenQuestion(q, movedIds.has(q.situation_id))}
                />
              ))
            )}
          </div>

          {spotlight && (
            <div className="bg-surface-1 border border-border-subtle rounded-lg p-3.5 space-y-2 flex flex-col">
              <div className="flex items-center justify-between gap-2 text-[12px]">
                <span className="font-semibold text-fg-muted">Spotlight 要旨 (直近 7 日)</span>
                {spotlight.item && (
                  <button
                    type="button"
                    onClick={() => onOpenSpotlight(spotlight.item!, spotlight.note)}
                    className="text-accent hover:text-accent-hover cursor-pointer shrink-0"
                  >
                    詳細 →
                  </button>
                )}
              </div>
              {spotlight.note && (
                <p className="m-0 text-[11.5px] text-warning">{spotlight.note}</p>
              )}
              {spotlight.item ? (
                <>
                  <div className="text-[11.5px] text-fg-subtle">
                    {spotlight.item.pir_title} · 記事 {spotlight.item.article_count} 件
                  </div>
                  <p className="m-0 text-[13px] font-medium text-fg leading-relaxed">
                    {spotlight.item.headline}
                  </p>
                  {spotlight.item.key_events.length > 0 && (
                    <ul className="m-0 p-0 list-none space-y-1 pt-1.5 border-t border-border-subtle text-[12px] text-fg-muted">
                      {spotlight.item.key_events.slice(0, 2).map((ke, idx) => (
                        <li key={idx} className="truncate">
                          ・{ke.title}
                        </li>
                      ))}
                    </ul>
                  )}
                </>
              ) : (
                <p className="m-0 text-[13px] text-fg-subtle">表示できる Spotlight はありません。</p>
              )}
            </div>
          )}
        </div>
      )}

      {/* 中段: 国家情勢相関 (テンポ推移 + 4 面 FacePanel を常時展開) */}
      <NationSituationInline iso={iso} />

      {/* 下段: 現況の判定 (主帰属修正済み・指標を最初から表示) */}
      {focusNation && (
        <div className="space-y-2.5 pt-1">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <h4 className="m-0 text-[13px] font-semibold text-fg-muted">
                現況の判定 (確度順)
              </h4>
              {sortedJudgments.length > 0 && (
                <span className="text-[12px] text-fg-subtle tnum">
                  高 {confCounts.high} / 中 {confCounts.moderate} / 低 {confCounts.low}
                </span>
              )}
            </div>
            {sortedJudgments.length > 0 && (
              <Seg items={FILTER_ITEMS} value={filterMode} onChange={setFilterMode} />
            )}
          </div>

          {filteredJudgments.length === 0 ? (
            <div className="bg-surface-1 border border-border-subtle rounded-lg px-3.5 py-4 text-[13px] text-fg-subtle">
              該当する判定はありません。
            </div>
          ) : (
            <div className="space-y-2">
              <ul className="m-0 p-0 list-none grid grid-cols-1 lg:grid-cols-2 gap-2.5">
                {visibleJudgments.map((j) => (
                  <JudgmentItem key={j.id} j={j} onOpen={() => onOpenJudgment(j)} />
                ))}
              </ul>
              {hiddenCount > 0 && (
                <button
                  type="button"
                  onClick={() => setShowAllJudgments(true)}
                  className="text-[12.5px] text-accent hover:text-accent-hover cursor-pointer"
                >
                  他 {hiddenCount} 件を表示
                </button>
              )}
              {showAllJudgments && filteredJudgments.length > DEFAULT_JUDGMENTS_SHOWN && (
                <button
                  type="button"
                  onClick={() => setShowAllJudgments(false)}
                  className="text-[12.5px] text-accent hover:text-accent-hover cursor-pointer"
                >
                  上位 {DEFAULT_JUDGMENTS_SHOWN} 件に戻す
                </button>
              )}
            </div>
          )}

          {related.length > 0 && (
            <div className="bg-surface-1 border border-border-subtle rounded-lg p-3.5 space-y-1.5">
              <h4 className="m-0 text-[12.5px] font-semibold text-fg-muted">現況の関連事案</h4>
              <ul className="m-0 p-0 list-none space-y-1 text-[13px] leading-relaxed">
                {related.map((ev, i) => (
                  <li key={`${ev.label}-${i}`}>
                    <span className="font-semibold text-fg mr-2">{ev.label}</span>
                    <span className="text-fg-muted">{ev.summary}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
