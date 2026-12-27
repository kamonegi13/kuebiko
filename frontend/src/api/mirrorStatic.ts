// 運用画面の「写し」からの読み取り (Cloudflare Pages 配信用)。
//
// Mac に到達できないときの継続が目的。ライブの代わりではなく **その時点の写し**で、
// 書き出しは scripts/export_ops_mirror.py が稼働中の API を叩いて作る。
//
// ⚠ 呼び手は経路を知らない。分岐は各 api/*.ts の入口 1 箇所に置き、画面側に
//    if を撒かない (片方の経路だけ壊れても気付けなくなる)。
import type { ArticleFeedResponse } from "./articles";
import type { EventNewsDetail, EventNewsListItem, EventNewsQuery } from "./eventnews";
import { filterMirrorEvents, type MirrorEventNewsItem } from "./mirrorEventsFilter";
import { createShardResolver, shardPath, type MirrorItemResult, type ShardCounts, type ShardKind } from "./mirrorShards";

/** 書き出したデータの置き場 (ページの基底に対する相対)。 */
import { STATIC_TTL_MS, ttlCached } from "./ttlCache";

const DATA_BASE = import.meta.env.VITE_MIRROR_DATA || "/data";

/** 写しの素性。画面はこれを読んで「○○時点の写し」を常時出す。
 *  無いとライブと見分けが付かず、いつの情報を見ているか判断できない。 */
export interface MirrorMeta {
  generated_at: string;
  kind: "ops-mirror";
  window_days: number;
  /** 記事本文を含むか。false なら詳細の body は空文字で、
   *  「取得に失敗した」ではなく「写していない」を意味する。 */
  with_bodies: boolean;
  counts: { articles: number; eventnews: number };
  /** 事象が上限で切れているか (ファイル数の予算)。true のとき window_days 全体は載っていない。 */
  events_truncated?: boolean;
  /** 載っている事象のうち最も古い最終報道時刻。切れているとき、ここより前の事象は無い。 */
  events_oldest_reported_at?: string | null;
  /** 詳細の束の数 (2026-11-28〜)。無い写しは詳細が 1 件 1 ファイル。 */
  shards?: ShardCounts;
}

async function getJson<T>(path: string): Promise<T> {
  const r = await fetch(`${DATA_BASE}${path}`, { credentials: "same-origin" });
  if (!r.ok) throw new Error(`${r.status} ${r.statusText}`);
  return (await r.json()) as T;
}

/** id → ファイル名 (実装は mirrorShards.ts の 1 箇所。書き出し側 `_safe_name` と同じ規則)。 */
export { fileName } from "./mirrorShards";

/** 無い・JSON でない (静的配信は無い path に index.html を 200 で返す) なら null。 */
async function getJsonOrNull(path: string): Promise<unknown | null> {
  const r = await fetch(`${DATA_BASE}${path}`, { credentials: "same-origin" });
  if (!r.ok || !(r.headers.get("content-type") || "").includes("json")) return null;
  return r.json();
}



// 期限付きで握る。無期限だと画面が取り直しても通信が起きず、再読込するまで
// 古いままになる (2026-08-29 に公開サイトで実際に起きた)。
const loadMeta = ttlCached(() => getJson<MirrorMeta>("/meta.json"), STATIC_TTL_MS);
const loadArticles = ttlCached(
  () => getJson<ArticleFeedResponse>("/articles.json"),
  STATIC_TTL_MS,
);
const loadEvents = ttlCached(
  () => getJson<{ items: MirrorEventNewsItem[] }>("/eventnews.json"),
  STATIC_TTL_MS,
);

interface EventSearchShardBundle {
  items: { id: string; item: string }[];
}

/** SF-30: 事象の検索用テキスト束 (shards/eventnews-search/*.json) を最初の検索時に全束読む。 */
const loadEventSearchTexts = ttlCached(async (): Promise<Map<string, string>> => {
  const counts = (await loadMeta()).shards;
  const count = counts?.["eventnews-search"] ?? 0;
  const map = new Map<string, string>();
  if (count <= 0) return map;
  const bundles = await Promise.all(
    Array.from({ length: count }, (_, i) =>
      getJsonOrNull(shardPath("eventnews-search", i)) as Promise<EventSearchShardBundle | null>,
    ),
  );
  for (const bundle of bundles) {
    if (!bundle?.items) continue;
    for (const entry of bundle.items) {
      if (typeof entry.item === "string") {
        map.set(entry.id, entry.item);
      }
    }
  }
  return map;
}, STATIC_TTL_MS);

const resolveItem = createShardResolver({
  loadShardCounts: async () => (await loadMeta()).shards,
  fetchJson: getJsonOrNull,
  ttlMs: STATIC_TTL_MS,
});

/** 記事・事象の詳細を写しから引く (束 → 旧 1 件 1 ファイル)。無ければ found=false。 */
export function fetchMirrorItem(kind: ShardKind, id: string): Promise<MirrorItemResult> {
  return resolveItem(kind, id);
}

/** 詳細を引き、無ければ従来の静的配信と同じ「404 Not Found」で失敗させる。 */
async function requireItem<T>(kind: ShardKind, id: string): Promise<T> {
  const r = await resolveItem(kind, id);
  if (!r.found) throw new Error("404 Not Found");
  return r.item as T;
}

/** 写しの素性を読む。 */
export function fetchMirrorMeta(): Promise<MirrorMeta> {
  return loadMeta();
}



/** 記事一覧。**絞り込みはブラウザ側で行う** — 写しは 1 ファイルなので、
 *  条件ごとに別ファイルを持つと組み合わせ爆発する。 */
export async function fetchArticlesStatic(limit = 200): Promise<ArticleFeedResponse> {
  const all = await loadArticles();
  return { articles: all.articles.slice(0, limit), count: all.count };
}

export async function fetchArticleDetailStatic(articleId: string): Promise<unknown> {
  return requireItem<unknown>("articles", articleId);
}



/** 絞り込み・並び順・ページングはブラウザ側で行う (mirrorEventsFilter.ts)。
 *  writeQuery/readQuery (EventNewsPage.tsx) が作る query をそのまま渡せる。
 *  scan_capped は「走査を打ち切った」ことを示すライブ側の事情。写しには無い。 */
export async function fetchEventNewsStatic(
  q: EventNewsQuery = {},
): Promise<{ items: EventNewsListItem[]; note: string; scan_capped?: boolean }> {
  const [all, searchTexts] = await Promise.all([
    loadEvents(),
    q.search?.trim() ? loadEventSearchTexts() : Promise.resolve(undefined),
  ]);
  return filterMirrorEvents(all.items, q, searchTexts);
}

export async function fetchEventNewsDetailStatic(id: string): Promise<EventNewsDetail> {
  return requireItem<EventNewsDetail>("eventnews", id);
}
