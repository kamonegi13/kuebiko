// 「脅威状況」1 画面融合ワークスペース (Stage A–C)。
// 上部 3 モード切替: 概観 (読む) / 根拠・点検 / SIR 一覧。
// 問い・Spotlight・現況の判定・SIR の詳細はページ遷移せず右ドロワーで開く。
import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ChevronDown, ChevronRight } from "lucide-react";
import { api } from "../api/client";
import { questionsApi } from "../api/jpci";
import { SPOTLIGHT_DEFAULT_PERIOD, spotlightApi } from "../api/spotlight";
import type { NationOption } from "../api/types";
import type { PeriodType } from "../state/filters";
import { pageContainer } from "../components/Page";
import { SectionHeading } from "../components/SectionHeading";
import { SynthesisProse } from "../components/SynthesisProse";
import { BasisView, ReviewView } from "../components/tabs/SynthesisTab";
import { PirListPage } from "./PirListPage";
import { DetailDrawer, type DrawerContent } from "./threatSituation/DetailDrawer";
import { NationDetailPanel } from "./threatSituation/NationDetailPanel";
import { PostureMatrixSection } from "./threatSituation/PostureMatrixSection";
import {
  FOCUS_NATIONS,
  buildPostureMatrix,
  pickTopIndicators,
  splitLeadSentence,
  type FocusNation,
} from "./threatSituation/model";
import { TOGGLE_BTN_CLS } from "./threatSituation/styles";

type ViewMode = "overview" | "basis" | "sir";
type BasisSubMode = "basis" | "review";
type ActivePeriod = Extract<PeriodType, "daily" | "weekly">;

const FOCUS_ISO_SET = new Set<string>(FOCUS_NATIONS.map((n) => n.iso));

function parseInitialParams(): {
  view: ViewMode;
  period: ActivePeriod;
  nationIso: string;
  pirId: string | null;
} {
  if (typeof window === "undefined") {
    return { view: "overview", period: "weekly", nationIso: "CN", pirId: null };
  }
  const sp = new URLSearchParams(window.location.search);
  const rawView = sp.get("view");
  const view: ViewMode =
    rawView === "basis" || rawView === "sir" || rawView === "overview" ? rawView : "overview";
  const rawPeriod = sp.get("period");
  const period: ActivePeriod = rawPeriod === "daily" ? "daily" : "weekly";
  const rawNation = (sp.get("nation") || "CN").trim().toUpperCase();
  const nationIso = rawNation || "CN";
  const pirId = sp.get("pir") || null;
  return { view, period, nationIso, pirId };
}

function CollapsibleAnalysis({ title, text }: { title: string; text: string }) {
  const [open, setOpen] = useState(false);
  const preview = splitLeadSentence(text).lead;
  const hasMore = text.trim() !== preview.trim() && text.trim().length > 0;

  return (
    <div className="rounded-lg border border-border-subtle bg-surface-1 p-3.5 space-y-2">
      <div className="flex items-center justify-between gap-2">
        <h4 className="m-0 text-[13px] font-semibold text-fg-muted">{title}</h4>
        {hasMore && (
          <button type="button" onClick={() => setOpen((v) => !v)} className={TOGGLE_BTN_CLS}>
            {open ? <ChevronDown className="size-3.5" /> : <ChevronRight className="size-3.5" />}
            {open ? "折りたたむ" : "全文を読む"}
          </button>
        )}
      </div>
      {!open ? (
        <p className="m-0 text-[13px] leading-relaxed text-fg-muted line-clamp-2">
          {preview || "特記なし。"}
        </p>
      ) : (
        <div className="rounded-md bg-bg/40 border border-border-subtle px-3 py-2.5">
          <SynthesisProse text={text || "特記なし。"} collapsedHeight={0} />
        </div>
      )}
    </div>
  );
}

const MODE_TABS: readonly { readonly id: ViewMode; readonly label: string }[] = [
  { id: "overview", label: "概観 (読む)" },
  { id: "basis", label: "根拠・点検" },
  { id: "sir", label: "SIR 一覧" },
];

export function ThreatSituationPage() {
  const initial = parseInitialParams();
  const [view, setView] = useState<ViewMode>(initial.view);
  const [basisSub, setBasisSub] = useState<BasisSubMode>("basis");
  const [period, setPeriod] = useState<ActivePeriod>(initial.period);
  const [selectedIso, setSelectedIso] = useState<string>(initial.nationIso);
  const [drawer, setDrawer] = useState<DrawerContent | null>(() =>
    initial.pirId ? { kind: "sir", pirId: initial.pirId } : null,
  );

  // URL クエリと同期 (再読込・ブックマークで表示モード/期間/国/SIR ドロワーを復元)
  useEffect(() => {
    if (typeof window === "undefined") return;
    const sp = new URLSearchParams(window.location.search);
    if (view === "overview") sp.delete("view");
    else sp.set("view", view);
    if (period === "weekly") sp.delete("period");
    else sp.set("period", period);
    if (selectedIso === "CN") sp.delete("nation");
    else sp.set("nation", selectedIso);
    if (drawer?.kind === "sir") sp.set("pir", drawer.pirId);
    else sp.delete("pir");
    const qs = sp.toString();
    const nextUrl = qs ? `${window.location.pathname}?${qs}` : window.location.pathname;
    if (`${window.location.pathname}${window.location.search}` !== nextUrl) {
      window.history.replaceState(null, "", nextUrl);
    }
  }, [view, period, selectedIso, drawer]);

  const { data: qData, isLoading: qLoading, error: qError } = useQuery({
    queryKey: ["questions"],
    queryFn: questionsApi.list,
    refetchInterval: 120_000,
  });
  const { data: spotData } = useQuery({
    queryKey: ["spotlight", SPOTLIGHT_DEFAULT_PERIOD],
    queryFn: () => spotlightApi.list(SPOTLIGHT_DEFAULT_PERIOD),
  });
  const { data: byNationData } = useQuery({
    queryKey: ["synthesis-by-nation", period],
    queryFn: () => api.synthesisByNation(period),
  });
  const { data: nationsData } = useQuery({
    queryKey: ["situation-nations", "30"],
    queryFn: () => api.situationNations("30"),
  });

  if (view === "overview" && qLoading) {
    return <div className={pageContainer("wide")}>読み込み中…</div>;
  }
  if (view === "overview" && qError) {
    return <div className={pageContainer("wide")}>読み込みに失敗しました</div>;
  }

  const questions = qData?.questions ?? [];
  const summary = qData?.summary;
  const movedIds = new Set(summary?.moved_ids ?? []);
  const matrix = buildPostureMatrix(questions);
  const topIndicators = pickTopIndicators(questions, movedIds, 5);
  const spotlightItems = spotData?.items ?? [];
  const latestSyn = byNationData?.has_data ? byNationData.latest : undefined;
  const headParts = splitLeadSentence(latestSyn?.headline ?? "");
  const movedCount = summary?.moved ?? 0;

  const focusMatch: FocusNation | undefined = FOCUS_NATIONS.find((n) => n.iso === selectedIso);
  const otherOptions: NationOption[] = (nationsData?.nations ?? []).filter(
    (n) => !FOCUS_ISO_SET.has(n.iso),
  );
  const otherMatch = otherOptions.find((n) => n.iso === selectedIso);
  const selectedLabel = focusMatch?.label ?? otherMatch?.label ?? selectedIso;
  const selectedBucket = focusMatch ? byNationData?.nations?.[focusMatch.code] : undefined;

  const roleGroups: readonly { readonly label: string; readonly items: NationOption[] }[] = [
    { label: "自国", items: otherOptions.filter((n) => n.role === "home") },
    { label: "同盟・同志国", items: otherOptions.filter((n) => n.role === "allied") },
    {
      label: "その他",
      items: otherOptions.filter((n) => n.role !== "home" && n.role !== "allied"),
    },
  ].filter((g) => g.items.length > 0);

  return (
    <div className={`${pageContainer("wide")} space-y-6`}>
      {/* 上部 3 モード切替 */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border-default pb-3">
        <div
          className="inline-flex rounded-lg border border-border-default bg-surface-1 p-0.5"
          role="tablist"
          aria-label="表示モード"
        >
          {MODE_TABS.map((tab) => {
            const active = view === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => setView(tab.id)}
                className={`px-3.5 py-1.5 text-[13px] rounded-md transition-colors cursor-pointer ${
                  active
                    ? "bg-accent-soft text-accent-hover font-semibold"
                    : "text-fg-muted hover:text-fg"
                }`}
              >
                {tab.label}
              </button>
            );
          })}
        </div>
        {latestSyn && view === "overview" && (
          <span className="text-[12px] text-fg-subtle">
            {period === "daily" ? "日次" : "週次"}現況 {latestSyn.period_start.slice(0, 10)} 〜{" "}
            {latestSyn.period_end.slice(0, 10)} (記事 {latestSyn.article_count} 件)
          </span>
        )}
      </div>

      {/* モード 1: 概観 (読む) */}
      {view === "overview" && (
        <div className="space-y-7">
          {/* ① 総括 + 日次/週次トグル */}
          <section className="rounded-lg border border-border-default border-l-4 border-l-accent bg-surface-2 p-5 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2 text-[12px]">
              <div className="flex flex-wrap items-center gap-2">
                <span className="rounded border border-border-default bg-surface-1 px-2 py-0.5 text-fg-muted">
                  常設の問い <strong className="text-fg">{summary?.total ?? 0}</strong> 問
                </span>
                <span
                  className={`rounded border px-2 py-0.5 font-semibold ${
                    movedCount > 0
                      ? "border-warning/40 bg-warning-soft text-warning"
                      : "border-border-default bg-surface-1 text-fg-muted"
                  }`}
                >
                  直近 {summary?.window_hours ?? 24}h 変化 {movedCount} 問
                </span>
              </div>
              <div
                className="inline-flex rounded-md border border-border-default overflow-hidden text-[11.5px]"
                role="group"
                aria-label="現況の期間"
              >
                {(
                  [
                    { v: "daily", label: "日次" },
                    { v: "weekly", label: "週次" },
                  ] as const
                ).map((p, idx) => (
                  <button
                    key={p.v}
                    type="button"
                    aria-pressed={period === p.v}
                    onClick={() => setPeriod(p.v)}
                    className={`px-2.5 py-1 cursor-pointer ${
                      idx > 0 ? "border-l border-border-default" : ""
                    } ${
                      period === p.v
                        ? "bg-accent-soft text-accent-hover font-semibold"
                        : "bg-surface-1 text-fg-muted hover:text-fg"
                    }`}
                  >
                    {p.label}
                  </button>
                ))}
              </div>
            </div>
            {headParts.lead ? (
              <div className="space-y-1.5">
                <p className="m-0 text-[16px] leading-[1.65] font-bold text-fg">
                  {headParts.lead}
                </p>
                {headParts.rest && (
                  <p className="m-0 text-[13px] leading-[1.75] text-fg-muted">{headParts.rest}</p>
                )}
              </div>
            ) : (
              <p className="m-0 text-[16px] font-bold text-fg">
                常設の問い {summary?.total ?? 0} 問の最新状況
              </p>
            )}
          </section>

          {/* ② 姿勢ボード */}
          <PostureMatrixSection
            matrix={matrix}
            selected={focusMatch?.code ?? ""}
            movedIds={movedIds}
            onSelectNation={(code) => {
              const target = FOCUS_NATIONS.find((n) => n.code === code);
              if (target) setSelectedIso(target.iso);
            }}
            onOpenQuestion={(card, moved) => setDrawer({ kind: "question", card, moved })}
          />

          {/* ③ 今週見る兆候 */}
          <section>
            <SectionHeading title="今週見る兆候" note="全問横断の上位 5 件 (発火優先)" sticky />
            {topIndicators.length === 0 ? (
              <p className="m-0 text-[13px] text-fg-subtle">
                現在、表示できる監視指標はありません。
              </p>
            ) : (
              <ul className="m-0 p-0 list-none space-y-1.5">
                {topIndicators.map((it) => {
                  const isFired = it.kind === "fired";
                  return (
                    <li
                      key={`${it.situationId}-${it.kind}-${it.indicator}`}
                      className={`rounded-md border border-border-subtle border-l-4 px-3.5 py-2.5 text-[13px] flex flex-wrap items-center gap-2.5 ${
                        isFired
                          ? "border-l-warning bg-warning-soft"
                          : "border-l-border-emphasized bg-surface-1"
                      }`}
                    >
                      <span
                        className={`text-[11px] font-bold px-2 py-0.5 rounded shrink-0 ${
                          isFired
                            ? "bg-warning text-bg"
                            : "border border-border-emphasized text-fg-muted bg-surface-2"
                        }`}
                      >
                        {isFired ? "発火" : "次に見る"}
                      </span>
                      <span className="text-[12px] font-semibold text-fg-muted shrink-0">
                        {it.nationLabel}
                      </span>
                      <span className={isFired ? "text-fg font-semibold" : "text-fg-muted"}>
                        {it.indicator}
                      </span>
                    </li>
                  );
                })}
              </ul>
            )}
          </section>

          {/* ④ 国を選ぶ (重点 4 カ国 + 他国…) */}
          <section>
            <SectionHeading
              title="国別の状況"
              note="姿勢ボードの行・ボタン・他国セレクタで切替"
              sticky
            />
            <div className="flex flex-wrap items-center gap-2 mb-3" role="tablist" aria-label="対象国">
              {FOCUS_NATIONS.map((n) => (
                <button
                  key={n.code}
                  type="button"
                  role="tab"
                  aria-selected={selectedIso === n.iso}
                  onClick={() => setSelectedIso(n.iso)}
                  className={`px-3.5 py-1.5 text-[13px] rounded-md border transition-colors cursor-pointer ${
                    selectedIso === n.iso
                      ? "bg-accent-soft border-accent text-accent-hover font-semibold"
                      : "bg-surface-1 border-border-default text-fg-muted hover:text-fg hover:border-border-emphasized"
                  }`}
                >
                  {n.label}
                </button>
              ))}
              {otherOptions.length > 0 && (
                <select
                  aria-label="他国を選択"
                  value={otherMatch ? otherMatch.iso : ""}
                  onChange={(e) => {
                    if (e.target.value) setSelectedIso(e.target.value);
                  }}
                  className={`px-3 py-1.5 text-[13px] rounded-md border bg-surface-1 cursor-pointer ${
                    otherMatch
                      ? "border-accent text-accent-hover font-semibold"
                      : "border-border-default text-fg-muted hover:border-border-emphasized"
                  }`}
                >
                  <option value="">他国…</option>
                  {roleGroups.map((g) => (
                    <optgroup key={g.label} label={g.label}>
                      {g.items.map((n) => (
                        <option key={n.iso} value={n.iso}>
                          {n.label} ({n.total})
                        </option>
                      ))}
                    </optgroup>
                  ))}
                </select>
              )}
            </div>
            <NationDetailPanel
              iso={selectedIso}
              label={selectedLabel}
              questions={questions}
              movedIds={movedIds}
              spotlightItems={spotlightItems}
              bucket={selectedBucket}
              onOpenQuestion={(card, moved) => setDrawer({ kind: "question", card, moved })}
              onOpenSpotlight={(item, note) => setDrawer({ kind: "spotlight", item, note })}
              onOpenJudgment={(judgment) => setDrawer({ kind: "judgment", judgment })}
            />
          </section>

          {/* ⑤ 全体の動き (連鎖・波及、既定は要点 1 文のみ) */}
          <section className="space-y-3">
            <SectionHeading title="全体の動き" note="現況の連鎖・波及 (既定は要点 1 文)" sticky />
            {latestSyn ? (
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
                <CollapsibleAnalysis title="連鎖" text={latestSyn.chain_section || "特記なし。"} />
                <CollapsibleAnalysis
                  title="波及"
                  text={latestSyn.spillover_section || "特記なし。"}
                />
              </div>
            ) : (
              <p className="m-0 text-[13px] text-fg-subtle">
                {period === "daily" ? "日次" : "週次"}現況はまだ生成されていません。
              </p>
            )}
          </section>
        </div>
      )}

      {/* モード 2: 根拠・点検 (サブ切替で縦長化を回避) */}
      {view === "basis" && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="inline-flex rounded-md border border-border-default overflow-hidden text-[12.5px]">
              <button
                type="button"
                aria-pressed={basisSub === "basis"}
                onClick={() => setBasisSub("basis")}
                className={`px-3 py-1 cursor-pointer ${
                  basisSub === "basis"
                    ? "bg-accent-soft text-accent-hover font-semibold"
                    : "bg-surface-1 text-fg-muted hover:text-fg"
                }`}
              >
                根拠 (ACH・軸別証拠)
              </button>
              <button
                type="button"
                aria-pressed={basisSub === "review"}
                onClick={() => setBasisSub("review")}
                className={`px-3 py-1 border-l border-border-default cursor-pointer ${
                  basisSub === "review"
                    ? "bg-accent-soft text-accent-hover font-semibold"
                    : "bg-surface-1 text-fg-muted hover:text-fg"
                }`}
              >
                点検 (情勢台帳)
              </button>
            </div>
            {basisSub === "basis" && (
              <div className="inline-flex rounded-md border border-border-default overflow-hidden text-[11.5px]">
                {(
                  [
                    { v: "daily", label: "日次" },
                    { v: "weekly", label: "週次" },
                  ] as const
                ).map((p, idx) => (
                  <button
                    key={p.v}
                    type="button"
                    onClick={() => setPeriod(p.v)}
                    className={`px-2.5 py-1 cursor-pointer ${
                      idx > 0 ? "border-l border-border-default" : ""
                    } ${
                      period === p.v
                        ? "bg-accent-soft text-accent-hover font-semibold"
                        : "bg-surface-1 text-fg-muted hover:text-fg"
                    }`}
                  >
                    {p.label}
                  </button>
                ))}
              </div>
            )}
          </div>
          {basisSub === "basis" ? <BasisView periodTypeOverride={period} /> : <ReviewView />}
        </div>
      )}

      {/* モード 3: SIR 一覧 (行クリックで右ドロワー表示) */}
      {view === "sir" && (
        <PirListPage onSelectPir={(pirId) => setDrawer({ kind: "sir", pirId })} />
      )}

      <DetailDrawer content={drawer} onClose={() => setDrawer(null)} />
    </div>
  );
}
