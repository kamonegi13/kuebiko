import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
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
              claim: "進行の兆候がある。通信機器の観測が増加。",
              leading_hypothesis: "posture_active_prepositioning_jp",
              leading_label: "事前配置が進行中",
              confidence: "moderate",
              confidence_basis: "複数ソースで確認。",
              delta_type: "confidence_up",
              delta_note: "前日比で確度上昇。",
              fired_indicators: ["国内通信機器への侵入"],
              missing_evidence: ["標的事業者側の最終確認"],
              assessed_at: "2026-12-19T00:00:00Z",
              last_evidence_at: "2026-12-18T00:00:00Z",
              indicators: [
                {
                  indicator: "VPN 悪用の再発",
                  status: "open",
                  opened_at: "2026-12-18",
                  horizon_days: 30,
                },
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
              outlook: "今後も継続する見通し。",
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
      const isDaily = url.includes("period_type=daily");
      return new Response(
        JSON.stringify({
          period_type: isDaily ? "daily" : "weekly",
          has_data: true,
          latest: {
            headline: isDaily
              ? "本日は国内 VPN 機器への探索が増えた。"
              : "今週は重要インフラへの探りが続いた。",
            chain_section: "連鎖の要約。",
            spillover_section: "波及の要約。",
            period_start: "2026-12-12",
            period_end: "2026-12-19",
            generated_at: "2026-12-19T00:00:00Z",
            article_count: isDaily ? 4 : 10,
            llm_model: "m",
          },
          nations: {
            cn: {
              iso: "CN",
              label: "中国",
              judgments: [
                {
                  id: "s-cn-1",
                  claim: "中国系の通信網偵察が継続している。詳細テキスト。",
                  domain: "cyber_incident",
                  leading_hypothesis: "h1",
                  confidence: "moderate",
                  confidence_basis: "根拠 A。",
                  evidence_count: 3,
                  indicators: ["ルータ設定変更の観測"],
                  missing_evidence: ["侵入初期ベクター"],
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
    if (url.startsWith("/api/v1/intel-graph/synthesis")) {
      return new Response(
        JSON.stringify({
          period_type: "weekly",
          has_data: true,
          latest: {
            headline: "週次総括",
            weight_section: "",
            chain_section: "",
            cog_section: "",
            spillover_section: "",
            pir_section: "",
            period_start: "2026-12-12",
            period_end: "2026-12-19",
            generated_at: "2026-12-19T00:00:00Z",
            article_count: 10,
            llm_model: "m",
          },
          axes_evidence: {},
        }),
      );
    }
    if (url.startsWith("/api/v1/intel-graph/situation/nations")) {
      return new Response(
        JSON.stringify({
          nations: [
            { iso: "CN", label: "中国", role: "adversary", cyber: 7, cyber_target: 2, geopol: 4, total: 13 },
            { iso: "JP", label: "日本", role: "home", cyber: 0, cyber_target: 6, geopol: 3, total: 9 },
          ],
        }),
      );
    }
    if (url.startsWith("/api/v1/intel-graph/situation")) {
      const isJp = url.includes("nation=JP");
      return new Response(
        JSON.stringify({
          nation: isJp ? "JP" : "CN",
          label: isJp ? "日本" : "中国",
          window_days: 30,
          cyber: { total: isJp ? 0 : 7, intents: [], domains: [], recent: [] },
          cyber_mention: { total: 3, intents: [], domains: [], recent: [] },
          cyber_target: { total: isJp ? 6 : 2, intents: [], domains: [], recent: [] },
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
    if (url.startsWith("/api/v1/pir")) {
      return new Response(
        JSON.stringify({
          priorities: [
            {
              id: "pir_china_apt",
              title: "中国系 APT 動向",
              description: "d",
              enabled: true,
              target_importance: "high",
              match_7d: 5,
              match_30d: 18,
              last_match: "2026-12-19T00:00:00Z",
              metadata: { approved_by_user: true },
              spotlight: { enabled: true, window: "rolling7" },
            },
          ],
          pending_draft_count: 0,
        }),
      );
    }
    if (url.startsWith("/api/v1/config/runtime-flags")) {
      return new Response(JSON.stringify({ read_only: false, authenticated: true }));
    }
    return new Response("{}", { status: 404 });
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/app/threat-situation");
});

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ThreatSituationPage />
    </QueryClientProvider>,
  );
}

describe("ThreatSituationPage (1画面融合)", () => {
  it("概観の 5 節・末尾リンク撤去・日次切替・イラン注記・他国選択を動作させる", async () => {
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

    // 旧 4 ページへの末尾リンクが存在しないこと
    const links = screen.queryAllByRole("link").map((el) => el.getAttribute("href") || "");
    for (const forbidden of ["/app/questions", "/app/pir", "/app/intel/synthesis", "/app/intel/pmesii"]) {
      expect(links.some((h) => h === forbidden || h.startsWith(`${forbidden}/`))).toBe(false);
    }

    // 日次 / 週次切替
    fireEvent.click(screen.getByRole("button", { name: "日次" }));
    expect(await screen.findByText("本日は国内 VPN 機器への探索が増えた。")).toBeTruthy();

    // 国家情勢インライン展開
    fireEvent.click(
      await screen.findByRole("button", { name: "テンポ推移・アクター/分野の内訳を展開" }),
    );
    expect(await screen.findByRole("button", { name: "テンポ・内訳を閉じる" })).toBeTruthy();

    // イラン選択時の注記
    fireEvent.click(screen.getByRole("tab", { name: "イラン" }));
    expect(await screen.findByText(/イラン専用の SIR は未定義のため/)).toBeTruthy();

    // 他国…セレクタで日本を選択
    const otherSelect = await screen.findByLabelText("他国を選択");
    fireEvent.change(otherSelect, { target: { value: "JP" } });
    expect(await screen.findByText(/重点 4 カ国.*外のため、国家情勢データのみ表示/)).toBeTruthy();
  });

  it("問い・Spotlight・判定の右ドロワーを開き、Escape で閉じられる", async () => {
    mockResponses();
    renderPage();

    expect(await screen.findByText("中国系の活動が続いている。")).toBeTruthy();

    // 問い詳細ドロワー
    fireEvent.click(screen.getByRole("button", { name: "問いの詳細・推移・根拠を見る" }));
    expect(await screen.findByRole("dialog", { name: "問いの詳細" })).toBeTruthy();
    expect(screen.getByText("前日比で確度上昇。")).toBeTruthy();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();

    // Spotlight 詳細ドロワー
    fireEvent.click(screen.getByRole("button", { name: /中国系 APT 動向/ }));
    expect(await screen.findByRole("dialog", { name: "中国系 APT 動向" })).toBeTruthy();
    expect(screen.getByText("今後も継続する見通し。")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "詳細を閉じる" }));
    expect(screen.queryByRole("dialog")).toBeNull();

    // 判定詳細ドロワー
    fireEvent.click(screen.getByRole("button", { name: "判定の詳細・指標を見る" }));
    expect(await screen.findByRole("dialog", { name: "現況の判定詳細" })).toBeTruthy();
    expect(screen.getByText("ルータ設定変更の観測")).toBeTruthy();
  });

  it("上部 3 モード切替で 根拠・点検 と SIR 一覧を表示できる", async () => {
    mockResponses();
    renderPage();

    expect(await screen.findByText("姿勢ボード")).toBeTruthy();

    fireEvent.click(screen.getByRole("tab", { name: "根拠・点検" }));
    expect(await screen.findByText("根拠")).toBeTruthy();
    expect(screen.getByRole("button", { name: "点検 (情勢台帳)" })).toBeTruthy();

    fireEvent.click(screen.getByRole("tab", { name: "SIR 一覧" }));
    expect(await screen.findByText("SIR (収集要求)")).toBeTruthy();
    expect(await screen.findByText("中国系 APT 動向")).toBeTruthy();
  });
});
