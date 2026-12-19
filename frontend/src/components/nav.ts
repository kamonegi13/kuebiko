// 左サイドバー / TopBar 共通のナビ構成 (single source of truth)。
// IA: 概観 / インテリジェンス / コンテンツ / 運用 / 設定 の 5 グループ。
// Intel Graph の 4 タブ (synthesis/pmesii/threats/operations) は第一級項目へ昇格。

import { BookOpen, BookOpenText, Bookmark, Bug, CalendarClock, ClipboardCheck, Crosshair, HelpCircle, History, LayoutDashboard, Map, MessageSquareText, Newspaper, Rss, Scale, Settings, ShieldAlert, Users, Workflow } from "lucide-react";

// lucide の LucideIcon 型は公開 export されていないため icon 値から型を取り出す
// (全 icon が同一の ForwardRefExoticComponent 型)。
export type IconComponent = typeof LayoutDashboard;

export interface NavLink {
  href: string;
  label: string;
  Icon: IconComponent;
  // active 判定: exact 一致 or これらの prefix で前方一致
  exact?: string[];
  prefixes?: string[];
  // full instance 専用 (主目的が編集/操作のページ)。readonly instance (Cloudflare 公開)
  // では write が全て 403 のため、メニューに出さない (機能しない項目を見せない)。
  fullOnly?: boolean;
  /** 写し (Cloudflare Pages) に含める画面。**書き出したデータがある画面だけ** true。
   *
   *  ⚠ 印が無い画面を写しのナビに残すと、データが無いまま開いて読み込み中のまま
   *  固まる (2026-08-29 実測: 着地先のダッシュボードがこれで固まっていた)。
   *  写しへ画面を足すときは export_mirror.py の書き出しと必ず同時に印を付ける。 */
  mirror?: boolean;
  /** 同じ値を持つ隣り合う項目は、サイドバーでは 1 項目 (ラベル = この値) に束ね、
   *  ページ上部のタブ (TabGroupStrip) で切り替える。ルート (URL) は変えない。 */
  tabGroup?: string;
}

export interface NavGroup {
  title: string;
  items: NavLink[];
}

export const NAV_GROUPS: NavGroup[] = [
  {
    title: "概観",
    items: [
      { href: "/app", mirror: true, label: "ダッシュボード", Icon: LayoutDashboard, exact: ["/app", "/app/"], prefixes: ["/app/dashboard"] },
    ],
  },
  {
    title: "インテリジェンス",
    items: [
      // 脅威状況 (段 3): 旧 4 画面 (PIR / SIR / 現況 / 国家情勢) を 1 項目に統合。
      // 各ルートは詳細ページとして残し、アクティブ判定と写し判定に含める (Discord リンク・ブックマーク保護)。
      {
        href: "/app/threat-situation",
        mirror: true,
        label: "脅威状況",
        Icon: HelpCircle,
        exact: ["/app/intel", "/app/intel/"],
        prefixes: [
          "/app/threat-situation",
          "/app/questions",
          "/app/pir",
          "/app/intel/synthesis",
          "/app/intel/pmesii",
        ],
      },
      { href: "/app/intel/threats", mirror: true, tabGroup: "脅威", label: "脅威アクター", Icon: Crosshair, prefixes: ["/app/intel/threats"] },
      { href: "/app/map", mirror: true, tabGroup: "脅威", label: "脅威マップ", Icon: Map, prefixes: ["/app/map"] },
      { href: "/app/actors", mirror: true, tabGroup: "脅威", label: "アクター辞書", Icon: Users, prefixes: ["/app/actors"] },
      { href: "/app/jpci", mirror: true, label: "重要インフラ脅威", Icon: ShieldAlert, prefixes: ["/app/jpci"] },
      { href: "/app/vulnerabilities", mirror: true, label: "注目すべき脆弱性", Icon: Bug, prefixes: ["/app/vulnerabilities"] },
      // 振り返り (過去参照) はブリーフページの週次ビューに統合 (2026-07-25 時間軸統合)
      // 事象ニュース (2026-08-24 交代 → 2026-08-24 インテリジェンスへ移動)。
      // 同一事象の複数報道を束ね、**ツールが生成した**読み物。収集物そのものではなく
      // 生成された分析なので コンテンツ ではなく インテリジェンス に置く
      // (収集 = コンテンツ / 生成 = インテリジェンス の区分)。
      { href: "/app/eventnews", mirror: true, label: "事象ニュース", Icon: Newspaper, prefixes: ["/app/eventnews"] },
      // 分析チャット (2026-07-12): 自然言語でデータ照会 → 簡易レポート。
      // read-only ツールのみのため readonly instance でも利用可 (2026-07-19 allowlist 化)
      // 分析チャットは写しに入れない — LLM を都度呼ぶので、静止画では成立しない
      // (利用者と合意済。運用・設定も同じく Tier2 のみ)。
      { href: "/app/assistant", label: "分析チャット", Icon: MessageSquareText, prefixes: ["/app/assistant"] },
    ],
  },
  {
    title: "コンテンツ",
    items: [
      // 日次ブリーフ = 完成した配信物 (朝刊/夕刊) を読むページ。分析サーフェスではなく
      // コンテンツ (2026-07-12 ユーザー指摘で インテリジェンス → コンテンツ へ移動)。
      { href: "/app/daily-brief", mirror: true, tabGroup: "レポート", label: "ブリーフ・振り返り", Icon: BookOpen, prefixes: ["/app/daily-brief", "/app/retrospect"] },
      { href: "/app/deep-dive", mirror: true, tabGroup: "レポート", label: "週次深掘り", Icon: BookOpenText, prefixes: ["/app/deep-dive"] },
      // 収集した個々の記事を探す画面。生成物ではないので コンテンツ に残す
      // (事象ニュースは生成物なので インテリジェンス へ移動した)。
      { href: "/app/news", mirror: true, tabGroup: "ニュース検索", label: "ニュース検索", Icon: Newspaper, prefixes: ["/app/news", "/app/search", "/app/pivot"] },
      // ブックマーク・メモ / 購読ソース / Grok 関連は写しでは書き出さない
      // (個人の読書メモ・運用者の購読設定・取込経路は匿名公開の対象外)。
      { href: "/app/notes", tabGroup: "ニュース検索", label: "ブックマーク・メモ", Icon: Bookmark, prefixes: ["/app/notes"] },
    ],
  },
  {
    title: "運用",
    items: [
      // 死活監視ページは廃止 (設定・死活の画面統合 P4) — ダッシュボード widget と
      // 各対象画面 (情報フロー/購読ソース/モデルタブ) に統合。
      { href: "/app/schedule", fullOnly: true, tabGroup: "運用", label: "ジョブ管理", Icon: CalendarClock, prefixes: ["/app/schedule", "/app/runs"] },
      // 旧「履歴・インシデント」(2026-07-25 改名+移動): 実体はパイプライン処理ログ
      // (失敗/重複含む全記事 + run 監査導線) = 運用サーフェス。読む用途はニュース・検索へ。
      { href: "/app/history", tabGroup: "運用", label: "取込・処理履歴", Icon: History, prefixes: ["/app/history", "/app/run/"] },
      { href: "/app/intel/operations", fullOnly: true, tabGroup: "運用", label: "運用レビュー", Icon: ClipboardCheck, prefixes: ["/app/intel/operations"] },
    ],
  },
  {
    title: "設定",
    items: [
      // ナビ整理 (2026-07-26): マッチリスト・設定変更履歴は設定のタブへ統合、
      // STIX エクスポート (空一覧の死にページ) は廃止 (単記事 STIX は記事詳細のボタン)。
      // 新ページ追加の規約: グループ動詞との語彙一致・専用ページに足る厚み/頻度・
      // 実体が生きている、の 3 基準を満たさなければ既存ページのタブ/カードにする。
      { href: "/app/config", fullOnly: true, label: "設定", Icon: Settings, exact: ["/app/config"], prefixes: ["/app/prompts", "/app/config-history"] },
      // 配信ルール / チャンネルの編集・プレビューは情報フローに完全内蔵 (専用ページ廃止)。
      { href: "/app/flow", fullOnly: true, label: "情報フロー", Icon: Workflow, prefixes: ["/app/flow", "/app/match-lists"] },
      { href: "/app/subscriptions", label: "購読ソース", Icon: Rss, prefixes: ["/app/subscriptions"] },
    ],
  },
];

export const NAV_FLAT: NavLink[] = NAV_GROUPS.flatMap((g) => g.items);

// readonly instance (Cloudflare 公開) 向け: fullOnly 項目を除いた nav。
// hideFullOnly の判定は useRuntimeFlags.shouldHideFullOnly (readonly かつ未認証) が持つ。
// 認証済み (Tier1) では閲覧できるためメニューにも出す。
const MIRROR = import.meta.env.VITE_MIRROR === "1";

export function visibleNavGroups(hideFullOnly: boolean): NavGroup[] {
  // 絞り込みは **ここ 1 箇所** に集約する。サイドバーとコマンドパレットで別々に
  // 判定すると、片方に写していない画面が残って読み込み中で固まる。
  if (MIRROR) return mirrorNavGroups();
  if (!hideFullOnly) return NAV_GROUPS;
  return NAV_GROUPS.map((g) => ({ ...g, items: g.items.filter((it) => !it.fullOnly) })).filter(
    (g) => g.items.length > 0,
  );
}

/** 同じ tabGroup の隣り合う項目を 1 項目に束ねる (サイドバー用)。
 *  束ねた項目は先頭の href・Icon を使い、ラベルは tabGroup、active 判定は全メンバーの和集合。
 *  束ねる相手が 1 つしか残らないとき (readonly で fullOnly が隠れた等) は元の項目のまま。
 *  ルートは変えない — 兄弟への切り替えはページ上部の TabGroupStrip が受け持つ。 */
export function collapseTabGroups(items: NavLink[]): NavLink[] {
  const out: NavLink[] = [];
  let i = 0;
  while (i < items.length) {
    const head = items[i];
    let j = i + 1;
    while (head.tabGroup && j < items.length && items[j].tabGroup === head.tabGroup) j += 1;
    const run = items.slice(i, j);
    i = j;
    if (run.length === 1) {
      out.push(head);
      continue;
    }
    out.push({
      href: head.href,
      label: head.tabGroup ?? head.label,
      Icon: head.Icon,
      tabGroup: head.tabGroup,
      mirror: run.some((it) => it.mirror),
      fullOnly: run.every((it) => it.fullOnly),
      exact: run.flatMap((it) => it.exact ?? []),
      prefixes: run.flatMap((it) => it.prefixes ?? []),
    });
  }
  return out;
}

/** サイドバー用: 見える項目を tabGroup で束ねる。コマンドパレットは束ねない (全ページを探せる)。 */
export function visibleSidebarGroups(hideFullOnly: boolean): NavGroup[] {
  return visibleNavGroups(hideFullOnly).map((g) => ({ ...g, items: collapseTabGroups(g.items) }));
}

/** 現在のページと同じ tabGroup の、見える兄弟 (自分を含む)。2 つ未満なら空 (タブを出さない)。 */
export function tabSiblings(pathname: string, hideFullOnly: boolean): NavLink[] {
  const here = NAV_FLAT.find((it) => it.tabGroup && isActive(it, pathname));
  if (!here?.tabGroup) return [];
  const visible = new Set(visibleNavFlat(hideFullOnly).map((it) => it.href));
  const sibs = NAV_FLAT.filter((it) => it.tabGroup === here.tabGroup && visible.has(it.href));
  return sibs.length >= 2 ? sibs : [];
}

// 写し用: mirror 印のある項目だけを残す。fullOnly の絞り込みと同じ形。
export function mirrorNavGroups(): NavGroup[] {
  return NAV_GROUPS.map((g) => ({ ...g, items: g.items.filter((it) => it.mirror) })).filter(
    (g) => g.items.length > 0,
  );
}

/** 写しに含まれない path か。含まれないなら「写しに無い」と伝えて止める。 */
export function isOutsideMirror(pathname: string): boolean {
  return !NAV_FLAT.some((it) => it.mirror && isActive(it, pathname));
}

const FOLDED_THREAT_DETAIL_PREFIXES = [
  "/app/questions",
  "/app/pir",
  "/app/intel/synthesis",
  "/app/intel/pmesii",
];

/** 脅威状況へ畳んだ旧 4 画面 (詳細ページ) か。戻り導線の表示に使う。 */
export function isThreatSituationDetail(pathname: string): boolean {
  const p = normalize(pathname);
  if (p === "/app/intel") return true;
  return FOLDED_THREAT_DETAIL_PREFIXES.some((pre) => p === pre || p.startsWith(`${pre}/`));
}

/** 写しの着地先。ダッシュボードは写しに含める (ライブ widget を除いた固定レイアウト)。 */
export const MIRROR_HOME = "/app";

export function visibleNavFlat(hideFullOnly: boolean): NavLink[] {
  if (MIRROR) return mirrorNavGroups().flatMap((g) => g.items);
  return visibleNavGroups(hideFullOnly).flatMap((g) => g.items);
}

// readonly instance で遮断する fullOnly ページの path 判定 (App.tsx のルートガード用)。
// メニュー非表示 (visibleNavGroups) と同じ fullOnly 宣言を SSoT とし、直 URL でも
// ページを描画しない。API 側はサーバの _READ_ONLY_GET_DENYLIST が 403 で防御の実体。
export function isFullOnlyPath(pathname: string): boolean {
  return NAV_FLAT.some((it) => it.fullOnly && isActive(it, pathname));
}

// モバイル ボトムタブバー: 高頻度の 4 項目 + 「メニュー」(全 nav を drawer で開く)。
// 「メニュー」は href なし (onOpenMenu コールバックで sidebar drawer を開く)。
export const BOTTOM_NAV: NavLink[] = [
  { href: "/app", mirror: true, label: "ホーム", Icon: LayoutDashboard, exact: ["/app", "/app/"], prefixes: ["/app/dashboard"] },
  // モバイルの主導線も事象ニュース (読む画面)。記事一覧はメニューから辿る。
  { href: "/app/eventnews", mirror: true, label: "事象ニュース", Icon: Newspaper, prefixes: ["/app/eventnews"] },
  { href: "/app/threat-situation", mirror: true, label: "情勢", Icon: Scale, prefixes: ["/app/threat-situation", "/app/intel", "/app/questions", "/app/pir"] },
  { href: "/app/map", mirror: true, label: "マップ", Icon: Map, prefixes: ["/app/map"] },
];

/** モバイル下部タブ。写しでは写した画面だけ (サイドバーと同じ規則)。 */
export function visibleBottomNav(): NavLink[] {
  return MIRROR ? BOTTOM_NAV.filter((it) => it.mirror) : BOTTOM_NAV;
}

function normalize(p: string): string {
  return p.length > 1 ? p.replace(/\/$/, "") : p;
}

export function isActive(item: NavLink, pathname: string): boolean {
  const p = normalize(pathname);
  if (item.exact?.some((e) => normalize(e) === p)) return true;
  if (item.prefixes?.some((pre) => p === normalize(pre) || p.startsWith(`${normalize(pre)}/`))) return true;
  return false;
}

// 現在地に対応する nav item (TopBar の現在地ラベル用)。
export function findActive(pathname: string): NavLink | undefined {
  return NAV_FLAT.find((it) => isActive(it, pathname));
}

// 現在地の (グループ見出し, item)。breadcrumb 用。
export function findActiveWithGroup(pathname: string): { group: string; item: NavLink } | undefined {
  for (const g of NAV_GROUPS) {
    const item = g.items.find((it) => isActive(it, pathname));
    if (item) return { group: g.title, item };
  }
  return undefined;
}
