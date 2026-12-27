// アドバンスド (写し) の詳細を束 (shards) から引く (2026-11-28)。
//
// 記事・事象の詳細は 1 件 1 ファイルではなく、id のハッシュで決めた束に入っている
// (Pages の 1 デプロイ 20,000 ファイルの上限が窓を縛っていたため)。書き出し側は
// scripts/export_mirror.py の shard_index / shard_relpath / build_shards で、
// ⚠ ここと **同じ規則** でなければ引けない (束の数は meta.json の `shards` で受け取る)。
//
// 束の数を持たない古い写し (meta に shards が無い) は従来の 1 件 1 ファイルを引く。

/** id → 32 桁のハッシュ。書き出し側 export_mirror.py `_safe_name` と **同じ規則**。
 *  記事 id は URL をそのまま使う経路があるため、ハッシュに落として桁を揃える。 */
export async function fileName(id: string): Promise<string> {
  const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(id));
  return [...new Uint8Array(buf)]
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("")
    .slice(0, 32);
}

export type ShardKind = "articles" | "eventnews" | "eventnews-search";

/** meta.json の束の数 (種類ごと)。 */
export type ShardCounts = Partial<Record<ShardKind, number>>;

/** id → 束の番号 (sha256 の先頭 8 桁 mod 束数)。export_mirror.py `shard_index` と対。 */
export async function shardIndex(id: string, count: number): Promise<number> {
  return parseInt((await fileName(id)).slice(0, 8), 16) % count;
}

/** 束の置き場 (データの基底からの相対)。export_mirror.py `shard_relpath` と対。 */
export function shardPath(kind: ShardKind, index: number): string {
  return `/shards/${kind}/${String(index).padStart(3, "0")}.json`;
}

interface ShardBundle {
  items: { id: string; item: unknown }[];
}

/** 引いた結果。束にも旧ファイルにも無ければ found=false (= 写しに無い)。 */
export type MirrorItemResult = { found: true; item: unknown } | { found: false };

export interface ShardResolverDeps {
  /** 束の数を返す (meta.json の `shards`)。無ければ旧形式 (1 件 1 ファイル)。 */
  loadShardCounts: () => Promise<ShardCounts | undefined>;
  /** データの基底からの相対 path の JSON を取る。無い・JSON でなければ null。 */
  fetchJson: (relPath: string) => Promise<unknown | null>;
  /** 束を握る時間 (ミリ秒)。束はまとめて書き出されるので一覧と同じ期限でよい。 */
  ttlMs: number;
}

/** 詳細の引き方を組み立てる。束は path ごとに期限付きで握る (同じ束の別の id は通信しない)。 */
export function createShardResolver(
  deps: ShardResolverDeps,
): (kind: ShardKind, id: string) => Promise<MirrorItemResult> {
  const held = new Map<string, { at: number; pending: Promise<unknown | null> }>();

  function loadShard(relPath: string): Promise<unknown | null> {
    const now = Date.now();
    const hit = held.get(relPath);
    if (hit && now - hit.at <= deps.ttlMs) return hit.pending;
    const pending = deps.fetchJson(relPath);
    // 失敗・欠けた束は握らない (握ると再読込まで見つからないままになる)
    pending.then(
      (v) => {
        if (v === null && held.get(relPath)?.pending === pending) held.delete(relPath);
      },
      () => {
        if (held.get(relPath)?.pending === pending) held.delete(relPath);
      },
    );
    held.set(relPath, { at: now, pending });
    return pending;
  }

  return async (kind, id) => {
    const counts = await deps.loadShardCounts();
    const count = counts?.[kind];
    if (!count || count <= 0) {
      // 古い写し: 1 件 1 ファイル
      const legacy = await deps.fetchJson(`/${kind}/${await fileName(id)}.json`);
      return legacy === null ? { found: false } : { found: true, item: legacy };
    }
    const bundle = (await loadShard(shardPath(kind, await shardIndex(id, count)))) as
      | ShardBundle
      | null;
    const hit = bundle?.items?.find((x) => x.id === id);
    return hit ? { found: true, item: hit.item } : { found: false };
  };
}
