import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ThreatsPage } from "./ThreatsPage";

function mockResponses() {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.startsWith("/api/v1/intel-graph/snapshot")) {
        return new Response(
          JSON.stringify({
            families: { china_apt: { label: "中国系 APT", count: 1 } },
            nations: ["cn"],
            actor_lookup: { volt_typhoon: "Volt Typhoon" },
            discovery: {
              new_actors: [],
              spiking_actors: [],
              waking_actors: [],
              unknown_bucket_count: 0,
            },
          }),
        );
      }
      if (url.startsWith("/api/v1/intel-graph/threats")) {
        return new Response(
          JSON.stringify({
            actors: [
              {
                actor_id: "volt_typhoon",
                canonical: "Volt Typhoon",
                family: "china_apt",
                nation: "cn",
                aliases: ["Bronze Silhouette"],
                total_articles: 4,
                is_new: false,
                is_spike: false,
                is_quiet_waking: false,
                japan_targeted_count: 1,
                matched_pir_ids: [],
              },
            ],
          }),
        );
      }
      if (url.startsWith("/api/v1/actors/observed-summary")) {
        return new Response(JSON.stringify({ summaries: {} }));
      }
      if (url.startsWith("/api/v1/actors/sync")) {
        return new Response(
          JSON.stringify({
            pending_count: 2,
            synced_actors: 10,
            total_actors: 12,
            proposals: [],
          }),
        );
      }
      if (url.startsWith("/api/v1/actors")) {
        return new Response(
          JSON.stringify({
            actors: [
              {
                id: "volt_typhoon",
                canonical: "Volt Typhoon",
                nation: "cn",
                family: "china_apt",
                aliases: ["Bronze Silhouette"],
                associated_malware: [],
                mitre_group: "G1017",
                summary: "重要インフラ狙い",
              },
            ],
            families: ["china_apt"],
          }),
        );
      }
      if (url.startsWith("/api/v1/config/runtime-flags")) {
        return new Response(JSON.stringify({ read_only: false, authenticated: true }));
      }
      return new Response("{}", { status: 404 });
    }),
  );
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/app/intel/threats");
});

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ThreatsPage />
    </QueryClientProvider>,
  );
}

describe("ThreatsPage (アクター統合ワークスペース)", () => {
  it("既定でトリアージを表示し、全件表へ切り替えて MITRE 未レビューリンクを出せる", async () => {
    mockResponses();
    renderPage();

    expect(await screen.findByText("Volt Typhoon")).toBeTruthy();
    expect(screen.getByText("トリアージ")).toBeTruthy();
    expect(screen.getByText("全件表")).toBeTruthy();

    fireEvent.click(screen.getByText("全件表"));
    expect(await screen.findByText("G1017")).toBeTruthy();
    const link = await screen.findByRole("link", { name: /MITRE 未レビュー 2 件/ });
    expect(link.getAttribute("href")).toBe("/app/config#actors");
  });
});
