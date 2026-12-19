import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ThreatSituationPage } from "./ThreatSituationPage";

function mockResponses() {
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url.startsWith("/api/v1/questions")) {
      return new Response(
        JSON.stringify({
          questions: [
            {
              situation_id: "s-standing-prepos-cn",
              nation: "cn",
              nation_label: "中国",
              question: "中国の国家アクターは事前配置を進めているか",
              assessed: true,
              claim: "進行の兆候がある。",
              leading_hypothesis: "posture_active_prepositioning_jp",
              leading_label: "事前配置が進行中",
              confidence: "moderate",
              confidence_basis: "",
              delta_type: "confidence_up",
              delta_note: "",
              fired_indicators: ["国内通信機器への侵入"],
              missing_evidence: [],
              assessed_at: "2026-12-19T00:00:00Z",
              last_evidence_at: "2026-12-18T00:00:00Z",
              indicators: [
                { indicator: "VPN 悪用の再発", status: "open", opened_at: "2026-12-18", horizon_days: 30 },
              ],
              evidence_related_30d: 2,
              evidence_direct_30d: 1,
              evidence_proximity_30d: null,
              evidence_counted_30d: 2,
              evidence_counted_direct_30d: 1,
              evidence_assigned_30d: 3,
              evidence_assigned_direct_30d: 1,
              evidence_proximity_counted_30d: null,
              trajectory: [],
            },
          ],
          summary: {
            total: 1,
            assessed: 1,
            moved: 1,
            unassessed: 0,
            window_hours: 24,
            moved_ids: ["s-standing-prepos-cn"],
          },
        }),
      );
    }
    if (url.startsWith("/api/v1/spotlight")) {
      return new Response(
        JSON.stringify({
          period_type: "rolling7",
          items: [
            {
              pir_id: "pir_china_apt",
              pir_title: "中国系 APT 動向",
              period_type: "rolling7",
              period_start: "2026-12-12",
              period_end: "2026-12-19",
              headline: "中国系の活動が続いている。",
              outlook: "",
              key_events: [],
              article_count: 5,
              llm_model: "m",
              generated_at: "2026-12-19T00:00:00Z",
            },
            {
              pir_id: "pir_critical_infra",
              pir_title: "防衛・政府・重要インフラ標的",
              period_type: "rolling7",
              period_start: "2026-12-12",
              period_end: "2026-12-19",
              headline: "重要インフラへの警戒を継続。",
              outlook: "",
              key_events: [],
              article_count: 4,
              llm_model: "m",
              generated_at: "2026-12-19T00:00:00Z",
            },
          ],
        }),
      );
    }
    if (url.startsWith("/api/v1/intel-graph/synthesis/by-nation")) {
      return new Response(
        JSON.stringify({
          period_type: "weekly",
          has_data: true,
          latest: {
            headline: "今週は重要インフラへの探りが続いた。",
            chain_section: "連鎖の要約。",
            spillover_section: "波及の要約。",
            period_start: "2026-12-12",
            period_end: "2026-12-19",
            generated_at: "2026-12-19T00:00:00Z",
            article_count: 10,
            llm_model: "m",
          },
          nations: {
            cn: {
              iso: "CN",
              label: "中国",
              judgments: [
                {
                  id: "s-cn-1",
                  claim: "中国系の通信網偵察が継続している。",
                  domain: "cyber_incident",
                  leading_hypothesis: "h1",
                  confidence: "moderate",
                  confidence_basis: "",
                  evidence_count: 3,
                  indicators: [],
                  missing_evidence: [],
                  matched_via: "anchor",
                },
              ],
              events: [
                {
                  axis: "weight",
                  label: "中国系の侵入",
                  summary: "通信事業者へのアクセス",
                  article_ids: ["a1"],
                  matched_via: "evidence",
                },
              ],
            },
            kp: { iso: "KP", label: "北朝鮮", judgments: [], events: [] },
            ru: { iso: "RU", label: "ロシア", judgments: [], events: [] },
            ir: { iso: "IR", label: "イラン", judgments: [], events: [] },
            cross: { iso: "", label: "横断", judgments: [], events: [] },
          },
        }),
      );
    }
    if (url.startsWith("/api/v1/intel-graph/situation")) {
      return new Response(
        JSON.stringify({
          nation: "CN",
          label: "中国",
          window_days: 30,
          cyber: { total: 7, intents: [], domains: [], recent: [] },
          cyber_mention: { total: 3, intents: [], domains: [], recent: [] },
          cyber_target: { total: 2, intents: [], domains: [], recent: [] },
          geopolitical: { total: 4, intents: [], domains: [], recent: [] },
          tempo: {
            buckets: [],
            cyber: [],
            geopol: [],
            cyber_event: [],
            geopol_event: [],
            coverage: { dated: 0, total: 0, event_in_window: 0 },
          },
        }),
      );
    }
    return new Response("{}", { status: 404 });
  });
  vi.stubGlobal("fetch", fetchMock);
}

afterEach(() => {
  vi.unstubAllGlobals();
});

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ThreatSituationPage />
    </QueryClientProvider>,
  );
}

describe("ThreatSituationPage", () => {
  it("5 節を描画し、イラン選択時に専用 SIR 未定義の注記を表示する", async () => {
    mockResponses();
    renderPage();

    expect(await screen.findByText("今週は重要インフラへの探りが続いた。")).toBeTruthy();
    expect(screen.getByText("姿勢ボード")).toBeTruthy();
    expect(screen.getByText("今週見る兆候")).toBeTruthy();
    expect(screen.getByText("国内通信機器への侵入")).toBeTruthy();
    expect(screen.getByText("VPN 悪用の再発")).toBeTruthy();
    expect(await screen.findByText("中国系の活動が続いている。")).toBeTruthy();
    expect(await screen.findByText("中国系の通信網偵察が継続している。")).toBeTruthy();
    expect(screen.getByText("連鎖の要約。")).toBeTruthy();
    expect(screen.getByText("波及の要約。")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "高・中のみ" }));
    expect(screen.getByText("中国系の通信網偵察が継続している。")).toBeTruthy();

    fireEvent.click(screen.getByRole("tab", { name: "イラン" }));
    expect(
      await screen.findByText(/イラン専用の SIR は未定義のため/),
    ).toBeTruthy();
    expect(await screen.findByText("重要インフラへの警戒を継続。")).toBeTruthy();
  });
});
