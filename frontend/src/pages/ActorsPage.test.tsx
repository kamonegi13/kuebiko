import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ActorsPage } from "./ActorsPage";

describe("ActorsPage (SF-14, SF-15)", () => {
  afterEach(() => {
    cleanup();
    vi.unstubAllEnvs();
    vi.restoreAllMocks();
  });

  it("static hides ops links and does not request actor sync", async () => {
    vi.stubEnv("VITE_MIRROR", "1");
    const requestedUrls: string[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      requestedUrls.push(url);
      if (url.includes("/api/v1/actors/observed-summary")) {
        return new Response(JSON.stringify({ summaries: {} }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url.includes("/api/v1/actors")) {
        return new Response(
          JSON.stringify({
            actors: [
              {
                id: "apt29",
                canonical: "APT29",
                aliases: ["Cozy Bear"],
                nation: "ru",
                family: "ru_svr",
                kind: "group",
                ambiguous: false,
                mitre_group: "G0016",
                summary: "Russian threat actor",
              },
            ],
            families: ["ru_svr"],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response(JSON.stringify({}), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <ActorsPage />
      </QueryClientProvider>,
    );

    await waitFor(() => {
      expect(screen.getByText("APT29")).toBeTruthy();
    });
    expect(requestedUrls.some((u) => u.includes("/actors/sync"))).toBe(false);
    expect(screen.queryByText(/MITRE 未レビュー/)).toBeNull();
    expect(screen.queryByText(/設定で確認/)).toBeNull();
  });
});
