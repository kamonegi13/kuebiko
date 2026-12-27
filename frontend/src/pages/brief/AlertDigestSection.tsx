// 速報で配信 (DA-19): alert / vuln / japan_watch の件数と alert で配信した主な事案。
// Discord の要点射影と同じ構造を Web のブリーフにも出す。

import { SUBHEAD } from "../../components/headings";
import type { BriefAlertDigest } from "../../api/types";

export function AlertDigestSection({ digest }: { digest: BriefAlertDigest }) {
  const alertCount = digest.counts?.alert ?? 0;
  const vulnCount = digest.counts?.vuln ?? 0;
  const jwCount = digest.counts?.japan_watch ?? 0;
  const events = digest.events ?? [];
  const more = Math.max(0, (digest.event_total ?? events.length) - events.length);

  return (
    <section className="space-y-2">
      <h4 className={`${SUBHEAD} border-t border-border-subtle pt-3 m-0`}>速報で配信</h4>
      <p className="text-sm text-fg-muted m-0 tnum">
        alert {alertCount} 件 · vuln {vulnCount} 件 · 日本関連の注視 {jwCount} 件
      </p>
      {events.length > 0 && (
        <div className="space-y-1.5">
          <div className="text-xs font-semibold text-fg-muted">alert で配信した主な事案</div>
          <ul className="space-y-1 m-0 p-0 list-none">
            {events.map((ev) => (
              <li key={ev.event_id} className="flex items-start gap-2 min-w-0 text-sm text-fg">
                {ev.is_japan && (
                  <span className="shrink-0 text-[12px] px-1.5 rounded border border-critical/40 text-critical whitespace-nowrap">
                    日本
                  </span>
                )}
                <span className="min-w-0 break-words">
                  {ev.headline}
                  {ev.articles > 1 && (
                    <span className="ml-1.5 text-xs text-fg-subtle whitespace-nowrap">
                      (alert {ev.articles} 件)
                    </span>
                  )}
                </span>
              </li>
            ))}
          </ul>
          {more > 0 && <p className="text-xs text-fg-subtle m-0">他 {more} 事象</p>}
        </div>
      )}
    </section>
  );
}
