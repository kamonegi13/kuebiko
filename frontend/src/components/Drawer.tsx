// 共通 Drawer (右から slide overlay)。Notion / Linear の deep-link review UX。
// 主 view (Threats actor 詳細など) の context を保持しつつ、operations review を即座に展開できる。
//
// 構造 (2026-12-27 改修):
// - 外枠 (panelRef) は overflow-hidden flex flex-col にし、スクロールするのは本文領域だけ。
//   これにより左端の grabber (灰色の縦線) とヘッダがスクロール中も常に定位置に追従する。
// - entering / open / closing の状態機械で開閉アニメーションと backdrop フェードを統一し、
//   × / backdrop / Esc / スワイプ / popstate のいずれで閉じても直前の内容のまま滑らかに畳む。

import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import {
  DRAWER_SHEET_EASING,
  useSwipeToClose,
  type SwipeExitInfo,
} from "../hooks/useSwipeToClose";

const ENTER_MS = 280;
const EXIT_MS = 240;
const EXIT_UNMOUNT_BUFFER_MS = 24;

type DrawerPhase = "closed" | "entering" | "open" | "closing";

function prefersReducedMotion(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

interface DrawerProps {
  isOpen: boolean;
  onClose: () => void;
  title: string;
  /** md+ で適用する幅クラス (例: "md:w-[min(92vw,72rem)]")。mobile は常に画面いっぱい近く。 */
  widthClass?: string;
  /** ヘッダ右側 (閉じるボタンの左) に置く追加要素 (例: ArticlePeek の「記事画面で開く」) */
  headerExtra?: React.ReactNode;
  /** 閉じるボタンの aria-label。既定は "閉じる"。 */
  closeLabel?: string;
  /** true ならモバイル (md 未満) に限りパネル幅を「画面幅 - 12px」にし、左の細い gutter と
   * 角丸・強めの左シャドウでオーバーレイであることを示しつつ横幅を広く使う。
   * 左端中央の grabber はスクロール領域の外に置くため常時追従する。 */
  mobileGutter?: boolean;
  /** true なら右フリックでこの Drawer を閉じられるようにする (touch イベント前提)。 */
  swipeToClose?: boolean;
  children: React.ReactNode;
}

export function Drawer({
  isOpen,
  onClose,
  title,
  widthClass = "md:w-[min(92vw,72rem)]",
  headerExtra,
  closeLabel = "閉じる",
  mobileGutter = false,
  swipeToClose = false,
  children,
}: DrawerProps) {
  const [phase, setPhase] = useState<DrawerPhase>(() => (isOpen ? "entering" : "closed"));
  const backdropRef = useRef<HTMLDivElement>(null);
  const closeTimerRef = useRef<number | null>(null);
  const swipeExitRef = useRef<SwipeExitInfo | null>(null);

  // isOpen が false に変わった瞬間、呼び出し側が children を null/false にしても
  // slide-out の間は直前の内容を描画し続ける (真っ白な板が閉じるのを防ぐ)。
  const lastTitleRef = useRef(title);
  const lastHeaderExtraRef = useRef(headerExtra);
  const lastChildrenRef = useRef(children);
  if (isOpen) {
    lastTitleRef.current = title;
    lastHeaderExtraRef.current = headerExtra;
    lastChildrenRef.current = children;
  }

  const mounted = isOpen || phase !== "closed";

  const handleSwipeExitStart = useCallback((info: SwipeExitInfo) => {
    swipeExitRef.current = info;
  }, []);

  const panelRef = useSwipeToClose<HTMLDivElement>({
    onClose,
    onExitStart: handleSwipeExitStart,
    disabled: !swipeToClose || !isOpen,
    backdropRef,
  });

  // 開閉の状態遷移 (rapid reopen 時は closeTimer をキャンセルして途中位置から戻す)。
  useEffect(() => {
    if (closeTimerRef.current !== null) {
      window.clearTimeout(closeTimerRef.current);
      closeTimerRef.current = null;
    }

    if (isOpen) {
      swipeExitRef.current = null;
      if (prefersReducedMotion()) {
        setPhase("open");
        return;
      }
      if (phase === "closing") {
        setPhase("open");
        return;
      }
      setPhase("entering");
      let raf2: number | null = null;
      const raf1 = window.requestAnimationFrame(() => {
        raf2 = window.requestAnimationFrame(() => {
          setPhase("open");
        });
      });
      return () => {
        window.cancelAnimationFrame(raf1);
        if (raf2 !== null) window.cancelAnimationFrame(raf2);
      };
    }

    if (phase === "closed") return;
    if (prefersReducedMotion()) {
      swipeExitRef.current = null;
      setPhase("closed");
      return;
    }
    const exitDurationMs = swipeExitRef.current?.durationMs ?? EXIT_MS;
    setPhase("closing");
    closeTimerRef.current = window.setTimeout(() => {
      closeTimerRef.current = null;
      swipeExitRef.current = null;
      setPhase("closed");
    }, exitDurationMs + EXIT_UNMOUNT_BUFFER_MS);
    return () => {
      if (closeTimerRef.current !== null) {
        window.clearTimeout(closeTimerRef.current);
        closeTimerRef.current = null;
      }
    };
    // phase を deps に含めない: isOpen のエッジ変化だけに応答して timer を回す。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isOpen]);

  // ESC で close + scroll lock
  useEffect(() => {
    if (!isOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    const prevOverflow = document.body.style.overflow;
    const prevPaddingRight = document.body.style.paddingRight;
    // overflow:hidden で縦スクロールバーが消えるとコンテンツ幅が広がり、背景の
    // オブジェクトが右へ数 px ずれる (classic scrollbar 環境)。消える幅と同じ
    // padding-right を補償してレイアウト幅を不変に保つ (モーダルの定石)。
    const scrollbarWidth = window.innerWidth - document.documentElement.clientWidth;
    document.body.style.overflow = "hidden";
    if (scrollbarWidth > 0) document.body.style.paddingRight = `${scrollbarWidth}px`;
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = prevOverflow;
      document.body.style.paddingRight = prevPaddingRight;
    };
  }, [isOpen, onClose]);

  if (!mounted) return null;

  const isVisible = phase === "open";
  const reduced = prefersReducedMotion();
  const displayTitle = isOpen ? title : lastTitleRef.current;
  const displayHeaderExtra = isOpen ? headerExtra : lastHeaderExtraRef.current;
  const displayChildren = isOpen ? children : lastChildrenRef.current;

  const swipeExit = phase === "closing" ? swipeExitRef.current : null;
  const closedTransform = swipeExit ? `translateX(${swipeExit.targetPx}px)` : "translateX(100%)";
  const exitMs = swipeExit?.durationMs ?? EXIT_MS;

  const panelTransition =
    reduced || phase === "entering"
      ? "none"
      : phase === "closing"
        ? `transform ${exitMs}ms ${DRAWER_SHEET_EASING}`
        : `transform ${ENTER_MS}ms ${DRAWER_SHEET_EASING}`;

  const backdropTransition =
    reduced || phase === "entering"
      ? "none"
      : phase === "closing"
        ? `opacity ${exitMs}ms ease-out`
        : `opacity ${ENTER_MS}ms ease-out`;

  // body 直下に portal で描画する。ページ内に置くと親の space-y-* の margin が
  // fixed 要素にも乗って上端に隙間が出る (実害確認済) ほか、祖先の transform/filter
  // で fixed の基準がズレる事故も防げる。
  return createPortal(
    <div
      aria-modal="true"
      role="dialog"
      aria-label={displayTitle}
      className="fixed inset-0 z-50 m-0 flex justify-end"
    >
      {/* Backdrop — ドラッグ割合と開閉状態の両方に opacity が連動 */}
      <div
        ref={backdropRef}
        onClick={onClose}
        style={{
          opacity: isVisible ? 1 : 0,
          transition: backdropTransition,
          willChange: "opacity",
        }}
        className={`absolute inset-0 bg-black/45 backdrop-blur-sm ${
          phase === "closing" ? "pointer-events-none" : ""
        }`}
      />
      {/* Drawer panel — 外枠はスクロールさせず、grabber とヘッダを常時固定する。 */}
      <div
        ref={panelRef}
        data-drawer-phase={phase}
        style={{
          transform: isVisible ? "translateX(0px)" : closedTransform,
          transition: panelTransition,
          willChange: "transform",
        }}
        className={`relative z-10 flex flex-col overflow-hidden ${
          mobileGutter ? "w-[calc(100%-12px)] rounded-l-xl md:rounded-none" : "w-full"
        } ${widthClass} max-w-full md:max-w-[95vw] h-full bg-bg border-l border-border-default shadow-[-12px_0_32px_rgba(0,0,0,0.45)]`}
      >
        {mobileGutter && (
          <div
            aria-hidden="true"
            data-drawer-grabber
            className="md:hidden pointer-events-none absolute left-1.5 top-1/2 -translate-y-1/2 z-30 w-1 h-12 rounded-full bg-fg-subtle/50"
          />
        )}
        <header className="shrink-0 bg-bg/95 backdrop-blur-md border-b border-border-subtle px-5 py-3 flex items-center justify-between gap-2">
          <h3 className="m-0 min-w-0 truncate text-md font-bold text-fg tracking-tight">
            {displayTitle}
          </h3>
          <div className="flex items-center gap-2 shrink-0">
            {displayHeaderExtra}
            <button
              type="button"
              onClick={onClose}
              aria-label={closeLabel}
              className="text-fg-muted hover:text-fg hover:bg-surface-2 rounded-md w-8 h-8 inline-flex items-center justify-center text-lg leading-none transition-colors cursor-pointer"
            >
              ×
            </button>
          </div>
        </header>
        <div data-drawer-scroll className="flex-1 min-h-0 overflow-y-auto p-4">
          {displayChildren}
        </div>
      </div>
    </div>,
    document.body,
  );
}
