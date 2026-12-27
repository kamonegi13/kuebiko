import { describe, expect, test } from "vitest";
import { cyberMapUrl, isExported, trendUrl } from "./isExported";

describe("isExported (SF-32)", () => {
  test("ransomware 30 days is exported", () => {
    expect(
      isExported(cyberMapUrl(30, "ransomware", "all", "medium_up", "all", "report")),
    ).toBe(true);
    expect(
      isExported(
        "/api/v1/geo/sub-country-points?days=30&threat_class=ransomware&source_status=all&min_importance=medium_up&time_basis=report",
      ),
    ).toBe(true);
    expect(
      isExported(trendUrl(30, "ransomware", "country", "cyber", "all", "medium_up", "all")),
    ).toBe(true);
  });

  test("unexported combinations return false", () => {
    // 全期間 (days=0)・その他・セクター別・地政学推移・発生時刻は未書き出し
    expect(isExported(cyberMapUrl(0, "all", "all", "medium_up", "all", "report"))).toBe(false);
    expect(isExported(cyberMapUrl(30, "other", "all", "medium_up", "all", "report"))).toBe(false);
    expect(isExported(cyberMapUrl(7, "ransomware", "all", "medium_up", "all", "report"))).toBe(
      false,
    );
    expect(isExported(cyberMapUrl(30, "all", "all", "medium_up", "all", "event"))).toBe(false);
    expect(isExported(trendUrl(30, "all", "sector", "cyber", "all", "medium_up", "all"))).toBe(
      false,
    );
    expect(
      isExported(trendUrl(30, "all", "country", "geopolitical", "all", "medium_up", "all")),
    ).toBe(false);
  });
});
