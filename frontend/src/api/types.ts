import type { TimeCoverage } from "../utils/timeVocab";
// Backend (Python) との型同期。openapi-typescript 自動生成は将来の improvement。

import type { SourceBasis } from "./spotlight";

// アクター・ミッション脅威評価 (docs/actor_mission_threat_design.md)。
// tier=null は「未評価 (データ不足)」— Watch (評価済み低位) と区別する。
// 90d 固定窓で server 計算 (UI の表示窓と独立、辞書には保存しない)。
export interface ActorThreat {
  tier: "critical" | "high" | "moderate" | "watch" | null;
  tier_rule: string;
  relevance_band: number; // 0-3
  capability_band: "high" | "medium" | "low" | "unknown";
  activity_state: "spiking" | "active" | "quiet" | "dormant";
  relevance_factors: string[];
  capability_factors: string[];
  activity_factors: string[];
  coverage_note: string | null;
}

export interface ActorBrief {
  actor_id: string;
  canonical: string;
  aliases: string[];
  nation: string;
  family: string;
  mitre_group: string;
  // 実体種別 (Actors Stage 5): group=攻撃グループ / organization=国家機関 / contractor=請負
  kind: "group" | "organization" | "contractor";
  sponsor_org: string | null;
  total_articles: number;
  daily_counts: number[];
  sparkline: string;
  is_new: boolean;
  is_spike: boolean;
  spike_ratio: number | null;
  is_quiet_waking: boolean;
  japan_targeted_count: number;
  last_seen_iso: string;
  // Phase Diamond-Axes: socio-political 軸 = この actor の意図分布 [(intent, count), ...]
  top_intents: [string, number][];
  // ③ SIR 連携: この actor が該当する enabled SIR の id 群 (UI バッジ/優先用)
  matched_pir_ids: string[];
  // ミッション脅威評価 (/threats 系 endpoint のみ添付。undefined = 添付なし、
  // null = 評価対象外 (organization/contractor) or 評価障害)
  threat?: ActorThreat | null;
}

export interface ActorActivity extends ActorBrief {
  sponsor: string;
  description: string;
  top_sectors: [string, number][];
  top_countries: [string, number][];
  top_cves: string[];
  top_ttps: string[];
  // Phase Diamond: Capability + Infrastructure 軸
  top_malware_families: [string, number][];
  top_tools: [string, number][];
  top_iocs_ip: [string, number][];
  top_iocs_domain: [string, number][];
  top_iocs_hash: [string, number][];
  top_iocs_url: [string, number][];
}

export interface ActorArticle {
  article_id: string;
  title: string;
  url: string;
  feed_title: string;
  importance: string;
  created_at: string;
  posted_channel: string;
  // Phase Diamond-Axes: incident 単位の 2 軸
  socio_political_intent: string | null;
  intent_confidence?: string | null;
  technical_axis_summary: string | null;
  // 発生日 (粒度反映: "2026-10-19" / "2026-10" / "2026-10-19頃")。報道日の写し・無しは null。
  event_date_label?: string | null;
  event_state?: "occurred" | "month_only" | "reported_only" | "unknown";
}

export interface ActorRelations {
  family_members: [string, number][];
  cooccur_actors: [string, number][];
  related_campaigns: string[];
}

export interface ActorCveMeta {
  kev: boolean;
  tier: string | null;
  jp: string;
}

export interface ActorJpciSector {
  id: string;
  label: string;
}

export interface ActorDetail {
  actor_id: string;
  found: boolean;
  cve_meta?: Record<string, ActorCveMeta>;
  jpci_sectors?: ActorJpciSector[];
  activity?: ActorActivity;
  relations?: ActorRelations;
  recent_articles?: ActorArticle[];
  timeline_daily?: [string, number][];
  // 時間軸トグル: 発生時刻 (event_date) 系列 + カバレッジ。報道時刻 timeline_daily と切替え、
  // アクターの実際の活動年代 (作戦史) を dated subset で復元 (過去事象に偏る・1y+ で効く)。
  timeline_event?: [string, number][];
  timeline_coverage?: TimeCoverage;
  // 発生日を日に置けない記事 (発生日なし・報道日のみ・月のみ) の日次系列 (報道時刻で配置)。
  timeline_event_undated?: [string, number][];
  // 既知 TTP (Actor 辞書由来の knowledge、"T1566 Phishing" 形式)。
  // 観測 top_ttps との突き合わせ (既知外ハイライト) に使う
  known_ttps?: string[];
  // 配下グループ rollup (organization のみ): [actor_id, canonical, count, sparkline]
  child_groups?: [string, string, number, string][];
}

export interface DiscoveryPanel {
  new_actors: ActorBrief[];
  spiking_actors: ActorBrief[];
  waking_actors: ActorBrief[];
  unknown_bucket_count: number;
}

export interface FamilyInfo {
  nation: string;
  label: string;
  description: string;
}

export interface SnapshotResponse {
  lookback_days: number;
  families: Record<string, FamilyInfo>;
  nations: string[];
  filters: Record<string, string>;
  actor_lookup: Record<string, string>;
  discovery: DiscoveryPanel;
  actors_count: number;
}

export interface ThreatsResponse {
  actors: ActorBrief[];
  discovery: DiscoveryPanel;
}

export interface PMESIIIncident {
  title: string;
  url: string;
  feed_title: string;
  importance: string | null;
  created_at: string;
}

export interface PMESIICard {
  axis_id: string;
  display: string;
  // 供給劣化 (baseline 比 <20% への崩落 = 「事象なし」でなく計測の欠損)。旧レコード互換で optional
  is_degraded?: boolean;
  total_current: number;
  total_baseline_avg: string;
  spike_ratio_label: string;
  is_spike: boolean;
  is_new: boolean;
  top_sectors: { label: string; count: number }[];
  top_countries: { label: string; count: number }[];
  recent_incidents: PMESIIIncident[];
  related_actors: number;
}

export interface PMESIISynthesisContext {
  kind: "daily" | "weekly";
  headline: string;
  weight_section: string;
  period_start: string;
  period_end: string;
  generated_at: string;
  article_count: number;
  truncated?: boolean;
  truncated_note?: string;
}

export interface PMESIIResponse {
  cards: PMESIICard[];
  lookback_hours: number;
  baseline_weeks: number;
  non_empty_count: number;
  focused_axis: string;
  synthesis: PMESIISynthesisContext | null;
}

// 国家中心 情勢ボード (National Situation Board): サイバー↔地政学を国家で相関。
export interface SituationRecent {
  article_id: string;
  title: string;
  url: string;
  importance: string | null;
  intent: string | null;
  date: string | null;
}

export interface SituationFace {
  total: number;
  // cyber 攻撃者面=その国の攻撃主体 (国家機関・APT 群を問わず) / 標的面=攻撃元アクター
  actors?: { actor_id: string; label: string; count: number }[];
  sectors?: { sector: string; label: string; count: number }[]; // 標的面のみ (狙われた分野)
  intents: { intent: string; count: number }[];
  domains: { axis: string; label: string; count: number }[]; // PMESII 足場 (内訳)
  recent: SituationRecent[];
  // 攻撃者面のみ: この国に帰属する辞書内アクター数。0 件表示の意味分離に使う
  // (追跡対象外 vs 追跡中だが窓内に主題帰属の攻勢記事なし)
  tracked_actor_count?: number;
}

export interface SituationResponse {
  nation: string;
  label: string;
  window_days: number | null;
  cyber: SituationFace | null; // 攻撃者レンズ: その国が主体のサイバー攻勢 (主題帰属済み)
  cyber_mention: SituationFace | null; // 言及レンズ: 帰属なしサイバー言及 (i_cyber×当事国×actor無し、政策/態勢中心)
  cyber_target: SituationFace | null; // 標的レンズ: その国が受けている脅威 (victim_country)
  geopolitical: SituationFace | null;
  // 時間軸トグル: 報道時刻系列 (cyber/geopol) + 発生時刻系列 (cyber_event/geopol_event)
  // + カバレッジ (発生日付き dated / total、うち窓内 event_in_window)。
  tempo: {
    buckets: string[];
    cyber: number[];
    geopol: number[];
    cyber_event: number[];
    geopol_event: number[];
    coverage: TimeCoverage;
  };
}

export interface NationOption {
  iso: string;
  label: string;
  role: "home" | "adversary" | "allied" | "other"; // セレクタの役割グループ分け (home=自国)
  cyber: number;
  cyber_target: number;
  geopol: number;
  total: number;
}

export interface NationsResponse {
  nations: NationOption[];
}

export interface SynthesisLatest {
  headline: string;
  weight_section: string;
  chain_section: string;
  cog_section: string;
  spillover_section: string;
  pir_section: string;
  period_start: string;
  period_end: string;
  generated_at: string;
  article_count: number;
  llm_model: string;
  truncated?: boolean;
  truncated_note?: string;
}

export interface SynthesisEvent {
  label: string;
  summary: string;
  article_ids?: string[];
  source_basis?: SourceBasis; // S1: 出典基盤の確度
}

// S2: 分析トレードクラフト (ICD 203) — トンネル視を防ぐメタ分析
export interface Tradecraft {
  leading_assessment?: string;
  alternatives?: string[];
  key_assumptions?: string[];
  indicators?: string[];
  // 構造的矯正: 注入信号への明示応答 (出典割引 / FC2予測整合 / 鮮度判定)
  source_caveat?: string;
  forecast_alignment?: string;
  freshness_note?: string;
  // B(2): 予測 + 前期予測の採点 (的中率 calibration)
  forecasts?: { claim: string; horizon: string; confidence: string }[];
  forecast_scorecard?: { claim: string; verdict: string; reason: string }[];
  // 証拠駆動 synthesis (SYNTHESIS_GROUNDED) の canonical estimate (ACH/証拠/確度のトレーサビリティ)
  grounded_estimate?: GroundedEstimate;
  // 冒頭総括の構造化データ (SYNTHESIS_OVERALL_ASSESSMENT=1)。脅威状況とダッシュボードで共有。
  overall_assessment?: SynthesisOverall;
}

export interface GroundedEvidence {
  article_id: string;
  source_tier: string;
  attribution_basis: string;
  excerpt: string;
  polarity: string; // supports / contradicts / neutral (leading 仮説基準)
}

export interface GroundedHypothesisScore {
  hypothesis: string;
  consistent: number;
  inconsistent: number;
  verdict: string; // leading / viable / refuted / unscored
}

export interface GroundedJudgment {
  id: string;
  claim: string;
  domain: string;
  leading_hypothesis: string;
  confidence: string; // high / moderate / low
  confidence_basis: string;
  hypotheses: GroundedHypothesisScore[];
  evidence: GroundedEvidence[];
  key_assumptions: string[];
  missing_evidence: string[];
  indicators: string[];
  adversarial_refuted: boolean;
  adversarial_note: string;
  // 割当のみで ACH 未評価の記事数 (状態分離 2026-07-16)。旧レコードには無い。
  unassessed_count?: number;
  // 台帳現在値 overlay (2026-07-25): 射影は生成時点の凍結スナップショットのため、
  // API が最新 revision の現在値を併記する。differs=true なら台帳が是正済み。
  ledger_now?: {
    rev: number;
    leading_hypothesis: string;
    confidence: string;
    updated_at: string;
    differs: boolean;
  };
}

export interface GroundedEstimate {
  period_type: string;
  judgments: GroundedJudgment[];
  model: string;
  considered_count?: number; // ノミネート時に考慮した記事プール総数 (接地数とは別)
}

export interface SynthesisResponse {
  period_type: "daily" | "weekly" | "monthly";
  has_data: boolean;
  latest?: SynthesisLatest;
  axes_evidence?: Record<string, SynthesisEvent[]>;
  tradecraft?: Tradecraft;
}

export interface SynthesisByNationJudgment {
  id: string;
  claim: string;
  domain: string;
  leading_hypothesis: string;
  confidence: string;
  confidence_basis: string;
  evidence_count: number;
  indicators: string[];
  missing_evidence: string[];
  matched_via: "anchor" | "evidence" | "none";
  ledger_now?: {
    rev: number;
    leading_hypothesis: string;
    confidence: string;
    updated_at: string;
    differs: boolean;
  };
}

export interface SynthesisByNationEvent {
  axis: string;
  label: string;
  summary: string;
  article_ids: string[];
  matched_via: "evidence" | "text" | "none";
}

export interface SynthesisByNationBucket {
  iso: string;
  label: string;
  judgments: SynthesisByNationJudgment[];
  events: SynthesisByNationEvent[];
}

export interface SynthesisOverallPattern {
  label: string;
  count: number;
  s3: number;
}

export interface SynthesisOverallDelta {
  label: string;
  current: number;
  previous: number | null;
  direction: "up" | "down" | "flat" | "none";
  word: string;
}

export interface SynthesisOverallEntity {
  category: "actor" | "vector";
  key: string;
  label: string;
  status: "new" | "returning";
}

export interface SynthesisOverallStandingMove {
  question: string;
  move: string;
  confidence: string;
  answer: string;
}

export interface SynthesisOverall {
  version: number;
  confidence: string;
  confidence_label: string;
  total: number;
  previous_total: number | null;
  comparable: boolean;
  previous_note: string;
  s3: number;
  japan: number;
  japan_s3: number;
  top_patterns: SynthesisOverallPattern[];
  deltas: SynthesisOverallDelta[];
  new_entities: SynthesisOverallEntity[];
  returning_entities: SynthesisOverallEntity[];
  history_windows: number;
  pattern_note: string;
  entity_note: string;
  japan_note: string;
  standing_moves: SynthesisOverallStandingMove[];
}

export interface SynthesisByNationResponse {
  period_type: "daily" | "weekly" | "monthly";
  has_data: boolean;
  latest?: {
    headline: string;
    chain_section: string;
    spillover_section: string;
    period_start: string;
    period_end: string;
    generated_at: string;
    article_count: number;
    llm_model: string;
    overall?: SynthesisOverall;
  };
  nations: Record<"cn" | "kp" | "ru" | "ir" | "cross", SynthesisByNationBucket>;
}

// Phase 6 過去参照 (Retrospect / time-machine)。
export interface RetrospectSynthesis {
  headline: string;
  weight_section: string;
  chain_section: string;
  cog_section: string;
  spillover_section: string;
  pir_section: string;
  article_count: number;
  generated_at: string;
  truncated?: boolean;
  truncated_note?: string;
}

export interface RetrospectArticle {
  article_id: string;
  title: string;
  url: string;
  importance: string | null;
  category: string | null;
  socio_political_intent: string | null;
  intent_confidence?: string | null;
  created_at: string | null;
}

// その週の週次深掘りダイジェスト本文 (weekly_recaps 永続化、job id: weekly-recap)
export interface RetrospectRecap {
  period_label: string;
  recap_text: string;
  candidate_count: number;
  generated_at: string;
}

export interface RetrospectResponse {
  weeks_ago: number;
  period: { start: string; end: string; label: string };
  synthesis: RetrospectSynthesis | null;
  recap: RetrospectRecap | null;
  top_articles: RetrospectArticle[];
  top_actors: { value: string; count: number }[];
  has_data: boolean;
}

// ブリーフ閲覧時の補足コンテキスト (時間軸統合 P2/P3): 閲覧時計算、配信物には焼き込まない
export interface BriefContextResponse {
  window_label: string;
  top_actors: { value: string; count: number }[];
  // 同じ 24h に発火した情勢の兆候 (台帳の I&W)。古い写しには無い
  fired_indicators?: { situation_id: string; title: string; indicator: string; note: string; scored_at: string }[];
}

export interface WsEvent {
  type: string;
  payload: Record<string, unknown>;
}

// W1 (通知再設計): 日次ブリーフ (朝刊/夕刊) の Web 通読。
export interface DailyBriefSource {
  title: string;
  url: string;
}

export interface BriefSynthesisSection {
  key: string;
  label: string;
  text: string;
}

export interface BriefTradecraft {
  leading_assessment?: string;
  alternatives?: string[];
  key_assumptions?: string[];
  indicators?: string[];
  source_caveat?: string;
  freshness_note?: string;
}

export interface BriefSynthesisPayload {
  headline: string;
  sections: BriefSynthesisSection[];
  tradecraft: BriefTradecraft | null;
}

export interface BriefPirMatch {
  title: string;
  url: string;
  importance: string; // high / medium / low
  feed: string;
  tier: string; // official / social / その他
}

export interface BriefPirSection {
  title: string;
  total: number;
  summary: string;
  matches: BriefPirMatch[];
}

// 構造化 payload (2026-07-12): Web はテキストでなく構造から描画する。旧行は null。
/** 段D: 常設の問いへの答え (朝ブリーフ、src/digest/pir_brief.py)。 */
export interface PirBriefMove {
  at: string;
  delta_type: string;
  label: string;
  reason: string;
  /** 24 時間に同じ種類・同じ理由の改訂が重なった回数 */
  count: number;
}

export interface PirBriefQuestion {
  situation_id: string;
  question: string;
  claim: string;
  confidence: string;
  moves: PirBriefMove[];
  fired_indicators: string[];
  missing_evidence: string[];
  days_since_evidence: number | null;
  open_indicators: number;
}

export interface PirBriefPayload {
  headline: string;
  total: number;
  moved_count: number;
  unassessed: number;
  window_hours: number;
  moved: PirBriefQuestion[];
  still: PirBriefQuestion[];
}

/** 高脅威の安全網 (2026-10-02): alert に流れなかった high の脅威。旧行には無い。 */
export interface HighThreatItem {
  article_id: string;
  title: string;
  category: string;
  category_label: string;
  url: string;
  is_japan: boolean;
}

export interface HighThreatsPayload {
  total: number;
  items: HighThreatItem[];
}

export interface BriefAlertEvent {
  event_id: string;
  headline: string;
  articles: number;
  is_japan: boolean;
}

export interface BriefAlertDigest {
  counts: Partial<Record<"alert" | "vuln" | "japan_watch", number>>;
  events: BriefAlertEvent[];
  event_total: number;
}

export interface DailyBriefPayload {
  /** 旧行 (段D 以前) と夕刊には無い */
  pir_brief?: PirBriefPayload | null;
  high_threats?: HighThreatsPayload | null;
  synthesis: BriefSynthesisPayload | null;
  pir: BriefPirSection[];
  alert_digest?: BriefAlertDigest | null;
  other_channels?: Partial<Record<"alert" | "japan_watch", number>> | null;
}

export interface DailyBrief {
  id: number;
  slot: string; // 'morning' (朝刊) / 'evening' (夕刊)
  period_label: string;
  title: string;
  bluf: string;
  summary: string;
  section_count: number;
  sources: DailyBriefSource[];
  payload: DailyBriefPayload | null;
  generated_at: string;
}

/** 一覧サイドバー用の軽量メタ (本文なし)。本文は /daily-briefs/{id} で選択時に取得 */
export type DailyBriefMeta = Pick<
  DailyBrief,
  "id" | "slot" | "period_label" | "title" | "section_count" | "generated_at"
>;

export interface DailyBriefMetasResponse {
  briefs: DailyBriefMeta[];
}

export interface DailyBriefDetailResponse {
  brief: DailyBrief;
}

export interface DailyBriefsResponse {
  briefs: DailyBrief[];
}

// 分析チャット (2026-07-12): 自然言語 → データツール実行 → 接地回答。
export interface AssistantTurn {
  role: "user" | "assistant";
  content: string;
}

export interface AssistantToolRun {
  tool: string;
  args: Record<string, unknown>;
  summary: string;
}

export interface AssistantChatResponse {
  answer: string;
  tools: AssistantToolRun[];
  model: string;
}
