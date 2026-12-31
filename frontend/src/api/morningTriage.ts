async function getJson<T>(path: string): Promise<T> {
  const r = await fetch(path, { credentials: "same-origin" });
  if (!r.ok) throw new Error(`HTTP ${r.status}: ${path}`);
  return r.json() as Promise<T>;
}

export interface TriageCard {
  article_id: string;
  title: string;
  url: string;
  feed_title: string;
  importance: string;
  posted_channel: string;
  event_ts: string;
  theatre: string;
  lanes: string[];
  reason_tags: string[];
  priority_rank: number;
}

export interface LaneBucket {
  cap: number;
  total: number;
  overflow: number;
  items: TriageCard[];
}

export interface TheatreWatchRow {
  theatre: string;
  label_ja: string;
  recent_count: number;
  baseline_90d_weekly_avg: number;
  baseline_coverage_days: number;
}

export interface MorningTriageResponse {
  generated_at: string;
  window_hours: number;
  today_must_read: Record<"A1" | "A2" | "A3" | "A4", LaneBucket>;
  pir_highlights: LaneBucket;
  theatre_watch: TheatreWatchRow[];
  note: string;
}

export const morningTriageApi = {
  get: (hours = 24) =>
    getJson<MorningTriageResponse>(`/api/v1/dashboard/morning-triage?hours=${hours}`),
};
