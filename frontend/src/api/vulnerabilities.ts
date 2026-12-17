// 注目すべき脆弱性の専用ページ用 API client。read-only。判定は backend (cti/vuln_notability) が SSoT。

import type { VulnItem, VulnTier } from "./overview";

export interface VulnSummary {
  total: number;
  by_tier: Record<VulnTier, number>;
  japan: number; // 日本関連 (jp が targeted / affected)
  new: number; // 状態が 7 日以内に変わった (理由に「新規」)
}

export interface NotableVulnerabilities {
  as_of: string;
  summary: VulnSummary;
  cards: VulnItem[];
}

export const VULN_TIERS: VulnTier[] = ["T0", "T1", "T2", "T3"];
const JP_AFFECTED = new Set(["targeted", "affected"]);

export function isJapanRelated(v: VulnItem): boolean {
  return JP_AFFECTED.has(v.jp);
}

export async function fetchNotableVulnerabilities(): Promise<NotableVulnerabilities> {
  const path = "/api/v1/vulnerabilities/notable";
  const r = await fetch(path, { credentials: "same-origin" });
  if (!r.ok) throw new Error(`HTTP ${r.status}: ${path}`);
  return r.json() as Promise<NotableVulnerabilities>;
}

/** 階層・日本関連だけの絞り込み (tier が null なら全階層)。階層順は API の並びを保つ。 */
export function filterVulns(cards: VulnItem[], tier: VulnTier | null, japanOnly: boolean): VulnItem[] {
  return cards.filter((v) => (tier === null || v.tier === tier) && (!japanOnly || isJapanRelated(v)));
}
