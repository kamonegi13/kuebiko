// 右フリックでパネルを閉じる汎用 hook (モバイル記事ピークの誤操作根治の一部)。
// 返す ref を対象要素 (パネル本体) に付けると、touchstart/touchmove/touchend を直接
// addEventListener し、水平優勢と判定した間だけ el.style.transform で指に追従させる。
// (React state 経由の再レンダーは 60fps 追従にオーバーヘッドが乗るため、DOM を直接操作する)
//
// 横スクロール衝突の回避: タッチ開始点の祖先に「横スクロール可能かつ scrollLeft > 0
// (= まだ左へスクロールできる余地がある)」要素があれば、このジェスチャは開始しない
// (表の overflow-x-auto — CLAUDE.md の横スクロール規約 — から操作を奪わない)。
// scrollLeft === 0 (もう左にはスクロールできない) ならこの要素の上で始まったタッチでも
// 通常どおり判定する (奪う余地が無いため)。
//
// 方向確定はタップ許容のため touchmove まで保留し (DIRECTION_LOCK_PX 未満は静観)、
// 一度「水平優勢 かつ 右向き」と確定したら touchend まで固定する (逆方向へ戻っても
// 縦スクロールへは戻さない — 一般的なタッチライブラリの direction-lock と同じ設計)。

import { useEffect, useRef, type RefObject } from "react";

import {
  DIRECTION_LOCK_PX,
  DIRECTION_LOCK_RATIO,
  startsInsideScrollRoom,
} from "./swipeGeometry";

const CLOSE_RATIO_THRESHOLD = 0.28; // パネル幅に対する移動量の閾値 (28%)
const CLOSE_VELOCITY_PX_MS = 0.45; // 離す瞬間の速度閾値 (px/ms)
const VELOCITY_WINDOW_MS = 80; // 速度平滑化ウィンドウ (1 サンプルのノイズ対策)
const SNAP_BACK_TRANSITION_MS = 200;
const EXIT_TRANSITION_MS = 200;
const SNAP_BACK_EASING = "cubic-bezier(0.16, 1, 0.3, 1)";
const EXIT_EASING = "cubic-bezier(0.2, 0.8, 0.2, 1)";

export interface UseSwipeToCloseOptions {
  /** 閾値を超えて指を離したときに呼ぶ */
  onClose: () => void;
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

export function useSwipeToClose<T extends HTMLElement>(
  options: UseSwipeToCloseOptions,
): RefObject<T> {
  const ref = useRef<T>(null);
  const onCloseRef = useRef(options.onClose);
  onCloseRef.current = options.onClose;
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

    const snapBack = () => {
      el.style.transition = `transform ${SNAP_BACK_TRANSITION_MS}ms ${SNAP_BACK_EASING}`;
      el.style.transform = "translateX(0px)";
      const backdrop = getBackdrop();
      if (backdrop) {
        backdrop.style.transition = `opacity ${SNAP_BACK_TRANSITION_MS}ms ease-out`;
        backdrop.style.opacity = "1";
      }
    };

    const slideOutAndClose = () => {
      el.style.transition = `transform ${EXIT_TRANSITION_MS}ms ${EXIT_EASING}`;
      el.style.transform = "translateX(100%)";
      const backdrop = getBackdrop();
      if (backdrop) {
        backdrop.style.transition = `opacity ${EXIT_TRANSITION_MS}ms ease-out`;
        backdrop.style.opacity = "0";
      }
      onCloseRef.current();
    };

    const onTouchStart = (e: TouchEvent) => {
      if (e.touches.length !== 1) {
        // swiping 中に2本目の指が触れた場合、素通しで idle に落とすと transform が
        // 追従した位置のまま凍結残留する。視覚的に元へ戻してから中断する。
        if (phase === "swiping") snapBack();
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
      panelWidth = el.getBoundingClientRect().width || el.offsetWidth;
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
        slideOutAndClose();
        return;
      }
      snapBack();
    };

    const onTouchCancel = () => {
      if (phase === "swiping") snapBack();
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
