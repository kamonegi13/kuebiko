// 「脅威状況」の右スライドオーバードロワー。
// 姿勢ボード・問いカード・Spotlight・現況の判定・SIR 一覧からページ遷移なしで詳細を開く。
import { useEffect } from "react";
import { X } from "lucide-react";
import type { PostureCard } from "../../api/jpci";
import type { SpotlightSummary } from "../../api/spotlight";
import type { SynthesisByNationJudgment } from "../../api/types";
import { SynthesisProse } from "../../components/SynthesisProse";
import { KeyEventList } from "../../components/spotlight/KeyEventList";
import { POSTURE_CONF_TONE } from "../../components/jpci/Badges";
import { vocabLabel } from "../../hooks/useVocab";
import { formatJst } from "../../utils/date";
import { PirDetailPage } from "../PirDetailPage";

export type DrawerContent =
  | { readonly kind: "question"; readonly card: PostureCard; readonly moved: boolean }
  | { readonly kind: "spotlight"; readonly item: SpotlightSummary; readonly note: string }
  | { readonly kind: "judgment"; readonly judgment: SynthesisByNationJudgment }
  | { readonly kind: "sir"; readonly pirId: string };

const INDICATOR_LABEL: Record<string, string> = {
  open: "未発火",
  hit: "発火",
  expired: "期限切れ",
};

const INDICATOR_TONE: Record<string, string> = {
  open: "border-border-emphasized text-fg-muted bg-surface-2",
  hit: "border-warning/40 text-warning bg-warning-soft font-semibold",
  expired: "border-border-default text-fg-subtle opacity-60",
};

function drawerTitle(content: DrawerContent): string {
  switch (content.kind) {
    case "question":
      return "問いの詳細";
    case "spotlight":
      return content.item.pir_title;
    case "judgment":
      return "現況の判定詳細";
    case "sir":
      return "SIR 詳細";
  }
}

function QuestionDrawerBody({ card: q, moved }: { card: PostureCard; moved: boolean }) {
  return (
    <div className="space-y-5">
      <div className="space-y-2">
        <h3 className="m-0 text-[15px] font-bold leading-snug text-fg">{q.question}</h3>
        <div className="flex flex-wrap items-center gap-1.5 text-[11.5px]">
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
          <span className="text-fg-subtle">
            評価根拠 {q.evidence_counted_30d} / 割当 {q.evidence_assigned_30d} 件 (30 日)
          </span>
        </div>
        {q.evidence_proximity_counted_30d && (
          <div className="text-[11.5px] text-fg-subtle">
            被害国 (評価根拠): 日本・同盟国 {q.evidence_proximity_counted_30d.direct} / それ以外{" "}
            {q.evidence_proximity_counted_30d.indirect} / 不明{" "}
            {q.evidence_proximity_counted_30d.unknown}
          </div>
        )}
      </div>

      {q.assessed ? (
        <section className="rounded-lg border border-border-default bg-surface-2 p-3.5 space-y-1.5">
          <div className="text-[11px] font-semibold tracking-wider text-accent">いまの答え</div>
          {q.leading_label && (
            <div className="text-[14px] font-bold text-fg">{q.leading_label}</div>
          )}
          <SynthesisProse text={q.claim || q.leading_label} collapsedHeight={0} />
        </section>
      ) : (
        <p className="m-0 text-[13px] text-fg-subtle">
          帰属済みの証拠がまだ無く、評価していません。
        </p>
      )}

      {(q.delta_note || q.fired_indicators.length > 0) && (
        <section className="border-t border-border-subtle pt-4 space-y-2">
          <h4 className="m-0 text-[12.5px] font-semibold text-fg-muted">前回からの変化</h4>
          {q.delta_note && <SynthesisProse text={q.delta_note} collapsedHeight={0} />}
          {q.fired_indicators.length > 0 && (
            <ul className="m-0 p-0 list-none space-y-1">
              {q.fired_indicators.map((f) => (
                <li key={f} className="text-[13px] text-fg flex items-baseline gap-2">
                  <span className="px-1.5 py-px rounded text-[10.5px] font-bold bg-warning text-bg shrink-0">
                    観測
                  </span>
                  <span>{f}</span>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      <section className="border-t border-border-subtle pt-4 space-y-2">
        <h4 className="m-0 text-[12.5px] font-semibold text-fg-muted">
          監視指標 ({q.indicators.length} 件)
        </h4>
        {q.indicators.length === 0 ? (
          <p className="m-0 text-[12.5px] text-fg-subtle">指標は立っていません。</p>
        ) : (
          <ul className="m-0 p-0 list-none space-y-1.5">
            {q.indicators.map((i) => (
              <li key={`${i.indicator}-${i.opened_at}`} className="text-[12.5px] flex items-baseline gap-2">
                <span
                  className={`px-1.5 py-px rounded border text-[10.5px] shrink-0 ${
                    INDICATOR_TONE[i.status] ?? INDICATOR_TONE.open
                  }`}
                >
                  {INDICATOR_LABEL[i.status] ?? i.status}
                </span>
                <span className="text-fg">{i.indicator}</span>
              </li>
            ))}
          </ul>
        )}
      </section>

      {q.missing_evidence.length > 0 && (
        <section className="border-t border-border-subtle pt-4 space-y-1.5">
          <h4 className="m-0 text-[12.5px] font-semibold text-fg-muted">まだ分かっていないこと</h4>
          <ul className="m-0 p-0 list-disc pl-5 space-y-1 text-[12.5px] text-fg-muted">
            {q.missing_evidence.map((m) => (
              <li key={m}>{m}</li>
            ))}
          </ul>
        </section>
      )}

      {q.confidence_basis && (
        <section className="border-t border-border-subtle pt-4 space-y-1">
          <h4 className="m-0 text-[12.5px] font-semibold text-fg-muted">確度の根拠</h4>
          <p className="m-0 text-[12.5px] text-fg-subtle leading-relaxed">{q.confidence_basis}</p>
        </section>
      )}

      {q.trajectory.length > 0 && (
        <section className="border-t border-border-subtle pt-4 space-y-2">
          <h4 className="m-0 text-[12.5px] font-semibold text-fg-muted">
            答えの推移 ({q.trajectory.length} 版)
          </h4>
          <ol className="m-0 p-0 list-none space-y-1.5 border-l-2 border-border-default pl-3">
            {[...q.trajectory].reverse().map((t) => (
              <li key={t.rev} className="text-[12px] text-fg-muted leading-relaxed">
                <span className="font-mono text-fg-subtle mr-1.5">{t.at.slice(0, 10)}</span>
                <span className="font-semibold text-fg">{vocabLabel("confidence", t.confidence)}</span>
                {t.delta_type !== "no_change" && t.delta_type !== "" && (
                  <span className="ml-1.5 text-warning font-semibold">
                    {vocabLabel("delta_type", t.delta_type)}
                  </span>
                )}
                {(t.reason ?? t.note) ? ` — ${t.reason ?? t.note}` : ""}
              </li>
            ))}
          </ol>
        </section>
      )}
    </div>
  );
}

function SpotlightDrawerBody({ item: s, note }: { item: SpotlightSummary; note: string }) {
  return (
    <div className="space-y-4">
      {note && (
        <p className="m-0 rounded border border-warning/30 bg-warning-soft px-3 py-1.5 text-[12px] text-warning">
          {note}
        </p>
      )}
      <div className="rounded-lg border border-border-default border-l-4 border-l-accent bg-surface-2 p-3.5 space-y-1.5">
        <div className="text-[11.5px] text-fg-muted">
          直近 7 日 · 該当 {s.article_count} 件 · {formatJst(s.generated_at)}
        </div>
        <p className="m-0 text-[15px] font-bold leading-relaxed text-fg">{s.headline}</p>
      </div>
      {s.key_events.length > 0 && <KeyEventList events={s.key_events} />}
      {s.outlook && (
        <section className="border-t border-border-subtle pt-3 space-y-1.5">
          <h4 className="m-0 text-[12.5px] font-semibold text-fg-muted">見通し</h4>
          <SynthesisProse text={s.outlook} collapsedHeight={0} />
        </section>
      )}
      {(s.caveats?.length ?? 0) > 0 && (
        <section className="border-t border-border-subtle pt-3 space-y-1.5">
          <h4 className="m-0 text-[12.5px] font-semibold text-fg-muted">留保</h4>
          <ul className="m-0 list-disc pl-5 space-y-1 text-[12.5px] text-fg-muted">
            {s.caveats!.map((c, i) => (
              <li key={i}>{c}</li>
            ))}
          </ul>
        </section>
      )}
      {(s.unknowns?.length ?? 0) > 0 && (
        <section className="border-t border-border-subtle pt-3 space-y-1.5">
          <h4 className="m-0 text-[12.5px] font-semibold text-fg-muted">不明点</h4>
          <ul className="m-0 list-disc pl-5 space-y-1 text-[12.5px] text-fg-muted">
            {s.unknowns!.map((u, i) => (
              <li key={i}>{u}</li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

function JudgmentDrawerBody({ judgment: j }: { judgment: SynthesisByNationJudgment }) {
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2 text-[11.5px]">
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
      <section className="rounded-lg border border-border-default bg-surface-2 p-3.5">
        <SynthesisProse text={j.claim} collapsedHeight={0} />
      </section>
      {j.confidence_basis && (
        <section className="border-t border-border-subtle pt-3 space-y-1">
          <h4 className="m-0 text-[12.5px] font-semibold text-fg-muted">確度の根拠</h4>
          <p className="m-0 text-[12.5px] text-fg-subtle leading-relaxed">{j.confidence_basis}</p>
        </section>
      )}
      {j.indicators.length > 0 && (
        <section className="border-t border-border-subtle pt-3 space-y-1.5">
          <h4 className="m-0 text-[12.5px] font-semibold text-fg-muted">次に見る指標</h4>
          <ul className="m-0 list-disc pl-5 space-y-1 text-[12.5px] text-fg">
            {j.indicators.map((ind) => (
              <li key={ind}>{ind}</li>
            ))}
          </ul>
        </section>
      )}
      {j.missing_evidence.length > 0 && (
        <section className="border-t border-border-subtle pt-3 space-y-1.5">
          <h4 className="m-0 text-[12.5px] font-semibold text-fg-muted">欠けている証拠</h4>
          <ul className="m-0 list-disc pl-5 space-y-1 text-[12.5px] text-fg-muted">
            {j.missing_evidence.map((m) => (
              <li key={m}>{m}</li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

interface DetailDrawerProps {
  readonly content: DrawerContent | null;
  readonly onClose: () => void;
}

export function DetailDrawer({ content, onClose }: DetailDrawerProps) {
  useEffect(() => {
    if (!content) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [content, onClose]);

  if (!content) return null;

  return (
    <div className="fixed inset-0 z-50 flex justify-end">
      <div
        className="absolute inset-0 bg-black/50"
        onClick={onClose}
        aria-hidden
      />
      <aside
        role="dialog"
        aria-modal="true"
        aria-label={drawerTitle(content)}
        className="relative z-10 w-full max-w-[680px] h-full bg-bg border-l border-border-default shadow-2xl flex flex-col animate-slide-in-right"
      >
        <header className="flex items-center justify-between gap-3 px-4 py-3 border-b border-border-default bg-surface-1 shrink-0">
          <h2 className="m-0 text-[15px] font-bold text-fg truncate">{drawerTitle(content)}</h2>
          <button
            type="button"
            onClick={onClose}
            aria-label="詳細を閉じる"
            className="rounded-md p-1.5 text-fg-muted hover:text-fg hover:bg-surface-2 cursor-pointer"
          >
            <X className="size-4" />
          </button>
        </header>
        <div className="flex-1 overflow-y-auto p-4">
          {content.kind === "question" && (
            <QuestionDrawerBody card={content.card} moved={content.moved} />
          )}
          {content.kind === "spotlight" && (
            <SpotlightDrawerBody item={content.item} note={content.note} />
          )}
          {content.kind === "judgment" && <JudgmentDrawerBody judgment={content.judgment} />}
          {content.kind === "sir" && <PirDetailPage pirId={content.pirId} embedded />}
        </div>
      </aside>
    </div>
  );
}
