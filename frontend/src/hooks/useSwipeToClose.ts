// 右フリックでパネルを閉じる汎用 hook (モバイル記事ピークの誤操作根治の一部)。
// 返す ref を対象要素 (パネル本体) に付けると、touchstart/touchmove/touchend を直接
// addEventListener し、水平優勢と判定した間だけ el.style.transform で指に追従させる。
// (React state 経由の再レンダーは 60fps 追従にオーバーヘッドが乗るため、DOM を直接操作する)
//
// 横スクロール衝突の回避: タッチ開始点の祖先に「横スクロール可能かつ scrollLeft > 0
// (= まだ左へスクロールできる余地がある)」要素があれば、このジェスチャは開始しない
// (表の overflow-x-auto — CLAUDE.md の横スクロール規約 — から操作を奪わない)。
//
// 滑らかな離脱 (2026-12-27 改修):
// - 離した瞬間に transition: none を抜けて即 translateX(...) を書き換えると、ブラウザが
//   同一フレームでまとめてしまいアニメーションが飛ぶ (いきなり畳まれて見える主因)。
//   必ず getBoundingClientRect() で現在位置を確定させてから exit transition を始める。
// - exit は % ではなく px (panelWidth) で統一し、残り距離と離脱速度から所要時間を算出して
//   onExitStart 経由で Drawer 側と同一のターゲット・時間・イージングを共有する。

import { useEffect, useRef, type RefObject } from "react";

import {
  DIRECTION_LOCK_PX,
  DIRECTION_LOCK_RATIO,
  startsInsideScrollRoom,
} from "./swipeGeometry";

const CLOSE_RATIO_THRESHOLD = 0.28; // パネル幅に対する移動量の閾値 (28%)
const CLOSE_VELOCITY_PX_MS = 0.45; // 離す瞬間の速度閾値 (px/ms)
const VELOCITY_WINDOW_MS = 80; // 速度平滑化ウィンドウ (1 サンプルのノイズ対策)
const SNAP_BACK_TRANSITION_MS = 240;
const EXIT_MIN_MS = 180;
const EXIT_MAX_MS = 300;
const EXIT_BASE_MS = 260;
export const DRAWER_SHEET_EASING = "cubic-bezier(0.32, 0.72, 0, 1)";

export interface SwipeExitInfo {
  readonly targetPx: number;
  readonly durationMs: number;
}

export interface UseSwipeToCloseOptions {
  /** 閾値を超えて指を離したときに呼ぶ */
  onClose: () => void;
  /** スワイプで離脱アニメーションを開始する直前に呼ぶ (Drawer 側と値を揃える) */
  onExitStart?: (info: SwipeExitInfo) => void;
  /** true の間は判定・追従を一切行わない (パネル非表示時など)。default false */
  disabled?: boolean;
  /** ドラッグ量に連動して不透明度を下げる背景 backdrop 要素 (任意) */
  backdropRef?: RefObject<HTMLElement>;
}

type DragPhase = "idle" | "pending" | "swiping" | "rejected";

interface TouchSample {
  x: number;
  t: number;
}

function computeExitDurationMs(remainingPx: number, panelWidth: number, velocity: number): number {
  if (panelWidth <= 0) return EXIT_BASE_MS;
  const remainingRatio = Math.min(1, Math.max(0.15, remainingPx / panelWidth));
  // 勢いよく払ったときは速め、ゆっくり閾値を越えて離したときは落ち着いた速度で畳む
  const distanceMs = EXIT_BASE_MS * (0.65 + 0.35 * remainingRatio);
  const speedMs = velocity > 0.3 ? remainingPx / velocity : EXIT_MAX_MS;
  const blended = Math.min(distanceMs, speedMs * 1.15);
  return Math.round(Math.min(EXIT_MAX_MS, Math.max(EXIT_MIN_MS, blended)));
}

export function useSwipeToClose<T extends HTMLElement>(
  options: UseSwipeToCloseOptions,
): RefObject<T> {
  const ref = useRef<T>(null);
  const onCloseRef = useRef(options.onClose);
  onCloseRef.current = options.onClose;
  const onExitStartRef = useRef(options.onExitStart);
  onExitStartRef.current = options.onExitStart;
  const backdropRef = options.backdropRef;
  const disabled = options.disabled ?? false;

  useEffect(() => {
    const el = ref.current;
    if (!el || disabled) return;

    let phase: DragPhase = "idle";
    let startX = 0;
    let startY = 0;
    let panelWidth = 0;
    let lastX = 0;
    let velocity = 0; // px/ms、正 = 右向き
    let samples: TouchSample[] = [];

    const getBackdrop = () => backdropRef?.current ?? null;

    const resolveWidth = () => {
      const measured = el.getBoundingClientRect().width || el.offsetWidth;
      if (measured > 0) return measured;
      return typeof window !== "undefined" && window.innerWidth > 0 ? window.innerWidth : 360;
    };

    const applyFollow = (dx: number) => {
      el.style.transition = "none";
      el.style.transform = `translateX(${dx}px)`;
      const backdrop = getBackdrop();
      if (backdrop && panelWidth > 0) {
        const progress = Math.min(1, Math.max(0, dx / panelWidth));
        backdrop.style.transition = "none";
        backdrop.style.opacity = String(1 - progress);
      }
    };

    const commitCurrentStyle = (dx: number) => {
      el.style.transition = "none";
      el.style.transform = `translateX(${dx}px)`;
      const backdrop = getBackdrop();
      if (backdrop && panelWidth > 0) {
        const progress = Math.min(1, Math.max(0, dx / panelWidth));
        backdrop.style.transition = "none";
        backdrop.style.opacity = String(1 - progress);
      }
      // 同一フレームでの transition スキップを防ぎ、現在の指位置から確実に補間を開始させる
      void el.getBoundingClientRect();
    };

    const snapBack = (currentDx: number) => {
      commitCurrentStyle(currentDx);
      el.style.transition = `transform ${SNAP_BACK_TRANSITION_MS}ms ${DRAWER_SHEET_EASING}`;
      el.style.transform = "translateX(0px)";
      const backdrop = getBackdrop();
      if (backdrop) {
        backdrop.style.transition = `opacity ${SNAP_BACK_TRANSITION_MS}ms ease-out`;
        backdrop.style.opacity = "1";
      }
    };

    const slideOutAndClose = (currentDx: number) => {
      const targetPx = Math.ceil(panelWidth);
      const remainingPx = Math.max(0, targetPx - currentDx);
      const durationMs = computeExitDurationMs(remainingPx, targetPx, velocity);

      commitCurrentStyle(currentDx);
      el.style.transition = `transform ${durationMs}ms ${DRAWER_SHEET_EASING}`;
      el.style.transform = `translateX(${targetPx}px)`;
      const backdrop = getBackdrop();
      if (backdrop) {
        backdrop.style.transition = `opacity ${durationMs}ms ease-out`;
        backdrop.style.opacity = "0";
      }
      onExitStartRef.current?.({ targetPx, durationMs });
      onCloseRef.current();
    };

    const onTouchStart = (e: TouchEvent) => {
      if (e.touches.length !== 1) {
        // swiping 中に2本目の指が触れた場合、素通しで idle に落とすと transform が
        // 追従した位置のまま凍結残留する。視覚的に元へ戻してから中断する。
        if (phase === "swiping") snapBack(Math.max(0, lastX - startX));
        phase = "idle";
        return;
      }
      const touch = e.touches[0];
      // 右フリックで閉じる = 左へスクロールする操作と競合する。競合する向きだけ譲る。
      if (startsInsideScrollRoom(e.target as Element | null, el, "right")) {
        phase = "rejected";
        return;
      }
      const now = Date.now();
      startX = touch.clientX;
      startY = touch.clientY;
      lastX = startX;
      velocity = 0;
      samples = [{ x: startX, t: now }];
      panelWidth = resolveWidth();
      phase = "pending";
    };

    const onTouchMove = (e: TouchEvent) => {
      if (phase === "idle" || phase === "rejected") return;
      if (e.touches.length !== 1) return;
      const touch = e.touches[0];
      const dx = touch.clientX - startX;
      const dy = touch.clientY - startY;

      if (phase === "pending") {
        if (Math.abs(dx) < DIRECTION_LOCK_PX && Math.abs(dy) < DIRECTION_LOCK_PX) return;
        const horizontal = Math.abs(dx) > DIRECTION_LOCK_RATIO * Math.abs(dy);
        if (!horizontal || dx <= 0) {
          phase = "rejected";
          return;
        }
        phase = "swiping";
      }

      if (phase !== "swiping") return;
      // ページ/backdrop のスクロールや OS のジェスチャに奪われないよう明示的に止める
      // (このリスナは passive:false で登録する)
      e.preventDefault();

      const now = Date.now();
      samples.push({ x: touch.clientX, t: now });
      while (samples.length > 2 && now - samples[0].t > VELOCITY_WINDOW_MS) {
        samples.shift();
      }
      const oldest = samples[0];
      const dt = now - oldest.t;
      velocity = dt > 0 ? (touch.clientX - oldest.x) / dt : 0;
      lastX = touch.clientX;

      applyFollow(Math.max(0, dx));
    };

    const onTouchEnd = (e: TouchEvent) => {
      // 2本目の指がまだ触れている間 (e.touches に残りがある) は主指のジェスチャを
      // 確定させない — 最後の指が離れた (touches.length === 0) ときだけ判定する。
      if (e.touches.length !== 0) return;
      if (phase !== "swiping") {
        phase = "idle";
        return;
      }
      const dx = Math.max(0, lastX - startX);
      const ratio = panelWidth > 0 ? dx / panelWidth : 0;
      const shouldClose = ratio > CLOSE_RATIO_THRESHOLD || velocity > CLOSE_VELOCITY_PX_MS;
      phase = "idle";
      if (shouldClose) {
        slideOutAndClose(dx);
        return;
      }
      snapBack(dx);
    };

    const onTouchCancel = () => {
      if (phase === "swiping") snapBack(Math.max(0, lastX - startX));
      phase = "idle";
    };

    el.addEventListener("touchstart", onTouchStart, { passive: true });
    el.addEventListener("touchmove", onTouchMove, { passive: false });
    el.addEventListener("touchend", onTouchEnd, { passive: true });
    el.addEventListener("touchcancel", onTouchCancel, { passive: true });

    return () => {
      // exit アニメーション中に transform / opacity を消さないよう、リスナのみ解除する
      // (最終的な位置・表示は Drawer 側の phase 遷移が管理する)。
      el.removeEventListener("touchstart", onTouchStart);
      el.removeEventListener("touchmove", onTouchMove);
      el.removeEventListener("touchend", onTouchEnd);
      el.removeEventListener("touchcancel", onTouchCancel);
    };
  }, [disabled, backdropRef]);

  return ref;
}
