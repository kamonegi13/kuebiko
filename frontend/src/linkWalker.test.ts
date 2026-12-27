import fs from "node:fs";
import path from "node:path";
import ts from "typescript";
import { describe, expect, it } from "vitest";
import canonical from "./routes.canonical.json";
import { resolveRoute } from "./routes";

const SRC_ROOT = path.resolve(__dirname);

function walkSourceFiles(dir: string): string[] {
  const out: string[] = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      out.push(...walkSourceFiles(full));
    } else if (
      (entry.name.endsWith(".ts") || entry.name.endsWith(".tsx")) &&
      !entry.name.includes(".test.") &&
      full !== path.join(SRC_ROOT, "routes.ts")
    ) {
      out.push(full);
    }
  }
  return out;
}

function isInsideNavMatcher(node: ts.Node, relFile: string): boolean {
  if (relFile !== "components/nav.ts") return false;
  let cur: ts.Node | undefined = node.parent;
  while (cur) {
    if (
      ts.isPropertyAssignment(cur) &&
      ts.isIdentifier(cur.name) &&
      (cur.name.text === "prefixes" || cur.name.text === "exact")
    ) {
      return true;
    }
    cur = cur.parent;
  }
  return false;
}

function isPathCheckCall(node: ts.Node): boolean {
  // pathname.startsWith("/app/...") のプレフィックス判定はリンクではない
  const p = node.parent;
  if (p && ts.isCallExpression(p) && ts.isPropertyAccessExpression(p.expression)) {
    if (p.expression.name.text === "startsWith" || p.expression.name.text === "endsWith") {
      return true;
    }
  }
  return false;
}

function extractInternalLinks(filePath: string): { line: number; raw: string; sample: string }[] {
  const rel = path.relative(SRC_ROOT, filePath).replace(/\\/g, "/");
  const text = fs.readFileSync(filePath, "utf-8");
  const sf = ts.createSourceFile(filePath, text, ts.ScriptTarget.ES2022, true);
  const found: { line: number; raw: string; sample: string }[] = [];

  function visit(node: ts.Node): void {
    if (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node)) {
      const val = node.text;
      if (val.startsWith("/app") && !isInsideNavMatcher(node, rel) && !isPathCheckCall(node)) {
        // "/app/intel" のようなベース定数連結 (${INTEL}/threats) は直親の TemplateSpan がチェックするので除外
        const isConstBase =
          val === "/app/intel" &&
          node.parent &&
          ts.isVariableDeclaration(node.parent) &&
          ts.isIdentifier(node.parent.name) &&
          node.parent.name.text === "INTEL";
        if (!isConstBase) {
          const line = sf.getLineAndCharacterOfPosition(node.getStart(sf)).line + 1;
          found.push({ line, raw: val, sample: val });
        }
      }
    } else if (ts.isTemplateExpression(node)) {
      const head = node.head.text;
      if (head.startsWith("/app") && !isInsideNavMatcher(node, rel)) {
        const parts = [head];
        for (const span of node.templateSpans) {
          // /app/intel/${tab} は ActiveIntelTab ("threats" | "operations")、他は数値・文字列 ID 兼用の "1"
          const placeholder = head === "/app/intel/" ? "threats" : "1";
          parts.push(placeholder, span.literal.text);
        }
        const sample = parts.join("");
        const line = sf.getLineAndCharacterOfPosition(node.getStart(sf)).line + 1;
        found.push({ line, raw: node.getText(sf), sample });
        return; // 子ノードの重複走査を避ける
      }
    }
    ts.forEachChild(node, visit);
  }
  visit(sf);
  return found;
}

function splitUrl(sample: string): { pathname: string; search: string; hash: string } {
  const hashIdx = sample.indexOf("#");
  const withoutHash = hashIdx >= 0 ? sample.slice(0, hashIdx) : sample;
  const hash = hashIdx >= 0 ? sample.slice(hashIdx) : "";
  const qIdx = withoutHash.indexOf("?");
  const pathname = qIdx >= 0 ? withoutHash.slice(0, qIdx) : withoutHash;
  const search = qIdx >= 0 ? withoutHash.slice(qIdx) : "";
  return { pathname, search, hash };
}

describe("internal link walker (SF-08)", () => {
  it("every canonical route resolves without redirect", () => {
    for (const p of canonical.exact) {
      const r = resolveRoute(p);
      expect(r.kind, `canonical exact route ${p}`).not.toBe("unknown");
      expect(r.redirectTo, `canonical exact route ${p} should not redirect`).toBeUndefined();
    }
    for (const sample of ["/app/run/123", "/app/article/abc", "/app/config/sir/edit/pir_1"]) {
      const r = resolveRoute(sample);
      expect(r.kind).not.toBe("unknown");
      expect(r.redirectTo).toBeUndefined();
    }
  });

  it("every internal href resolves without redirect", () => {
    const failures: string[] = [];
    for (const file of walkSourceFiles(SRC_ROOT)) {
      const rel = path.relative(SRC_ROOT, file).replace(/\\/g, "/");
      for (const link of extractInternalLinks(file)) {
        const { pathname, search, hash } = splitUrl(link.sample);
        // 静的配信のパス (/app/assets 等) や /app/ から始まる別オリジン案内用のプレフィックス以外を検査
        if (pathname === "/app/assets" || pathname === "/app/pwa") continue;
        const resolved = resolveRoute(pathname, search, hash);
        if (resolved.kind === "unknown") {
          failures.push(`${rel}:${link.line} "${link.raw}" -> unknown route`);
        } else if (resolved.redirectTo) {
          failures.push(`${rel}:${link.line} "${link.raw}" -> redirects to "${resolved.redirectTo}"`);
        }
      }
    }
    expect(failures).toEqual([]);
  });
});
