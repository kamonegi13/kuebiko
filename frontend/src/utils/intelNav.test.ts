import { describe, expect, it } from "vitest";
import { situationHref } from "./intelNav";

describe("intelNav", () => {
  it("situationHref points to the review tab", () => {
    expect(situationHref("sit_cn_001")).toBe(
      "/app/threat-situation?view=basis&sub=review#situation=sit_cn_001",
    );
    expect(situationHref("a/b c")).toBe(
      "/app/threat-situation?view=basis&sub=review#situation=a%2Fb%20c",
    );
  });
});
