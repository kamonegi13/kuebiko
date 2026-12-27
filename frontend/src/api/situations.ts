// 情勢台帳 (Situation Ledger) API client。read-only (書込は synthesis run のみ)。

async function getJson<T>(path: string): Promise<T> {
  const r = await fetch(path, { credentials: "same-origin" });
  if (!r.ok) throw new Error(`HTTP ${r.status}: ${path}`);
  return r.json() as Promise<T>;
}

// delta_type → 日本語ラベル。render 時は vocab "delta_type" (vocabLabel) を SSoT に解決する。
// この静的マップは未移行の JpCiBoardPage (board posture カード) の後方互換でのみ残置。
// delta_type は backend 配信 vocab (delta_type) へ移行済み。静的マップを再生しないこと。

export interface SituationRevision {
  rev: number;
  claim: string;
  claim_type: string;
  leading_hypothesis: string;
  confidence: string;
  confidence_basis: string;
  hypotheses: { hypothesis: string; consistent: number; inconsistent: number; verdict: string }[];
  assumptions: string[];
  missing: string[];
  indicators: string[];
  implication: string;
  delta_type: string;
  delta_note: string;
  created_at: string;
}

export interface SituationSummary {
  kind?: string; // event / standing (常設情報要求)
  // 台帳の型 (2026-09-27): actor = 主題アクターを追う (自動では閉じない) / campaign = 期間と標的で区切られた活動
  track?: string | null;
  situation_id: string;
  title: string;
  domain: string;
  status: string;
  pir_ids: string[];
  opened_at: string;
  last_evidence_at: string;
  evidence_count: number;
  event_count?: number;
  // ACH が引用した証拠件数。未引用は read_not_cited_count (読了・未引用) と unread_count (未読) に分ける。
  assessed_count?: number;
  read_not_cited_count?: number;
  unread_count?: number;
  salience: number;
  latest: SituationRevision | null;
}

export interface SituationEvidence {
  article_id: string;
  polarity: string;
  attribution_basis: string;
  excerpt: string;
  source_tier: string;
  added_at: string;
  assigned_by: string;
  // 状態分離: 未読 (read_at 空) / 読了・未引用 (read_at あり・assessed_at 空) / 引用済み (assessed_at あり)。
  // polarity/excerpt は assessed_at が入っている行でのみ有意 (割当だけの行を「中立の証拠」と混同しない)。
  read_at?: string;
  assessed_at?: string;
  article_title?: string;
  article_url?: string;
}

export interface SituationRelation {
  a_id: string;
  b_id: string;
  rel_type: string;
  basis: string;
  other_title: string;
}

export interface SituationDetail {
  situation: {
    situation_id: string;
    title: string;
    domain: string;
    status: string;
    anchors: string[];
    pir_ids: string[];
    opened_at: string;
    last_evidence_at: string;
  };
  revisions: SituationRevision[];
  evidence: SituationEvidence[];
  relations: SituationRelation[];
}

export interface ArticleSituation {
  situation_id: string;
  title: string;
  status: string;
  track: string;
  polarity: string; // 評価済みのときだけ (supports / contradicts / neutral)。未評価は空
}

export const situationsApi = {
  byArticle: (articleId: string) =>
    getJson<{ situations: ArticleSituation[] }>(
      `/api/v1/situations/by-article/${encodeURIComponent(articleId)}`,
    ),
  list: (status = "active,dormant") =>
    getJson<{ situations: SituationSummary[]; total: number }>(
      `/api/v1/situations?status=${encodeURIComponent(status)}`,
    ),
  detail: (id: string) => getJson<SituationDetail>(`/api/v1/situations/${encodeURIComponent(id)}`),
};
