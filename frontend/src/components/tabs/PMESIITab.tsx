// 国家情勢ボードの 4 面カード (FacePanel)。NationSituationInline から利用する。

import type { SituationFace } from "../../api/types";
import { intentHex, intentLabel } from "../../utils/diamond";
import { formatJstDate } from "../../utils/date";

const TONE_CLASS: Record<"accent" | "info" | "warning" | "muted", string> = {
  accent: "text-accent",
  info: "text-cyan-400",
  warning: "text-warning",
  muted: "text-violet-400",
};

export function FacePanel({
  title,
  tone,
  face,
  emptyHint,
  note,
  actorsLabel = "攻撃主体",
  onActor,
}: {
  title: string;
  tone: "accent" | "info" | "warning" | "muted";
  face: SituationFace | null;
  emptyHint: string;
  note?: string;
  actorsLabel?: string;
  onActor?: (actorId: string) => void;
}) {
  const total = face?.total ?? 0;
  const accent = TONE_CLASS[tone];
  return (
    <div className="bg-surface-1 border border-border-subtle rounded-lg p-3.5 space-y-2.5">
      <div className="flex items-baseline justify-between">
        <span className="text-sm font-bold text-fg">{title}</span>
        <span className={`tnum text-base font-bold ${accent}`}>
          {total}
          <span className="text-[12px] text-fg-subtle ml-1 font-normal">件</span>
        </span>
      </div>
      {note && <div className="text-[12px] leading-snug text-fg-subtle -mt-1">{note}</div>}

      {total === 0 ? (
        <div className="text-xs text-fg-subtle italic py-3">{emptyHint}</div>
      ) : (
        <>
          {/* アクター (攻撃者面=その国の攻撃主体 / 標的面=攻撃元) — click でアクター詳細へドリル */}
          {face?.actors && face.actors.length > 0 && (
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-[12px] text-fg-subtle uppercase tracking-wider">{actorsLabel}</span>
              {face.actors.map((a) => (
                <button
                  key={a.actor_id}
                  onClick={() => onActor?.(a.actor_id)}
                  className="inline-flex items-center gap-1 rounded bg-accent-soft text-accent-hover border border-accent/30 px-1.5 py-0.5 text-xs hover:bg-accent/20"
                  title="アクター詳細へ"
                >
                  {a.label} <span className="text-fg-subtle tnum">{a.count}</span>
                </button>
              ))}
            </div>
          )}

          {/* 標的セクター (標的面のみ: どの分野が狙われたか) */}
          {face?.sectors && face.sectors.length > 0 && (
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-[12px] text-fg-subtle uppercase tracking-wider">分野</span>
              {face.sectors.map((s) => (
                <span
                  key={s.sector}
                  className="inline-flex items-center gap-1 rounded bg-surface-2 border border-cyan-400/30 px-1.5 py-0.5 text-[13px] text-fg-muted"
                >
                  {s.label} <span className="text-fg-subtle tnum">{s.count}</span>
                </span>
              ))}
            </div>
          )}

          {/* 動機 (intent) */}
          {face && face.intents.length > 0 && (
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-[12px] text-fg-subtle uppercase tracking-wider">動機</span>
              {face.intents.map((i) => (
                <span
                  key={i.intent}
                  className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[13px]"
                  style={{ color: intentHex(i.intent), border: `1px solid ${intentHex(i.intent)}55` }}
                >
                  {intentLabel(i.intent)} <span className="text-fg-subtle tnum">{i.count}</span>
                </span>
              ))}
            </div>
          )}

          {/* PMESII ドメイン (足場=内訳) */}
          {face && face.domains.length > 0 && (
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-[12px] text-fg-subtle uppercase tracking-wider">領域</span>
              {face.domains.map((d) => (
                <span
                  key={d.axis}
                  className="inline-flex items-center gap-1 rounded bg-surface-2 border border-border-subtle px-1.5 py-0.5 text-[13px] text-fg-muted"
                >
                  {d.label} <span className="text-fg-subtle tnum">{d.count}</span>
                </span>
              ))}
            </div>
          )}

          {/* 直近 */}
          {face && face.recent.length > 0 && (
            <ul className="space-y-1 pt-1 border-t border-border-subtle">
              {face.recent.map((r) => (
                <li key={r.article_id} className="flex items-start gap-1.5 text-xs">
                  <span
                    className={`mt-1.5 w-1 h-1 rounded-full shrink-0 ${
                      r.importance === "high"
                        ? "bg-critical"
                        : r.importance === "medium"
                          ? "bg-warning"
                          : "bg-fg-subtle"
                    }`}
                  />
                  <div className="min-w-0 flex-1">
                    <a
                      href={`/app/article/${encodeURIComponent(r.article_id)}`}
                      className="text-fg hover:text-accent line-clamp-2"
                    >
                      {r.title}
                    </a>
                    <span className="text-[12px] text-fg-subtle ml-0.5">
                      {r.intent && (
                        <span style={{ color: intentHex(r.intent) }}>{intentLabel(r.intent)} · </span>
                      )}
                      {r.date && formatJstDate(r.date)}
                    </span>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </div>
  );
}
