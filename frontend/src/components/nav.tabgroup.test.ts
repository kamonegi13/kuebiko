import { describe, expect, it } from "vitest";
import {
  collapseTabGroups,
  isActive,
  isOutsideMirror,
  NAV_FLAT,
  tabSiblings,
  visibleSidebarGroups,
} from "./nav";

describe("サイドバーの束ね (tabGroup)", () => {
  it("全項目が見える状態でサイドバーは 14 項目になる", () => {
    const items = visibleSidebarGroups(false).flatMap((g) => g.items);
    expect(items).toHaveLength(14);
    expect(items.map((it) => it.label)).toEqual(
      expect.arrayContaining(["脅威状況", "アクター", "脅威マップ", "レポート", "ニュース検索", "運用"]),
    );
  });

  it("脅威状況は旧 4 画面の URL でも active・写し内になる (転送保護)", () => {
    const ts = visibleSidebarGroups(false)
      .flatMap((g) => g.items)
      .find((it) => it.label === "脅威状況");
    expect(ts).toBeDefined();
    for (const path of ["/app/threat-situation", "/app/questions", "/app/pir", "/app/intel/synthesis", "/app/intel/pmesii"]) {
      expect(isActive(ts!, path)).toBe(true);
      expect(isOutsideMirror(path)).toBe(false);
    }
  });

  it("アクターは旧辞書 URL も active・写し内になり、脅威マップは独立項目になる", () => {
    const items = visibleSidebarGroups(false).flatMap((g) => g.items);
    const actors = items.find((it) => it.label === "アクター");
    const map = items.find((it) => it.label === "脅威マップ");
    expect(actors).toBeDefined();
    expect(map).toBeDefined();
    for (const path of ["/app/intel/threats", "/app/actors"]) {
      expect(isActive(actors!, path)).toBe(true);
      expect(isOutsideMirror(path)).toBe(false);
    }
    expect(isActive(actors!, "/app/map")).toBe(false);
    expect(isActive(map!, "/app/map")).toBe(true);
    expect(isOutsideMirror("/app/map")).toBe(false);
    expect(tabSiblings("/app/intel/threats", false)).toEqual([]);
    expect(tabSiblings("/app/map", false)).toEqual([]);
  });

  it("束ねる相手が 1 つしか見えないときは元の項目のまま (readonly の運用)", () => {
    const ops = visibleSidebarGroups(true)
      .flatMap((g) => g.items)
      .filter((it) => ["運用", "取込・処理履歴"].includes(it.label));
    expect(ops.map((it) => it.label)).toEqual(["取込・処理履歴"]);
  });

  it("隣り合わない同名の tabGroup は束ねない", () => {
    const a = NAV_FLAT.find((it) => it.tabGroup === "レポート")!;
    const other = NAV_FLAT.find((it) => !it.tabGroup)!;
    expect(collapseTabGroups([a, other, a]).map((it) => it.label)).toHaveLength(3);
  });
});

describe("兄弟タブ (tabSiblings)", () => {
  it("旧 4 画面を畳んだため脅威状況・現況ではタブ帯を出さない", () => {
    expect(tabSiblings("/app/threat-situation", false)).toEqual([]);
    expect(tabSiblings("/app/intel/synthesis", false)).toEqual([]);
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
