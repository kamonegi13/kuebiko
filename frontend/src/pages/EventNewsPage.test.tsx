import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { EventNewsPage } from "./EventNewsPage";

vi.mock("../api/eventnews", () => ({
  fetchEventNews: vi.fn().mockResolvedValue({
    items: [],
    total: 0,
    scan_capped: false,
  }),
  fetchEventNewsDetail: vi.fn(),
}));

vi.mock("../components/news/facets", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../components/news/facets")>();
  return {
    ...actual,
    useFacetOptions: () => ({
      categories: [],
      channels: [],
      feeds: [],
      actors: [],
      intents: [],
      pirs: [],
    }),
  };
});

describe("EventNewsPage", () => {
  beforeEach(() => {
    window.history.replaceState(null, "", "/app/eventnews");
  });

  it("default filter is announced and dismissed by showing all", () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <EventNewsPage />
      </QueryClientProvider>
    );

    expect(
      screen.getByText("深刻さ「注意以上」の事象を表示しています。参考程度の事象は含みません。")
    ).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "すべて表示" }));

    expect(
      screen.queryByText("深刻さ「注意以上」の事象を表示しています。参考程度の事象は含みません。")
    ).toBeNull();
  });
});
