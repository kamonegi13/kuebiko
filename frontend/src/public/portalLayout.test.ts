import { describe, expect, it } from "vitest";
import type { PublicNewsItem } from "../api/publicNews";
import { allocatePortalItems } from "./portalLayout";

function makeItem(id: string, category = "vuln"): PublicNewsItem {
  return {
    id,
    headline: `見出し ${id}`,
    category,
    summary: `要約 ${id}`,
    generated: true,
    sources: 2,
    independent_sources: 2,
    published_at: "2027-01-01T00:00:00+00:00",
    citations: [],
  };
}

describe("allocatePortalItems", () => {
  it("注目 -> 新着 -> 各カテゴリ棚の順で重複なく割り当てる", () => {
    const categories = ["japan", "vuln", "incident_breach", "threat"];
    const sharedFeatured = makeItem("ev-1", "vuln");
    const sharedLatest = makeItem("ev-2", "incident_breach");
    const sharedJapan = makeItem("ev-3", "threat");

    const res = allocatePortalItems({
      featuredPool: [sharedFeatured, makeItem("ev-f2", "threat"), makeItem("ev-f3", "vuln")],
      latestPool: [
        sharedFeatured,
        sharedLatest,
        makeItem("ev-l2", "vuln"),
        makeItem("ev-l3", "threat"),
        makeItem("ev-l4", "incident_breach"),
        makeItem("ev-l5", "vuln"),
        makeItem("ev-l6", "threat"),
      ],
      categories,
      categoryPools: {
        japan: [sharedFeatured, sharedLatest, sharedJapan, makeItem("ev-j2", "vuln")],
        vuln: [sharedFeatured, makeItem("ev-v1", "vuln"), makeItem("ev-v2", "vuln")],
        incident_breach: [sharedLatest, makeItem("ev-i1", "incident_breach")],
        threat: [sharedJapan, makeItem("ev-t1", "threat"), makeItem("ev-t2", "threat")],
      },
      featuredCount: 3,
      latestCount: 6,
      categoryCount: 4,
    });

    expect(res.featured.map((i) => i.id)).toEqual(["ev-1", "ev-f2", "ev-f3"]);
    expect(res.latest.map((i) => i.id)).toEqual(["ev-2", "ev-l2", "ev-l3", "ev-l4", "ev-l5", "ev-l6"]);
    expect(res.byCategory.japan.map((i) => i.id)).toEqual(["ev-3", "ev-j2"]);
    expect(res.byCategory.vuln.map((i) => i.id)).toEqual(["ev-v1", "ev-v2"]);
    expect(res.byCategory.incident_breach.map((i) => i.id)).toEqual(["ev-i1"]);
    expect(res.byCategory.threat.map((i) => i.id)).toEqual(["ev-t1", "ev-t2"]);

    const allIds = [
      ...res.featured,
      ...res.latest,
      ...categories.flatMap((k) => res.byCategory[k]),
    ].map((i) => i.id);
    expect(new Set(allIds).size).toBe(allIds.length);
  });

  it("内容カテゴリ棚では代表カテゴリ一致を優先しつつ、不足時は既出記事を戻さず少ないまま返す", () => {
    const res = allocatePortalItems({
      featuredPool: [makeItem("ev-1", "threat")],
      latestPool: [makeItem("ev-2", "threat")],
      categories: ["threat"],
      categoryPools: {
        threat: [
          makeItem("ev-1", "threat"),
          makeItem("ev-2", "threat"),
          makeItem("ev-secondary", "vuln"),
          makeItem("ev-primary", "threat"),
        ],
      },
      featuredCount: 3,
      latestCount: 6,
      categoryCount: 4,
    });

    // 4 件枠に対して未出は 2 件だけ -> 重複を戻さず 2 件、かつ代表一致 (ev-primary) を先頭にする
    expect(res.byCategory.threat.map((i) => i.id)).toEqual(["ev-primary", "ev-secondary"]);
  });

  it("入力配列を変更しない純関数である", () => {
    const pool = [makeItem("ev-1", "vuln"), makeItem("ev-2", "threat")];
    const snapshot = [...pool];
    allocatePortalItems({
      featuredPool: pool,
      latestPool: pool,
      categories: ["vuln"],
      categoryPools: { vuln: pool },
      featuredCount: 1,
      latestCount: 1,
      categoryCount: 1,
    });
    expect(pool).toEqual(snapshot);
  });
});
