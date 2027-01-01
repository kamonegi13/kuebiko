import type { PublicNewsItem } from "../api/publicNews";

export interface PortalAllocation {
  featured: PublicNewsItem[];
  latest: PublicNewsItem[];
  byCategory: Record<string, PublicNewsItem[]>;
}

export interface PortalAllocationInput {
  featuredPool: readonly PublicNewsItem[];
  latestPool: readonly PublicNewsItem[];
  categories: readonly string[];
  categoryPools: Readonly<Record<string, readonly PublicNewsItem[]>>;
  featuredCount: number;
  latestCount: number;
  categoryCount: number;
}

/**
 * ホーム面 (`Portal`) の表示項目を純関数で重複排除して割り当てる。
 *
 * 優先順: 注目 (featured) -> 新着 (latest) -> 各カテゴリ棚 (backend 順)。
 * - 描画中の外部ミューテーションを行わず、入力から決定論的に結果を構築する。
 * - 内容カテゴリ棚 (`japan` 以外) では代表カテゴリ一致を優先する。
 * - 上位枠と重複して候補が不足しても既出記事は戻さず、少ない件数のまま返す。
 */
export function allocatePortalItems(input: PortalAllocationInput): PortalAllocation {
  const seen = new Set<string>();

  const featured: PublicNewsItem[] = [];
  for (const item of input.featuredPool) {
    if (featured.length >= input.featuredCount) break;
    if (seen.has(item.id)) continue;
    seen.add(item.id);
    featured.push(item);
  }

  const latest: PublicNewsItem[] = [];
  for (const item of input.latestPool) {
    if (latest.length >= input.latestCount) break;
    if (seen.has(item.id)) continue;
    seen.add(item.id);
    latest.push(item);
  }

  const byCategory: Record<string, PublicNewsItem[]> = {};
  for (const key of input.categories) {
    const pool = input.categoryPools[key] ?? [];
    const unseen = pool.filter((item) => !seen.has(item.id));
    const ordered =
      key === "japan"
        ? unseen
        : [
            ...unseen.filter((item) => !item.category || item.category === key),
            ...unseen.filter((item) => Boolean(item.category) && item.category !== key),
          ];
    const picked: PublicNewsItem[] = [];
    for (const item of ordered) {
      if (picked.length >= input.categoryCount) break;
      if (seen.has(item.id)) continue;
      seen.add(item.id);
      picked.push(item);
    }
    byCategory[key] = picked;
  }

  return { featured, latest, byCategory };
}
