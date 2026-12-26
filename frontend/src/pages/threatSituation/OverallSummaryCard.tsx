// ① 総括カード (脅威状況ページ冒頭)。
// 既存の静かなカード様式 (bg-surface-1 / border-border-subtle / POSTURE_CONF_TONE /
// vocabLabel / tnum / チップ) に統一し、KPI・前期比・新規主体・要点・動いた常設の問いを分離して表示する。
// 構造化データ (latest.overall) が無い過去レコードは SynthesisProse (headline) へフォールバックする。
import type { PostureCard } from "../../api/jpci";
import type { SynthesisOverall, SynthesisOverallDelta } from "../../api/types";
import { SynthesisProse } from "../../components/SynthesisProse";
import { POSTURE_CONF_TONE } from "../../components/jpci/Badges";
import { vocabLabel } from "../../hooks/useVocab";

interface OverallSummaryCardProps {
  readonly totalQuestions: number;
  readonly windowHours: number;
  readonly movedCount: number;
  readonly movedQuestions: readonly PostureCard[];
  readonly headline: string | undefined;
  readonly overall: SynthesisOverall | undefined;
  readonly onOpenQuestion: (card: PostureCard, moved: boolean) => void;
}

function deltaArrow(direction: SynthesisOverallDelta["direction"]): string {
  if (direction === "up") return "↑";
  if (direction === "down") return "↓";
  return "→";
}

function topPatternText(overall: SynthesisOverall): { title: string; sub: string } {
  const tops = overall.top_patterns;
  if (overall.total === 0) return { title: "なし", sub: "動いた事案なし" };
  if (tops.length === 0) return { title: "分散", sub: "まとまりなし" };
  if (tops.length === 1) {
    return { title: tops[0].label, sub: `${tops[0].count} 件` };
  }
  return {
    title: tops.map((p) => p.label).join("・"),
    sub: `各 ${tops[0].count} 件`,
  };
}

function StructuredBody({ overall }: { overall: SynthesisOverall }) {
  const top = topPatternText(overall);
  const hasNotes = Boolean(overall.pattern_note || overall.entity_note || overall.japan_note);
  const showDeltaLine =
    overall.deltas.length > 0 || !overall.comparable || overall.previous_total !== null;

  return (
    <div className="space-y-3">
      {/* KPI 3 列 */}
      <div className="grid grid-cols-3 gap-2">
        <div className="bg-surface-2/60 border border-border-subtle rounded-md px-2.5 py-2 min-w-0">
          <div className="text-[11px] text-fg-subtle">動いた事案</div>
          <div className="text-[17px] font-bold text-fg tnum leading-tight mt-0.5">
            {overall.total}
            <span className="ml-0.5 text-[11px] font-normal text-fg-subtle">件</span>
          </div>
          <div className="text-[11px] text-fg-subtle tnum mt-0.5 truncate">
            {overall.comparable && overall.previous_total !== null
              ? `前期 ${overall.previous_total} 件`
              : overall.s3 > 0
                ? `S3 ${overall.s3} 件`
                : "前期比較なし"}
          </div>
        </div>

        <div className="bg-surface-2/60 border border-border-subtle rounded-md px-2.5 py-2 min-w-0">
          <div className="text-[11px] text-fg-subtle">日本</div>
          <div className="text-[17px] font-bold text-fg tnum leading-tight mt-0.5">
            {overall.japan}
            <span className="ml-0.5 text-[11px] font-normal text-fg-subtle">件</span>
          </div>
          <div className="text-[11px] text-fg-subtle tnum mt-0.5">
            {overall.japan_s3 > 0 ? `うち S3 ${overall.japan_s3} 件` : "S3 なし"}
          </div>
        </div>

        <div className="bg-surface-2/60 border border-border-subtle rounded-md px-2.5 py-2 min-w-0">
          <div className="text-[11px] text-fg-subtle">最多分類</div>
          <div className="text-[12.5px] font-semibold text-fg leading-snug mt-0.5 break-words">
            {top.title}
          </div>
          <div className="text-[11px] text-fg-subtle tnum mt-0.5">{top.sub}</div>
        </div>
      </div>

      {/* 前期比 & 新規主体 (チップで 1 か所だけ) */}
      {(showDeltaLine || overall.new_entities.length > 0) && (
        <div className="space-y-1.5 text-[12px]">
          {showDeltaLine && (
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-[11.5px] text-fg-subtle shrink-0">前期比</span>
              {overall.deltas.length > 0 ? (
                overall.deltas.map((d) => (
                  <span
                    key={d.label}
                    className="rounded border border-border-subtle bg-surface-2 px-1.5 py-px text-[11.5px] text-fg-muted tnum"
                  >
                    {d.label}{" "}
                    <strong className="text-fg font-semibold">
                      {d.previous}→{d.current} {deltaArrow(d.direction)}
                    </strong>
                  </span>
                ))
              ) : (
                <span className="text-[11.5px] text-fg-subtle">
                  {overall.comparable
                    ? `前期 (${overall.previous_total} 件) と差は小さく傾向なし`
                    : overall.previous_note}
                </span>
              )}
            </div>
          )}

          {overall.new_entities.length > 0 && (
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-[11.5px] text-fg-subtle shrink-0 tnum">
                新規主体 ({overall.history_windows}期間ぶり)
              </span>
              {overall.new_entities.map((e) => (
                <span
                  key={e.key}
                  className="rounded border border-border-subtle bg-surface-2 px-1.5 py-px text-[11.5px] text-fg font-medium"
                >
                  {e.label}
                </span>
              ))}
            </div>
          )}
        </div>
      )}

      {/* 定性要点メモ */}
      {hasNotes && (
        <div className="pt-2.5 border-t border-border-subtle space-y-1.5 text-[13px] leading-relaxed text-fg">
          {overall.pattern_note && <p className="m-0">{overall.pattern_note}</p>}
          {overall.entity_note && <p className="m-0 text-fg-muted">{overall.entity_note}</p>}
          {overall.japan_note && (
            <div className="flex items-baseline gap-1.5">
              <span className="px-1 rounded border border-border-subtle text-fg-subtle text-[10.5px] font-semibold shrink-0">
                日本
              </span>
              <p className="m-0 min-w-0">{overall.japan_note}</p>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export function OverallSummaryCard({
  totalQuestions,
  windowHours,
  movedCount,
  movedQuestions,
  headline,
  overall,
  onOpenQuestion,
}: OverallSummaryCardProps) {
  const confKey = overall?.confidence || "";
  return (
    <section className="bg-surface-1 border border-border-subtle rounded-lg p-4 space-y-3">
      {/* ヘッダ行 (既存スタイル統一 + 確度バッジを右上に集約) */}
      <div className="flex flex-wrap items-center justify-between gap-2 text-[12px]">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-fg-muted tnum">
            常設の問い <strong className="text-fg">{totalQuestions}</strong> 問
          </span>
          <span className="text-fg-subtle">·</span>
          <span
            className={movedCount > 0 ? "text-warning font-semibold tnum" : "text-fg-muted tnum"}
          >
            直近 {windowHours}h 変化 {movedCount} 問
          </span>
        </div>
        {confKey && (
          <div className="flex items-center gap-1.5 shrink-0" title="帰属・見立ての確度中央値">
            <span className="text-[11px] text-fg-subtle">確度中央値</span>
            <span
              className={`px-1.5 py-px rounded border text-[11px] font-semibold whitespace-nowrap ${
                POSTURE_CONF_TONE[confKey] ?? "border-border-subtle text-fg-subtle"
              }`}
            >
              {vocabLabel("confidence", confKey)}
            </span>
          </div>
        )}
      </div>

      {overall ? (
        <StructuredBody overall={overall} />
      ) : headline ? (
        <SynthesisProse text={headline} collapsedHeight={0} />
      ) : (
        <p className="m-0 text-[15px] font-bold text-fg">
          常設の問い {totalQuestions} 問の最新状況
        </p>
      )}

      {/* 動いた常設の問い (ヘッダの件数と一致させ、タップで既存ドロワーを開く) */}
      {movedQuestions.length > 0 && (
        <div className="pt-2.5 border-t border-border-subtle space-y-1.5">
          <div className="text-[11.5px] font-medium text-fg-subtle tnum">
            動いた常設の問い ({movedQuestions.length})
          </div>
          <ul className="m-0 p-0 list-none border border-border-subtle rounded-md divide-y divide-border-subtle overflow-hidden">
            {movedQuestions.map((q) => (
              <li key={q.situation_id}>
                <button
                  type="button"
                  onClick={() => onOpenQuestion(q, true)}
                  className="w-full text-left px-3 py-2 hover:bg-surface-2/70 transition-colors cursor-pointer space-y-0.5"
                >
                  <div className="flex flex-wrap items-center gap-1.5 text-[11.5px]">
                    <span
                      className={`px-1.5 py-px rounded border text-[11px] font-semibold whitespace-nowrap ${
                        q.assessed
                          ? (POSTURE_CONF_TONE[q.confidence] ?? "border-border-subtle text-fg-subtle")
                          : "border-border-subtle text-fg-subtle bg-surface-2"
                      }`}
                    >
                      {q.assessed ? vocabLabel("confidence", q.confidence) : "未評価"}
                    </span>
                    <span className="text-[11.5px] font-semibold text-fg-muted shrink-0">
                      {q.nation_label || "横断"}
                    </span>
                    <span className="ml-auto text-[11.5px] text-accent shrink-0">詳細 →</span>
                  </div>
                  <div className="text-[12.5px] font-medium text-fg leading-snug line-clamp-1">
                    {q.question}
                  </div>
                  {(q.leading_label || q.claim) && (
                    <div className="text-[12px] text-fg-muted leading-snug line-clamp-1">
                      {q.claim || q.leading_label}
                    </div>
                  )}
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
