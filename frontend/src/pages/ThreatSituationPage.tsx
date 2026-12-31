// 「脅威状況」1 画面相関ワークスペース。
// デザインは他ページ (Shell の ControlBar + Seg / SectionHeading / bg-surface-1 border-border-subtle)
// と完全統一し、相関に必要な一次情報 (姿勢・横断脅威・テンポ・4面・指標・連鎖/波及) は最初から表示する。
import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import { fetchCyberMap } from "../api/geo";
import { questionsApi } from "../api/jpci";
import { SPOTLIGHT_DEFAULT_PERIOD, spotlightApi } from "../api/spotlight";
import type { NationOption } from "../api/types";
import type { PeriodType } from "../state/filters";
import { pageContainer } from "../components/Page";
import { SectionHeading } from "../components/SectionHeading";
import { ControlBar, Seg } from "../components/Shell";
import { SynthesisProse } from "../components/SynthesisProse";
import { useCapability } from "../hooks/useCapability";
import { QueryError } from "../components/QueryState";
import { BasisView, ReviewView } from "../components/tabs/SynthesisTab";
import { PirListPage } from "./PirListPage";
import { DetailDrawer, type DrawerContent } from "./threatSituation/DetailDrawer";
import { NationDetailPanel } from "./threatSituation/NationDetailPanel";
import { NationPicker } from "./threatSituation/NationPicker";
import { OverallSummaryCard } from "./threatSituation/OverallSummaryCard";
import { PostureMatrixSection, type JpRansomActor } from "./threatSituation/PostureMatrixSection";
import { TheatreCorrelationPanel } from "./threatSituation/TheatreCorrelationPanel";
import {
  FOCUS_NATIONS,
  buildPostureMatrix,
  extractCrossCuttingThreats,
  pickTopIndicators,
  type FocusNation,
} from "./threatSituation/model";

type ViewMode = "overview" | "basis" | "sir";
type BasisSubMode = "basis" | "review";
type ActivePeriod = Extract<PeriodType, "daily" | "weekly">;

const FOCUS_ISO_SET = new Set<string>(FOCUS_NATIONS.map((n) => n.iso));

const MODE_ITEMS: { v: ViewMode; label: string }[] = [
  { v: "overview", label: "概観" },
  { v: "basis", label: "根拠・点検" },
  { v: "sir", label: "SIR 一覧" },
];

const PERIOD_ITEMS: { v: ActivePeriod; label: string }[] = [
  { v: "daily", label: "日次" },
  { v: "weekly", label: "週次" },
];

const BASIS_ITEMS: { v: BasisSubMode; label: string }[] = [
  { v: "basis", label: "根拠 (ACH・軸別証拠)" },
  { v: "review", label: "点検 (情勢台帳)" },
];

function parseInitialParams(): {
  view: ViewMode;
  sub: BasisSubMode;
  period: ActivePeriod;
  nationIso: string;
  pirId: string | null;
} {
  if (typeof window === "undefined") {
    return { view: "overview", sub: "basis", period: "daily", nationIso: "CN", pirId: null };
  }
  const sp = new URLSearchParams(window.location.search);
  const hashParams = new URLSearchParams(
    window.location.hash.startsWith("#") ? window.location.hash.slice(1) : "",
  );
  const hasSituationHash = Boolean(hashParams.get("situation"));
  const rawView = sp.get("view");
  const view: ViewMode = hasSituationHash
    ? "basis"
    : rawView === "basis" || rawView === "sir" || rawView === "overview"
      ? rawView
      : "overview";
  const sub: BasisSubMode = hasSituationHash || sp.get("sub") === "review" ? "review" : "basis";
  const rawPeriod = sp.get("period");
  const period: ActivePeriod = rawPeriod === "weekly" ? "weekly" : "daily";
  const rawNation = (sp.get("nation") || "CN").trim().toUpperCase();
  return { view, sub, period, nationIso: rawNation || "CN", pirId: sp.get("pir") || null };
}

export function ThreatSituationPage() {
  const cap = useCapability();
  const isStatic = cap.mode === "static";
  const initial = parseInitialParams();
  const [view, setView] = useState<ViewMode>(initial.view);
  const [basisSub, setBasisSub] = useState<BasisSubMode>(isStatic ? "basis" : initial.sub);
  const effectiveBasisSub: BasisSubMode = isStatic ? "basis" : basisSub;
  const visibleBasisItems = isStatic ? BASIS_ITEMS.filter((b) => b.v !== "review") : BASIS_ITEMS;
  const visibleModeItems = isStatic
    ? MODE_ITEMS.map((m) => (m.v === "basis" ? { ...m, label: "根拠" } : m))
    : MODE_ITEMS;
  const [period, setPeriod] = useState<ActivePeriod>(initial.period);
  const [selectedIso, setSelectedIso] = useState<string>(initial.nationIso);
  const [drawer, setDrawer] = useState<DrawerContent | null>(() =>
    initial.pirId ? { kind: "sir", pirId: initial.pirId } : null,
  );

  useEffect(() => {
    if (typeof window === "undefined") return;
    const sp = new URLSearchParams(window.location.search);
    if (view === "overview") sp.delete("view");
    else sp.set("view", view);
    if (view === "basis" && effectiveBasisSub === "review") sp.set("sub", "review");
    else sp.delete("sub");
    if (period === "daily") sp.delete("period");
    else sp.set("period", period);
    if (selectedIso === "CN") sp.delete("nation");
    else sp.set("nation", selectedIso);
    if (drawer?.kind === "sir") sp.set("pir", drawer.pirId);
    else sp.delete("pir");
    const qs = sp.toString();
    const hash = window.location.hash;
    const nextUrl = `${qs ? `${window.location.pathname}?${qs}` : window.location.pathname}${hash}`;
    if (`${window.location.pathname}${window.location.search}${hash}` !== nextUrl) {
      window.history.replaceState(null, "", nextUrl);
    }
  }, [view, effectiveBasisSub, period, selectedIso, drawer]);

  const questionsQ = useQuery({
    queryKey: ["questions"],
    queryFn: questionsApi.list,
    refetchInterval: 120_000,
  });
  const { data: qData, isLoading: qLoading, error: qError } = questionsQ;
  const spotQ = useQuery({
    queryKey: ["spotlight", SPOTLIGHT_DEFAULT_PERIOD],
    queryFn: () => spotlightApi.list(SPOTLIGHT_DEFAULT_PERIOD),
  });
  const { data: spotData } = spotQ;
  const byNationQ = useQuery({
    queryKey: ["synthesis-by-nation", period],
    queryFn: () => api.synthesisByNation(period),
  });
  const { data: byNationData } = byNationQ;
  const nationsQ = useQuery({
    queryKey: ["situation-nations", "30"],
    queryFn: () => api.situationNations("30"),
  });
  const { data: nationsData } = nationsQ;
  const mapQ = useQuery({
    queryKey: ["cyber-map", 30, "all", "all", "all", "all", "report"],
    queryFn: () => fetchCyberMap(30, "all", "all", "all", "all", "report"),
  });
  const { data: mapData } = mapQ;

  const jpRansomActors: JpRansomActor[] = (mapData?.actors ?? [])
    .map((a) => {
      const jp = a.victims.find((v) => v.iso === "JP");
      return jp && jp.count > 0
        ? { actorId: a.actor_id, label: a.label, count: jp.count }
        : null;
    })
    .filter((x): x is JpRansomActor => x !== null)
    .sort((a, b) => b.count - a.count)
    .slice(0, 3);

  const questions = qData?.questions ?? [];
  const summary = qData?.summary;
  const movedIds = new Set(summary?.moved_ids ?? []);
  const movedQuestions = questions.filter((q) => movedIds.has(q.situation_id));
  const matrix = buildPostureMatrix(questions);
  const crossThreats = extractCrossCuttingThreats(questions);
  const topIndicators = pickTopIndicators(questions, movedIds, 5);
  const spotlightItems = spotData?.items ?? [];
  const latestSyn = byNationData?.has_data ? byNationData.latest : undefined;
  const movedCount = summary?.moved ?? 0;

  const focusMatch: FocusNation | undefined = FOCUS_NATIONS.find((n) => n.iso === selectedIso);
  const otherOptions: NationOption[] = (nationsData?.nations ?? []).filter(
    (n) => !FOCUS_ISO_SET.has(n.iso),
  );
  const otherMatch = otherOptions.find((n) => n.iso === selectedIso);
  const selectedLabel = focusMatch?.label ?? otherMatch?.label ?? selectedIso;
  const selectedBucket = focusMatch ? byNationData?.nations?.[focusMatch.code] : undefined;

  return (
    <div className="flex flex-col" data-has-control-bar="">
      {/* Shell.tsx と同一の全幅フラット ControlBar + Seg */}
      <ControlBar>
        <Seg items={visibleModeItems} value={view} onChange={setView} />
        {view !== "sir" && <Seg items={PERIOD_ITEMS} value={period} onChange={setPeriod} />}
        {view === "basis" && visibleBasisItems.length > 1 && (
          <Seg items={visibleBasisItems} value={effectiveBasisSub} onChange={setBasisSub} />
        )}
        {view === "overview" && period === "weekly" && (
          <a
            href="/app/deep-dive"
            className="text-[12px] px-2.5 py-1 rounded border border-border-default text-fg-muted hover:text-fg hover:border-accent transition-colors whitespace-nowrap"
          >
            週次深掘りへ →
          </a>
        )}
        {latestSyn && view === "overview" && (
          <span className="hidden sm:inline ml-auto text-[12px] text-fg-subtle tnum">
            {period === "daily" ? "日次" : "週次"}現況 {latestSyn.period_start.slice(0, 10)} 〜{" "}
            {latestSyn.period_end.slice(0, 10)} (記事 {latestSyn.article_count} 件)
          </span>
        )}
      </ControlBar>

      <div className={`${pageContainer("wide")} space-y-6`}>
        {latestSyn && view === "overview" && (
          <div className="sm:hidden -mb-3 text-[11.5px] text-fg-subtle tnum">
            {period === "daily" ? "日次" : "週次"}現況 {latestSyn.period_start.slice(0, 10)} 〜{" "}
            {latestSyn.period_end.slice(0, 10)} (記事 {latestSyn.article_count} 件)
          </div>
        )}
        {view === "overview" && qLoading && (
          <div className="text-fg-muted text-sm py-12 text-center">読み込み中…</div>
        )}
        {view === "overview" && qError && (
          <QueryError what="問いの一覧" error={qError} onRetry={() => void questionsQ.refetch()} />
        )}
        {view === "overview" && spotQ.error && !spotData && (
          <QueryError what="Spotlight" error={spotQ.error} onRetry={() => void spotQ.refetch()} />
        )}
        {view === "overview" && byNationQ.error && !byNationData && (
          <QueryError what="国別の総括" error={byNationQ.error} onRetry={() => void byNationQ.refetch()} />
        )}
        {view === "overview" && nationsQ.error && !nationsData && (
          <QueryError what="国の一覧" error={nationsQ.error} onRetry={() => void nationsQ.refetch()} />
        )}
        {view === "overview" && mapQ.error && !mapData && (
          <QueryError what="脅威マップ" error={mapQ.error} onRetry={() => void mapQ.refetch()} />
        )}

        {view === "overview" && !qLoading && !qError && (
          <div className="space-y-6">
            {/* ① 現況評価 (構造化カード / 過去レコードは SynthesisProse) */}
            <section>
              <SectionHeading title="現況評価" sticky />
              <OverallSummaryCard
                totalQuestions={summary?.total ?? 0}
                windowHours={summary?.window_hours ?? 24}
                movedCount={movedCount}
                movedQuestions={movedQuestions}
                headline={latestSyn?.headline}
                overall={latestSyn?.overall}
                onOpenQuestion={(card, moved) => setDrawer({ kind: "question", card, moved })}
              />
            </section>

            {/* ② 国別姿勢ボード (4 カ国のみ) + ③ 日本に対する脅威タイプ別 (横断 3 カード) */}
            <PostureMatrixSection
              matrix={matrix}
              crossThreats={crossThreats}
              jpRansomActors={jpRansomActors}
              selected={focusMatch?.code ?? ""}
              movedIds={movedIds}
              onSelectNation={(code) => {
                const target = FOCUS_NATIONS.find((n) => n.code === code);
                if (target) setSelectedIso(target.iso);
              }}
              onOpenQuestion={(card, moved) => setDrawer({ kind: "question", card, moved })}
            />

            {/* ④ 今週見る兆候 */}
            <section>
              <SectionHeading title="今週見る兆候" sticky />
              {topIndicators.length === 0 ? (
                <p className="m-0 text-[13px] text-fg-subtle">
                  現在、表示できる監視指標はありません。
                </p>
              ) : (
                <ul className="m-0 p-0 list-none bg-surface-1 border border-border-subtle rounded-lg divide-y divide-border-subtle">
                  {topIndicators.map((it) => {
                    const isFired = it.kind === "fired";
                    return (
                      <li
                        key={`${it.situationId}-${it.kind}-${it.indicator}`}
                        className="px-3.5 py-2 text-[13px] flex flex-wrap items-center gap-2"
                      >
                        <span
                          className={`text-[11px] font-semibold px-1.5 py-px rounded shrink-0 ${
                            isFired
                              ? "bg-warning-soft text-warning"
                              : "border border-border-subtle text-fg-subtle"
                          }`}
                        >
                          {isFired ? "発火" : "監視"}
                        </span>
                        <span className="text-[12px] font-semibold text-fg-muted shrink-0">
                          {it.nationLabel}
                        </span>
                        <span className={isFired ? "text-fg font-medium" : "text-fg-muted"}>
                          {it.indicator}
                        </span>
                      </li>
                    );
                  })}
                </ul>
              )}
            </section>

            {/* ⑤ 国別相関コックピット (重点 4 カ国 + 他国… / テンポ・4面常時展開) */}
            <section>
              <SectionHeading
                title={`国別の相関 (${selectedLabel})`}
                sticky
              />
              <div className="flex flex-wrap items-center gap-1.5 mb-3" role="tablist" aria-label="対象国">
                {FOCUS_NATIONS.map((n) => {
                  const active = selectedIso === n.iso;
                  return (
                    <button
                      key={n.code}
                      type="button"
                      role="tab"
                      aria-selected={active}
                      onClick={() => setSelectedIso(n.iso)}
                      className={`px-3 py-1 text-[13px] rounded border transition-colors cursor-pointer ${
                        active
                          ? "border-accent bg-accent/10 text-fg font-semibold"
                          : "border-border-subtle bg-surface-1 text-fg-muted hover:text-fg"
                      }`}
                    >
                      {n.label}
                    </button>
                  );
                })}
                {otherOptions.length > 0 && (
                  <NationPicker
                    options={otherOptions}
                    selectedIso={selectedIso}
                    activeOther={otherMatch}
                    onSelect={setSelectedIso}
                  />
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

            {/* ⑥ 全体の動き (連鎖・波及をそのまま表示) */}
            <section className="space-y-3">
              <SectionHeading title="全体の動き (連鎖・波及)" sticky />
              {latestSyn ? (
                <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
                  <div className="bg-surface-1 border border-border-subtle rounded-lg p-4 space-y-2">
                    <h4 className="m-0 text-[13px] font-semibold text-fg-muted">連鎖</h4>
                    <SynthesisProse text={latestSyn.chain_section || "特記なし。"} collapsedHeight={0} />
                  </div>
                  <div className="bg-surface-1 border border-border-subtle rounded-lg p-4 space-y-2">
                    <h4 className="m-0 text-[13px] font-semibold text-fg-muted">波及</h4>
                    <SynthesisProse text={latestSyn.spillover_section || "特記なし。"} collapsedHeight={0} />
                  </div>
                </div>
              ) : (
                <p className="m-0 text-[13px] text-fg-subtle">
                  {period === "daily" ? "日次" : "週次"}現況はまだ生成されていません。
                </p>
              )}
            </section>

            {/* ⑦ 戦域別 ±14 日並列相関 (海外軍事・地政学動向 × CTI) */}
            {!isStatic && (
              <section className="space-y-3">
                <SectionHeading title="戦域別 ±14 日並列相関 (軍事・地政学 × CTI)" sticky />
                <TheatreCorrelationPanel />
              </section>
            )}
          </div>
        )}

        {view === "basis" && (
          effectiveBasisSub === "basis" ? <BasisView periodTypeOverride={period} /> : <ReviewView />
        )}

        {view === "sir" && (
          <PirListPage onSelectPir={(pirId) => setDrawer({ kind: "sir", pirId })} />
        )}
      </div>

      <DetailDrawer content={drawer} onClose={() => setDrawer(null)} />
    </div>
  );
}
