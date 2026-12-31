import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { TheatreCorrelationPanel } from "./TheatreCorrelationPanel";

vi.mock("../../hooks/useCapability", () => ({
  useCapability: () => ({ mode: "full", canWrite: true }),
}));

const MOCK_PAYLOAD = {
  generated_at: "2026-12-31T12:00:00+00:00",
  window_days: 14,
  baseline_days: 90,
  coverage_days: 84,
  time_anchor: "EVENT_TS_EXPR",
  buckets: Array.from({ length: 14 }, (_, i) => `2026-12-${String(18 + i).padStart(2, "0")}`),
  theatres: [
    {
      id: "east_asia",
      label: "東アジア・台湾海峡",
      isos: ["CN", "JP", "KP", "KR", "PH", "TW"],
      military_geo_count: 6,
      military_geo_weekly_rate: 3.0,
      military_geo_weekly_baseline: 2.1,
      military_geo_daily: [0, 1, 0, 2, 0, 0, 1, 0, 1, 0, 0, 0, 1, 0],
      cyber_count: 14,
      cyber_weekly_rate: 7.0,
      cyber_weekly_baseline: 5.5,
      cyber_daily: [1, 2, 1, 0, 1, 2, 1, 0, 1, 2, 1, 0, 1, 1],
    },
  ],
  disclaimer:
    "※ 並列表記は時間的近接の可視化であり、軍事・地政学動向とサイバー事案の因果関係を断定するものではありません。",
};

describe("TheatreCorrelationPanel", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("renders theatre counts, 90d baseline, coverage days, and non-causality disclaimer", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue({
      ok: true,
      json: async () => MOCK_PAYLOAD,
    } as Response);

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <TheatreCorrelationPanel />
      </QueryClientProvider>,
    );

    expect(await screen.findByTestId("theatre-correlation-panel")).toBeTruthy();
    expect(screen.getByText("東アジア・台湾海峡")).toBeTruthy();
    expect(screen.getByText(/実カバー日数: 84\/90 日/)).toBeTruthy();
    expect(screen.getByText(/因果関係を断定するものではありません/)).toBeTruthy();
  });
});
