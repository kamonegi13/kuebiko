import type { UseQueryResult } from "@tanstack/react-query";
import type { ReactElement, ReactNode } from "react";

function isStaticBuild(): boolean {
  return import.meta.env.VITE_MIRROR === "1";
}

export interface QueryErrorProps {
  what: string;
  error: unknown;
  onRetry?: () => void;
}

/** 問い合わせ失敗の表示 (M7)。運用版は 0 件と誤認させない文言 + 再読み込み、静的版はこの版に無い旨。 */
export function QueryError({ what, onRetry }: QueryErrorProps): ReactElement {
  const isStatic = isStaticBuild();
  return (
    <div
      role="alert"
      className="rounded-md border border-border-default bg-surface-2 px-3 py-2 text-sm text-fg-muted"
    >
      {isStatic ? (
        <span>この版では{what}を表示できません。</span>
      ) : (
        <span className="flex flex-wrap items-center gap-2">
          <span>{what}を取得できませんでした。件数が 0 という意味ではありません。</span>
          {onRetry && (
            <button
              type="button"
              onClick={onRetry}
              className="rounded border border-border-default bg-surface-1 px-2 py-0.5 text-xs text-fg hover:bg-surface-3"
            >
              再読み込み
            </button>
          )}
        </span>
      )}
    </div>
  );
}

export interface QueryStateProps<T> {
  query: Pick<UseQueryResult<T>, "data" | "error" | "isPending" | "refetch">;
  what: string;
  isEmpty?: (data: T) => boolean;
  emptyText: string;
  children: (data: T) => ReactNode;
}

/** 取得状態 (data / 再取得失敗 / 失敗 / 読み込み中 / 0 件) を一貫して描く部品 (M7)。 */
export function QueryState<T>({
  query,
  what,
  isEmpty,
  emptyText,
  children,
}: QueryStateProps<T>): ReactElement {
  const retry = () => {
    void query.refetch();
  };

  if (query.data !== undefined) {
    const empty = isEmpty ? isEmpty(query.data) : false;
    return (
      <>
        {query.error && <QueryError what={what} error={query.error} onRetry={retry} />}
        {empty ? (
          <div className="p-4 text-center text-sm text-fg-subtle">{emptyText}</div>
        ) : (
          children(query.data)
        )}
      </>
    );
  }

  if (query.error) {
    return <QueryError what={what} error={query.error} onRetry={retry} />;
  }

  if (query.isPending) {
    return <div className="p-4 text-sm text-fg-muted">読み込み中…</div>;
  }

  return <div className="p-4 text-center text-sm text-fg-subtle">{emptyText}</div>;
}
