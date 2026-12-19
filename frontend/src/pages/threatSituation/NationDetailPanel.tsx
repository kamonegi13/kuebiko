// ④ 国別の状況パネル (焦点 4 カ国 + 「他国…」で選んだ任意の ISO 国コードを表示)。
// ページ遷移リンクは置かず、問い・Spotlight・判定の詳細は右ドロワーで開く。
import { useEffect, useState } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import type { PostureCard } from "../../api/jpci";
import type { SpotlightSummary } from "../../api/spotlight";
import type { SynthesisByNationBucket, SynthesisByNationJudgment } from "../../api/types";
import { POSTURE_CONF_TONE } from "../../components/jpci/Badges";
import { vocabLabel } from "../../hooks/useVocab";
import {
  FOCUS_NATIONS,
  countJudgmentsByConfidence,
  questionsForNation,
  resolveCountrySpotlight,
  sortJudgmentsByPriority,
  splitLeadSentence,
  type FocusNation,
} from "./model";
import { NationSituationInline } from "./NationSituationInline";
import { CONF_LEFT_BAR, TOGGLE_BTN_CLS } from "./styles";

const DEFAULT_JUDGMENTS_SHOWN = 5;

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

function QuestionSummaryCard({
  q,
  moved,
  onOpen,
}: {
  q: PostureCard;
  moved: boolean;
  onOpen: () => void;
}) {
  const bar = q.assessed
    ? (CONF_LEFT_BAR[q.confidence] ?? "border-l-border-strong")
    : "border-l-border-default";
  const parts = splitLeadSentence(q.claim || "");

  return (
    <article
      className={`rounded-lg border border-border-default border-l-4 ${bar} bg-bg/40 p-3.5 space-y-2.5`}
    >
      <div className="space-y-1.5">
        <div className="text-[12px] text-fg-muted leading-snug">{q.question}</div>
        <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
          <span
            className={`px-1.5 py-px rounded border font-semibold ${
              q.assessed
                ? (POSTURE_CONF_TONE[q.confidence] ?? "border-border-default text-fg-subtle")
                : "border-border-default text-fg-subtle bg-surface-3/40"
            }`}
          >
            {q.assessed ? vocabLabel("confidence", q.confidence) : "未評価"}
          </span>
          {moved && (
            <span className="px-1.5 py-px rounded border border-warning/40 bg-warning-soft text-warning font-semibold">
              24h 以内に変化
            </span>
          )}
          <span className="text-fg-subtle">評価根拠 {q.evidence_counted_30d} 件 (30 日)</span>
        </div>
      </div>

      {!q.assessed ? (
        <p className="m-0 text-[12.5px] text-fg-subtle">帰属済みの証拠が無く未評価</p>
      ) : (
        <div className="rounded bg-surface-2 px-3 py-2 space-y-1">
          <div className="text-[10.5px] font-semibold tracking-wider text-accent uppercase">
            答えの要点
          </div>
          <div className="text-[14px] font-bold leading-snug text-fg">
            {q.leading_label || parts.lead}
          </div>
          {q.leading_label && parts.lead && (
            <p className="m-0 text-[12.5px] leading-relaxed text-fg-muted">{parts.lead}</p>
          )}
        </div>
      )}

      <div>
        <button type="button" onClick={onOpen} className={TOGGLE_BTN_CLS}>
          <ChevronRight className="size-3.5" />
          問いの詳細・推移・根拠を見る
        </button>
      </div>
    </article>
  );
}

function JudgmentRow({
  j,
  onOpen,
}: {
  j: SynthesisByNationJudgment;
  onOpen: () => void;
}) {
  const parts = splitLeadSentence(j.claim);
  const bar = CONF_LEFT_BAR[j.confidence] ?? "border-l-border-strong";

  return (
    <li
      className={`rounded-md border border-border-subtle border-l-2 ${bar} bg-bg/30 px-3 py-2.5 space-y-1.5`}
    >
      <div className="flex flex-wrap items-center gap-2 text-[11px]">
        <span
          className={`px-1.5 py-px rounded border font-semibold ${
            POSTURE_CONF_TONE[j.confidence] ?? "border-border-default text-fg-subtle"
          }`}
        >
          {vocabLabel("confidence", j.confidence)}
        </span>
        <span className="text-fg-subtle">根拠 {j.evidence_count} 件</span>
        {j.ledger_now?.differs && (
          <span className="px-1.5 py-px rounded border border-warning/40 bg-warning-soft text-warning font-semibold">
            台帳で更新あり
          </span>
        )}
      </div>
      <div className="text-[13px] font-medium leading-relaxed text-fg">{parts.lead}</div>
      <div>
        <button type="button" onClick={onOpen} className={TOGGLE_BTN_CLS}>
          <ChevronRight className="size-3" />
          判定の詳細・指標を見る
        </button>
      </div>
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

  const [onlyPriority, setOnlyPriority] = useState(false);
  const [showAllJudgments, setShowAllJudgments] = useState(false);

  useEffect(() => {
    setOnlyPriority(false);
    setShowAllJudgments(false);
  }, [iso]);

  const filteredJudgments = onlyPriority
    ? sortedJudgments.filter((j) => j.confidence === "high" || j.confidence === "moderate")
    : sortedJudgments;
  const visibleJudgments = showAllJudgments
    ? filteredJudgments
    : filteredJudgments.slice(0, DEFAULT_JUDGMENTS_SHOWN);
  const hiddenCount = Math.max(0, filteredJudgments.length - visibleJudgments.length);

  return (
    <div className="bg-surface-1 border border-border-default rounded-lg overflow-hidden">
      <div className="bg-surface-2 border-b border-border-default px-4 py-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2.5">
          <h3 className="m-0 text-[16px] font-bold text-fg">{label}</h3>
          <span className="text-[11.5px] text-fg-muted">
            {focusNation
              ? `常設の問い ${nationQs.length} 問 / 判定 ${sortedJudgments.length} 件`
              : `ISO: ${iso} · 国家情勢データ`}
          </span>
        </div>
      </div>

      <div className="p-4 space-y-5">
        {!focusNation && (
          <p className="m-0 rounded border border-border-default bg-surface-2/60 px-3 py-2 text-[12.5px] text-fg-muted">
            {label} ({iso}) は常設の問い・国別現況の重点 4 カ国 (中国・北朝鮮・ロシア・イラン) 外のため、国家情勢データのみ表示しています。
          </p>
        )}

        {focusNation && (
          <>
            <div className="space-y-2.5">
              <h4 className="m-0 text-[12.5px] font-semibold tracking-wide text-fg-muted">
                問いの答え
              </h4>
              {nationQs.length === 0 ? (
                <p className="m-0 text-[13px] text-fg-subtle">
                  この国に紐づく常設の問いはありません。
                </p>
              ) : (
                <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
                  {nationQs.map((q) => (
                    <QuestionSummaryCard
                      key={q.situation_id}
                      q={q}
                      moved={movedIds.has(q.situation_id)}
                      onOpen={() => onOpenQuestion(q, movedIds.has(q.situation_id))}
                    />
                  ))}
                </div>
              )}
            </div>

            {spotlight && (
              <div className="border-t border-border-subtle pt-4 space-y-2">
                <h4 className="m-0 text-[12.5px] font-semibold tracking-wide text-fg-muted">
                  Spotlight の要旨 (直近 7 日)
                </h4>
                {spotlight.note && (
                  <p className="m-0 rounded border border-warning/30 bg-warning-soft px-3 py-1.5 text-[12px] text-warning">
                    {spotlight.note}
                  </p>
                )}
                {spotlight.item ? (
                  <button
                    type="button"
                    onClick={() => onOpenSpotlight(spotlight.item!, spotlight.note)}
                    className="w-full text-left rounded-r-md border-l-2 border-l-accent bg-surface-2/70 hover:bg-surface-2 px-3.5 py-2.5 space-y-1 transition-colors cursor-pointer"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2 text-[11.5px] text-fg-muted">
                      <span>
                        {spotlight.item.pir_title} · 記事 {spotlight.item.article_count} 件
                      </span>
                      <span className="text-accent font-semibold">詳細を開く →</span>
                    </div>
                    <p className="m-0 text-[13.5px] font-medium text-fg leading-relaxed">
                      {spotlight.item.headline}
                    </p>
                  </button>
                ) : (
                  <p className="m-0 text-[13px] text-fg-subtle">
                    表示できる Spotlight はありません。
                  </p>
                )}
              </div>
            )}
          </>
        )}

        <div className={focusNation ? "border-t border-border-subtle pt-4" : ""}>
          <NationSituationInline iso={iso} />
        </div>

        {focusNation && (
          <>
            <div className="border-t border-border-subtle pt-4 space-y-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <h4 className="m-0 text-[12.5px] font-semibold tracking-wide text-fg-muted">
                    現況の判定 (確度順)
                  </h4>
                  {sortedJudgments.length > 0 && (
                    <div className="flex items-center gap-1.5 text-[11px]">
                      <span className={`px-1.5 py-px rounded border font-semibold ${POSTURE_CONF_TONE.high}`}>
                        高 {confCounts.high}
                      </span>
                      <span className={`px-1.5 py-px rounded border font-semibold ${POSTURE_CONF_TONE.moderate}`}>
                        中 {confCounts.moderate}
                      </span>
                      <span className={`px-1.5 py-px rounded border font-semibold ${POSTURE_CONF_TONE.low}`}>
                        低 {confCounts.low}
                      </span>
                    </div>
                  )}
                </div>
                {sortedJudgments.length > 0 && (
                  <div className="inline-flex rounded-md border border-border-default overflow-hidden text-[11.5px]">
                    <button
                      type="button"
                      onClick={() => setOnlyPriority(false)}
                      className={`px-2.5 py-1 cursor-pointer ${
                        !onlyPriority
                          ? "bg-accent-soft text-accent-hover font-semibold"
                          : "bg-surface-2 text-fg-muted hover:text-fg"
                      }`}
                    >
                      すべて
                    </button>
                    <button
                      type="button"
                      onClick={() => setOnlyPriority(true)}
                      className={`px-2.5 py-1 border-l border-border-default cursor-pointer ${
                        onlyPriority
                          ? "bg-accent-soft text-accent-hover font-semibold"
                          : "bg-surface-2 text-fg-muted hover:text-fg"
                      }`}
                    >
                      高・中のみ
                    </button>
                  </div>
                )}
              </div>

              {filteredJudgments.length === 0 ? (
                <p className="m-0 text-[12.5px] text-fg-subtle">該当する判定はありません。</p>
              ) : (
                <div className="space-y-2">
                  <ul className="m-0 p-0 list-none space-y-2">
                    {visibleJudgments.map((j) => (
                      <JudgmentRow key={j.id} j={j} onOpen={() => onOpenJudgment(j)} />
                    ))}
                  </ul>
                  {hiddenCount > 0 && (
                    <button
                      type="button"
                      onClick={() => setShowAllJudgments(true)}
                      className={TOGGLE_BTN_CLS}
                    >
                      <ChevronDown className="size-3.5" />
                      他 {hiddenCount} 件を表示
                    </button>
                  )}
                  {showAllJudgments && filteredJudgments.length > DEFAULT_JUDGMENTS_SHOWN && (
                    <button
                      type="button"
                      onClick={() => setShowAllJudgments(false)}
                      className={TOGGLE_BTN_CLS}
                    >
                      <ChevronRight className="size-3.5 rotate-[-90deg]" />
                      上位 {DEFAULT_JUDGMENTS_SHOWN} 件だけ表示
                    </button>
                  )}
                </div>
              )}
            </div>

            {related.length > 0 && (
              <div className="border-t border-border-subtle pt-4 space-y-1.5">
                <h4 className="m-0 text-[12.5px] font-semibold tracking-wide text-fg-muted">
                  現況の関連事案
                </h4>
                <ul className="m-0 p-0 list-none space-y-1.5">
                  {related.map((ev, i) => (
                    <li key={`${ev.label}-${i}`} className="text-[13px] leading-relaxed">
                      <span className="font-semibold text-fg mr-2">{ev.label}</span>
                      <span className="text-fg-muted">{ev.summary}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}
