import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import type { ReactElement } from "react";
import { afterEach, describe, expect, test, vi } from "vitest";
import { QueryState } from "./QueryState";

function renderWithQuery(ui: ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

describe("QueryState (M7)", () => {
  afterEach(() => {
    cleanup();
    vi.unstubAllEnvs();
  });

  test("失敗は 0 件と表示しない", () => {
    const refetch = vi.fn();
    renderWithQuery(
      <QueryState
        query={{ data: undefined, error: new Error("HTTP 500"), isPending: false, refetch }}
        what="脅威アクター"
        emptyText="条件に一致する actor がいません"
      >
        {() => <div>ok</div>}
      </QueryState>,
    );
    expect(
      screen.getByText("脅威アクターを取得できませんでした。件数が 0 という意味ではありません。"),
    ).toBeTruthy();
    expect(screen.queryByText("条件に一致する actor がいません")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "再読み込み" }));
    expect(refetch).toHaveBeenCalledTimes(1);
  });

  test("静的版の失敗は「この版では表示できません」を出し再読み込みを出さない", () => {
    vi.stubEnv("VITE_MIRROR", "1");
    renderWithQuery(
      <QueryState
        query={{ data: undefined, error: new Error("HTTP 501"), isPending: false, refetch: vi.fn() }}
        what="国の記事"
        emptyText="該当する記事がありません"
      >
        {() => <div>ok</div>}
      </QueryState>,
    );
    expect(screen.getByText("この版では国の記事を表示できません。")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "再読み込み" })).toBeNull();
  });

  test("読み込み中は読み込み文言を出す", () => {
    renderWithQuery(
      <QueryState
        query={{ data: undefined, error: null, isPending: true, refetch: vi.fn() }}
        what="情勢の一覧"
        emptyText="0 件"
      >
        {() => <div>ok</div>}
      </QueryState>,
    );
    expect(screen.getByText("読み込み中…")).toBeTruthy();
  });

  test("本当に 0 件のときだけ emptyText を出す", () => {
    renderWithQuery(
      <QueryState<string[]>
        query={{ data: [], error: null, isPending: false, refetch: vi.fn() }}
        what="情勢の一覧"
        isEmpty={(d) => d.length === 0}
        emptyText="該当する情勢はありません"
      >
        {(d) => <div>{d.length}</div>}
      </QueryState>,
    );
    expect(screen.getByText("該当する情勢はありません")).toBeTruthy();
  });

  test("data ありで再取得が失敗したときは中身を保ち上に失敗文を出す", () => {
    renderWithQuery(
      <QueryState<string[]>
        query={{ data: ["a"], error: new Error("500"), isPending: false, refetch: vi.fn() }}
        what="脅威マップ"
        isEmpty={(d) => d.length === 0}
        emptyText="0 件"
      >
        {(d) => <div>item:{d[0]}</div>}
      </QueryState>,
    );
    expect(screen.getByText("item:a")).toBeTruthy();
    expect(
      screen.getByText("脅威マップを取得できませんでした。件数が 0 という意味ではありません。"),
    ).toBeTruthy();
  });
});
