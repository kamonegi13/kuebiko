// SPA ルート解決の純関数 (SF-08)。window.location.replace の副作用は App.tsx 側に置く。

import { situationHref } from "./utils/intelNav";

export type IntelTab = "synthesis" | "pmesii" | "threats" | "operations";

export type Route =
  | { kind: "dashboard" }
  | { kind: "news" }
  | { kind: "intel"; tab: IntelTab }
  | { kind: "run-detail"; runId: number }
  | { kind: "history" }
  | { kind: "article"; articleId: string }
  | { kind: "notes" }
  | { kind: "daily-brief" }
  | { kind: "deep-dive" }
  | { kind: "vulnerabilities" }
  | { kind: "eventnews" }
  | { kind: "assistant" }
  | { kind: "subscriptions" }
  | { kind: "config" }
  | { kind: "flow" }
  | { kind: "map" }
  | { kind: "threat-situation" }
  | { kind: "jpci" }
  | { kind: "schedule" }
  | { kind: "pir-edit"; pirId: string | null }
  | { kind: "unknown" };

export type ResolvedRoute = Route & { redirectTo?: string };

const INTEL_TABS: IntelTab[] = ["threats", "operations"];

export function resolveRoute(pathname: string, search = "", hash = ""): ResolvedRoute {
  const p = pathname.replace(/\/$/, "");
  if (p === "/app" || p === "") return { kind: "dashboard" };
  if (p === "/app/dashboard") return { kind: "dashboard" };
  if (p === "/app/news") return { kind: "news" };

  if (p === "/app/intel") {
    return { kind: "threat-situation", redirectTo: "/app/threat-situation" };
  }
  if (p === "/app/intel/synthesis" || p === "/app/intel/forecast") {
    const hashParams = new URLSearchParams(hash.startsWith("#") ? hash.slice(1) : hash);
    const sit = hashParams.get("situation");
    return {
      kind: "threat-situation",
      redirectTo: sit ? situationHref(sit) : "/app/threat-situation?view=basis",
    };
  }
  if (p === "/app/intel/pmesii") {
    const src = new URLSearchParams(search);
    const nation = src.get("nation");
    return {
      kind: "threat-situation",
      redirectTo: nation
        ? `/app/threat-situation?nation=${encodeURIComponent(nation)}`
        : "/app/threat-situation",
    };
  }
  const intelMatch = p.match(/^\/app\/intel\/([a-z]+)$/);
  if (intelMatch && (INTEL_TABS as string[]).includes(intelMatch[1])) {
    return { kind: "intel", tab: intelMatch[1] as IntelTab };
  }
  if (p === "/app/runs") {
    return { kind: "schedule", redirectTo: "/app/schedule" };
  }
  const m = p.match(/^\/app\/run\/(\d+)$/);
  if (m) return { kind: "run-detail", runId: parseInt(m[1], 10) };
  if (p === "/app/history") return { kind: "history" };
  if (p === "/app/health") {
    return { kind: "dashboard", redirectTo: "/app/" };
  }
  if (p === "/app/pivot" || p === "/app/search") {
    const src = new URLSearchParams(search);
    const out = new URLSearchParams();
    const type = src.get("type");
    const value = src.get("value");
    const q = src.get("q");
    if (type && value) {
      out.set("pivot_type", type);
      out.set("pivot_value", value);
    } else if (q) {
      out.set("search", q);
    }
    const qs = out.toString();
    return { kind: "news", redirectTo: qs ? `/app/news?${qs}` : "/app/news" };
  }
  if (p === "/app/notes") return { kind: "notes" };
  if (p === "/app/actors") {
    const src = new URLSearchParams(search);
    const actor = src.get("actor");
    const target = actor
      ? `/app/intel/threats?actor=${encodeURIComponent(actor)}`
      : "/app/intel/threats?mode=table";
    return { kind: "intel", tab: "threats", redirectTo: target };
  }
  if (p === "/app/retrospect") {
    return { kind: "daily-brief", redirectTo: "/app/daily-brief#weekly" };
  }
  if (p === "/app/daily-brief") return { kind: "daily-brief" };
  if (p === "/app/deep-dive") return { kind: "deep-dive" };
  if (p === "/app/vulnerabilities") return { kind: "vulnerabilities" };
  if (p === "/app/eventnews") return { kind: "eventnews" };
  if (p === "/app/assistant") return { kind: "assistant" };
  const articleMatch = p.match(/^\/app\/article\/(.+)$/);
  if (articleMatch) return { kind: "article", articleId: decodeURIComponent(articleMatch[1]) };
  if (p === "/app/subscriptions") return { kind: "subscriptions" };
  if (p === "/app/prompts") {
    return { kind: "config", redirectTo: "/app/config#prompts" };
  }
  if (p === "/app/config") return { kind: "config" };
  if (p === "/app/config-history") {
    return { kind: "config", redirectTo: "/app/config#history" };
  }
  if (p === "/app/match-lists" || p === "/app/routing" || p === "/app/channels") {
    return { kind: "flow", redirectTo: "/app/flow" };
  }
  if (p === "/app/flow") return { kind: "flow" };
  if (p === "/app/map") return { kind: "map" };
  if (p === "/app/jpci/operators") {
    return { kind: "config", redirectTo: "/app/config#operators" };
  }
  if (p === "/app/questions") {
    return { kind: "threat-situation", redirectTo: "/app/threat-situation" };
  }
  if (p === "/app/threat-situation") return { kind: "threat-situation" };
  if (p === "/app/jpci") return { kind: "jpci" };
  if (p === "/app/schedule") return { kind: "schedule" };
  if (p === "/app/pir") {
    return { kind: "threat-situation", redirectTo: "/app/threat-situation?view=sir" };
  }
  if (p === "/app/config/sir/edit") return { kind: "pir-edit", pirId: null };
  const editMatch = p.match(/^\/app\/config\/sir\/edit\/(.+)$/);
  if (editMatch) return { kind: "pir-edit", pirId: decodeURIComponent(editMatch[1]) };
  const legacyEdit = p.match(/^\/app\/pir\/edit(?:\/(.+))?$/);
  if (legacyEdit) {
    const suffix = legacyEdit[1] ? `/${legacyEdit[1]}` : "";
    return { kind: "config", redirectTo: `/app/config/sir/edit${suffix}` };
  }
  const detailMatch = p.match(/^\/app\/pir\/(.+)$/);
  if (detailMatch) {
    const id = decodeURIComponent(detailMatch[1]);
    return {
      kind: "threat-situation",
      redirectTo: `/app/threat-situation?view=sir&pir=${encodeURIComponent(id)}`,
    };
  }
  return { kind: "unknown" };
}
