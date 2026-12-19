// ② 姿勢ボード: 4 カ国 + 横断 × (事前配置 / 平時の水準超え)。
// 行クリックで下の国パネル切替、セル内の問いをクリックで右ドロワーを開く。
import type { PostureCard } from "../../api/jpci";
import { SectionHeading } from "../../components/SectionHeading";
import { POSTURE_CONF_TONE } from "../../components/jpci/Badges";
import { vocabLabel } from "../../hooks/useVocab";
import type { FocusNation, PostureMatrixRow } from "./model";
import { CONF_LEFT_BAR } from "./styles";

interface PostureMatrixSectionProps {
  readonly matrix: readonly PostureMatrixRow[];
  readonly selected: string;
  readonly movedIds: ReadonlySet<string>;
  readonly onSelectNation: (code: FocusNation["code"]) => void;
  readonly onOpenQuestion: (card: PostureCard, moved: boolean) => void;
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
        const bar = q.assessed
          ? (CONF_LEFT_BAR[q.confidence] ?? "border-l-border-strong")
          : "border-l-border-default";
        return (
          <button
            key={q.situation_id}
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              onOpenQuestion(q, moved);
            }}
            className={`w-full text-left border-l-2 pl-2.5 py-0.5 space-y-1 rounded-r hover:bg-surface-2/80 transition-colors cursor-pointer ${bar}`}
          >
            <div className="flex flex-wrap items-center gap-1.5">
              <span
                className={`px-1.5 py-px rounded border text-[11px] font-semibold ${
                  q.assessed
                    ? (POSTURE_CONF_TONE[q.confidence] ?? "border-border-default text-fg-subtle")
                    : "border-border-default text-fg-subtle bg-surface-3/40"
                }`}
              >
                {q.assessed ? vocabLabel("confidence", q.confidence) : "未評価"}
              </span>
              {moved && (
                <span className="px-1.5 py-px rounded border border-warning/40 bg-warning-soft text-[11px] text-warning font-semibold">
                  変化あり
                </span>
              )}
            </div>
            <div
              className={`text-[12.5px] leading-snug line-clamp-2 ${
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
  selected,
  movedIds,
  onSelectNation,
  onOpenQuestion,
}: PostureMatrixSectionProps) {
  return (
    <section>
      <SectionHeading
        title="姿勢ボード"
        note="行クリックで国パネル切替 · 各セルクリックで詳細ドロワー"
        sticky
      />
      <div className="overflow-x-auto border border-border-default rounded-lg bg-surface-1">
        <table className="w-full border-collapse text-left">
          <thead>
            <tr className="border-b border-border-default bg-surface-2 text-[12px] text-fg-muted">
              <th className="py-2.5 px-3 w-[190px]">対象</th>
              <th className="py-2.5 px-3">
                事前配置
                <span className="block text-[10.5px] font-normal text-fg-subtle">
                  日本の重要インフラへの準備
                </span>
              </th>
              <th className="py-2.5 px-3">
                平時の水準超え
                <span className="block text-[10.5px] font-normal text-fg-subtle">
                  活動量の高まり
                </span>
              </th>
            </tr>
          </thead>
          <tbody>
            {matrix.map((row) => {
              const isSelected = row.isNation && selected === row.key;
              return (
                <tr
                  key={row.key}
                  onClick={() => {
                    if (row.isNation) onSelectNation(row.key as FocusNation["code"]);
                  }}
                  className={`border-b border-border-subtle last:border-b-0 transition-colors ${
                    row.isNation ? "cursor-pointer hover:bg-surface-2/60" : ""
                  } ${isSelected ? "bg-accent-subtle" : ""}`}
                >
                  <td
                    className={`py-3 px-3 align-top text-[13px] font-semibold border-l-4 ${
                      isSelected
                        ? "border-l-accent text-accent-hover"
                        : "border-l-transparent text-fg"
                    }`}
                  >
                    {row.isNation ? (
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          onSelectNation(row.key as FocusNation["code"]);
                        }}
                        className="text-left cursor-pointer"
                      >
                        {row.label}
                      </button>
                    ) : (
                      <span className="text-fg-muted font-medium">{row.label}</span>
                    )}
                  </td>
                  <td className="py-3 px-3 align-top">
                    <MatrixCell
                      cards={row.prepos}
                      movedIds={movedIds}
                      onOpenQuestion={onOpenQuestion}
                    />
                  </td>
                  <td className="py-3 px-3 align-top">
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
  );
}
