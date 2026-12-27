import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { PirDetailPage } from "./PirDetailPage";

const mockGetSpotlight = vi.fn();

vi.mock("../hooks/useCapability", () => ({
  useCapability: () => ({
    mode: "full",
    isStatic: false,
    canWrite: true,
    canRemoteAction: true,
    isAuthenticated: true,
  }),
}));

vi.mock("../api/pir", () => ({
  pirApi: {
    get: vi.fn().mockResolvedValue({
      id: "pir_apt_leak",
      title: "APT リーク監視",
      description: "説明",
      enabled: true,
      approved_by_user: true,
      target_importance: "high",
      strong_signals: {
        keywords: [],
        actors: [],
        sectors: [],
        countries: [],
        actor_nations: [],
        feed_titles: [],
      },
      spotlight: { enabled: true, title: "APT Leak", window: "7d" },
      metadata: {},
    }),
    kpi: vi.fn().mockResolvedValue({
      pir_id: "pir_apt_leak",
      match_count_7d: 2,
      match_count_30d: 10,
      last_match_at: null,
      top_feeds: [],
      top_actors: [],
      channel_distribution: {},
      samples: [],
    }),
  },
}));

vi.mock("../api/spotlight", () => ({
  SPOTLIGHT_DEFAULT_PERIOD: "rolling7",
  spotlightApi: {
    get: (...args: unknown[]) => mockGetSpotlight(...args),
    regenerate: vi.fn(),
  },
}));

afterEach(() => {
  cleanup();
  mockGetSpotlight.mockReset();
});

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <PirDetailPage pirId="pir_apt_leak" />
    </QueryClientProvider>,
  );
}

describe("PirDetailPage stale Spotlight banner (AN-12)", () => {
  it("is_stale=true のとき材料不足の理由と該当件数を表示する", async () => {
    mockGetSpotlight.mockResolvedValue({
      pir_id: "pir_apt_leak",
      pir_title: "APT リーク監視",
      period_type: "rolling7",
      period_start: "2026-12-01T00:00:00Z",
      period_end: "2026-12-08T00:00:00Z",
      headline: "古い見出し",
      outlook: "古い見通し",
      key_events: [],
      article_count: 5,
      llm_model: "n21b",
      generated_at: "2026-12-08T00:00:00Z",
      is_stale: true,
      matches_in_window: 2,
    });
    renderPage();
    expect(
      await screen.findByText(
        "材料不足のため更新していません (直近 7 日の該当 2 件、必要 5 件)",
      ),
    ).toBeTruthy();
  });
});
