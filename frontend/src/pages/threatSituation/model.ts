// 「脅威状況」画面の純粋な変換ロジック (既存 API の結果から 5 節のビューモデルを組む)。
import type { PostureCard } from "../../api/jpci";
import type { SpotlightSummary } from "../../api/spotlight";
import type { SynthesisByNationJudgment } from "../../api/types";

export interface FocusNation {
  readonly code: "cn" | "kp" | "ru" | "ir";
  readonly iso: "CN" | "KP" | "RU" | "IR";
  readonly label: string;
  readonly aliases: readonly string[];
  readonly dedicatedPirId: string;
}

export const FOCUS_NATIONS: readonly FocusNation[] = [
  { code: "cn", iso: "CN", label: "中国", aliases: ["中国", "CN", "中"], dedicatedPirId: "pir_china_apt" },
  { code: "kp", iso: "KP", label: "北朝鮮", aliases: ["北朝鮮", "KP", "DPRK", "朝"], dedicatedPirId: "pir_dprk_apt" },
  { code: "ru", iso: "RU", label: "ロシア", aliases: ["ロシア", "RU", "露"], dedicatedPirId: "pir_russia_apt" },
  { code: "ir", iso: "IR", label: "イラン", aliases: ["イラン", "IR"], dedicatedPirId: "pir_iran_apt" },
];

export const FALLBACK_SIR_ID = "pir_critical_infra";

export type MatrixRowKey = "cn" | "kp" | "ru" | "ir" | "cross";
export type MatrixColKey = "prepos" | "baseline";

export interface PostureMatrixRow {
  readonly key: MatrixRowKey;
  readonly label: string;
  readonly isNation: boolean;
  readonly prepos: readonly PostureCard[];
  readonly baseline: readonly PostureCard[];
}

export interface WatchIndicatorItem {
  readonly kind: "fired" | "open";
  readonly indicator: string;
  readonly situationId: string;
  readonly nation: string;
  readonly nationLabel: string;
  readonly question: string;
  readonly moved: boolean;
}

export interface ResolvedCountrySpotlight {
  readonly item: SpotlightSummary | null;
  readonly isFallback: boolean;
  readonly note: string;
}

function classifyRowKey(card: PostureCard): MatrixRowKey {
  const n = card.nation.trim().toLowerCase();
  if (n === "cn" || n === "kp" || n === "ru" || n === "ir") return n;
  return "cross";
}

function classifyColKey(card: PostureCard): MatrixColKey {
  const text = `${card.situation_id} ${card.question}`;
  if (text.includes("prepos") || text.includes("事前配置")) return "prepos";
  return "baseline";
}

export interface CrossThreatItem {
  readonly card: PostureCard;
  readonly categoryLabel: string;
}

function classifyThreatLabel(q: PostureCard): string {
  const text = q.question;
  if (text.includes("金銭")) return "金銭目的";
  if (text.includes("破壊") || text.includes("妨害")) return "破壊・妨害";
  if (text.includes("諜報") || text.includes("情報窃取")) return "諜報・情報窃取";
  return q.nation_label || "横断";
}

/** 姿勢ボード: 重点 4 カ国 × (事前配置 / 平時の水準超え)。横断 3 問は別枠で表示する。 */
export function buildPostureMatrix(questions: readonly PostureCard[]): PostureMatrixRow[] {
  const buckets: Record<FocusNation["code"], { prepos: PostureCard[]; baseline: PostureCard[] }> = {
    cn: { prepos: [], baseline: [] },
    kp: { prepos: [], baseline: [] },
    ru: { prepos: [], baseline: [] },
    ir: { prepos: [], baseline: [] },
  };
  for (const q of questions) {
    const rk = classifyRowKey(q);
    if (rk === "cross") continue;
    const ck = classifyColKey(q);
    buckets[rk][ck].push(q);
  }
  return FOCUS_NATIONS.map((n) => ({
    key: n.code as MatrixRowKey,
    label: n.label,
    isNation: true,
    prepos: buckets[n.code].prepos,
    baseline: buckets[n.code].baseline,
  }));
}

/** 横断の脅威タイプ別 (日本に対する 金銭目的 / 破壊・妨害 / 諜報・情報窃取)。 */
export function extractCrossCuttingThreats(
  questions: readonly PostureCard[],
): CrossThreatItem[] {
  const ORDER: Record<string, number> = {
    "金銭目的": 0,
    "破壊・妨害": 1,
    "諜報・情報窃取": 2,
  };
  return questions
    .filter((q) => classifyRowKey(q) === "cross")
    .map((card) => ({ card, categoryLabel: classifyThreatLabel(card) }))
    .sort((a, b) => {
      const oa = ORDER[a.categoryLabel] ?? 9;
      const ob = ORDER[b.categoryLabel] ?? 9;
      if (oa !== ob) return oa - ob;
      return a.card.situation_id.localeCompare(b.card.situation_id);
    });
}

/** 今週見る兆候: 全問を横断して発火を先に、次に未発火を重複なく上位 limit 件抽出。 */
export function pickTopIndicators(
  questions: readonly PostureCard[],
  movedIds: ReadonlySet<string>,
  limit = 5,
): WatchIndicatorItem[] {
  const seen = new Set<string>();
  const out: WatchIndicatorItem[] = [];
  const norm = (s: string) => s.replace(/\s+/g, "").trim();

  const tryPush = (item: WatchIndicatorItem): boolean => {
    const k = `${item.kind}:${norm(item.indicator)}`;
    if (!norm(item.indicator) || seen.has(k)) return false;
    seen.add(k);
    out.push(item);
    return out.length >= limit;
  };

  // 動いた問いを優先して並べる
  const ordered = [...questions].sort((a, b) => {
    const ma = movedIds.has(a.situation_id) ? 0 : 1;
    const mb = movedIds.has(b.situation_id) ? 0 : 1;
    if (ma !== mb) return ma - mb;
    return a.situation_id.localeCompare(b.situation_id);
  });

  // 1) 発火済み (fired_indicators + status === "hit")
  for (const q of ordered) {
    const moved = movedIds.has(q.situation_id);
    for (const f of q.fired_indicators) {
      if (
        tryPush({
          kind: "fired",
          indicator: f,
          situationId: q.situation_id,
          nation: q.nation,
          nationLabel: q.nation_label || q.nation.toUpperCase(),
          question: q.question,
          moved,
        })
      ) {
        return out;
      }
    }
    for (const ind of q.indicators) {
      if (ind.status !== "hit") continue;
      if (
        tryPush({
          kind: "fired",
          indicator: ind.indicator,
          situationId: q.situation_id,
          nation: q.nation,
          nationLabel: q.nation_label || q.nation.toUpperCase(),
          question: q.question,
          moved,
        })
      ) {
        return out;
      }
    }
  }

  // 2) 未発火 (status === "open")
  for (const q of ordered) {
    const moved = movedIds.has(q.situation_id);
    for (const ind of q.indicators) {
      if (ind.status !== "open") continue;
      if (
        tryPush({
          kind: "open",
          indicator: ind.indicator,
          situationId: q.situation_id,
          nation: q.nation,
          nationLabel: q.nation_label || q.nation.toUpperCase(),
          question: q.question,
          moved,
        })
      ) {
        return out;
      }
    }
  }

  return out;
}

/** 国 → Spotlight の対応。専用 SIR が無ければ防衛・政府・重要インフラ標的 (pir_critical_infra) を注記つきで返す。 */
export function resolveCountrySpotlight(
  nationCode: FocusNation["code"],
  items: readonly SpotlightSummary[],
): ResolvedCountrySpotlight {
  const nation = FOCUS_NATIONS.find((n) => n.code === nationCode);
  if (!nation) return { item: null, isFallback: false, note: "" };

  const byId = items.find((it) => it.pir_id === nation.dedicatedPirId);
  if (byId) return { item: byId, isFallback: false, note: "" };

  const byTitle = items.find((it) => it.pir_title.includes(nation.label));
  if (byTitle) return { item: byTitle, isFallback: false, note: "" };

  const fallback = items.find((it) => it.pir_id === FALLBACK_SIR_ID) ?? null;
  if (fallback) {
    return {
      item: fallback,
      isFallback: true,
      note: `${nation.label}専用の SIR は未定義のため、${fallback.pir_title} の要旨を表示しています`,
    };
  }
  return {
    item: null,
    isFallback: false,
    note: `${nation.label}に対応する Spotlight はまだありません`,
  };
}

/** 国の問い (2 問を基本とする) を取り出す。 */
export function questionsForNation(
  questions: readonly PostureCard[],
  nationCode: FocusNation["code"],
): PostureCard[] {
  return questions
    .filter((q) => q.nation.trim().toLowerCase() === nationCode)
    .sort((a, b) => a.situation_id.localeCompare(b.situation_id));
}

const CONF_RANK: Record<string, number> = { high: 0, moderate: 1, low: 2 };

export interface ConfidenceCounts {
  readonly high: number;
  readonly moderate: number;
  readonly low: number;
}

/** 判定を確度 (high → moderate → low) → 根拠件数の降順で並べる (元の配列は変更しない)。 */
export function sortJudgmentsByPriority(
  judgments: readonly SynthesisByNationJudgment[],
): SynthesisByNationJudgment[] {
  return [...judgments].sort((a, b) => {
    const ra = CONF_RANK[a.confidence] ?? 3;
    const rb = CONF_RANK[b.confidence] ?? 3;
    if (ra !== rb) return ra - rb;
    if (b.evidence_count !== a.evidence_count) return b.evidence_count - a.evidence_count;
    return a.id.localeCompare(b.id);
  });
}

/** 確度別の判定件数を数える。 */
export function countJudgmentsByConfidence(
  judgments: readonly SynthesisByNationJudgment[],
): ConfidenceCounts {
  let high = 0;
  let moderate = 0;
  let low = 0;
  for (const j of judgments) {
    if (j.confidence === "high") high += 1;
    else if (j.confidence === "moderate") moderate += 1;
    else low += 1;
  }
  return { high, moderate, low };
}

/** 先頭 1 文 (要点リード) と残りの本文に分ける。句点が無い場合は全文を lead とする。 */
export function splitLeadSentence(text: string): { readonly lead: string; readonly rest: string } {
  const flat = text.trim();
  if (!flat) return { lead: "", rest: "" };
  const idx = flat.indexOf("。");
  if (idx < 0 || idx === flat.length - 1) return { lead: flat, rest: "" };
  return {
    lead: flat.slice(0, idx + 1).trim(),
    rest: flat.slice(idx + 1).trim(),
  };
}
