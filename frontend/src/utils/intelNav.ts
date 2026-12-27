// 実体間 cross-navigation の SSoT (single source of truth)。
// Intel Graph タブバー撤去後、ビュー移動は左 nav と同じ pathname 遷移 (/app/intel/<tab>) に
// 一本化する。各 call site が href / 遷移先を手書きせずここ経由にすることで、「どの実体を
// どのサーフェスに飛ばすか」を一元管理し、リンク切れ・id 落ち・行き先のばらつきを防ぐ。
//
// 同一ページ内の選択 (脅威アクタータブの actor 一覧、アクター辞書の table など) は従来どおり
// filters の in-place 選択 / drawer を使う。ここは cross-page 遷移リンク専用。

import type { UiMode } from "../hooks/useCapability";

export type ActiveIntelTab = "threats" | "operations";

// ── Intel ビュー (threats / operations) ──
export function intelHref(tab: ActiveIntelTab): string {
  return `/app/intel/${tab}`;
}
export function goToIntel(tab: ActiveIntelTab): void {
  window.location.href = intelHref(tab);
}

// ── 脅威状況 (旧 synthesis / pmesii / questions / pir の統合先) ──
export function nationHref(iso?: string): string {
  return iso ? `/app/threat-situation?nation=${encodeURIComponent(iso)}` : "/app/threat-situation";
}
export function basisHref(period?: "daily" | "weekly"): string {
  return period
    ? `/app/threat-situation?view=basis&period=${encodeURIComponent(period)}`
    : "/app/threat-situation?view=basis";
}
export function sirListHref(): string {
  return "/app/threat-situation?view=sir";
}
export function sirHref(id: string): string {
  return `/app/threat-situation?view=sir&pir=${encodeURIComponent(id)}`;
}

// ── アクター ──
// 既定 = 観測ビュー (脅威アクタータブ)。記事・関係・共起を見る分析文脈はこちら。
// /app/intel/threats#actor=<id> は filters が初回ロード時にも消費し当該 actor を選択する。
export function actorHref(actorId: string): string {
  return `/app/intel/threats#actor=${encodeURIComponent(actorId)}`;
}
export function goToActor(actorId: string): void {
  window.location.href = actorHref(actorId);
}
// 辞書ビュー (全件表)。旧 /app/actors は /app/intel/threats?mode=table へ転送される。
export function actorDictHref(actorId: string): string {
  return `/app/intel/threats?mode=table&actor=${encodeURIComponent(actorId)}`;
}
// アクター逆引き。静的版は事象ニュースの逆引きへ、運用版はニュース検索の逆引きへ飛ばす (SF-07)。
export function actorPivotHref(actorId: string, mode: UiMode): string {
  const qs = `pivot_type=actor&pivot_value=${encodeURIComponent(actorId)}`;
  return mode === "static" ? `/app/eventnews?${qs}` : `/app/news?${qs}`;
}

// 脅威マップビュー (独立ページ /app/map、指定アクターの被害国強調 + 期間引継ぎ)。
export function threatMapHref(actorId?: string, days?: number | string): string {
  const sp = new URLSearchParams();
  if (actorId) sp.set("actor", actorId);
  if (days != null && String(days) !== "") sp.set("days", String(days));
  const qs = sp.toString();
  return qs ? `/app/map?${qs}` : "/app/map";
}

// ── 状況台帳 (situation) ──
// 実体ページ (アクター辞書の関連情勢等) から台帳の個別 situation への着地 (C-lite)。
// filters.parseHash が situation param で ledger ビューを強制し、LedgerView が
// mount 時に該当カードを展開してスクロールする。
export function situationHref(situationId: string): string {
  return `/app/threat-situation?view=basis&sub=review#situation=${encodeURIComponent(situationId)}`;
}
