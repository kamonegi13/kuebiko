// SIR Spotlight API client。

async function getJson<T>(path: string): Promise<T> {
  const r = await fetch(path, { credentials: "same-origin" });
  if (!r.ok) throw new Error(`HTTP ${r.status}: ${path}`);
  return r.json() as Promise<T>;
}

async function postJson<T>(path: string, body: unknown): Promise<T> {
  const r = await fetch(path, {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!r.ok) {
    const text = await r.text();
    throw new Error(`HTTP ${r.status}: ${text}`);
  }
  return r.json() as Promise<T>;
}

export type SpotlightPeriod = "daily" | "rolling7" | "weekly" | "monthly";

export interface SourceBasis {
  confidence: "high" | "medium" | "low";
  best_tier: "official" | "research" | "news" | "social" | "state_media" | "unknown";
  source_count: number;
  has_official_authority: boolean;
  social_only: boolean;
  reason: string;
}

export interface KeyEvent {
  article_id: string;
  title: string;
  url: string;
  feed_title: string;
  importance: string;
  published_at: string;
  /** 本文の [N] の番号 (生成時の候補の番号)。旧行は null/欠落 */
  ref?: number | null;
  source_basis: SourceBasis;
}

export interface SpotlightSummary {
  pir_id: string;
  pir_title: string;
  period_type: string;
  period_start: string;
  period_end: string;
  headline: string;
  outlook: string;
  key_events: KeyEvent[];
  article_count: number;
  llm_model: string;
  generated_at: string;
  caveats?: string[];
  unknowns?: string[];
  is_stale?: boolean;
  matches_in_window?: number | null;
}

export interface SpotlightListResponse {
  period_type: string;
  items: SpotlightSummary[];
}

// 既定は rolling7 (毎日作り直す直近 7 日)。週次は最大 7 日古いので既定に据えない。
// ⚠ 呼出側で期間を**上書きしない**こと。2026-08-29 の日次化で weekly の生成は止まって
// おり、固定していた 2 画面が 18 日前を表示していた (2026-09-16 発見)。
export const SPOTLIGHT_DEFAULT_PERIOD: SpotlightPeriod = "rolling7";
export const spotlightApi = {
  list: (period_type: SpotlightPeriod = "rolling7") =>
    getJson<SpotlightListResponse>(`/api/v1/spotlight?period_type=${period_type}`),
  get: (pir_id: string, period_type: SpotlightPeriod = "rolling7") =>
    getJson<SpotlightSummary>(`/api/v1/spotlight/${encodeURIComponent(pir_id)}?period_type=${period_type}`),
  regenerate: (pir_id: string, period_type: SpotlightPeriod = "rolling7", model?: string) =>
    postJson<SpotlightSummary>(`/api/v1/spotlight/${encodeURIComponent(pir_id)}/regenerate`, {
      period_type,
      model,
    }),
};
