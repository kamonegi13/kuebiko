import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

const SRC_ROOT = path.resolve(__dirname, "..");

/** M7: `.read_only` の直接参照が許されるファイル (useCapability 経由へ統一)。 */
const ALLOWED_FILES = new Set([
  "hooks/useRuntimeFlags.ts",
  "hooks/useCapability.ts",
  "hooks/useWebSocket.ts",
  "components/OpsLoginLanding.tsx",
]);

function walkFiles(dir: string): string[] {
  const out: string[] = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      out.push(...walkFiles(full));
    } else if (
      (entry.name.endsWith(".ts") || entry.name.endsWith(".tsx")) &&
      !entry.name.includes(".test.")
    ) {
      out.push(full);
    }
  }
  return out;
}

describe("capability usage gate (M7)", () => {
  it("forbids direct .read_only / destructured read_only outside allowed hooks", () => {
    const violations: string[] = [];
    const pattern = /\.read_only\b|\{\s*[^}]*\bread_only\b/;
    for (const file of walkFiles(SRC_ROOT)) {
      const rel = path.relative(SRC_ROOT, file).replace(/\\/g, "/");
      if (ALLOWED_FILES.has(rel)) continue;
      const lines = fs.readFileSync(file, "utf-8").split("\n");
      lines.forEach((line, idx) => {
        const trimmed = line.trim();
        if (trimmed.startsWith("//") || trimmed.startsWith("*")) return;
        if (pattern.test(line)) {
          violations.push(`${rel}:${idx + 1}: ${trimmed}`);
        }
      });
    }
    expect(violations).toEqual([]);
  });
});
