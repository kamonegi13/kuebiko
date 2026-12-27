import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "./api/client";
import { useFilters } from "./state/filters";
import { AppShell } from "./components/AppShell";
import { Shell } from "./components/Shell";
import { QueryError } from "./components/QueryState";
import { basisHref, goToIntel, nationHref } from "./utils/intelNav";
import { resolveRoute, type IntelTab, type Route } from "./routes";
import { DashboardPage } from "./pages/DashboardPage";
import { NewsPage } from "./pages/NewsPage";
import { RunDetailPage } from "./pages/RunDetailPage";
import { HistoryPage } from "./pages/HistoryPage";
import { ArticleDetailPage } from "./pages/ArticleDetailPage";
import { EventNewsPage } from "./pages/EventNewsPage";
import { NotesPage } from "./pages/NotesPage";
import { DailyBriefPage } from "./pages/DailyBriefPage";
import { DeepDivePage } from "./pages/DeepDivePage";
import { VulnerabilitiesPage } from "./pages/VulnerabilitiesPage";
import { AssistantPage } from "./pages/AssistantPage";
import { SubscriptionsPage } from "./pages/SubscriptionsPage";
import { ConfigPage } from "./pages/ConfigPage";
import { JobsConsolePage } from "./pages/JobsConsolePage";
import { PirEditPage } from "./pages/PirEditPage";
import { FlowPage } from "./pages/FlowPage";
import { MapPage } from "./pages/MapPage";
import { JpCiBoardPage } from "./pages/JpCiBoardPage";
import { ThreatSituationPage } from "./pages/ThreatSituationPage";
import { ThreatsPage } from "./pages/ThreatsPage";
import { useWebSocket } from "./hooks/useWebSocket";
import { useRuntimeFlags, shouldHideFullOnly } from "./hooks/useRuntimeFlags";
import { isOutsideMirror } from "./components/nav";
import { OutsideMirror } from "./components/OutsideMirror";
import { isFullOnlyPath } from "./components/nav";
import { ArticlePeekHost } from "./components/ArticlePeek";
import { OpsLoginLanding } from "./components/OpsLoginLanding";

function parseRoute(): Route {
  const resolved = resolveRoute(
    window.location.pathname,
    window.location.search,
    window.location.hash,
  );
  if (resolved.redirectTo) {
    window.location.replace(resolved.redirectTo);
  }
  return resolved;
}

export default function App() {
  const [route, setRoute] = useState(parseRoute);
  const flags = useRuntimeFlags();

  useEffect(() => {
    const handler = () => setRoute(parseRoute());
    window.addEventListener("popstate", handler);
    return () => window.removeEventListener("popstate", handler);
  }, []);

  const pathname = typeof window !== "undefined" ? window.location.pathname : "/app";

  // 公開 instance (運用画面の公開側) の未認証アクセスは、ログインの入口と公開版への案内だけを
  // 出す (2026-10-08)。以前 (2026-08-25〜) はここで公開ニュースサイトを出していたが、公開ニュースは
  // 公開ドメイン (標準 / 拡張) へ移った。運用画面には標準 / 拡張の区別が無い (利用者指摘)。
  // 認証 (Cloudflare Access) すれば従来どおり全機能。判定は shouldHideFullOnly と同じ述語。
  if (shouldHideFullOnly(flags)) return <OpsLoginLanding flags={flags} />;

  // 写し (Cloudflare Pages) では、書き出した画面しか描かない。
  // 着地先のダッシュボードは写していないため、そのままだと読み込み中で固まる。
  // 既定の着地 (/ と /app) の付け替えは main.tsx が mount 前に済ませている。
  // ここに残るのは「写しに無い画面を直に開いた」場合だけ。
  if (import.meta.env.VITE_MIRROR === "1" && isOutsideMirror(pathname)) {
    return (
      <AppShell pathname={pathname}>
        <OutsideMirror />
      </AppShell>
    );
  }

  // readonly instance かつ未認証では fullOnly ページを直 URL でも描画しない
  // (nav.ts fullOnly が SSoT)。API はサーバ側 PUBLIC_GET_ALLOWLIST (default-deny) が 403 で遮断する
  // ため、ここは UI の整合 (壊れた画面を見せない) が目的。認証済み (Tier1) は閲覧可。
  const effectiveRoute: Route =
    shouldHideFullOnly(flags) && isFullOnlyPath(pathname) ? { kind: "unknown" } : route;

  return (
    <>
    {/* 記事サイドピーク: /app/article/ リンクのクリックを捕捉して遷移なしでプレビュー */}
    <ArticlePeekHost />
    <AppShell pathname={pathname}>
      {effectiveRoute.kind === "dashboard" && <DashboardPage />}
      {effectiveRoute.kind === "news" && <NewsPage />}
      {effectiveRoute.kind === "intel" && <IntelGraphRoute tab={effectiveRoute.tab} />}
      {effectiveRoute.kind === "run-detail" && <RunDetailPage runId={effectiveRoute.runId} />}
      {effectiveRoute.kind === "history" && <HistoryPage />}
      {effectiveRoute.kind === "article" && <ArticleDetailPage articleId={effectiveRoute.articleId} />}
      {effectiveRoute.kind === "eventnews" && <EventNewsPage />}
      {effectiveRoute.kind === "notes" && <NotesPage />}
      {effectiveRoute.kind === "daily-brief" && <DailyBriefPage />}
      {effectiveRoute.kind === "deep-dive" && <DeepDivePage />}
      {effectiveRoute.kind === "vulnerabilities" && <VulnerabilitiesPage />}
      {effectiveRoute.kind === "assistant" && <AssistantPage />}
      {effectiveRoute.kind === "subscriptions" && <SubscriptionsPage />}
      {effectiveRoute.kind === "config" && <ConfigPage />}
      {effectiveRoute.kind === "flow" && <FlowPage />}
      {effectiveRoute.kind === "map" && <MapPage />}
      {effectiveRoute.kind === "threat-situation" && <ThreatSituationPage />}
      {effectiveRoute.kind === "jpci" && <JpCiBoardPage />}
      {effectiveRoute.kind === "schedule" && <JobsConsolePage />}
      {effectiveRoute.kind === "pir-edit" && <PirEditPage pirId={effectiveRoute.pirId} />}
      {effectiveRoute.kind === "unknown" && (
        <div className="max-w-[800px] mx-auto p-10 text-center">
          <h2 className="text-fg text-xl mb-4">404 — Not Found</h2>
          <a href="/app/" className="text-accent hover:underline">→ ダッシュボードに戻る</a>
        </div>
      )}
    </AppShell>
    </>
  );
}

function IntelGraphRoute({ tab }: { tab: IntelTab }) {
  const f = useFilters();
  const qc = useQueryClient();

  useEffect(() => {
    f.setTab(tab);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tab]);

  const snapshotQ = useQuery({
    queryKey: ["snapshot", f.time, f.nation, f.family, f.japan_only, f.high_only, f.search],
    queryFn: () => api.snapshot({
      time: f.time, nation: f.nation, family: f.family,
      japan_only: f.japan_only, high_only: f.high_only, search: f.search,
    }),
    enabled: tab !== "threats",
  });
  const snapshot = snapshotQ.data;

  useWebSocket((ev) => {
    if (ev.type === "article_posted") {
      qc.invalidateQueries({ queryKey: ["snapshot"] });
      qc.invalidateQueries({ queryKey: ["threats"] });
    }
    if (ev.type === "synthesis_ready") {
      qc.invalidateQueries({ queryKey: ["synthesis"] });
      qc.invalidateQueries({ queryKey: ["pmesii"] });
    }
    if (ev.type === "actor_new" || ev.type === "spike_alert") {
      qc.invalidateQueries({ queryKey: ["snapshot"] });
      qc.invalidateQueries({ queryKey: ["threats"] });
    }
  });

  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      if (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT") return;
      if (e.key === "g") {
        (window as unknown as { _ig_gPressed: boolean })._ig_gPressed = true;
        setTimeout(() => { (window as unknown as { _ig_gPressed: boolean })._ig_gPressed = false; }, 800);
        return;
      }
      const g = (window as unknown as { _ig_gPressed?: boolean })._ig_gPressed;
      if (g) {
        // g+letter: ビュー遷移 (左 nav と同じ pathname 遷移に一本化)
        if (e.key === "s") { e.preventDefault(); window.location.href = basisHref(); }
        if (e.key === "p") { e.preventDefault(); window.location.href = nationHref(); }
        if (e.key === "t") { e.preventDefault(); goToIntel("threats"); }
        if (e.key === "o") { e.preventDefault(); goToIntel("operations"); }
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, []);

  if (tab === "threats") return <ThreatsPage />;
  if (snapshotQ.error && !snapshot) {
    return (
      <div className="p-4">
        <QueryError what="画面全体" error={snapshotQ.error} onRetry={() => void snapshotQ.refetch()} />
      </div>
    );
  }
  return <Shell snapshot={snapshot} tab={tab} />;
}
