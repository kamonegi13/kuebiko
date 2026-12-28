import { fetchEventNewsStatic, fetchEventNewsDetailStatic } from "./mirrorStatic";
/** 事象ニュースの一覧行。裏取りは independent_sources で表す (member_count ではない)。 */
export interface EventNewsListItem {
  id: string;
  headline: string;
  preview: string;
  status: "new" | "updated" | "reinforced" | "dormant";
  change_kind: "add" | "correct" | null;
  importance: string;
  member_count: number;
  independent_sources: number;
  state_media_count: number;
  unclassified_sources: number;
  best_source_tier: string;
  first_reported_at: string;
  last_reported_at: string;
  current_version: number;
  has_news: boolean;
  /** 構成記事のうち最も強い日本との関係 (targeted > affected > mentioned)。未記録のみなら null。 */
  jp?: "targeted" | "affected" | "mentioned" | "none" | null;
  /** 構成記事のうち最良 (最小) の重要度 6 段階。1 件も記録が無ければ null (2026-10-04)。 */
  level?: number | null;
  /** 上記 level に対応する深刻さ (S3/S2/S1)。level が null なら null。 */
  severity?: "S3" | "S2" | "S1" | null;
  /** 構成記事に軸なし (severity=null) で strategic_weight='heavy' のものを 1 件でも
   *  含むか。旧 level_filter="notable" / include_strategic の client 側再現用 (2026-10-04)。 */
  strategic_weight_heavy_no_level?: boolean;
  /** 構成記事に関連性ありのものを 1 件でも含むか。relevant_only の client 側再現用
   *  (level の奇偶だけでは severity 無しのメンバーの関連性を再現できないため、2026-10-04)。 */
  relevant?: boolean;
}

export interface EventNewsFact {
  text: string;
  source_index: number;
  paragraph: number;
  /** 節の key (SECTION_KEYS)。2026-08-26 より前の版は持たない。 */
  section?: string;
  /** DA-06 / IN-07: 保存時の拡張欄 (日付・役割・行為の状態・相違種別・対向出典番号)。 */
  date?: string;
  date_role?: string;
  status?: "confirmed" | "attempted" | "claimed" | "suspected" | "unstated";
  kind?: string;
  source_b?: number;
}

export interface EventNewsMember {
  index: number;
  article_id: string;
  title: string;
  url: string;
  feed_title: string;
  source_tier: string;
  /** 発信者種別 (Grok/X の account_class)。空 = 未分類 / 非 X。 */
  account_class: string;
  published_at: string | null;
  summary: string;
  joined_at: string;
  contributed_new_facts: boolean;
  /** SF-34: 静的写しに記事詳細の束があるか (false なら出典 URL リンクへフォールバック)。 */
  has_detail?: boolean;
}

export interface EventNewsFacet {
  key: string;
  /** label = 表示名、vocab = 値のラベル解決に使う語彙名 (backend が指定)。 */
  label: string;
  vocab: string;
  values: { value: string; articles: number }[];
}

/** 記事画面の「Diamond / 判定」と同じ行を出すための集計。 */
export interface EventNewsJudgement {
  intent?: EventNewsFacet | null;
  intent_confidence?: { value: string; articles: number }[];
  texts?: { label: string; items: { text: string; source_index: number }[] }[];
  stance?: EventNewsFacet | null;
  victim_sector?: EventNewsFacet | null;
  victim_country?: EventNewsFacet | null;
  channel?: EventNewsFacet | null;
  category?: EventNewsFacet | null;
  pmesii?: { axis: string; articles: number }[];
}

/** 原記事から抽出済みのメタデータ (決定論の集約。LLM を通らない)。 */
export interface EventNewsMetadata {
  entities: {
    type: string;
    values: { value: string; articles: number }[];
    omitted: number;
    cvss?: Record<string, { score: number; severity: string }>;
    affected?: Record<string, { vendors: string[]; products: string[] }>;
  }[];
  subject_actors: { id: string; label: string; articles: number }[];
  facets: EventNewsFacet[];
  judgement: EventNewsJudgement;
}

export interface RelatedIdentifier {
  kind: string;
  value: string;
  sources: number[];
}

export interface EventNewsDetail {
  id: string;
  status: string;
  change_kind: string | null;
  importance: string;
  independent_sources: number;
  state_media_count: number;
  unclassified_sources: number;
  best_source_tier: string;
  first_reported_at: string;
  last_reported_at: string;
  news: {
    version: number;
    generated_at: string;
    model: string;
    headline: string;
    bluf: string;
    /** 拾い読み用の要点。公開面と同じ版を読むので中身は共通。 */
    key_points?: string[];
    facts: EventNewsFact[];
    discrepancies: EventNewsFact[];
    /** 原文が自ら付けた但し書き。 */
    caveats?: EventNewsFact[];
    unknowns: string[];
    dropped_lines: number;
    resolved_ids: number;
    /** 構成記事から抽出済みの固有情報 (CVE・アクター・マルウェア・被害組織・製品・ベンダ) のうち
     *  要約に書かれていないもの。機械的な文字列照合 (LLM なし)。照合対象が無ければ null。 */
    fidelity?: { checked: number; missing: { type: string; value: string }[] } | null;
    history: { version: number; generated_at: string }[];
  } | null;
  /** 構成記事に出てくるが生成本文に無い cve / cvss (IN-05)。 */
  related_identifiers?: RelatedIdentifier[];
  members: EventNewsMember[];
  /** 裏取りの内訳 = 媒体単位の tier 分布 (記事数ではない)。 */
  corroboration: { tier: string; media: number }[];
  metadata: EventNewsMetadata;
  /** 「別事象だが関連」(分割の由来)。parent = この事象が外れてきた本体。 */
  related: { parent: RelatedEvent | null; children: RelatedEvent[] };
  note: string;
}

export interface RelatedEvent {
  id: string;
  headline: string;
  member_count: number;
  last_reported_at: string;
}

async function get<T>(path: string): Promise<T> {
  const r = await fetch(path, { credentials: "same-origin" });
  if (!r.ok) throw new Error(`${r.status} ${r.statusText}`);
  return (await r.json()) as T;
}

/** 一覧の絞り込み。記事側の条件はニュース検索と同じ語彙 (同じ経路で解決される)。 */
export interface EventNewsQuery {
  limit?: number;
  offset?: number;
  importance?: string;
  search?: string;
  category?: string;
  channel?: string;
  /** 情報源 (feed_title)。記事側 facet をそのまま持ち上げる。 */
  feed?: string;
  actor?: string;
  cve?: string;
  malware?: string;
  intent?: string;
  pir?: string;
  affected_vendor?: string;
  entity_type?: string;
  entity_value?: string;
  /** 日本との関係: "targeted_affected"=標的・被害 / "mentioned"=言及以上。構成記事のいずれか
   *  1 件でも満たせばその事象を返す (事象 = 構成記事の OR)。 */
  jp?: "targeted_affected" | "mentioned";
  /** 重要度 6 段階による絞り込み (旧 1 本化 facet、後方互換のみ)。事象は構成記事のうち
   *  最良 (最小) の level で判定。"top"=重大のみ / "notable"=注意以上 /
   *  "relevant"=関連性ありのみ。**非推奨** — 新規コードは下の 3 独立 facet を使う。 */
  level_filter?: "top" | "notable" | "relevant";
  /** 深刻さ: ""(すべて) / "S3"(重大のみ) / "S2"(注意以上) / "S1"(参考以上)。 */
  min_severity?: "" | "S3" | "S2" | "S1";
  /** 関連性ありのみ (いずれかの構成記事が該当、深刻さの設定と独立)。 */
  relevant_only?: boolean;
  /** 政策・地政学を含める (min_severity 指定時のみ意味を持つ)。 */
  include_strategic?: boolean;
  /** 並び順。"level"=重要度 6 段階の高い順 (未記録は最後)。未指定=新着順 (既定)。 */
  sort?: "level";
  since_hours?: number;
  /** 事象固有: 独立媒体数の下限 (2 = 複数媒体が報じた事象のみ)。0 = 絞らない。 */
  min_independent_sources?: number;
  /** 事象固有: 生成済み (統合記事あり) だけに絞る。未指定 = 絞らない。 */
  has_news?: boolean;
  /** 事象固有: 状態 (new / updated / reinforced) のカンマ区切り。 */
  status?: string;
  /** 意味検索を併用する (言い換え・多言語を拾う)。既定 off。 */
  semantic?: boolean;
}

/** 写し (Cloudflare Pages) から読むか。ビルド時に決まる。
 *  **呼び手は分岐を知らない** — 画面に if を撒くと片方の経路だけ壊れても気付けない。 */
const MIRROR = import.meta.env.VITE_MIRROR === "1";

export function fetchEventNews(q: EventNewsQuery = {}) {
  // 写しはライブと同じ絞り込み・並び順・ページングをブラウザ側で適用する
  // (mirrorEventsFilter.ts)。意味検索 (semantic) は embedding 計算が要るため
  // 写しでは効かない — EventNewsPage.tsx がボタンを隠す。
  if (MIRROR) return fetchEventNewsStatic({ ...q, limit: q.limit ?? 50 });
  const p = new URLSearchParams({ limit: String(q.limit ?? 50) });
  if (q.offset) p.set("offset", String(q.offset));
  if (q.since_hours) p.set("since_hours", String(q.since_hours));
  if (q.min_independent_sources) p.set("min_independent_sources", String(q.min_independent_sources));
  // false も意味を持つ (未生成のみ) ため undefined とだけ区別する
  if (q.has_news !== undefined) p.set("has_news", String(q.has_news));
  if (q.semantic) p.set("semantic", "true");
  if (q.relevant_only) p.set("relevant_only", "1");
  if (q.include_strategic) p.set("include_strategic", "1");
  for (const k of [
    "importance", "search", "category", "channel", "feed", "actor", "cve",
    "malware", "intent", "pir", "affected_vendor", "entity_type", "entity_value", "status", "jp",
    "level_filter", "min_severity", "sort",
  ] as const) {
    const v = q[k];
    if (v) p.set(k, String(v));
  }
  return get<{ items: EventNewsListItem[]; note: string; scan_capped?: boolean }>(
    `/api/v1/eventnews?${p}`,
  );
}

export function fetchEventNewsDetail(id: string) {
  if (MIRROR) return fetchEventNewsDetailStatic(id);
  return get<EventNewsDetail>(`/api/v1/eventnews/${encodeURIComponent(id)}`);
}

/** 事象単位の memo / bookmark。記事単位のメモとは粒度が違う (事象は記事の集合)。 */
export interface EventNote {
  item_id: string;
  bookmarked: boolean;
  note: string;
  tags: string[];
  judgment: string;
  updated_at?: string | null;
}

/** 事象から導いた関係 (2026-09-27)。同じ出来事の関連 = 分類器 / 同じアクター = 主題アクターの共有 */
export interface DerivedEventRelation {
  item_id: string;
  headline: string;
  rel_type: string;
  label: string;
  role: "a" | "b"; // この事象が先 (a) か後 (b) か。包含は a = まとめの側
  basis: string[]; // 画面用の文言 (「被害組織: …」「攻撃者: …」)
  confidence: number | null; // 同じ出来事の関連の確率 (同じアクターは決定論なので null)
}

export function fetchEventRelations(itemId: string) {
  return get<{ relations: DerivedEventRelation[] }>(
    `/api/v1/eventnews/${encodeURIComponent(itemId)}/relations`,
  );
}

export function fetchEventNote(itemId: string) {
  return get<EventNote>(`/api/v1/event-notes/${encodeURIComponent(itemId)}`);
}

export async function saveEventNote(
  itemId: string,
  body: Pick<EventNote, "bookmarked" | "note" | "tags" | "judgment">,
): Promise<EventNote> {
  const r = await fetch(`/api/v1/event-notes/${encodeURIComponent(itemId)}`, {
    method: "PUT",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!r.ok) throw new Error(`${r.status} ${r.statusText}`);
  return (await r.json()) as EventNote;
}
