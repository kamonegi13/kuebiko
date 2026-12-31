import { Component, type ErrorInfo, type ReactNode } from "react";

const RELOAD_GUARD_KEY = "kuebiko:chunk_reload_at";
const RELOAD_COOLDOWN_MS = 30_000;

function isChunkLoadError(err: unknown): boolean {
  const msg = err instanceof Error ? err.message : String(err ?? "");
  return (
    msg.includes("Failed to fetch dynamically imported module") ||
    msg.includes("Importing a module script failed") ||
    msg.includes("Loading chunk") ||
    msg.includes("ChunkLoadError")
  );
}

interface Props {
  children: ReactNode;
}

interface State {
  hasError: boolean;
}

/**
 * Step B4 (3C): デプロイ直後の旧ハッシュ chunk 404 で画面が固まるのを防ぐ ErrorBoundary。
 * 動的 import 失敗を検知したら 30 秒に 1 回だけ自動リロードして最新 index.html を取り直す。
 */
export class ChunkErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false };

  static getDerivedStateFromError(): State {
    return { hasError: true };
  }

  componentDidCatch(error: Error, _info: ErrorInfo): void {
    if (!isChunkLoadError(error) || typeof window === "undefined") return;
    try {
      const now = Date.now();
      const prev = Number(window.sessionStorage.getItem(RELOAD_GUARD_KEY) || "0");
      if (!Number.isFinite(prev) || now - prev > RELOAD_COOLDOWN_MS) {
        window.sessionStorage.setItem(RELOAD_GUARD_KEY, String(now));
        window.location.reload();
      }
    } catch {
      // sessionStorage 利用不可時はフォールバック UI を表示
    }
  }

  render(): ReactNode {
    if (this.state.hasError) {
      return (
        <div className="max-w-[640px] mx-auto p-8 text-center">
          <p className="text-fg text-base mb-3">画面の読み込みに失敗しました（更新直後の可能性があります）。</p>
          <button
            type="button"
            onClick={() => window.location.reload()}
            className="rounded border border-border-subtle bg-surface-2 px-3 py-1.5 text-sm text-fg hover:bg-surface-3"
          >
            再読み込み
          </button>
        </div>
      );
    }
    return this.props.children;
  }
}
