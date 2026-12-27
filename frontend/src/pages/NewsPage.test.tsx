import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

const capMock = vi.hoisted(() => ({
  mode: "static" as "full" | "viewer" | "anonymous" | "static",
  canWrite: false,
  canRunJobs: false,
  canUseServer: false,
  canSeeOpsPages: false,
}));

const articlesListMock = vi.hoisted(() => vi.fn());

vi.mock("../hooks/useCapability", () => ({
  useCapability: () => capMock,
}));

vi.mock("../api/articles", () => ({
  articlesApi: { list: articlesListMock },
}));

vi.mock("../components/channel", () => ({
  useChannelMeta: () => () => ({ label: "ch", tone: "" }),
}));

vi.mock("../components/news/NewsViewTabs", () => ({
  NewsViewTabs: () => null,
}));

vi.mock("../components/news/facets", async () => {
  const actual = await vi.importActual<typeof import("../components/news/facets")>(
    "../components/news/facets",
  );
  return {
    ...actual,
    useFacetOptions: () => ({
      category: [{ value: "", label: "カテゴリ: 全て" }],
      feed: [{ value: "", label: "サイト: 全て" }],
      intent: [
        { value: "", label: "意図: 全て" },
        { value: "espionage", label: "諜報" },
      ],
      pir: [{ value: "", label: "SIR: 全て" }],
      actor: [{ value: "", label: "アクター: 全て" }],
      vendor: ["Fortinet"],
      channel: [{ value: "", label: "チャンネル: 全て" }],
    }),
  };
});

import { NewsPage } from "./NewsPage";

function renderNews(search = "") {
  window.history.replaceState(null, "", search ? `/app/news${search}` : "/app/news");
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <NewsPage />
    </QueryClientProvider>,
  );
}

describe("NewsPage (SF-07)", () => {
  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
    window.history.replaceState(null, "", "/app/news");
  });

  test("static hides unsupported facets", async () => {
    capMock.mode = "static";
    articlesListMock.mockResolvedValue({ articles: [], count: 0 });
    renderNews();

    fireEvent.click(screen.getByRole("button", { name: /詳細な絞り込み/ }));

    expect(screen.queryByText("カテゴリ: 全て")).not.toBeNull();
    expect(screen.queryByText("サイト: 全て")).not.toBeNull();
    expect(screen.queryByText("意図: 全て")).toBeNull();
    expect(screen.queryByText("SIR: 全て")).toBeNull();
    expect(screen.queryByText("アクター: 全て")).toBeNull();
    expect(screen.queryByText("本文: 全て")).toBeNull();
    expect(screen.queryByPlaceholderText(/影響ベンダ|ベンダー/)).toBeNull();
  });

  test("unsupported filter shows unavailable, not zero", async () => {
    capMock.mode = "static";
    articlesListMock.mockRejectedValue(new Error("HTTP 501"));
    renderNews("?intent=espionage");

    expect(
      await screen.findByText("この版では記事の一覧を表示できません。"),
    ).toBeTruthy();
    expect(screen.queryByText(/該当記事がありません/)).toBeNull();
  });
});
