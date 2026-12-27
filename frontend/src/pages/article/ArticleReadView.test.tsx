import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ArticleDetailResponse } from "../../api/article";
import { ArticleReadView } from "./ArticleReadView";

vi.mock("../../hooks/useCapability", () => ({
  useCapability: () => ({
    mode: "full",
    isStatic: false,
    canWrite: true,
    canRemoteAction: true,
    isAuthenticated: true,
  }),
}));

vi.mock("../../components/channel", () => ({
  useChannelMeta: () => (ch: string) => ({ id: ch, label: ch, tone: "" }),
}));

vi.mock("../../components/analysis/ArticleSituations", () => ({
  ArticleSituations: () => null,
}));

afterEach(() => {
  cleanup();
});

function makeResponse(overrides: Partial<ArticleDetailResponse["article"]> = {}): ArticleDetailResponse {
  return {
    article: {
      article_id: "a1",
      title: "テスト記事",
      url: "https://kuebiko.example/a1",
      feed_title: "Feed",
      importance: "high",
      level: 3,
      category: "apt",
      status: "posted",
      posted_channel: "alert",
      routing_rule_id: "r1",
      routing_rule_label: "緊急ルール",
      routing_reason: "S3 かつ関連",
      routing_snapshot: { severity: "S3", relevant: true, jp: "targeted", level: 1 },
      summary: "要約",
      body: null,
      body_ja: null,
      victim_sector: null,
      victim_sector_raw: null,
      victim_country: null,
      victim_country_raw: null,
      socio_political_intent: null,
      intent_confidence: null,
      socio_political_rationale: null,
      technical_axis_summary: null,
      remediation: null,
      analyst_note: null,
      editorial_stance: null,
      pmesii: {
        p: false,
        m: false,
        e: false,
        s: false,
        i_infra: false,
        i_cyber: false,
        p_env: false,
        t: false,
      },
      discord_message_id: null,
      discord_channel_id: null,
      published_at: "2026-12-28T00:00:00Z",
      created_at: "2026-12-28T00:00:00Z",
      event_date: null,
      event_date_basis: null,
      compromise_date: null,
      reporting_lag_days: null,
      dwell_days: null,
      body_source: null,
      extraction_failure_reason: null,
      subject_actor_ids: [],
      subject_actors: [],
      subject_actor_source: null,
      subject_actor_confidence: null,
      subject_actor_rationale: null,
      article_type: null,
      ...overrides,
    },
    discord_url: null,
    entities: [],
    note: null,
  };
}

function renderView(data: ArticleDetailResponse) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ArticleReadView data={data} />
    </QueryClientProvider>,
  );
}

describe("ArticleReadView routing_snapshot (AN-06)", () => {
  it("配信時の level が現在と異なるときだけ「配信時: <label>」を表示する", () => {
    renderView(makeResponse({ level: 3, routing_snapshot: { severity: "S3", relevant: true, jp: "targeted", level: 1 } }));
    expect(screen.getByText("配信時: 重大◎")).toBeTruthy();
  });

  it("配信時の level が現在と同じときは表示しない", () => {
    renderView(makeResponse({ level: 1, routing_snapshot: { severity: "S3", relevant: true, jp: "targeted", level: 1 } }));
    expect(screen.queryByText(/配信時:/)).toBeNull();
  });

  it("routing_snapshot が null のときは表示しない", () => {
    renderView(makeResponse({ level: 1, routing_snapshot: null }));
    expect(screen.queryByText(/配信時:/)).toBeNull();
  });
});
