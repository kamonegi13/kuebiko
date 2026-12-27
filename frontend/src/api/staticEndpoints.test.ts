import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import staticSpec from "./staticEndpoints.json";
import { api } from "./client";
import { fetchCyberMap, fetchSubCountryPoints, fetchTrend } from "./geo";
import { spotlightApi } from "./spotlight";

function expandSpec(): Set<string> {
  const out = new Set<string>(staticSpec.reference);
  for (const entry of staticSpec.endpoints) {
    const entries = Object.entries(entry.params) as [string, string[]][];
    if (entries.length === 0) {
      out.add(entry.template);
      continue;
    }
    let combos: Record<string, string>[] = [{}];
    for (const [k, vals] of entries) {
      combos = combos.flatMap((c) => vals.map((v) => ({ ...c, [k]: v })));
    }
    for (const c of combos) {
      let url = entry.template;
      for (const [k, v] of Object.entries(c)) {
        url = url.replaceAll(`{${k}}`, v);
      }
      out.add(url);
    }
  }
  return out;
}

describe("staticEndpoints.json (SF-13)", () => {
  const requested: string[] = [];
  let origFetch: typeof globalThis.fetch;

  beforeEach(() => {
    requested.length = 0;
    origFetch = globalThis.fetch;
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      requested.push(String(input));
      return new Response(JSON.stringify({}), {
        status: 200,
        headers: { "content-type": "application/json" },
      });
    }) as typeof globalThis.fetch;
  });

  afterEach(() => {
    globalThis.fetch = origFetch;
  });

  test("screens request only exported urls", async () => {
    const exported = expandSpec();

    await api.synthesis("daily");
    await api.synthesis("weekly");
    await api.synthesisByNation("daily");
    await api.synthesisByNation("weekly");
    for (const t of ["7", "30", "90", "365"]) {
      await api.snapshot({ time: t });
      await api.threats({ time: t });
      await api.situation("", t);
    }
    for (const t of ["1", "7", "30", "90", "365"]) {
      await api.situationNations(t);
    }
    // 脅威状況画面が日本向けランサム欄で呼ぶ min_importance=all の組 (SF-13)
    await fetchCyberMap(30, "all", "all", "all", "all", "report");
    for (const d of [1, 7, 30, 90, 365]) {
      await fetchCyberMap(d, "all", "all", "medium_up", "all", "report");
      await fetchSubCountryPoints(d, "all", "all", "medium_up", "report");
    }
    for (const d of [7, 30, 90, 365]) {
      await fetchTrend(d, "all", "country", "cyber", "all", undefined, "medium_up", "all");
    }
    await spotlightApi.list();
    await api.dailyBriefMetas(60);
    await api.pmesii(30);

    expect(requested.length).toBeGreaterThan(20);
    for (const url of requested) {
      expect(exported.has(url), `not exported: ${url}`).toBe(true);
    }
    // SF-34: /api/v1/articles?... は入れない
    for (const url of exported) {
      expect(url.startsWith("/api/v1/articles")).toBe(false);
    }
  });
});
