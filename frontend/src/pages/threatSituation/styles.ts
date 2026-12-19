// 「脅威状況」画面で共有する視覚階層スタイル定数。
export const CONF_LEFT_BAR: Record<string, string> = {
  high: "border-l-critical",
  moderate: "border-l-warning",
  low: "border-l-border-strong",
};

export const TOGGLE_BTN_CLS =
  "inline-flex items-center gap-1 rounded-md border border-border-default bg-surface-2 " +
  "px-2.5 py-1 text-[12px] text-fg-muted hover:text-fg hover:border-border-emphasized " +
  "transition-colors cursor-pointer";
