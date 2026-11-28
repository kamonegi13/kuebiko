import { describe, expect, test, vi } from "vitest";

import { createShardResolver, shardIndex, shardPath, type ShardCounts } from "./mirrorShards";

// 書き出し側 (scripts/export_mirror.py の shard_index) で計算した値。
// ここがずれると、詳細が「見つからない」形で表に出る。
const PY_VECTORS: [string, number, number][] = [
  ["https://example.com/a?token=x", 64, 32],
  ["ev-123", 15, 79],
  ["記事", 99, 131],
];

function deps(files: Record<string, unknown>, counts: ShardCounts | undefined) {
  const fetchJson = vi.fn(async (p: string) => (p in files ? files[p] : null));
  return {
    fetchJson,
    resolve: createShardResolver({
      loadShardCounts: async () => counts,
      fetchJson,
      ttlMs: 60_000,
    }),
  };
}

describe("詳細の束 (shards)", () => {
  test.each(PY_VECTORS)("束の番号は書き出し側と同じ (%s)", async (id, i128, i160) => {
    expect(await shardIndex(id, 128)).toBe(i128);
    expect(await shardIndex(id, 160)).toBe(i160);
  });

  test("束の置き場は 3 桁で埋める", () => {
    expect(shardPath("eventnews", 7)).toBe("/shards/eventnews/007.json");
  });

  test("束から id の詳細を返す", async () => {
    const { resolve } = deps(
      { "/shards/eventnews/079.json": { items: [{ id: "ev-123", item: { headline: "h" } }] } },
      { eventnews: 160 },
    );
    expect(await resolve("eventnews", "ev-123")).toEqual({ found: true, item: { headline: "h" } });
  });

  test("束に無い id は見つからない (found=false)", async () => {
    const { resolve } = deps(
      { "/shards/eventnews/079.json": { items: [{ id: "other", item: {} }] } },
      { eventnews: 160 },
    );
    expect(await resolve("eventnews", "ev-123")).toEqual({ found: false });
  });

  test("束そのものが無い (静的配信の取りこぼし) も見つからない扱い", async () => {
    const { resolve } = deps({}, { eventnews: 160 });
    expect(await resolve("eventnews", "ev-123")).toEqual({ found: false });
  });

  test("同じ束の別の id は通信しない", async () => {
    const { resolve, fetchJson } = deps(
      {
        "/shards/articles/015.json": {
          items: [
            { id: "ev-123", item: 1 },
            { id: "x", item: 2 },
          ],
        },
      },
      { articles: 128 },
    );
    await resolve("articles", "ev-123");
    await resolve("articles", "ev-123");
    expect(fetchJson).toHaveBeenCalledTimes(1);
  });

  test("束の数を持たない古い写しは 1 件 1 ファイルを引く", async () => {
    const { resolve } = deps(
      { "/articles/c974b88f34943ce4c4250c7e06b5dba9.json": { title: "旧" } },
      undefined,
    );
    expect(await resolve("articles", "ev-123")).toEqual({ found: true, item: { title: "旧" } });
    expect(await resolve("articles", "missing")).toEqual({ found: false });
  });
});
