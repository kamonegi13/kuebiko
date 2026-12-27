import { describe, expect, it } from "vitest";
import { actorPivotHref, situationHref } from "./intelNav";

describe("intelNav", () => {
  it("situationHref points to the review tab", () => {
    expect(situationHref("sit_cn_001")).toBe(
      "/app/threat-situation?view=basis&sub=review#situation=sit_cn_001",
    );
    expect(situationHref("a/b c")).toBe(
      "/app/threat-situation?view=basis&sub=review#situation=a%2Fb%20c",
    );
  });

  it("actorPivotHref routes static to eventnews and live to news", () => {
    expect(actorPivotHref("apt29", "static")).toBe(
      "/app/eventnews?pivot_type=actor&pivot_value=apt29",
    );
    expect(actorPivotHref("apt29", "full")).toBe(
      "/app/news?pivot_type=actor&pivot_value=apt29",
    );
    expect(actorPivotHref("apt29", "viewer")).toBe(
      "/app/news?pivot_type=actor&pivot_value=apt29",
    );
  });
});
