import { describe, expect, it } from "vitest";
import { collapseTabGroups, isActive, NAV_FLAT, tabSiblings, visibleSidebarGroups } from "./nav";

describe("サイドバーの束ね (tabGroup)", () => {
  it("全項目が見える状態でサイドバーは 13 項目になる", () => {
    const items = visibleSidebarGroups(false).flatMap((g) => g.items);
    expect(items).toHaveLength(13);
    expect(items.map((it) => it.label)).toEqual(
      expect.arrayContaining(["問いと状況", "脅威", "レポート", "ニュース検索", "運用"]),
    );
  });

  it("束ねた項目は全メンバーのページで active になる", () => {
    const threats = visibleSidebarGroups(false)
      .flatMap((g) => g.items)
      .find((it) => it.label === "脅威");
    expect(threats).toBeDefined();
    for (const path of ["/app/intel/threats", "/app/map", "/app/actors"]) {
      expect(isActive(threats!, path)).toBe(true);
    }
    expect(isActive(threats!, "/app/eventnews")).toBe(false);
  });

  it("束ねる相手が 1 つしか見えないときは元の項目のまま (readonly の運用)", () => {
    const ops = visibleSidebarGroups(true)
      .flatMap((g) => g.items)
      .filter((it) => ["運用", "取込・処理履歴"].includes(it.label));
    expect(ops.map((it) => it.label)).toEqual(["取込・処理履歴"]);
  });

  it("隣り合わない同名の tabGroup は束ねない", () => {
    const a = NAV_FLAT.find((it) => it.tabGroup === "脅威")!;
    const other = NAV_FLAT.find((it) => !it.tabGroup)!;
    expect(collapseTabGroups([a, other, a]).map((it) => it.label)).toHaveLength(3);
  });
});

describe("兄弟タブ (tabSiblings)", () => {
  it("現況のページでは 脅威状況・問い・SIR・現況・国家情勢 が出る", () => {
    expect(tabSiblings("/app/intel/synthesis", false).map((it) => it.label)).toEqual([
      "脅威状況",
      "PIR (問い)",
      "SIR / Spotlight",
      "現況",
      "国家情勢",
    ]);
  });

  it("束ねていないページでは出ない", () => {
    expect(tabSiblings("/app/eventnews", false)).toEqual([]);
    expect(tabSiblings("/app/jpci", false)).toEqual([]);
  });

  it("兄弟が 1 つしか見えないときは出さない (readonly の運用)", () => {
    expect(tabSiblings("/app/history", true)).toEqual([]);
    expect(tabSiblings("/app/history", false).length).toBe(3);
  });
});
