import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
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
            {
              situation_id: "s-standing-q-fin",
              nation: "",
              nation_label: "",
              question: "日本の組織に対する金銭目的は悪化しているか",
              assessed: true,
              claim: "ランサム被害が続いている。",
              leading_hypothesis: "worsening",
              leading_label: "悪化している",
              confidence: "moderate",
              confidence_basis: "",
              delta_type: "no_change",
              delta_note: "",
              fired_indicators: [],
              missing_evidence: [],
              assessed_at: "2026-12-19T00:00:00Z",
              last_evidence_at: "2026-12-18T00:00:00Z",
              indicators: [],
              evidence_related_30d: 5,
              evidence_direct_30d: 3,
              evidence_proximity_30d: null,
              evidence_counted_30d: 5,
              evidence_counted_direct_30d: 3,
              evidence_assigned_30d: 5,
              evidence_assigned_direct_30d: 3,
              evidence_proximity_counted_30d: null,
              trajectory: [],
            },
            {
              situation_id: "s-standing-q-dis",
              nation: "",
              nation_label: "",
              question: "日本の重要インフラに対する破壊・妨害は悪化しているか",
              assessed: true,
              claim: "報道量に偏り。",
              leading_hypothesis: "artifact",
              leading_label: "報道アーティファクト",
              confidence: "low",
              confidence_basis: "",
              delta_type: "no_change",
              delta_note: "",
              fired_indicators: [],
              missing_evidence: [],
              assessed_at: "2026-12-19T00:00:00Z",
              last_evidence_at: "2026-12-18T00:00:00Z",
              indicators: [],
              evidence_related_30d: 1,
              evidence_direct_30d: 0,
              evidence_proximity_30d: null,
              evidence_counted_30d: 1,
              evidence_counted_direct_30d: 0,
              evidence_assigned_30d: 1,
              evidence_assigned_direct_30d: 0,
              evidence_proximity_counted_30d: null,
              trajectory: [],
            },
            {
              situation_id: "s-standing-q-esp",
              nation: "",
              nation_label: "",
              question: "日本の重要インフラに対する諜報・情報窃取は悪化しているか",
              assessed: true,
              claim: "諜報活動が継続。",
              leading_hypothesis: "worsening",
              leading_label: "悪化している",
              confidence: "low",
              confidence_basis: "",
              delta_type: "no_change",
              delta_note: "",
              fired_indicators: [],
              missing_evidence: [],
              assessed_at: "2026-12-19T00:00:00Z",
              last_evidence_at: "2026-12-18T00:00:00Z",
              indicators: [],
              evidence_related_30d: 3,
              evidence_direct_30d: 1,
              evidence_proximity_30d: null,
              evidence_counted_30d: 3,
              evidence_counted_direct_30d: 1,
              evidence_assigned_30d: 3,
              evidence_assigned_direct_30d: 1,
              evidence_proximity_counted_30d: null,
              trajectory: [],
            },
          ],
          summary: {
            total: 4,
            assessed: 4,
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
                  claim: "中国系の通信網偵察が継続している。",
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
              events: [],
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
          cyber: {
            total: isJp ? 0 : 7,
            actors: isJp ? [] : [{ actor_id: "salt_typhoon", label: "Salt Typhoon", count: 5 }],
            intents: [],
            domains: [],
            recent: [],
          },
          cyber_mention: { total: 3, intents: [], domains: [], recent: [] },
          cyber_target: {
            total: isJp ? 6 : 2,
            sectors: [{ sector: "energy", label: "エネルギー", count: 2 }],
            intents: [],
            domains: [],
            recent: [],
          },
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
    if (url.startsWith("/api/v1/geo/cyber-map")) {
      return new Response(
        JSON.stringify({
          actors: [
            { actor_id: "qilin", label: "Qilin", nation: null, total: 10, victims: [{ iso: "JP", count: 8 }] },
            { actor_id: "inc_ransom", label: "INC Ransom", nation: null, total: 7, victims: [{ iso: "JP", count: 5 }] },
          ],
          nodes: [],
          geo_events: [],
          totals: { placed_events: 0, countries: 0 },
          excluded: { non_cyber: 0, accidental: 0, unplaced: 0 },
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

describe("ThreatSituationPage (統一デザイン・相関常時表示)", () => {
  it("姿勢ボードから横断 3 問を分離し、折りたたまずにアクター・分野・指標・連鎖/波及を表示する", async () => {
    mockResponses();
    renderPage();

    expect(await screen.findByText("本日は国内 VPN 機器への探索が増えた。")).toBeTruthy();
    expect(screen.getByText("姿勢ボード")).toBeTruthy();
    // 横断 3 問が独立セクションとして種別ラベル付きで出ること
    expect(screen.getByText("日本に対する脅威タイプ別 (横断)")).toBeTruthy();
    expect(screen.getByText("金銭目的")).toBeTruthy();
    expect(screen.getByText("破壊・妨害")).toBeTruthy();
    expect(screen.getByText("諜報・情報窃取")).toBeTruthy();

    // 折りたたみを開かなくても相関情報が最初から見えていること
    expect(await screen.findByText("Salt Typhoon")).toBeTruthy();
    expect(screen.getByText("エネルギー")).toBeTruthy();
    expect(screen.getByText("・ルータ設定変更の観測")).toBeTruthy();
    expect(screen.getByText("連鎖の要約。")).toBeTruthy();
    expect(screen.getByText("波及の要約。")).toBeTruthy();

    // 旧 4 ページへのリンクが無いこと
    const links = screen.queryAllByRole("link").map((el) => el.getAttribute("href") || "");
    for (const forbidden of ["/app/questions", "/app/pir", "/app/intel/synthesis", "/app/intel/pmesii"]) {
      expect(links.some((h) => h === forbidden || h.startsWith(`${forbidden}/`))).toBe(false);
    }

    // 既定は日次、週次へ切り替えると URL に period=weekly が付く
    expect(await screen.findByText("本日は国内 VPN 機器への探索が増えた。")).toBeTruthy();
    expect(window.location.search).not.toContain("period=");
    fireEvent.click(screen.getByText("週次"));
    expect(await screen.findByText("今週は重要インフラへの探りが続いた。")).toBeTruthy();
    expect(window.location.search).toContain("period=weekly");

    // イラン選択時の注記
    fireEvent.click(screen.getByRole("tab", { name: "イラン" }));
    expect(await screen.findByText(/イラン専用の SIR は未定義のため/)).toBeTruthy();

    // 他国ピッカー (検索 + 役割別チップ)
    fireEvent.click(await screen.findByRole("button", { name: "他国を選択" }));
    const picker = await screen.findByRole("region", { name: "他国ピッカー" });
    const searchInput = within(picker).getByLabelText("国名で絞り込み");
    fireEvent.change(searchInput, { target: { value: "日本" } });
    fireEvent.click(within(picker).getByRole("button", { name: /日本/ }));
    expect(await screen.findByText(/重点 4 カ国.*外のため、国家情勢データのみ表示/)).toBeTruthy();
  });

  it("問い・Spotlight・判定の詳細ドロワーを開閉でき、上部モード切替が動作する", async () => {
    mockResponses();
    renderPage();

    expect(await screen.findByText("中国系の活動が続いている。")).toBeTruthy();

    // 問い詳細ドロワー
    fireEvent.click(screen.getByRole("button", { name: "詳細・推移 →" }));
    expect(await screen.findByRole("dialog", { name: "問いの詳細" })).toBeTruthy();
    expect(screen.getByText("前日比で確度上昇。")).toBeTruthy();
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());

    // 金銭目的カードに脅威マップ由来の日本被害上位アクターが表示されること
    expect(await screen.findByText("Qilin 8")).toBeTruthy();
    expect(screen.getByText("INC Ransom 5")).toBeTruthy();

    // 横断 3 カードからも詳細ドロワーを開けること
    fireEvent.click(screen.getByText("金銭目的"));
    expect(await screen.findByRole("dialog", { name: "問いの詳細" })).toBeTruthy();
    expect(screen.getByText("ランサム被害が続いている。")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "詳細を閉じる" }));

    // モード切替: 根拠・点検 / SIR 一覧
    fireEvent.click(screen.getByText("根拠・点検"));
    expect(await screen.findByText("根拠")).toBeTruthy();

    fireEvent.click(screen.getByText("SIR 一覧"));
    expect(await screen.findByText("SIR (収集要求)")).toBeTruthy();
    expect(await screen.findByText("中国系 APT 動向")).toBeTruthy();
  });

  it("構造化 overall がある場合は KPI・前期比・新規主体チップ・動いた問いを表示しドロワーを開ける", async () => {
    const base = mockResponses();
    vi.stubGlobal("fetch", async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.startsWith("/api/v1/intel-graph/synthesis/by-nation")) {
        return new Response(
          JSON.stringify({
            period_type: "weekly",
            has_data: true,
            latest: {
              headline: "fallback headline",
              chain_section: "連鎖。",
              spillover_section: "波及。",
              period_start: "2026-12-19",
              period_end: "2026-12-26",
              generated_at: "2026-12-26T21:37:00Z",
              article_count: 19,
              llm_model: "m",
              overall: {
                version: 1,
                confidence: "low",
                confidence_label: "低確度",
                total: 19,
                previous_total: 22,
                comparable: true,
                previous_note: "前期間",
                s3: 3,
                japan: 5,
                japan_s3: 2,
                top_patterns: [{ label: "海外の侵害・情報漏えい", count: 7, s3: 1 }],
                deltas: [
                  {
                    label: "日本の侵害・情報漏えい",
                    current: 2,
                    previous: 9,
                    direction: "down",
                    word: "減少",
                  },
                ],
                new_entities: [
                  { category: "actor", key: "actor:RTCGnaw", label: "RTCGnaw", status: "new" },
                  { category: "actor", key: "actor:dprk_rgb", label: "DPRK RGB", status: "new" },
                ],
                returning_entities: [],
                history_windows: 7,
                pattern_note: "顧客情報や決済ページを狙う手口が共通する。",
                entity_note: "",
                japan_note: "日本では外部サービス経由の流出に注意が必要。",
                standing_moves: [],
              },
            },
            nations: {
              cn: { iso: "CN", label: "中国", judgments: [], events: [] },
              kp: { iso: "KP", label: "北朝鮮", judgments: [], events: [] },
              ru: { iso: "RU", label: "ロシア", judgments: [], events: [] },
              ir: { iso: "IR", label: "イラン", judgments: [], events: [] },
              cross: { iso: "", label: "横断", judgments: [], events: [] },
            },
          }),
        );
      }
      return base(input);
    });
    renderPage();

    expect(await screen.findByText("動いた事案")).toBeTruthy();
    for (const heading of [
      "現況評価",
      "姿勢ボード",
      "日本に対する脅威タイプ別 (横断)",
      "今週見る兆候",
      "国別の相関 (中国)",
      "全体の動き (連鎖・波及)",
    ]) {
      expect(screen.getByText(heading).parentElement?.className).toContain("sticky");
    }
    expect(screen.getByText("確度中央値")).toBeTruthy();
    expect(screen.getByText("海外の侵害・情報漏えい")).toBeTruthy();
    expect(screen.getByText("9→2 ↓")).toBeTruthy();
    expect(screen.getAllByText("RTCGnaw")).toHaveLength(1);
    expect(screen.getByText("DPRK RGB")).toBeTruthy();
    expect(screen.getByText("顧客情報や決済ページを狙う手口が共通する。")).toBeTruthy();
    expect(screen.getByText("日本では外部サービス経由の流出に注意が必要。")).toBeTruthy();
    expect(screen.getByText("動いた常設の問い (1)")).toBeTruthy();
    expect(screen.queryByText("fallback headline")).toBeNull();

    // 動いた常設の問い行タップで詳細ドロワーが開く
    fireEvent.click(screen.getByRole("button", { name: /中国の国家アクターは事前配置を進めているか/ }));
    expect(await screen.findByRole("dialog", { name: "問いの詳細" })).toBeTruthy();
  });

  it("static hides the review tab", async () => {
    vi.stubEnv("VITE_MIRROR", "1");
    window.history.replaceState(null, "", "/app/threat-situation?view=basis&sub=review");
    vi.stubGlobal("fetch", mockResponses());

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <ThreatSituationPage />
      </QueryClientProvider>,
    );

    expect(screen.queryByRole("button", { name: "点検 (情勢台帳)" })).toBeNull();
    vi.unstubAllEnvs();
    window.history.replaceState(null, "", "/app/threat-situation");
  });
});
