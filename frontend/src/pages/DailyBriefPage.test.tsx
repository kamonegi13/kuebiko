import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { DailyBriefPage } from "./DailyBriefPage";

describe("DailyBriefPage (SF-06)", () => {
  afterEach(() => {
    cleanup();
    vi.unstubAllEnvs();
    vi.restoreAllMocks();
    window.history.replaceState(null, "", "/app/daily-brief");
  });

  it("static hides weekly", async () => {
    vi.stubEnv("VITE_MIRROR", "1");
    window.history.replaceState(null, "", "/app/daily-brief#weekly");
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/api/v1/intel-graph/daily-briefs")) {
        return new Response(JSON.stringify({ briefs: [] }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      return new Response(JSON.stringify({}), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <DailyBriefPage />
      </QueryClientProvider>,
    );

    expect(screen.queryByRole("button", { name: "週次振り返り" })).toBeNull();
    expect(screen.queryByRole("button", { name: "日次 (朝刊 / 夕刊)" })).toBeNull();
  });
});
