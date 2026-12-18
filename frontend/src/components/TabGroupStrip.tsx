// 同じ tabGroup のページ間を切り替える帯 (サイドバーで 1 項目に束ねた画面の中の切り替え)。
// ルートは各ページのまま。束ね先が 1 つしか見えない場合は何も出さない。

import { isActive, tabSiblings } from "./nav";
import { useRuntimeFlags, shouldHideFullOnly } from "../hooks/useRuntimeFlags";

interface TabGroupStripProps {
  pathname: string;
}

export function TabGroupStrip({ pathname }: TabGroupStripProps) {
  const flags = useRuntimeFlags();
  const tabs = tabSiblings(pathname, shouldHideFullOnly(flags));
  if (tabs.length === 0) return null;
  return (
    <nav aria-label="関連ページ" className="border-b border-border-subtle bg-surface-1">
      <ul className="m-0 px-4 py-1.5 list-none flex flex-wrap gap-1">
        {tabs.map((it) => {
          const active = isActive(it, pathname);
          return (
            <li key={it.href}>
              <a
                href={it.href}
                aria-current={active ? "page" : undefined}
                className={[
                  "inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-[13px] no-underline transition-colors",
                  active
                    ? "bg-accent-subtle text-accent-hover font-semibold"
                    : "text-fg-muted hover:bg-surface-2 hover:text-fg",
                ].join(" ")}
              >
                <it.Icon size={14} className="shrink-0" />
                {it.label}
              </a>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
