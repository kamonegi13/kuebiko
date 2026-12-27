import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

vi.mock("../components/geo/LeafletThreatMap", () => ({
  LeafletThreatMap: () => <div data-testid="mock-map" />,
}));
vi.mock("../components/geo/TrendChart", () => ({
  TrendChart: () => <div data-testid="mock-trend" />,
}));

import { MapPage } from "./MapPage";

describe("MapPage (SF-32)", () => {
  let origFetch: typeof globalThis.fetch;

  beforeEach(() => {
    localStorage.clear();
    origFetch = globalThis.fetch;
    globalThis.fetch = vi.fn(async () =>
      new Response(
        JSON.stringify({
          window_days: 30,
          generated_at: "2026-12-27T00:00:00Z",
          nodes: [],
          actors: [],
          geo_events: [],
          unplaced_count: 0,
          excluded: { non_cyber: 0, accidental: 0, unplaced: 0 },
          totals: { placed_events: 0, countries: 0 },
          buckets: [],
          group_by: "country",
          series: [],
          points: [],
        }),
        { status: 200, headers: { "content-type": "application/json" } },
      ),
    ) as typeof globalThis.fetch;
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllEnvs();
    globalThis.fetch = origFetch;
  });

  test("static disables unexported facets", () => {
    vi.stubEnv("VITE_MIRROR", "1");
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MapPage />
      </QueryClientProvider>,
    );

    // 既定 (30日 / サイバー / 両方 / すべて / 中+) で、書き出されていない選択肢は押せない
    for (const label of ["全期間", "地政学", "その他", "報道", "台帳", "全件", "高のみ", "セクター別"]) {
      const btn = screen.getByRole("button", { name: label });
      expect((btn as HTMLButtonElement).disabled, `expected disabled: ${label}`).toBe(true);
      expect(btn.getAttribute("title")).toBe("公開版には含まれません");
    }

    // 地域フィルタも静的版では無効
    const regionSelect = document.querySelector(
      "select[title='公開版には含まれません']",
    ) as HTMLSelectElement | null;
    expect(regionSelect).not.toBeNull();
    expect(regionSelect?.disabled).toBe(true);

    // 30 日とランサム (30 日) は書き出し済みなので有効
    expect((screen.getByRole("button", { name: "30日" }) as HTMLButtonElement).disabled).toBe(false);
    expect((screen.getByRole("button", { name: "ランサム" }) as HTMLButtonElement).disabled).toBe(
      false,
    );
  });
});
