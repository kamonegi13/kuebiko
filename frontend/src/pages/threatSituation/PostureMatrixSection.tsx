// ② 姿勢ボード (重点 4 カ国 × 事前配置/平時超え) と、
// ③ 日本に対する脅威タイプ別 (横断 3 問: 金銭目的 / 破壊・妨害 / 諜報・情報窃取)。
// 他のページと同じ静かな表様式 (THEAD + bg-surface-1 + border-border-subtle) に統一。
import type { PostureCard } from "../../api/jpci";
import { SectionHeading } from "../../components/SectionHeading";
import { THEAD } from "../../components/tableChrome";
import { POSTURE_CONF_TONE } from "../../components/jpci/Badges";
import { vocabLabel } from "../../hooks/useVocab";
import { actorHref, threatMapHref } from "../../utils/intelNav";
import type { CrossThreatItem, FocusNation, PostureMatrixRow } from "./model";

export interface JpRansomActor {
  readonly actorId: string;
  readonly label: string;
  readonly count: number;
}

interface PostureMatrixSectionProps {
  readonly matrix: readonly PostureMatrixRow[];
  readonly crossThreats: readonly CrossThreatItem[];
  readonly jpRansomActors?: readonly JpRansomActor[];
  readonly selected: string;
  readonly movedIds: ReadonlySet<string>;
  readonly onSelectNation: (code: FocusNation["code"]) => void;
  readonly onOpenQuestion: (card: PostureCard, moved: boolean) => void;
}

function ConfPill({ card }: { card: PostureCard }) {
  return (
    <span
      className={`px-1.5 py-px rounded border text-[11px] font-semibold whitespace-nowrap ${
        card.assessed
          ? (POSTURE_CONF_TONE[card.confidence] ?? "border-border-subtle text-fg-subtle")
          : "border-border-subtle text-fg-subtle bg-surface-2"
      }`}
    >
      {card.assessed ? vocabLabel("confidence", card.confidence) : "未評価"}
    </span>
  );
}

function MatrixCell({
  cards,
  movedIds,
  onOpenQuestion,
}: {
  cards: readonly PostureCard[];
  movedIds: ReadonlySet<string>;
  onOpenQuestion: (card: PostureCard, moved: boolean) => void;
}) {
  if (cards.length === 0) {
    return <span className="text-[12px] text-fg-subtle">—</span>;
  }
  return (
    <div className="space-y-2">
      {cards.map((q) => {
        const moved = movedIds.has(q.situation_id);
        return (
          <button
            key={q.situation_id}
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              onOpenQuestion(q, moved);
            }}
            className="w-full text-left space-y-1 rounded px-1.5 py-1 -mx-1.5 hover:bg-surface-2 transition-colors cursor-pointer"
          >
            <div className="flex flex-wrap items-center gap-1.5">
              <ConfPill card={q} />
              {moved && (
                <span className="px-1.5 py-px rounded bg-warning-soft text-warning text-[11px] font-semibold">
                  変化あり
                </span>
              )}
              <span className="text-[11px] text-fg-subtle tnum">
                根拠 {q.evidence_counted_30d} 件
              </span>
            </div>
            <div
              className={`text-[13px] leading-snug ${
                q.assessed ? "text-fg font-medium" : "text-fg-subtle"
              }`}
            >
              {q.leading_label || q.question}
            </div>
          </button>
        );
      })}
    </div>
  );
}

export function PostureMatrixSection({
  matrix,
  crossThreats,
  jpRansomActors = [],
  selected,
  movedIds,
  onSelectNation,
  onOpenQuestion,
}: PostureMatrixSectionProps) {
  return (
    <div className="space-y-6">
      <section>
        <SectionHeading
          title="姿勢ボード"
          sticky
        />
        <div className="overflow-x-auto border border-border-subtle rounded-lg bg-surface-1">
          <table className="w-full border-collapse text-left text-sm">
            <thead className={THEAD}>
              <tr>
                <th className="py-2.5 px-3 font-semibold w-[140px]">対象国</th>
                <th className="py-2.5 px-3 font-semibold">
                  事前配置
                  <span className="block text-[11px] font-normal normal-case tracking-normal text-fg-subtle">
                    日本の重要インフラへの準備
                  </span>
                </th>
                <th className="py-2.5 px-3 font-semibold">
                  平時の水準超え
                  <span className="block text-[11px] font-normal normal-case tracking-normal text-fg-subtle">
                    活動量の高まり
                  </span>
                </th>
              </tr>
            </thead>
            <tbody>
              {matrix.map((row) => {
                const isSelected = selected === row.key;
                return (
                  <tr
                    key={row.key}
                    onClick={() => onSelectNation(row.key as FocusNation["code"])}
                    className={`border-t border-border-subtle cursor-pointer transition-colors ${
                      isSelected ? "bg-accent-subtle" : "hover:bg-surface-2/60"
                    }`}
                  >
                    <td className="py-3 px-3 align-top">
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          onSelectNation(row.key as FocusNation["code"]);
                        }}
                        className={`text-left text-[13.5px] font-semibold cursor-pointer ${
                          isSelected ? "text-accent-hover" : "text-fg"
                        }`}
                      >
                        {row.label}
                      </button>
                    </td>
                    <td className="py-2.5 px-3 align-top">
                      <MatrixCell
                        cards={row.prepos}
                        movedIds={movedIds}
                        onOpenQuestion={onOpenQuestion}
                      />
                    </td>
                    <td className="py-2.5 px-3 align-top">
                      <MatrixCell
                        cards={row.baseline}
                        movedIds={movedIds}
                        onOpenQuestion={onOpenQuestion}
                      />
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      {crossThreats.length > 0 && (
        <section>
          <SectionHeading
            title="日本に対する脅威タイプ別 (横断)"
            sticky
          />
          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            {crossThreats.map(({ card: q, categoryLabel }) => {
              const moved = movedIds.has(q.situation_id);
              const showJpRansom = categoryLabel === "金銭目的" && jpRansomActors.length > 0;
              return (
                <div
                  key={q.situation_id}
                  onClick={() => onOpenQuestion(q, moved)}
                  role="button"
                  tabIndex={0}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      onOpenQuestion(q, moved);
                    }
                  }}
                  className="text-left bg-surface-1 border border-border-subtle hover:border-border-default rounded-lg p-3.5 space-y-2 transition-colors cursor-pointer"
                >
                  <div className="flex flex-wrap items-center justify-between gap-1.5">
                    <span className="text-[13px] font-bold text-fg">{categoryLabel}</span>
                    <div className="flex items-center gap-1.5">
                      <ConfPill card={q} />
                      {moved && (
                        <span className="px-1.5 py-px rounded bg-warning-soft text-warning text-[11px] font-semibold">
                          変化
                        </span>
                      )}
                    </div>
                  </div>
                  <div className="text-[14px] font-semibold text-fg leading-snug">
                    {q.assessed ? (q.leading_label || "評価済み") : "未評価"}
                  </div>
                  <p className="m-0 text-[12px] text-fg-subtle leading-snug">{q.question}</p>
                  {showJpRansom && (
                    <div
                      className="flex flex-wrap items-center gap-1.5 pt-1.5 border-t border-border-subtle text-[11.5px]"
                      onClick={(e) => e.stopPropagation()}
                    >
                      <span className="text-fg-subtle shrink-0">JP 被害上位:</span>
                      {jpRansomActors.map((a) => (
                        <a
                          key={a.actorId}
                          href={actorHref(a.actorId)}
                          className="rounded border border-border-subtle bg-surface-2 px-1.5 py-px text-fg-muted hover:text-accent hover:border-accent/40 no-underline tnum"
                        >
                          {a.label} {a.count}
                        </a>
                      ))}
                      <a
                        href={threatMapHref(undefined, 30)}
                        className="ml-auto text-accent hover:text-accent-hover no-underline shrink-0"
                      >
                        マップ →
                      </a>
                    </div>
                  )}
                  <div className="flex items-center justify-between text-[11.5px] text-fg-subtle tnum pt-1 border-t border-border-subtle">
                    <span>評価根拠 {q.evidence_counted_30d} 件 (30日)</span>
                    <span className="text-accent">詳細 →</span>
                  </div>
                </div>
              );
            })}
          </div>
        </section>
      )}
    </div>
  );
}
