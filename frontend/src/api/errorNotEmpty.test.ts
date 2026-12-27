/**
 * M7: useQuery を呼ぶ画面・部品が取得失敗を黙って 0 件に見せないことを固定するテスト。
 *
 * surfaces.md M7:
 *   src/**\/*.tsx のうち useQuery( を含むファイルは QueryState・QueryError・isError・
 *   .error・WidgetError のいずれかを含むこと。例外は定数 ALLOW に理由付きで書く。
 */

import fs from "node:fs";
import path from "node:path";
import { describe, expect, test } from "vitest";

const SRC_ROOT = path.resolve(__dirname, "..");

const ERROR_TOKENS = ["QueryState", "QueryError", "isError", ".error", "WidgetError"] as const;

const ALLOW: Record<string, string> = {
  "components/channel.tsx": "チャンネル表示名解決用の補助フック (取得失敗時は id そのままを返す)",
  "components/tabs/PMESIITab.tsx": "SF-09 (束 2-7) で本体削除予定の旧到達不能タブ",
  "pages/QuestionsPage.tsx": "SF-09 (束 2-7) で削除予定の旧到達不能ページ",
};

function walkTsx(dir: string, out: string[] = []): string[] {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      walkTsx(full, out);
    } else if (entry.name.endsWith(".tsx") && !entry.name.includes(".test.")) {
      out.push(full);
    }
  }
  return out;
}

describe("errorNotEmpty (M7)", () => {
  test("every .tsx file calling useQuery handles errors explicitly", () => {
    const violations: string[] = [];
    for (const file of walkTsx(SRC_ROOT)) {
      const rel = path.relative(SRC_ROOT, file).split(path.sep).join("/");
      if (rel in ALLOW) continue;
      const src = fs.readFileSync(file, "utf-8");
      if (!src.includes("useQuery(")) continue;
      const hasHandler = ERROR_TOKENS.some((tok) => src.includes(tok));
      if (!hasHandler) {
        violations.push(rel);
      }
    }
    expect(violations).toEqual([]);
  });
});
