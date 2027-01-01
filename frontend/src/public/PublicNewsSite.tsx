// 公開ニュースサイト (匿名 = Tier0 が見る唯一の画面)。
//
// 分析者向けの AppShell (サイドバー・タブ・操作系) は出さない。読み手ができるのは
// 「読む / カテゴリで絞る / 検索する / 開く / 出典へ辿る」だけ。
//
// **一覧に出すのは「何の話か」だけ** (カテゴリ → 見出し → 要約 → 日付)。
// 媒体数・出典名・裏取りの内訳は分析者向けの情報なので **開いてから**見せる
// (2026-08-25 利用者指摘:「何件が報道などは最初から見られる必要はない」)。
//
// 画像は持っていないので、写真ではなく **文字の大きさと余白**で階層をつくる。

import { useEffect, useRef, useState } from "react";
import { useQueries, useQuery, keepPreviousData } from "@tanstack/react-query";
import { ExternalLink, Search, ChevronLeft, Sun, Moon } from "lucide-react";
import {
  fetchPublicNews,
  fetchPublicNewsDetail,
  type PublicCitation,
  type PublicNewsItem,
  type PublicNewsRevision,
} from "../api/publicNews";
import { formatJstDate, relativeFromNow } from "../utils/date";
import { citeDates } from "../utils/citeDate";
import { vocabLabel } from "../hooks/useVocab";
import { staticCategoryLabels } from "../api/publicNewsStatic";
import { PublicErrorBoundary } from "./PublicErrorBoundary";
import { Drawer } from "../components/Drawer";
import { SiteSwitch } from "../components/SiteSwitch";
import { categoryColor } from "./categoryColors";
import { allocatePortalItems } from "./portalLayout";
import { buildSections } from "./sections";

const PAGE_SIZE = 24;
const FEATURED_COUNT = 3;
// トップに出す件数。多すぎると「入口」でなく一覧になってしまう
/** 開いたままのタブを更新する間隔。**一覧だけでなくトップページも更新する** —
 *  主導線であるトップが古いまま残ると、更新されていないサイトに見える
 *  (2026-08-26 利用者指摘)。記事詳細は開いている間に書き換わると読みにくいので除く。 */
const REFETCH_MS = 10 * 60 * 1000;

const PORTAL_LATEST_COUNT = 6;
const PORTAL_CATEGORY_COUNT = 4;
// 上位枠 (注目 3 + 新着 6 + 先行カテゴリ 4x3 = 21) と重複しても最下段カテゴリが枯渇しない取得上限
const PORTAL_CATEGORY_POOL_LIMIT = 24;
/** 公開面の基底パス。
 *
 * 運用者の PC で配信するとき (`/app/news`) と、Cloudflare Pages で配信するとき
 * (`/news`) で変わる。**経路の組み立てはすべてここを通す** — 直書きすると
 * 配信先を変えたときに一部のリンクだけ壊れる。 */
const HOME_PATH = import.meta.env.VITE_PUBLIC_BASE || "/app/news";

/** カテゴリの表示名。どの category を束ねるかの定義も表示名も backend が持つ。
 *
 * 静的配信 (Cloudflare Pages) では語彙 API を読めないので、書き出しに同梱された
 * ラベルを使う。**入れ忘れると内部 key がそのまま画面に出る**
 * (2026-08-26 実測: タブが vuln / incident_breach と英語で表示された)。 */
function categoryLabel(key: string): string {
  if (!key) return "";
  return (
    staticCategoryLabels[key] ||
    vocabLabel("category_group", key) ||
    vocabLabel("category", key) ||
    key
  );
}

type Route =
  | { kind: "home" }
  | { kind: "latest" }
  | { kind: "category"; key: string }
  | { kind: "detail"; id: string };

/** 基底パスから経路の正規表現を組む (基底を直書きしない)。 */
function routePattern(suffix: string): RegExp {
  const base = HOME_PATH.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  return new RegExp(`^${base}${suffix}/?$`);
}

function parseRoute(): Route {
  const p = window.location.pathname;
  // 廃止済みの旧 URL (/map および ?country=...) はホームへ転送する (Track 1A)
  if (routePattern("/map").test(p)) return { kind: "home" };
  if (new URLSearchParams(window.location.search).has("country")) return { kind: "home" };
  if (routePattern("/latest").test(p)) return { kind: "latest" };
  const cat = routePattern("/c/([^/]+)").exec(p);
  if (cat) return { kind: "category", key: decodeURIComponent(cat[1]) };
  const detail = routePattern("/([^/]+)").exec(p);
  return detail ? { kind: "detail", id: decodeURIComponent(detail[1]) } : { kind: "home" };
}

/** 背後に出す面。詳細は「一覧の上に重なる」ので、その一覧が何かを決める。
 *
 * ⚠ 詳細のときは **開く前に見ていた面** を渡すこと。URL だけから推測すると、
 * 新着やカテゴリの一覧から記事を開いたときに背景がトップページへ差し替わり、
 * 別コンポーネントなので**先頭から描き直される** (2026-08-27 利用者報告:
 * 「ドロワーを出すと背景が一番上に戻る」)。閉じると一覧に戻るため位置が復帰し、
 * スクロールロックの不具合に見えるが、実体は背景の取り違え。 */
function isPortal(route: Route, backdrop?: Route): boolean {
  const surface = route.kind === "detail" ? (backdrop ?? route) : route;
  if (surface.kind === "home") return true;
  if (surface.kind !== "detail") return false;
  // 開いた元が分からない詳細 (直リンク) だけ URL から推測する
  const q = new URLSearchParams(window.location.search);
  return !q.get("q");
}

function navigate(path: string): void {
  window.history.pushState(null, "", path);
  window.dispatchEvent(new PopStateEvent("popstate"));
}

export function PublicNewsSite() {
  const [route, setRoute] = useState(parseRoute);
  /** 詳細を開く直前に見ていた面。ドロワーの背景をこれで固定し、開閉でスクロール
   *  位置を失わないようにする (直リンクで詳細に来た場合は undefined)。 */
  const backdropRef = useRef<Route | undefined>(
    parseRoute().kind === "detail" ? undefined : parseRoute(),
  );
  if (route.kind !== "detail") backdropRef.current = route;
  const backdrop = backdropRef.current;

  useEffect(() => {
    const handler = () => setRoute(parseRoute());
    window.addEventListener("popstate", handler);
    return () => window.removeEventListener("popstate", handler);
  }, []);

  useEffect(() => {
    const p = window.location.pathname;
    const params = new URLSearchParams(window.location.search);
    if (params.has("country")) {
      params.delete("country");
      const qs = params.toString();
      window.history.replaceState(null, "", qs ? `${HOME_PATH}?${qs}` : HOME_PATH);
      return;
    }
    if (route.kind === "home" && p !== HOME_PATH) {
      window.history.replaceState(null, "", `${HOME_PATH}${window.location.search}`);
    }
  }, [route]);

  // ⚠ 背後のスクロールロックは **Drawer が持っている** (scrollbar 幅の補正込み)。
  // ここで二重に掛けると、閉じるときに互いの復元が競合して `overflow: hidden` が
  // 残り、**一覧がスクロールできなくなる** (2026-08-25 に実際に起きた)。
  // グローバルなスタイルの持ち主は 1 つに保つ。

  return (
    <div className="min-h-screen bg-surface-1 text-fg flex flex-col">
      <SiteHeader route={route} backdrop={backdrop} />
      <main className="flex-1 w-full max-w-[72rem] mx-auto px-5 py-8">
        {/* 描画で落ちてもヘッダ・カテゴリ・フッタは残す (他の記事へ移れるように) */}
        <PublicErrorBoundary onReset={() => navigate(HOME_PATH)}>
          {isPortal(route, backdrop) ? (
            /* トップは各カテゴリの最新を少数ずつ並べた **入口**。
               全件を追うのは「新着」タブ (/app/news/latest)。 */
            <Portal openedId={route.kind === "detail" ? route.id : undefined} />
          ) : (
            <NewsList
              // ⚠ query を key にする。検索語だけが変わったときは route の種類が
              //    変わらないので、key が無いと初期値を読み直さない
              key={window.location.search}
              category={
                route.kind === "category"
                  ? route.key
                  : // 詳細の背景は「開く前の面」— カテゴリ一覧から開いたら
                    // そのカテゴリのまま残す (別の一覧に差し替えない)
                    backdrop?.kind === "category"
                    ? backdrop.key
                    : undefined
              }
              /* 記事を開いていても一覧は裏に残す (閉じたとき位置が戻らないように) */
              openedId={route.kind === "detail" ? route.id : undefined}
            />
          )}
        </PublicErrorBoundary>
      </main>
      <SiteFooter />

      {/* 記事はドロワーで読む。URL は /app/news/{id} のまま維持するので、
          共有もブラウザバックもそのまま効く (2026-08-25 利用者提案)。 */}
      <Drawer
        isOpen={route.kind === "detail"}
        onClose={() => window.history.back()}
        title="記事"
        widthClass="md:w-[min(92vw,72rem)]"
        mobileGutter
        swipeToClose
      >
        {route.kind === "detail" && (
          <PublicErrorBoundary onReset={() => window.history.back()}>
            <NewsDetail id={route.id} />
          </PublicErrorBoundary>
        )}
      </Drawer>
    </div>
  );
}

/** 明暗の切替。
 *
 *  既定は **OS の設定に従う** (public.html が描画前に属性を立てる)。ここでは
 *  利用者が明示的に選んだときだけ localStorage に残す。ニュースは屋外の昼間にも
 *  読まれるので、暗い画面固定は読み物として無理がある (2026-08-28 利用者指摘)。 */
function ThemeToggle() {
  const [theme, setTheme] = useState<"light" | "dark">(() =>
    typeof document !== "undefined" && document.documentElement.dataset.theme === "light"
      ? "light"
      : "dark",
  );
  const flip = () => {
    const next = theme === "light" ? "dark" : "light";
    setTheme(next);
    document.documentElement.setAttribute("data-theme", next);
    document
      .querySelector('meta[name="theme-color"]')
      ?.setAttribute("content", next === "light" ? "#faf9f6" : "#0b0d11");
    try {
      localStorage.setItem("kuebiko-theme", next);
    } catch {
      /* プライベートブラウズ等で書けなくても切替自体は効かせる */
    }
  };
  return (
    <button
      onClick={flip}
      aria-label={theme === "light" ? "暗い配色に切り替える" : "明るい配色に切り替える"}
      className="ml-auto shrink-0 p-1.5 -mr-1.5 rounded text-fg-subtle [@media(hover:hover)]:hover:text-accent transition-colors"
    >
      {theme === "light" ? <Moon className="w-4 h-4" /> : <Sun className="w-4 h-4" />}
    </button>
  );
}

function SiteHeader({ route, backdrop }: { route: Route; backdrop?: Route }) {
  return (
    <>
      {/* 題字は **スクロールで流す**。読み始めたら要らない (2026-08-25 利用者指摘)。 */}
      <header className="w-full max-w-[72rem] mx-auto px-5">
        <div className="flex items-center gap-2.5 whitespace-nowrap pt-4 pb-3">
          <button
            onClick={() => navigate(HOME_PATH)}
            className="text-[17px] font-bold tracking-tight text-fg [@media(hover:hover)]:hover:text-accent transition-colors"
          >
            kuebiko
          </button>
          <span className="hidden sm:inline text-[13px] text-fg-subtle">サイバー脅威ニュース</span>
          <div className="ml-auto">
            <SiteSwitch current="standard" />
          </div>
        </div>
      </header>
      {/* 追従するのは **ナビだけ**。本文より前面に出るよう z-20 を保つ */}
      <div className="sticky top-0 z-20 border-b border-border-subtle bg-surface-1/95 backdrop-blur-md">
        {/* 追従時にタブが画面の上端へ貼り付かないよう、内側に上余白を取る
            (2026-08-25 利用者指摘)。iOS のブラウザ枠の直下でも詰まって見えない。 */}
        {/* 検索と明暗の切替は **追従する行**に置く。題字はスクロールで流れるので、
            そこに置くと一番上まで戻らないと使えない (2026-08-28 利用者指摘)。 */}
        <div className="w-full max-w-[72rem] mx-auto px-5 pt-3 flex items-start gap-3">
          <CategoryNav
            active={
              route.kind === "category"
                ? route.key
                : backdrop?.kind === "category"
                  ? backdrop.key
                  : undefined
            }
            home={isPortal(route, backdrop)}
            latest={
              route.kind === "latest" ||
              (route.kind === "detail" && backdrop?.kind === "latest")
            }
          />
          <div className="ml-auto shrink-0 flex items-center gap-1 pb-2.5">
            <NavSearch />
            <ThemeToggle />
          </div>
        </div>
      </div>
    </>
  );
}

/** 追従行の検索。**URL を通して**一覧へ伝える (状態を持たない)。
 *
 *  一覧側は ``?q=`` を初期値として読むので、ここは navigate するだけでよい。
 *  一覧を query で key しているため、同じ面のまま語だけ変えても読み直される。 */
function NavSearch() {
  const [term, setTerm] = useState(
    () => new URLSearchParams(window.location.search).get("q") ?? "",
  );
  const submit = () => {
    const q = term.trim();
    navigate(q ? `${HOME_PATH}/latest?q=${encodeURIComponent(q)}` : `${HOME_PATH}/latest`);
  };
  return (
    <div className="relative">
      <Search className="absolute left-2 top-1/2 -translate-y-1/2 w-3.5 h-3.5 text-fg-subtle" />
      <input
        value={term}
        onChange={(e) => setTerm(e.target.value)}
        onKeyDown={(e) => e.key === "Enter" && submit()}
        placeholder="検索"
        aria-label="記事を検索"
        className="h-8 w-[8rem] focus:w-[12rem] pl-7 pr-2 bg-surface-2 border border-border-subtle rounded text-[13px] placeholder:text-fg-subtle focus:outline-none focus:border-accent transition-all"
      />
    </div>
  );
}

function SiteFooter() {
  return (
    <footer className="border-t border-border-subtle mt-12">
      <div className="w-full max-w-[72rem] mx-auto px-5 py-6 text-[13px] leading-relaxed text-fg-subtle space-y-2">
        <p>
          掲載しているのは kuebiko が公開報道から生成した要約です。原記事そのものではありません。
          各記事の出典をご確認ください。
        </p>
      </div>
    </footer>
  );
}

/** カテゴリの並びは backend が返す順をそのまま使う (定義を frontend に複製しない)。 */
function CategoryNav({
  active,
  home,
  latest,
}: {
  active?: string;
  home: boolean;
  latest: boolean;
}) {
  const catQ = useQuery({
    queryKey: ["public-news-categories"],
    queryFn: () => fetchPublicNews({ limit: 1 }),
    staleTime: 30 * 60 * 1000,
    refetchInterval: REFETCH_MS,
  });
  const keys = catQ.data?.categories ?? [];
  if (catQ.error && keys.length === 0) {
    return (
      <p className="text-xs text-critical py-2">
        読み込みに失敗しました。時間をおいてお試しください。
      </p>
    );
  }
  if (keys.length === 0) return null;
  return (
    /* ⚠ `flex-wrap` と `overflow-x-auto` を併用しない。CSS では片方の軸が visible で
       なくなるともう一方も auto になるため、折り返した瞬間に **縦のスクロールバー**が
       出る (2026-08-25 実機で発生)。横 1 列 + 横スクロールに固定し、バーは隠す。 */
    <nav className="flex flex-nowrap gap-x-4 overflow-x-auto overflow-y-hidden [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
      <CategoryTab href={HOME_PATH} label="ホーム" active={home} />
      <CategoryTab href={`${HOME_PATH}/latest`} label="新着" active={latest} />
      {keys.map((k) => (
        <CategoryTab
          key={k}
          href={`${HOME_PATH}/c/${encodeURIComponent(k)}`}
          label={categoryLabel(k)}
          active={active === k}
        />
      ))}
    </nav>
  );
}

function CategoryTab({ href, label, active }: { href: string; label: string; active: boolean }) {
  return (
    <a
      href={href}
      onClick={(e) => {
        e.preventDefault();
        navigate(href);
      }}
      className={`shrink-0 pb-2.5 text-[13px] border-b-2 -mb-px transition-colors ${
        active
          ? "border-accent text-fg font-semibold"
          : "border-transparent text-fg-subtle hover:text-fg"
      }`}
    >
      {label}
    </a>
  );
}

/**
 * トップページ = 各カテゴリへの **入口**。
 *
 * 全件を時系列で追う面 (新着タブ) とは役割を分ける。トップに無限の一覧を置くと
 * 「今どの分野で何が起きているか」が掴めないため、カテゴリごとに最新を少数ずつ
 * 並べ、それぞれの一覧へ送る (参照サイト cyber.nexsight.co と同じ構成)。
 */
function Portal({ openedId }: { openedId?: string }) {
  const featuredQ = useQuery({
    queryKey: ["public-news-featured"],
    queryFn: () => fetchPublicNews({ limit: FEATURED_COUNT, featured: true }),
    staleTime: 10 * 60 * 1000,
    refetchInterval: REFETCH_MS,
  });
  const latestQ = useQuery({
    queryKey: ["public-news-portal-latest"],
    queryFn: () => fetchPublicNews({ limit: PORTAL_LATEST_COUNT + FEATURED_COUNT }),
    staleTime: 5 * 60 * 1000,
    refetchInterval: REFETCH_MS,
  });
  const featured = featuredQ.data;
  const latest = latestQ.data;
  const categories = latest?.categories ?? [];

  const categoryQueries = useQueries({
    queries: categories.map((key) => ({
      queryKey: ["public-news-teaser", key],
      queryFn: () => fetchPublicNews({ limit: PORTAL_CATEGORY_POOL_LIMIT, category: key }),
      staleTime: 5 * 60 * 1000,
      refetchInterval: REFETCH_MS,
    })),
  });

  const categoryPools: Record<string, PublicNewsItem[]> = {};
  categories.forEach((key, idx) => {
    categoryPools[key] = categoryQueries[idx]?.data?.items ?? [];
  });
  const allocated = allocatePortalItems({
    featuredPool: featured?.items ?? [],
    latestPool: latest?.items ?? [],
    categories,
    categoryPools,
    featuredCount: FEATURED_COUNT,
    latestCount: PORTAL_LATEST_COUNT,
    categoryCount: PORTAL_CATEGORY_COUNT,
  });
  const featuredItems = allocated.featured;
  const latestItems = allocated.latest;

  if ((featuredQ.error || latestQ.error) && featuredItems.length === 0 && latestItems.length === 0) {
    return (
      <p className="text-sm text-critical">
        読み込みに失敗しました。時間をおいてお試しください。
      </p>
    );
  }

  return (
    <div className="space-y-12">
      {featuredItems.length > 0 && (
        <section className="space-y-5">
          <div className="flex items-center gap-2">
            <span
              className="w-[3px] h-[15px] rounded-full shrink-0"
              style={{ background: "var(--color-accent, #e0603a)" }}
              aria-hidden
            />
            <h2 className="text-[15px] font-bold tracking-wide text-fg">注目</h2>
            <span className="text-[13px] text-fg-subtle">
              直近 72 時間で影響度・緊急度の高い事案
            </span>
            <span className="flex-1 border-b border-border-subtle" />
          </div>
          <LeadStory item={featuredItems[0]} />
          {featuredItems.length > 1 && (
            <ul className="grid gap-x-8 gap-y-4 md:gap-y-6 md:grid-cols-2 pt-5 border-t border-border-subtle">
              {featuredItems.slice(1).map((it) => (
                <li key={it.id}>
                  <NewsCard item={it} opened={it.id === openedId} />
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      <PortalSection title="新着" href={`${HOME_PATH}/latest`}>
        <ul className="grid gap-x-8 gap-y-4 md:gap-y-7 md:grid-cols-2">
          {latestItems.map((it) => (
            <li key={it.id}>
              <NewsCard item={it} opened={it.id === openedId} />
            </li>
          ))}
        </ul>
      </PortalSection>

      {/* カテゴリごとの入口。PC は 2 列に並べて幅を使う */}
      <div className="grid gap-x-10 gap-y-12 lg:grid-cols-2">
        {categories.map((key, idx) => {
          const q = categoryQueries[idx];
          return (
            <CategoryTeaser
              key={key}
              categoryKey={key}
              items={allocated.byCategory[key] ?? []}
              error={Boolean(q?.error && !q?.data)}
              openedId={openedId}
            />
          );
        })}
      </div>
    </div>
  );
}

/** 節の枠 (見出し + 一覧への導線 + 罫線)。 */
function PortalSection({
  title,
  href,
  color,
  boxed,
  children,
}: {
  title: string;
  href: string;
  /** 節の識別色。省略時はアクセント色 (注目・新着など分類でない節)。 */
  color?: string;
  /** true でカード状の面に載せる。**分類の区画だけ**に使う
   *  (注目・新着まで面にすると 6 個の箱が並んで、かえって区切りが読めなくなる)。 */
  boxed?: boolean;
  children: React.ReactNode;
}) {
  return (
    /* ⚠ 節を **淡い面** で囲って区画にする。全部が地の色だとどこで節が切り替わった
       のか分からない (利用者指摘)。ただし塗りは薄く保つ — 4 区画が濃く塗られると
       今度は面同士がうるさくなり、記事の見出しが沈む。 */
    <section
      className={
        boxed
          ? "rounded-lg border border-border-subtle bg-surface-2/40 p-4 space-y-4"
          : "space-y-4 pt-2"
      }
    >
      <div className="flex items-center gap-2">
        <span
          className="w-[3px] h-[15px] rounded-full shrink-0"
          style={{ background: color ?? "var(--color-accent, #e0603a)" }}
          aria-hidden
        />
        <h2 className="text-[15px] font-bold tracking-wide text-fg">{title}</h2>
        <span className="flex-1 border-b border-border-subtle" />
        <a
          href={href}
          onClick={(e) => {
            e.preventDefault();
            navigate(href);
          }}
          className="shrink-0 text-[13px] text-fg-subtle hover:text-accent"
        >
          一覧へ →
        </a>
      </div>
      {children}
    </section>
  );
}

/** 1 カテゴリの入口: 先頭 1 本を大きく + 残りを見出しだけ。 */
function CategoryTeaser({
  categoryKey,
  items,
  error,
  openedId,
}: {
  categoryKey: string;
  items: PublicNewsItem[];
  error: boolean;
  openedId?: string;
}) {
  if (error) {
    return (
      <p className="text-sm text-critical">
        読み込みに失敗しました。時間をおいてお試しください。
      </p>
    );
  }
  if (items.length === 0) return null;
  const [head, ...rest] = items;
  return (
    <PortalSection
      title={categoryLabel(categoryKey)}
      href={`${HOME_PATH}/c/${encodeURIComponent(categoryKey)}`}
      color={categoryColor(categoryKey)}
      boxed
    >
      <div className="space-y-5">
        {/* 節の見出しが既にカテゴリを示しているのでバッジは出さない (重複) */}
        <NewsCard item={head} opened={head.id === openedId} hideCategory flat />
        {rest.length > 0 && (
          /* ⚠ 先頭カードの **要約と同じ色・同じ字送り**にしない。13px の text-fg-muted
             だと本文の続きに見えて、見出しの一覧だと分からなくなる (利用者指摘)。
             通常色 + 中太 で「別の記事の見出し」だと分かる形にする。
             行頭記号 (●) は **置かない** — 罫線が既に行を区切っており、
             記号は繰り返しがくどいだけで情報を足さない (2026-08-28 利用者指摘)。 */
          <ul className="divide-y divide-border-subtle border-t border-border-subtle">
            {rest.map((it) => (
              <li key={it.id}>
                <button
                  onClick={() => navigate(`${HOME_PATH}/${encodeURIComponent(it.id)}`)}
                  // 見出しは上寄せ、日付とバッジは下寄せ。見出しの行数が
                  // 1〜3 行と揺れるので、上下を突き放したほうが行の切れ目が
                  // 読み取りやすい (2026-08-28 利用者指摘)。
                  // 行の高さを 2 行で固定する。ここは「一覧へ」で全件が見える
                  // **入口**なので、見出しを切ってでも行位置を揃える方を採る
                  // (2026-08-28 利用者判断)。カードと先頭記事は切らないまま。
                  className="group w-full flex items-stretch gap-2 py-2.5 min-h-[4.4rem] text-left transition-colors"
                >
                  <span
                    className={`flex-1 text-[15.5px] font-medium leading-[1.65] line-clamp-2 [@media(hover:hover)]:group-hover:text-accent ${
                      it.id === openedId ? "text-fg-subtle" : "text-fg"
                    }`}
                  >
                    {it.headline}
                  </span>
                  {/* ⚠ バッジを見出しの **前** に置かない。付いている行だけ見出しの
                      開始位置が右へずれ、行頭が揃わなくなる (2026-08-28 利用者指摘)。
                      日付と同じ右の列に積めば、見出しは常に同じ位置から始まる。 */}
                  <span className="shrink-0 flex flex-col items-end justify-end gap-0.5">
                    <time dateTime={it.published_at} className="text-[12px] text-fg-subtle tnum">
                      {formatJstDate(it.published_at)}
                    </time>
                    {it.update_kind === "rewritten" && (
                      <span className="text-[12px] font-semibold text-accent">更新</span>
                    )}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </PortalSection>
  );
}

/** カテゴリバッジ。一覧で「何の話か」を最初に示す唯一のメタ情報。 */
function CategoryBadge({ category }: { category: string }) {
  const label = categoryLabel(category);
  if (!label) return null;
  // 節の識別色と同じ色を使い、「どの区画の記事か」を一覧でも保つ
  // 色は点だけでなく **文字にも乗せる**。点だけだと 1.5px の面積しかなく、
  // 分類の違いが一覧を流し読みしたときに残らない (2026-08-28 利用者指摘)。
  return (
    <span
      className="inline-flex items-center gap-1.5 text-[12.5px] font-semibold tracking-wide"
      style={{ color: categoryColor(category) }}
    >
      <span
        className="w-1.5 h-1.5 rounded-full"
        style={{ background: categoryColor(category) }}
        aria-hidden
      />
      {label}
    </span>
  );
}

function NewsList({ category, openedId }: { category?: string; openedId?: string }) {
  const [term, setTerm] = useState(() => new URLSearchParams(window.location.search).get("q") ?? "");
  const [search, setSearch] = useState(term);
  const [page, setPage] = useState(0);
  const basePath = category ? `${HOME_PATH}/c/${encodeURIComponent(category)}` : HOME_PATH;

  useEffect(() => {
    setTerm("");
    setSearch("");
    setPage(0);
  }, [category]);


  const { data, isFetching, error } = useQuery({
    queryKey: ["public-news", category ?? "", search, page],
    queryFn: () =>
      fetchPublicNews({
        limit: PAGE_SIZE,
        offset: page * PAGE_SIZE,
        search: search || undefined,
        category,
      }),
    placeholderData: keepPreviousData,
    refetchInterval: REFETCH_MS,
  });

  const items = data?.items ?? [];

  return (
    <div className="space-y-8">
      <section className="space-y-5">
        <div className="flex items-center gap-3 pt-4 border-t border-border-subtle">
          <h2 className="text-[13px] font-semibold text-fg-muted">
            {search
              ? `「${search}」の検索結果`
              : category
                ? categoryLabel(category)
                : "新着"}
          </h2>
          {search && (
            // 検索窓は追従行に移したので、ここには **解除だけ**を残す
            <button
              onClick={() => navigate(basePath)}
              className="ml-auto text-[13px] text-fg-subtle hover:text-accent underline"
            >
              検索を解除
            </button>
          )}
        </div>

        {isFetching && !data && <p className="text-sm text-fg-subtle">読み込み中…</p>}
        {error && (
          <p className="text-sm text-critical">
            読み込みに失敗しました。時間をおいてお試しください。
          </p>
        )}
        {data && items.length === 0 && (
          <p className="text-sm text-fg-muted py-6">該当する記事がありません。</p>
        )}

        {/* PC は 2 列。カードは高さがまちまちなので grid で行を揃える */}
        <ul className="grid gap-x-8 gap-y-5 md:gap-y-7 md:grid-cols-2">
          {items.map((it) => (
            <li key={it.id}>
              <NewsCard item={it} opened={it.id === openedId} />
            </li>
          ))}
        </ul>

        {(page > 0 || (data?.items.length ?? 0) === PAGE_SIZE) && (
          <div className="flex items-center gap-3 pt-6 border-t border-border-subtle">
            <button
              disabled={page === 0}
              onClick={() => {
                setPage((n) => Math.max(0, n - 1));
                window.scrollTo(0, 0);
              }}
              className="text-[13px] text-fg-muted hover:text-accent disabled:opacity-40 disabled:hover:text-fg-muted transition-colors"
            >
              ← 新しい記事
            </button>
            <span className="text-[13px] text-fg-subtle tnum">{page + 1}</span>
            <button
              disabled={(data?.items.length ?? 0) < PAGE_SIZE}
              onClick={() => {
                setPage((n) => n + 1);
                window.scrollTo(0, 0);
              }}
              className="text-[13px] text-fg-muted hover:text-accent disabled:opacity-40 disabled:hover:text-fg-muted transition-colors"
            >
              古い記事 →
            </button>
          </div>
        )}
      </section>
    </div>
  );
}

function UpdateBadge({ item }: { item: PublicNewsItem }) {
  if (item.update_kind === "rewritten") {
    return (
      <span className="inline-flex items-center rounded-sm bg-accent/12 px-1.5 py-px text-[12px] font-semibold text-accent">
        更新
      </span>
    );
  }
  if (item.update_kind === "follow_up") {
    return (
      <span className="inline-flex items-center rounded-sm border border-border-subtle px-1.5 py-px text-[12px] font-medium text-fg-subtle">
        続報
      </span>
    );
  }
  return null;
}

/** メタ行。一覧では **日付だけ**。媒体数や出典名は開いてから見せる。 */
function CardMeta({ item }: { item: PublicNewsItem }) {
  // 続報で日付が動いた事象は、いつの出来事なのかを初報で補う
  const showFirst =
    !!item.update_kind && !!item.first_reported_at && item.first_reported_at !== item.published_at;
  return (
    <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[13px] text-fg-subtle">
      <UpdateBadge item={item} />
      <time dateTime={item.published_at}>{formatJstDate(item.published_at)}</time>
      <span>{relativeFromNow(item.published_at)}</span>
      {showFirst && <span className="tnum">初報 {formatJstDate(item.first_reported_at)}</span>}
    </div>
  );
}

/** 先頭記事。画像が無いので見出しを一段大きくして階層をつくる。
 *
 *  ⚠ **行数を必ず抑える。** 生成された見出しは中央値 62 字・最長 173 字あり、
 *  スマートフォンの 1 行 20〜25 字では 3〜7 行になる。22px 太字が 5 行続くと
 *  1 件で画面の半分を占め、一覧としての拾い読みが成立しない (2026-08-28 実機で確認)。
 *  見出しを途中で切ることになるが、**一覧の役割は「読む」ではなく「選ぶ」**なので、
 *  全文が読めることより件数が見えることを優先する。 */
function LeadStory({ item }: { item: PublicNewsItem }) {
  return (
    <article>
      <button
        onClick={() => navigate(`${HOME_PATH}/${encodeURIComponent(item.id)}`)}
        className="block w-full text-left group space-y-1.5"
      >
        <CategoryBadge category={item.category} />
        <h2 className="text-[20px] lg:text-[25px] font-bold leading-[1.45] text-fg [@media(hover:hover)]:group-hover:text-accent transition-colors">
          {item.headline}
        </h2>
        {item.summary && (
          <p className="border-l-2 border-accent/40 pl-3 text-[15px] lg:text-[16px] leading-[1.8] text-fg-muted line-clamp-2">
            {item.summary}
          </p>
        )}
      </button>
      <div className="mt-2">
        <CardMeta item={item} />
      </div>
    </article>
  );
}

function NewsCard({
  item,
  opened,
  hideCategory,
  flat,
}: {
  item: PublicNewsItem;
  opened?: boolean;
  hideCategory?: boolean;
  /** 既に枠のある場所 (カテゴリ節の中) で使うとき。枠を二重にしない。 */
  flat?: boolean;
}) {
  // ⚠ ここで <li> を返さない。カテゴリ節では <ul> の外 (先頭記事) にも置くため、
  // 裸の <li> がブラウザ既定のマーカー (●) を出してしまう (2026-08-25 利用者指摘)。
  // リストに入れるのは呼び手の責務。
  return (
    // 記事ごとに面を持たせて境界を出す。余白だけで区切ると、見出しと要約と
    // 次の記事の見出しが同じ「文字の連なり」に見えて切れ目が読み取れない。
    // グリッドの行内で高さを揃える。揃えないと下端がばらつき、PC の 2 列表示で
    // 隙間が目立つ (2026-08-28 利用者指摘)。日付は常にカードの下端へ送る。
    <article
      // ⚠ 枠を入れ子にしない。節が既に枠を持つ場所で更に枠を描くと、その 1 件だけ
      //    **選択されているように見える** (2026-08-28 利用者指摘)。
      className={`flex h-full flex-col ${
        flat
          ? "pb-1"
          : "rounded-xl border border-border-subtle bg-surface-1 px-4 py-3.5 transition-colors [@media(hover:hover)]:hover:border-border-default"
      } ${opened ? "opacity-60" : ""}`}
    >
      <button
        onClick={() => navigate(`${HOME_PATH}/${encodeURIComponent(item.id)}`)}
        // ⚠ ここに flex-1 を置かない。**button は内容を上下中央に置く**ため、
        //    伸ばすと見出しが下がって上寄せにならない (2026-08-28 利用者指摘)。
        //    伸ばすのはメタ側 (mt-auto) の役目。
        className="block w-full text-left group space-y-1.5"
      >
        {!hideCategory && <CategoryBadge category={item.category} />}
        {/* ⚠ **見出しは切らない。** 要約を外した今、見出しが唯一の情報なので、
            省略記号で消すと何の記事か分からなくなる (2026-08-28 利用者指摘)。
            3 行で止めていたときは **63% の記事が切れていた**。長すぎるのは
            生成側の問題 (中央値 62 字) なので、そちらで直す。 */}
        <h3 className="text-[17px] font-semibold leading-[1.6] text-fg [@media(hover:hover)]:group-hover:text-accent transition-colors">
          {item.headline}
        </h3>
        {/* 要約は **画面幅で出し分ける**。制約が縦か横かで最適が逆になる:
            - モバイル (1 列): 縦が足りない。見出しが中央値 62 字あるので
              それだけで選べる。要約は 1 件の高さを倍にする割に、冒頭が見出しを
              中央値 53% なぞっていて足す情報が少ない
            - PC (2 列): 横に広く、見出しだけだとカードが空いて間延びする。
              ここは要約を入れたほうが密度が釣り合う (2026-08-28 利用者指摘)
            段数の切替 (md) と同じ境目で出し分ける。 */}
        {item.summary && (
          <p className="hidden md:block border-l-2 border-border-default pl-3 text-[14.5px] leading-[1.75] text-fg-muted line-clamp-3">
            {item.summary}
          </p>
        )}
      </button>
      <div className="mt-auto pt-2.5">
        <CardMeta item={item} />
      </div>
    </article>
  );
}

/** 読了目安 (日本語は 1 分あたり約 500 字)。参照サイトと同じく目安として出す。 */
function readingMinutes(data: {
  bluf: string;
  key_points?: string[];
  facts: { text: string }[];
}): number {
  const chars =
    data.bluf.length +
    (data.key_points ?? []).reduce((n, p) => n + p.length, 0) +
    data.facts.reduce((n, f) => n + f.text.length, 0);
  return Math.max(1, Math.round(chars / 500));
}

/**
 * 記事冒頭の要約 (BLUF)。本文と地の色を変え、拾い読みでも目に入るようにする。
 *
 * ⚠ ラベルは **「要約」**。中身は 2〜3 文の散文で、結論を先に述べたもの。
 * 参照サイトの "Key points" は箇条書きの要点だが、こちらは形が違う。
 * **要点と要約は別物**なので「要点」とは呼ばない (2026-08-25 利用者指摘)。
 * サイトの他の箇所 (フッタ・注記) も「生成した要約」で統一している。
 */
function LeadSummary({ text }: { text: string }) {
  return (
    <div className="rounded-lg border border-border-subtle bg-surface-2 px-4 py-3.5">
      <p className="text-[13px] font-semibold tracking-wide text-fg-subtle mb-1.5">要約</p>
      <p className="text-[17px] leading-[1.85] text-fg">{text}</p>
    </div>
  );
}

/** 拾い読み用の**要点**。要約 (散文) とは別物で、参照サイトの "Key points" に当たる。
 *
 * 2026-08-26 まで生成側は要点を作っていたが、識別子関門が draft を組み直すときに
 * 渡し忘れており **本番 542 版すべてでキーごと消えていた**。過去の版には無いので
 * 空配列で必ず落ちること (`key_points` が無い版は何も描かない)。
 */
function KeyPoints({ points }: { points: string[] }) {
  if (points.length === 0) return null;
  return (
    <div className="rounded-lg border border-accent/25 bg-accent/[0.06] px-4 py-3.5">
      <p className="text-[13px] font-semibold tracking-wide text-accent mb-2">要点</p>
      <ul className="space-y-1.5">
        {points.map((point, i) => (
          <li key={i} className="flex gap-2 text-[16px] leading-[1.85] text-fg">
            <span aria-hidden className="mt-[0.55em] size-1.5 shrink-0 rounded-full bg-accent/70" />
            <span>{point}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** 本文中の出典番号。**押すと下の「出典」の該当行へ飛ぶ。**
 *
 * ⚠ 番号を出しておいて飛べないと、読み手は「押したのに何も起きない」経験をする
 * (2026-08-30 利用者報告)。運用画面 (EventNewsDetail) は記事ページへのリンクに
 * していたのに、**公開面だけが素の sup のまま取り残されていた**。
 *
 * 飛び先を出典一覧にするのは、公開面が記事本文を持たないため。外部サイトへ直接
 * 飛ばすと、どの媒体なのか分からないまま離脱させることになる。
 *
 * 本文側の 2 箇所 (事実の段落 / 食い違う点) で必ず同じ実装を使う — 片方だけ
 * リンクになっている状態がこの不具合そのものだった。
 */
function CiteRef({ index, date }: { index: number; date?: string }) {
  return (
    <sup className="ml-0.5 tnum">
      <a
        href={`#cite-${index}`}
        aria-label={`出典 ${index} へ移動`}
        className="text-accent no-underline hover:underline underline-offset-2"
      >
        [{index}{date ? `・${date}` : ""}]
      </a>
    </sup>
  );
}

/** 事実行 1 段落。**同じ段落の文は連結して散文にする** (行ごとに割らない)。
 *
 * ⚠ 出典が 1 件しかない記事では **番号を出さない**。全部 [1] になり情報を持たない
 * うえ、読みの邪魔になる (2026-08-26 利用者指摘)。データ側の `source_index` は
 * 検証のためそのまま保持し、**表示だけ抑制する**。
 */
function FactParagraph({
  facts,
  showCitations,
  dateMap,
}: {
  facts: { text: string; source_index: number }[];
  showCitations: boolean;
  dateMap?: ReadonlyMap<number, string>;
}) {
  // break-words: CVSS ベクトルや URL のような分割不能トークンが段落幅を押し広げ、
  // モバイルで本文列が画面外へはみ出す (2026-09-03 利用者報告)。
  return (
    <p className="text-[16.5px] leading-[1.85] text-fg indent-[1em] break-words">
      {facts.map((f, i) => (
        <span key={i}>
          {f.text}
          {showCitations && f.source_index > 0 && (
            <CiteRef index={f.source_index} date={dateMap?.get(f.source_index)} />
          )}
        </span>
      ))}
    </p>
  );
}

/** 記事本文の節。見出しと罫線で区切り、節どうしの間隔を広めに取る。 */
function ArticleSection({
  title,
  tone,
  children,
}: {
  title: string;
  tone?: "warning";
  children: React.ReactNode;
}) {
  return (
    <section className="space-y-3 pt-5 border-t border-border-subtle">
      <h2
        className={`text-[13px] font-semibold ${tone === "warning" ? "text-warning" : "text-fg-muted"}`}
      >
        {title}
      </h2>
      {children}
    </section>
  );
}

/** 事実行を paragraph 番号でまとめる (順序は生成時のまま)。 */
function groupByParagraph<T extends { paragraph: number }>(facts: T[]): T[][] {
  const out: T[][] = [];
  let current = -1;
  for (const f of facts) {
    if (f.paragraph !== current) {
      out.push([]);
      current = f.paragraph;
    }
    out[out.length - 1].push(f);
  }
  return out;
}

/** この記事が続報でどう動いたか。
 *
 *  ⚠ **本文の行単位の差分ではない。** 合流のたびに本文はゼロから書き直されるので、
 *  版どうしの文面を比べても内容の異同は測れない (実測で、同じ事実を述べた 2 版の
 *  12 行中 11 行が「新規」と出た)。ここに出すのは合流判定が決定論で記録した
 *  「加わった要素」だけ — 測れないものを差分として見せれば、それは捏造になる。 */
function UpdateHistory({ revisions }: { revisions: PublicNewsRevision[] }) {
  if (revisions.length === 0) return null;
  return (
    <ArticleSection title="この記事の更新">
      <ol className="space-y-3">
        {revisions.map((r, i) => (
          <li key={i} className="text-[14.5px] leading-[1.8]">
            <div className="flex flex-wrap items-baseline gap-x-2 text-[13px] text-fg-subtle">
              <time dateTime={r.at} className="tnum">
                {formatJstDate(r.at)}
              </time>
              {r.source && <span>{r.source} の続報を反映</span>}
            </div>
            {r.added.length > 0 || r.quantities.length > 0 ? (
              <ul className="mt-1 space-y-0.5">
                {r.added.map((a) => (
                  <li key={a.type} className="text-fg-muted">
                    <span className="text-fg-subtle">{a.label}: </span>
                    {a.values.join("、")}
                  </li>
                ))}
                {r.quantities.length > 0 && (
                  <li className="text-fg-muted">
                    <span className="text-fg-subtle">新たに報じられた数値: </span>
                    {r.quantities.join("、")}
                  </li>
                )}
              </ul>
            ) : (
              <p className="mt-1 text-fg-muted">{r.note || "報道の追加を反映して書き直しました"}</p>
            )}
          </li>
        ))}
      </ol>
    </ArticleSection>
  );
}

/** 「別事象だが関連」— 分割で分かれた同一作戦・同一掲載シリーズへの導線。
    非公開の関連はサーバ側で落ちて来る (リンク先 404 を作らない)。 */
function RelatedEvents({
  related,
}: {
  related?: { parent: { id: string; headline: string } | null; children: { id: string; headline: string }[] };
}) {
  if (!related || (!related.parent && related.children.length === 0)) return null;
  const row = (r: { id: string; headline: string }, tag: string) => (
    <li key={r.id} className="text-[14.5px] leading-[1.8]">
      <span className="text-fg-subtle mr-1.5 text-[12px]">{tag}</span>
      <button
        type="button"
        onClick={() => navigate(`${HOME_PATH}/${encodeURIComponent(r.id)}`)}
        className="text-left text-fg hover:text-accent underline decoration-border-default underline-offset-2"
      >
        {r.headline || r.id}
      </button>
    </li>
  );
  return (
    <ArticleSection title="関連する事象">
      <ul className="space-y-1.5 list-none p-0 m-0">
        {related.parent && row(related.parent, "本体")}
        {related.children.map((c) => row(c, "関連"))}
      </ul>
    </ArticleSection>
  );
}

/** 出典の並び。**詳細でだけ** 見せる。 */
function Citations({ citations }: { citations: PublicCitation[] }) {
  // 1 件なら番号を振らない (本文側でも番号を出していないため対応が付かない)
  const numbered = citations.length > 1;
  return (
    <ArticleSection title={numbered ? `出典 (${citations.length})` : "出典"}>
      <ol className={numbered ? "space-y-2.5" : "space-y-2.5 list-none"}>
        {citations.map((c) => (
          <li
            key={c.index}
            // 本文の [N] からの飛び先。sticky ヘッダに隠れないよう scroll-mt を置き、
            // 飛んだ先がどれか分かるよう :target で一瞬だけ地色を変える。
            id={`cite-${c.index}`}
            className={`scroll-mt-24 rounded-sm target:bg-accent/[0.10] text-[14.5px] leading-[1.8] ${
              numbered ? "pl-7 -indent-7" : ""
            }`}
          >
            {numbered && <span className="text-fg-subtle mr-1.5 tnum">[{c.index}]</span>}
            <a
              href={c.url}
              target="_blank"
              rel="noopener noreferrer nofollow"
              className="text-fg hover:text-accent underline decoration-border-default underline-offset-2"
            >
              {c.title}
              <ExternalLink className="inline w-3 h-3 ml-1 align-baseline" />
            </a>
            {c.source && (
              <div className="text-[13px] text-fg-subtle mt-0.5 indent-0">{c.source}</div>
            )}
          </li>
        ))}
      </ol>
    </ArticleSection>
  );
}

function NewsDetail({ id }: { id: string }) {
  const { data, isFetching, error } = useQuery({
    queryKey: ["public-news-detail", id],
    queryFn: () => fetchPublicNewsDetail(id),
  });

  useEffect(() => {
    window.scrollTo(0, 0);
  }, [id]);

  const paragraphs = data ? groupByParagraph(data.facts) : [];
  // v4 以降は節を持つ。持たない記事 (既存) は節見出し無しで従来どおり描く
  const sections = data ? buildSections(data.facts) : [];
  // 出典が 1 件なら番号は情報を持たない (全部 [1] になる)
  const showCitations = (data?.citations.length ?? 0) > 1;
  // IN-16: 出典が 2 日以上 (JST) に分かれる項目だけ番号に日付を添える
  const dateMap = data ? citeDates(data.citations) : new Map<number, string>();

  if (isFetching && !data) return <p className="text-sm text-fg-subtle">読み込み中…</p>;
  if (error || !data) {
    return (
      <div className="space-y-3">
        <p className="text-sm text-fg-muted">記事が見つかりませんでした。</p>
        <button
          onClick={() => window.history.back()}
          className="inline-flex items-center gap-1 text-sm text-accent hover:underline"
        >
          <ChevronLeft className="w-3.5 h-3.5" />
          閉じる
        </button>
      </div>
    );
  }

  return (
    <article className="space-y-6 max-w-[42rem]">
      <header className="space-y-3 pb-1">
        <CategoryBadge category={data.category} />
        <h1 className="text-[24px] lg:text-[27px] font-bold leading-[1.45] text-fg">
          {data.headline}
        </h1>
        {/* メタ行: 日付 / 読了目安 / 裏取り。分析的な情報は開いた人にだけ見せる */}
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[13px] text-fg-subtle">
          <time dateTime={data.published_at}>{formatJstDate(data.published_at)}</time>
          {data.update_kind === "rewritten" && data.first_reported_at !== data.published_at && (
            <span className="tnum">初報 {formatJstDate(data.first_reported_at)}</span>
          )}
          <span>約 {readingMinutes(data)} 分で読めます</span>
          {data.independent_sources >= 2 && <span>独立 {data.independent_sources} 媒体が報道</span>}
        </div>
      </header>

      {data.bluf && <LeadSummary text={data.bluf} />}
      <KeyPoints points={data.key_points ?? []} />

      {sections.length > 0
        ? sections.map((sec) => (
            <ArticleSection key={sec.key} title={sec.label}>
              <div className="space-y-4">
                {sec.paragraphs.map((facts, i) => (
                  <FactParagraph key={i} facts={facts} showCitations={showCitations} dateMap={dateMap} />
                ))}
              </div>
            </ArticleSection>
          ))
        : paragraphs.length > 0 && (
            /* 節を持たない記事 (v4 より前に生成) は従来どおり段落だけで描く */
            <ArticleSection title="報じられている内容">
              <div className="space-y-4">
                {paragraphs.map((facts, i) => (
                  <FactParagraph key={i} facts={facts} showCitations={showCitations} dateMap={dateMap} />
                ))}
              </div>
            </ArticleSection>
          )}

      {(data.related_identifiers ?? []).length > 0 && (
        <ArticleSection title="記事に出てくるほかの識別子">
          <div className="flex flex-wrap gap-1.5">
            {(data.related_identifiers ?? []).map((ident) => (
              <span
                key={`${ident.kind}:${ident.value}`}
                className="inline-flex items-center gap-1 text-[13px] px-2 py-0.5 rounded bg-surface-2 border border-border-subtle text-fg-muted font-mono"
              >
                <span className="text-[12px] uppercase text-fg-subtle">{ident.kind}</span>
                <span className="text-fg">{ident.value}</span>
                {showCitations &&
                  ident.sources.map((idx) => <CiteRef key={idx} index={idx} />)}
              </span>
            ))}
          </div>
        </ArticleSection>
      )}

      {/* 原文が付けた但し書き。**本文の直後・食い違いより前**に置く —
          数字の読み方を限定する情報なので、数字を読んだ直後に目に入る必要がある。 */}
      {(data.caveats ?? []).length > 0 && (
        <ArticleSection title="読むうえでの但し書き">
          <ul className="space-y-2 text-[15px] leading-[1.85] text-fg-muted">
            {(data.caveats ?? []).map((c, i) => (
              <li key={i} className="flex gap-2">
                <span aria-hidden className="mt-[0.7em] size-1 shrink-0 rounded-full bg-fg-subtle" />
                <span>
                  {c.text}
                  {showCitations && c.source_index > 0 && (
                    <CiteRef index={c.source_index} date={dateMap.get(c.source_index)} />
                  )}
                </span>
              </li>
            ))}
          </ul>
        </ArticleSection>
      )}

      {data.discrepancies.length > 0 && (
        <ArticleSection title="媒体間で食い違う点" tone="warning">
          <ul className="space-y-2 text-[15px] leading-[1.85] text-fg-muted">
            {data.discrepancies.map((d, i) => (
              <li key={i} className="pl-4 -indent-4">
                <span className="text-fg-subtle">・</span>
                {d.text}
                {showCitations && d.source_index > 0 && (
                  <CiteRef index={d.source_index} date={dateMap.get(d.source_index)} />
                )}
              </li>
            ))}
          </ul>
        </ArticleSection>
      )}

      {data.unknowns.length > 0 && (
        <ArticleSection title="わかっていない点">
          <ul className="space-y-2 text-[15px] leading-[1.85] text-fg-muted">
            {data.unknowns.map((u, i) => (
              <li key={i} className="pl-4 -indent-4">
                <span className="text-fg-subtle">・</span>
                {u}
              </li>
            ))}
          </ul>
        </ArticleSection>
      )}

      <UpdateHistory revisions={data.revisions ?? []} />
      <Citations citations={data.citations} />
      <RelatedEvents related={data.related} />

      <p className="text-[13px] leading-relaxed text-fg-subtle">{data.note}</p>
    </article>
  );
}
