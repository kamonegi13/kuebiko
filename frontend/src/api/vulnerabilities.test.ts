import { describe, expect, it } from "vitest";
import { filterVulns } from "./vulnerabilities";
import type { VulnItem } from "./overview";

const mk = (cve: string, tier: VulnItem["tier"], jp: string): VulnItem => ({
  cve, cves: [cve], headline: null, tier, reasons: [], jp, severity: null, cvss: null, kev: false,
  title: cve, url: "", article_id: cve, created_at: "2026-12-01T00:00:00Z", is_roundup: false, nvd_url: "",
});

describe("filterVulns", () => {
  const cards = [mk("A", "T0", "targeted"), mk("B", "T2", "none"), mk("C", "T2", "affected")];
  it("階層で絞る", () => expect(filterVulns(cards, "T2", false).map((c) => c.cve)).toEqual(["B", "C"]));
  it("日本関連だけ", () => expect(filterVulns(cards, null, true).map((c) => c.cve)).toEqual(["A", "C"]));
  it("両方", () => expect(filterVulns(cards, "T2", true).map((c) => c.cve)).toEqual(["C"]));
  it("絞らない", () => expect(filterVulns(cards, null, false)).toHaveLength(3));
});
