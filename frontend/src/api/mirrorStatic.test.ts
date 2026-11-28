import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { fetchEventNewsDetailStatic } from "./mirrorStatic";

const json = (body: unknown) =>
  new Response(JSON.stringify(body), { headers: { "content-type": "application/json" } });
const html = () => new Response("<!doctype html>", { headers: { "content-type": "text/html" } });

describe("事象の詳細 (写し)", () => {
  let original: typeof window.fetch;
  const served: Record<string, unknown> = {
    "/data/meta.json": { shards: { articles: 128, eventnews: 160 } },
    "/data/shards/eventnews/079.json": { items: [{ id: "ev-123", item: { id: "ev-123" } }] },
  };

  beforeEach(() => {
    original = window.fetch;
    window.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const u = String(input);
      return u in served ? json(served[u]) : html();
    }) as typeof window.fetch;
  });
  afterEach(() => {
    window.fetch = original;
  });

  test("束から引く", async () => {
    expect(await fetchEventNewsDetailStatic("ev-123")).toEqual({ id: "ev-123" });
  });

  test("無い id は従来の静的配信と同じ 404 で失敗する", async () => {
    await expect(fetchEventNewsDetailStatic("no-such-event")).rejects.toThrow("404");
  });
});
