import { create } from "zustand";

export type Tab = "threats" | "operations";
export type PeriodType = "daily" | "weekly";
export type OperationsView = "taxonomy" | "editorial";

export interface FilterState {
  tab: Tab;
  time: string;              // "7" | "30" | "90" | "365"
  nation: string;
  family: string;
  japan_only: boolean;
  high_only: boolean;
  search: string;
  actor: string;             // selected actor in threats tab
  period_type: PeriodType;   // synthesis period
  op: OperationsView;        // operations tab sub-view

  setTab: (t: Tab) => void;
  setFilter: <K extends keyof FilterState>(k: K, v: FilterState[K]) => void;
  toggleChip: (k: "japan_only" | "high_only") => void;
  selectActor: (id: string) => void;
  setPeriodType: (p: PeriodType) => void;
  setOp: (op: OperationsView) => void;
  reset: () => void;
}

const initial = {
  tab: "threats" as Tab,
  time: "30",
  nation: "",
  family: "",
  japan_only: false,
  high_only: false,
  search: "",
  actor: "",
  period_type: "weekly" as PeriodType,
  op: "taxonomy" as OperationsView,
};

// URL hash <-> state sync (bookmark / share / back-button 対応)。
// 値が無いキーは含めない (含めると ``{...initial, ...fromHash}`` で initial を
// undefined で上書きしてしまい、tab: "synthesis" がデフォルト適用されなくなる)。
function parseHash(): Partial<FilterState> {
  if (typeof window === "undefined") return {};
  const h = window.location.hash.startsWith("#") ? window.location.hash.slice(1) : "";
  const p = new URLSearchParams(h);
  const out: Partial<FilterState> = {};
  // tab は pathname (/app/intel/<tab>) が SSoT。hash には載せない (二重符号化の解消)。
  const period = p.get("period_type");
  if (period && ["daily", "weekly"].includes(period)) {
    out.period_type = period as PeriodType;
  } else if (period === "monthly") {
    // 月次は廃止 (2026-09-29)。古いリンクは週次へ
    out.period_type = "weekly";
  }
  const op = p.get("op");
  if (op && ["taxonomy", "editorial"].includes(op)) {
    out.op = op as OperationsView;
  }
  const time = p.get("time");
  if (time) out.time = time;
  const nation = p.get("nation");
  if (nation) out.nation = nation;
  const family = p.get("family");
  if (family) out.family = family;
  if (p.get("japan_only") === "1") out.japan_only = true;
  if (p.get("high_only") === "1") out.high_only = true;
  const search = p.get("search");
  if (search) out.search = search;
  const actor = p.get("actor");
  if (actor) out.actor = actor;
  return out;
}

function buildHash(state: FilterState): string {
  const p = new URLSearchParams();
  // tab は pathname が SSoT のため hash には含めない。
  if (state.time && state.time !== "30") p.set("time", state.time);
  if (state.nation) p.set("nation", state.nation);
  if (state.family) p.set("family", state.family);
  if (state.japan_only) p.set("japan_only", "1");
  if (state.high_only) p.set("high_only", "1");
  if (state.search) p.set("search", state.search);
  if (state.actor) p.set("actor", state.actor);
  if (state.period_type && state.period_type !== "weekly") p.set("period_type", state.period_type);
  if (state.op && state.op !== "taxonomy") p.set("op", state.op);
  return "#" + p.toString();
}

export const useFilters = create<FilterState>((set, get) => {
  // initial: merge defaults with URL hash
  const fromHash = parseHash();
  const initialState = { ...initial, ...fromHash };

  const syncHash = () => {
    if (typeof window === "undefined") return;
    const next = buildHash(get());
    if (window.location.hash !== next && !(window.location.hash === "" && next === "#")) {
      // avoid pushing identical hash
      history.replaceState(null, "", next || "#");
    }
  };

  // hashchange listener (browser back / share link)
  if (typeof window !== "undefined") {
    window.addEventListener("hashchange", () => {
      const parsed = parseHash();
      set((s) => ({ ...s, ...parsed }));
    });
  }

  return {
    ...initialState,
    setTab: (t) => {
      set((s) => {
        const next: Partial<FilterState> = { tab: t };
        if (t !== "threats") next.actor = "";
        return { ...s, ...next };
      });
      syncHash();
    },
    setFilter: (k, v) => {
      set((s) => ({ ...s, [k]: v, ...(k === "search" ? { actor: "" } : {}) }));
      syncHash();
    },
    toggleChip: (k) => {
      set((s) => ({ ...s, [k]: !s[k] }));
      syncHash();
    },
    selectActor: (id) => {
      set((s) => ({ ...s, tab: "threats", actor: id }));
      syncHash();
    },
    setPeriodType: (p) => {
      set((s) => ({ ...s, period_type: p }));
      syncHash();
    },
    setOp: (op) => {
      set((s) => ({ ...s, op }));
      syncHash();
    },
    reset: () => {
      set(initial);
      syncHash();
    },
  };
});
