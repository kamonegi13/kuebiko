// 「脅威状況」画面の純粋な変換ロジック (既存 API の結果から 5 節のビューモデルを組む)。
import type { PostureCard } from "../../api/jpci";
import type { SpotlightSummary } from "../../api/spotlight";
import type { SynthesisEvent, SynthesisResponse } from "../../api/types";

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

/** 姿勢ボード: 4 カ国 + 横断 × (事前配置 / 平時の水準超え)。どの問いも取りこぼさない。 */
export function buildPostureMatrix(questions: readonly PostureCard[]): PostureMatrixRow[] {
  const buckets: Record<MatrixRowKey, { prepos: PostureCard[]; baseline: PostureCard[] }> = {
    cn: { prepos: [], baseline: [] },
    kp: { prepos: [], baseline: [] },
    ru: { prepos: [], baseline: [] },
    ir: { prepos: [], baseline: [] },
    cross: { prepos: [], baseline: [] },
  };
  for (const q of questions) {
    const rk = classifyRowKey(q);
    const ck = classifyColKey(q);
    buckets[rk][ck].push(q);
  }
  const rows: PostureMatrixRow[] = [
    ...FOCUS_NATIONS.map((n) => ({
      key: n.code as MatrixRowKey,
      label: n.label,
      isNation: true,
      prepos: buckets[n.code].prepos,
      baseline: buckets[n.code].baseline,
    })),
    {
      key: "cross",
      label: "横断 (金銭目的・破壊妨害・諜報)",
      isNation: false,
      prepos: buckets.cross.prepos,
      baseline: buckets.cross.baseline,
    },
  ];
  return rows.filter((r) => r.isNation || r.prepos.length > 0 || r.baseline.length > 0);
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

/** 現況の axes_evidence から国名に言及する関連事案を抽出 (段 1: 既存構造化フィールドの簡易照合)。 */
export function extractRelatedSynthesisEvents(
  nationCode: FocusNation["code"],
  synthesis: SynthesisResponse | undefined,
  limit = 6,
): SynthesisEvent[] {
  const nation = FOCUS_NATIONS.find((n) => n.code === nationCode);
  if (!nation || !synthesis?.axes_evidence) return [];
  const seen = new Set<string>();
  const out: SynthesisEvent[] = [];
  for (const entries of Object.values(synthesis.axes_evidence)) {
    for (const ev of entries) {
      const hay = `${ev.label ?? ""} ${ev.summary ?? ""}`;
      const hit = nation.aliases.some((alias) =>
        alias.length <= 1 ? false : hay.includes(alias),
      );
      if (!hit) continue;
      const key = `${ev.label}|${ev.summary}`;
      if (seen.has(key)) continue;
      seen.add(key);
      out.push(ev);
      if (out.length >= limit) return out;
    }
  }
  return out;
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
