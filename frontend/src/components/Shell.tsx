import {
  useFilters,
  type Tab,
  type FilterState,
  type PeriodType,
  type OperationsView,
  type SynthesisView,
} from "../state/filters";
import { pageContainer } from "./Page";
import type { SnapshotResponse } from "../api/types";
import { SynthesisTab } from "./tabs/SynthesisTab";
import { PMESIITab } from "./tabs/PMESIITab";
import { ThreatsTab } from "./tabs/ThreatsTab";
import { OperationsTab } from "./tabs/OperationsTab";
import { DiscoveryPanel } from "./DiscoveryPanel";

// 各ページの「実際に効く」コントロールだけを並べる定義 (旧・全ページ共通ツールバーを廃止)。
/** 期間の選択肢。フリックの前後もこの順で辿るので export する
 *  (画面ごとに別の並びを持つと、切替とフリックで順序がずれる)。 */
export const TIMES: { v: string; label: string }[] = [
  { v: "7", label: "7d" },
  { v: "30", label: "30d" },
  { v: "90", label: "90d" },
  { v: "365", label: "1y" },
];
const PERIODS: { v: PeriodType; label: string }[] = [
  { v: "daily", label: "日次" },
  { v: "weekly", label: "週次" },
  // 月次は 2026-09-29 に廃止 (長期の軌跡は PIR の問いの面の 30 日推移で読む)。
];
const VIEWS: { v: SynthesisView; label: string }[] = [
  { v: "read", label: "読む" },
  { v: "basis", label: "根拠" },
  { v: "review", label: "点検" },
];
const OPS: { v: OperationsView; label: string }[] = [
  { v: "taxonomy", label: "分類語彙" },
  { v: "editorial", label: "論調" },
];

// Intel ビューの共有レイアウト。表示ビューは左 nav 由来の route (`tab` prop) が決める。
// 上部は「ページ自前のコントロールバー」: そのページで実際に効くコントロールだけを、
// 脅威マップ上部と同じ全幅フラット border-b 様式で出す (各ページの特性に適合)。
// ページ名は TopBar の breadcrumb が出すため、ここでは見出しを重複表示しない。
export function Shell({ snapshot, tab }: { snapshot?: SnapshotResponse; tab: Tab }) {
  const f = useFilters();
  const families = snapshot?.families || {};
  const nations = snapshot?.nations || [];
  const controls = renderTabControls(tab, f, nations, families);

  return (
    <div className="flex flex-col" data-has-control-bar={controls ? "" : undefined}>
      {controls && <ControlBar>{controls}</ControlBar>}

      {/* コンテンツは中央 container 内 (バーのみ全幅、本文は従来の幅・余白) */}
      <div className={`${pageContainer("wide")} space-y-2`}>
        <div className="animate-fade-in pt-1 min-h-[480px]">
          {tab === "synthesis" && <SynthesisTab />}
          {tab === "pmesii" && <PMESIITab />}
          {tab === "threats" && <ThreatsTab actorLookup={snapshot?.actor_lookup || {}} />}
          {tab === "operations" && <OperationsTab />}
        </div>

        {/* Discovery panel (新規/spike アクター発見。既定は折りたたみ、threats で展開) */}
        {snapshot && <DiscoveryPanel snapshot={snapshot} />}
      </div>
    </div>
  );
}

// ページごとのコントロール集合。何も無いページは null → バー自体を出さない。
function renderTabControls(
  tab: Tab,
  f: FilterState,
  nations: string[],
  families: SnapshotResponse["families"],
): React.ReactNode {
  switch (tab) {
    case "synthesis":
      // 現況: 面 (読む/根拠/点検) と期間が本質。time/国/family 等は効かないので出さない。
      return (
        <>
          <Seg items={VIEWS} value={f.synthesisView} onChange={f.setSynthesisView} />
          {/* ⚠ 読む面では期間をここに置かない。期間で変わるのは全体総括だけで、
              SIR 別の動向は常に直近 7 日 — 画面上部に置くと「全部が切り替わる」と
              読めてしまう (2026-08-29 利用者指摘)。全体の節見出しへ移した。
              根拠・点検は面ぜんぶが期間に従うので、ここで切り替える。 */}
          {f.synthesisView !== "read" && (
            <Seg items={PERIODS} value={f.period_type} onChange={f.setPeriodType} />
          )}
        </>
      );
    case "pmesii":
      // 国家情勢: 期間 + 国 のみ効く。
      return (
        <>
          <Seg items={TIMES} value={f.time} onChange={(v) => f.setFilter("time", v)} />
          <NationSelect f={f} nations={nations} />
        </>
      );
    case "threats": {
      const isStatic = import.meta.env.VITE_MIRROR === "1";
      return (
        <>
          <Seg items={TIMES} value={f.time} onChange={(v) => f.setFilter("time", v)} />
          <NationSelect f={f} nations={nations} />
          <FamilySelect f={f} families={families} />
          {!isStatic && (
            <>
              <Chip on={f.japan_only} onClick={() => f.toggleChip("japan_only")}>JP</Chip>
              <Chip on={f.high_only} onClick={() => f.toggleChip("high_only")}>高</Chip>
            </>
          )}
          <span className="ml-auto text-[12.5px] tnum text-fg-subtle bg-surface-2 border border-border-subtle rounded-md h-7 leading-7 px-2">
            系統 <span className="text-fg font-semibold">{Object.keys(families).length}</span>
          </span>
        </>
      );
    }
    case "operations":
      // 運用レビュー: サブビュー切替 (Taxonomy / Editorial) が本質。
      return <Seg items={OPS} value={f.op} onChange={f.setOp} />;
    default:
      return null;
  }
}

// 全幅フラット border-b の sticky バー (シームレス)。border/bg は全幅のままだが、
// 内側のコントロールは pageContainer と同じ max-w-[1680px] + 中央寄せ + 同一 padding に
// 制約し、下のコンテンツと左右端を揃える (ワイド画面でのズレ解消)。
export function ControlBar({ children }: { children: React.ReactNode }) {
  return (
    <div className="sticky top-12 z-20 backdrop-blur-md bg-bg/95 border-b border-border-subtle">
      <div className="mx-auto w-full max-w-[1680px] px-4 md:px-6 lg:px-8 py-2 flex flex-wrap items-center gap-1.5 md:gap-2.5">
        {children}
      </div>
    </div>
  );
}

// 汎用 segmented control (期間 / view / op など)。
/** 区分の切替 (期間・面など)。読む面の期間切替からも使うので export する
 *  — 同じ見た目のものを 2 つ持つと、片方だけ直したときにずれる。 */
export function Seg<T extends string>({
  items,
  value,
  onChange,
}: {
  items: { v: T; label: string }[];
  value: T;
  onChange: (v: T) => void;
}) {
  return (
    <div className="inline-flex shrink-0 bg-surface-2 border border-border-subtle rounded-md p-0.5 h-7 items-center">
      {items.map((it) => (
        <span
          key={it.v}
          onClick={() => onChange(it.v)}
          className={`px-2.5 h-6 leading-6 cursor-pointer rounded-sm text-sm font-medium tnum whitespace-nowrap transition-all ${
            value === it.v
              ? "bg-surface-overlay text-fg shadow-[0_1px_2px_rgba(0,0,0,0.3)]"
              : "text-fg-muted hover:text-fg hover:bg-surface-3"
          }`}
        >
          {it.label}
        </span>
      ))}
    </div>
  );
}

const SELECT_CLASS =
  "h-7 pl-2.5 pr-7 bg-surface-2 border rounded-md text-sm font-medium cursor-pointer appearance-none bg-[url('data:image/svg+xml,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20width%3D%2210%22%20height%3D%226%22%20viewBox%3D%220%200%2010%206%22%20fill%3D%22none%22%3E%3Cpath%20d%3D%22M1%201l4%204%204-4%22%20stroke%3D%22%239aa3b2%22%20stroke-width%3D%221.5%22%20stroke-linecap%3D%22round%22%20stroke-linejoin%3D%22round%22%2F%3E%3C%2Fsvg%3E')] bg-no-repeat bg-[right_8px_center] transition-colors";

export function NationSelect({ f, nations }: { f: FilterState; nations: string[] }) {
  return (
    <select
      value={f.nation}
      onChange={(e) => f.setFilter("nation", e.target.value)}
      className={`${SELECT_CLASS} ${
        f.nation
          ? "border-accent bg-accent-subtle text-accent-hover font-semibold"
          : "border-border-subtle text-fg hover:bg-surface-3"
      }`}
    >
      <option value="">国</option>
      {nations.map((n) => (
        <option key={n} value={n}>{n.toUpperCase()}</option>
      ))}
    </select>
  );
}

export function FamilySelect({ f, families }: { f: FilterState; families: SnapshotResponse["families"] }) {
  return (
    <select
      value={f.family}
      onChange={(e) => f.setFilter("family", e.target.value)}
      className={`${SELECT_CLASS} ${
        f.family
          ? "border-accent bg-accent-subtle text-accent-hover font-semibold"
          : "border-border-subtle text-fg hover:bg-surface-3"
      }`}
    >
      <option value="">系統</option>
      {Object.entries(families).map(([fid, finfo]) => (
        <option key={fid} value={fid}>{finfo.label}</option>
      ))}
    </select>
  );
}

export function Chip({ on, onClick, children }: { on: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <span
      onClick={onClick}
      className={`relative pl-7 pr-3 h-7 rounded-md border cursor-pointer text-sm font-medium select-none transition-all inline-flex items-center gap-1 ${
        on
          ? "bg-accent-subtle border-accent text-accent-hover font-semibold"
          : "bg-surface-2 border-border-subtle text-fg-muted hover:bg-surface-3 hover:text-fg hover:border-border-default"
      }`}
    >
      <span
        className={`absolute left-2.5 top-1/2 -translate-y-1/2 w-1.5 h-1.5 rounded-full transition-all ${
          on ? "bg-accent shadow-[0_0_0_3px_rgba(107,136,255,0.18)]" : "bg-border-emphasized"
        }`}
      />
      {children}
    </span>
  );
}
