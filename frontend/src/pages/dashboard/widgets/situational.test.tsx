import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { BOTTOM_NAV } from "../../../components/nav";
import { StandingAssessmentWidget } from "./situational";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function renderWidget() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <StandingAssessmentWidget config={{ days: "1" }} />
    </QueryClientProvider>,
  );
}

describe("StandingAssessmentWidget & BOTTOM_NAV", () => {
  it("モバイル下部ナビのラベルが「脅威状況」に統一されている", () => {
    const item = BOTTOM_NAV.find((it) => it.href === "/app/threat-situation");
    expect(item?.label).toBe("脅威状況");
    expect(BOTTOM_NAV.some((it) => it.label === "情勢")).toBe(false);
  });

  it("overall_assessment がある場合はダッシュボード向けに凝縮表示する", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        new Response(
          JSON.stringify({
            period_type: "daily",
            has_data: true,
            latest: {
              headline: "長文の旧ヘッドライン（非表示になるべき）",
              weight_section: "",
              chain_section: "",
              cog_section: "",
              spillover_section: "",
              pir_section: "",
              period_start: "2026-12-26T15:00:00Z",
              period_end: "2026-12-27T00:00:00Z",
              generated_at: "2026-12-26T21:37:00Z",
              article_count: 19,
              llm_model: "m",
            },
            tradecraft: {
              overall_assessment: {
                version: 1,
                confidence: "low",
                confidence_label: "低確度",
                total: 19,
                previous_total: 22,
                comparable: true,
                previous_note: "",
                s3: 3,
                japan: 5,
                japan_s3: 2,
                top_patterns: [{ label: "海外の侵害・情報漏えい", count: 7, s3: 1 }],
                deltas: [
                  { label: "日本の侵害・情報漏えい", current: 2, previous: 9, direction: "down", word: "減少" },
                  { label: "日本の事案", current: 5, previous: 10, direction: "down", word: "減少" },
                  { label: "3つ目は出さない", current: 9, previous: 1, direction: "up", word: "増加" },
                ],
                new_entities: [
                  { category: "actor", key: "actor:RTCGnaw", label: "RTCGnaw", status: "new" },
                  { category: "actor", key: "actor:hybridWs", label: "hybridWs", status: "new" },
                  { category: "actor", key: "actor:dprk_rgb", label: "DPRK RGB", status: "new" },
                ],
                returning_entities: [],
                history_windows: 7,
                pattern_note: "顧客情報や決済ページを狙う型が目立つ。",
                entity_note: "",
                japan_note: "日本では外部サービス経由の流出に注意。",
                standing_moves: [],
              },
            },
          }),
        ),
      ),
    );

    renderWidget();
    const patternEl = await screen.findByText("顧客情報や決済ページを狙う型が目立つ。");
    const japanEl = screen.getByText("日本では外部サービス経由の流出に注意。");
    expect(patternEl.className).not.toMatch(/line-clamp-/);
    expect(japanEl.className).not.toMatch(/line-clamp-/);
    expect(screen.getByText("9→2 ↓")).toBeTruthy();
    expect(screen.getByText("10→5 ↓")).toBeTruthy();
    expect(screen.queryByText("1→9 ↑")).toBeNull();
    expect(screen.getByText("RTCGnaw・hybridWs ほか 1")).toBeTruthy();
    expect(screen.queryByText("長文の旧ヘッドライン（非表示になるべき）")).toBeNull();
    expect(screen.getByRole("link", { name: "脅威状況 →" }).getAttribute("href")).toBe(
      "/app/threat-situation?period=daily",
    );
  });

  it("overall_assessment が無い過去レコードは headline にフォールバックする", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        new Response(
          JSON.stringify({
            period_type: "daily",
            has_data: true,
            latest: {
              headline: "過去形式の見出し。",
              weight_section: "",
              chain_section: "",
              cog_section: "",
              spillover_section: "",
              pir_section: "",
              period_start: "2026-12-25T15:00:00Z",
              period_end: "2026-12-26T00:00:00Z",
              generated_at: "2026-12-25T21:37:00Z",
              article_count: 10,
              llm_model: "m",
            },
            tradecraft: {},
          }),
        ),
      ),
    );

    renderWidget();
    expect(await screen.findByText("過去形式の見出し。")).toBeTruthy();
  });
});
