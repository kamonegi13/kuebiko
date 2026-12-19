// 「国別の相関」の他国ピッカー (PMESIITab の NationChip 様式を踏襲 + 検索・件数表示)。
// 150+ カ国の <select> ドロップダウンを置き換え、検索と役割別チップで素早く選べるようにする。
import { useEffect, useState } from "react";
import { ChevronDown, ChevronUp, Search, X } from "lucide-react";
import type { NationOption } from "../../api/types";
import { vocabLabel } from "../../hooks/useVocab";

const OTHER_CAP = 14;

const ROLE_ORDER: readonly NationOption["role"][] = ["home", "allied", "other"];

interface NationPickerProps {
  readonly options: readonly NationOption[];
  readonly selectedIso: string;
  readonly activeOther: NationOption | undefined;
  readonly onSelect: (iso: string) => void;
}

function NationChip({
  n,
  selected,
  onClick,
}: {
  n: NationOption;
  selected: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`inline-flex items-center gap-1 rounded border px-2 py-1 text-xs transition-colors cursor-pointer ${
        selected
          ? "border-accent text-fg bg-accent/10 font-semibold"
          : "border-border-subtle bg-surface-1 text-fg-muted hover:text-fg hover:border-border-default"
      }`}
      title={`攻撃者 ${n.cyber} / 標的(被害) ${n.cyber_target} / 地政学 ${n.geopol}`}
    >
      <span className="font-medium text-fg">{n.label}</span>
      <span className="text-accent tnum">{n.cyber}</span>
      <span className="text-fg-subtle">/</span>
      <span className="text-cyan-400 tnum">{n.cyber_target}</span>
      <span className="text-fg-subtle">/</span>
      <span className="text-warning tnum">{n.geopol}</span>
    </button>
  );
}

export function NationPicker({
  options,
  selectedIso,
  activeOther,
  onSelect,
}: NationPickerProps) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [showAllOther, setShowAllOther] = useState(false);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  const q = query.trim().toLowerCase();
  const filtered = q
    ? options.filter(
        (n) => n.label.toLowerCase().includes(q) || n.iso.toLowerCase().includes(q),
      )
    : options;

  const choose = (iso: string) => {
    onSelect(iso);
    setOpen(false);
    setQuery("");
  };

  return (
    <div className="contents">
      <button
        type="button"
        aria-expanded={open}
        aria-label="他国を選択"
        onClick={() => setOpen((v) => !v)}
        className={`inline-flex items-center gap-1 px-3 py-1 text-[13px] rounded border transition-colors cursor-pointer ${
          activeOther || open
            ? "border-accent bg-accent/10 text-fg font-semibold"
            : "border-border-subtle bg-surface-1 text-fg-muted hover:text-fg"
        }`}
      >
        <span>{activeOther ? activeOther.label : `他国 (${options.length})`}</span>
        {open ? <ChevronUp className="size-3.5" /> : <ChevronDown className="size-3.5" />}
      </button>

      {open && (
        <div
          role="region"
          aria-label="他国ピッカー"
          className="w-full basis-full mt-1 bg-surface-1 border border-border-subtle rounded-lg p-3 space-y-2.5"
        >
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative flex-1 min-w-[200px] max-w-[360px]">
              <Search className="size-3.5 text-fg-subtle absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
              <input
                type="text"
                autoFocus
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="国名・ISO で絞り込み (例: 日本, 米国, UA)"
                aria-label="国名で絞り込み"
                className="w-full h-8 pl-8 pr-7 rounded border border-border-subtle bg-surface-2 text-[13px] text-fg placeholder:text-fg-subtle focus:outline-none focus:border-accent"
              />
              {query && (
                <button
                  type="button"
                  onClick={() => setQuery("")}
                  aria-label="検索をクリア"
                  className="absolute right-2 top-1/2 -translate-y-1/2 text-fg-subtle hover:text-fg cursor-pointer"
                >
                  <X className="size-3.5" />
                </button>
              )}
            </div>
            <div className="text-[11.5px] text-fg-subtle flex items-center gap-2">
              <span>件数:</span>
              <span className="text-accent">攻撃者</span>
              <span>/</span>
              <span className="text-cyan-400">標的</span>
              <span>/</span>
              <span className="text-warning">地政学</span>
            </div>
          </div>

          {filtered.length === 0 ? (
            <div className="text-[12.5px] text-fg-subtle py-2">
              該当する国が見つかりません。
            </div>
          ) : (
            <div className="space-y-2">
              {ROLE_ORDER.map((role) => {
                const items = filtered.filter((n) => n.role === role);
                if (!items.length) return null;
                const capped = !q && role === "other" && !showAllOther;
                const shown = capped ? items.slice(0, OTHER_CAP) : items;
                const hidden = items.length - shown.length;
                return (
                  <div key={role} className="flex items-start gap-2">
                    <span className="shrink-0 w-10 pt-1 text-[12px] font-medium text-fg-subtle">
                      {vocabLabel("pmesii_role", role)}
                    </span>
                    <div className="flex flex-wrap gap-1.5">
                      {shown.map((n) => (
                        <NationChip
                          key={n.iso}
                          n={n}
                          selected={selectedIso === n.iso}
                          onClick={() => choose(n.iso)}
                        />
                      ))}
                      {hidden > 0 && (
                        <button
                          type="button"
                          onClick={() => setShowAllOther(true)}
                          className="rounded border border-dashed border-border-subtle px-2 py-1 text-xs text-fg-subtle hover:text-fg transition-colors cursor-pointer"
                        >
                          +{hidden} 全て
                        </button>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
