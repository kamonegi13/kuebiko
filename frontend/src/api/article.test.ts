import { afterEach, describe, expect, it, vi } from "vitest";
import { translateArticle } from "./article";

describe("translateArticle async polling", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.useRealTimers();
  });

  it("status が idle に戻った場合 (再起動等) は明示エラーを投げる", async () => {
    vi.useFakeTimers();
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({
        ok: true,
        status: 202,
        json: async () => ({ article_id: "a1", status: "running", body_ja: null, cached: false }),
      })
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => ({ article_id: "a1", status: "idle", body_ja: null, cached: false }),
      });
    vi.stubGlobal("fetch", fetchMock);

    const promise = translateArticle("a1");
    const assertion = expect(promise).rejects.toThrow("翻訳処理が中断されました");
    await vi.advanceTimersByTimeAsync(2500);
    await assertion;
  });

  it("running → done で翻訳本文を返す", async () => {
    vi.useFakeTimers();
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({
        ok: true,
        status: 202,
        json: async () => ({ article_id: "a2", status: "running", body_ja: null, cached: false }),
      })
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => ({
          article_id: "a2",
          status: "done",
          body_ja: "日本語訳テキスト",
          cached: false,
        }),
      });
    vi.stubGlobal("fetch", fetchMock);

    const promise = translateArticle("a2");
    await vi.advanceTimersByTimeAsync(2500);
    const res = await promise;
    expect(res.body_ja).toBe("日本語訳テキスト");
  });
});
