import { describe, expect, it } from "vitest";
import { citeDates } from "./citeDate";

describe("citeDates (IN-16)", () => {
  it("returns empty when all sources share a day", () => {
    const out = citeDates([
      { index: 1, published_at: "2026-12-21T01:00:00Z" },
      { index: 2, published_at: "2026-12-21T14:59:59Z" },
    ]);
    expect(out.size).toBe(0);
  });

  it("uses JST day boundaries", () => {
    // 2026-12-21T14:59:59Z = 2026-12-21 23:59:59 JST
    // 2026-12-21T15:00:00Z = 2026-12-22 00:00:00 JST
    const out = citeDates([
      { index: 1, published_at: "2026-12-21T14:59:59Z" },
      { index: 2, published_at: "2026-12-21T15:00:00Z" },
    ]);
    expect(out.get(1)).toBe("12/21");
    expect(out.get(2)).toBe("12/22");
  });

  it("skips sources without a date", () => {
    const out = citeDates([
      { index: 1, published_at: "2026-12-20T03:00:00Z" },
      { index: 2, published_at: null },
      { index: 3, published_at: "2026-12-22T03:00:00Z" },
      { index: 4, published_at: "" },
    ]);
    expect(out.get(1)).toBe("12/20");
    expect(out.has(2)).toBe(false);
    expect(out.get(3)).toBe("12/22");
    expect(out.has(4)).toBe(false);
  });
});
