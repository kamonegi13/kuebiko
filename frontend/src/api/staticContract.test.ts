import fs from "node:fs";
import path from "node:path";
import ts from "typescript";
import { describe, expect, it } from "vitest";

type AllowNode = boolean | string | { [k: string]: AllowNode };
type AllowTree = { [k: string]: AllowNode };

interface FamilyTypeSpec {
  file: string;
  typeName: string;
  /** 許可木側でラッパ (items.item / items / actors / feeds) の中へ降りる経路 */
  treePath?: string[];
}

const REPO_ROOT = path.resolve(__dirname, "../../..");
const API_DIR = path.resolve(__dirname);

const MIRROR_ALLOW: Record<string, AllowTree> = JSON.parse(
  fs.readFileSync(path.join(REPO_ROOT, "src/export/mirror_allow.json"), "utf-8"),
);
const PUBLIC_ALLOW: Record<string, AllowTree> = JSON.parse(
  fs.readFileSync(path.join(REPO_ROOT, "src/export/public_allow.json"), "utf-8"),
);

/** M6: 画面の型と許可木の対応表 (40 family)。 */
const FAMILY_TYPES: Record<string, FamilyTypeSpec> = {
  // types.ts (11)
  "/api/v1/intel-graph/snapshot": { file: "types.ts", typeName: "SnapshotResponse" },
  "/api/v1/intel-graph/threats": { file: "types.ts", typeName: "ThreatsResponse" },
  "/api/v1/intel-graph/synthesis": { file: "types.ts", typeName: "SynthesisResponse" },
  "/api/v1/intel-graph/synthesis/by-nation": { file: "types.ts", typeName: "SynthesisByNationResponse" },
  "/api/v1/intel-graph/situation": { file: "types.ts", typeName: "SituationResponse" },
  "/api/v1/intel-graph/situation/nations": { file: "types.ts", typeName: "NationsResponse" },
  "/api/v1/intel-graph/pmesii": { file: "types.ts", typeName: "PMESIIResponse" },
  "/api/v1/intel-graph/threats/actor/{id}": { file: "types.ts", typeName: "ActorDetail" },
  "/api/v1/intel-graph/daily-briefs": { file: "types.ts", typeName: "DailyBriefMetasResponse" },
  "/api/v1/intel-graph/daily-briefs/{id}": { file: "types.ts", typeName: "DailyBriefDetailResponse" },
  "/api/v1/intel-graph/brief-context": { file: "types.ts", typeName: "BriefContextResponse" },
  // pages.ts (4)
  "/api/v1/actors": { file: "pages.ts", typeName: "ActorsResponse" },
  "/api/v1/actors/observed-summary": { file: "pages.ts", typeName: "ActorsObservedSummaryResponse" },
  "/api/v1/actors/{id}/history": { file: "pages.ts", typeName: "ActorHistoryResponse" },
  "/api/v1/actors/{id}/situations": { file: "pages.ts", typeName: "ActorSituationsResponse" },
  // geo.ts (4)
  "/api/v1/geo/cyber-map": { file: "geo.ts", typeName: "CyberMapResponse" },
  "/api/v1/geo/sub-country-points": { file: "geo.ts", typeName: "SubCountryPointsResponse" },
  "/api/v1/geo/trend": { file: "geo.ts", typeName: "TrendResponse" },
  "/api/v1/geo/country/{iso}": { file: "geo.ts", typeName: "CountryArticlesResponse" },
  // pir.ts (5)
  "/api/v1/pir": { file: "pir.ts", typeName: "PirListResponse" },
  "/api/v1/pir/{id}": { file: "pir.ts", typeName: "Pir" },
  "/api/v1/pir/{id}/kpi": { file: "pir.ts", typeName: "KpiResponse" },
  "/api/v1/pir/dashboard/overview": { file: "pir.ts", typeName: "DashboardOverviewResponse" },
  "/api/v1/pir/options": { file: "pir.ts", typeName: "PirOption" },
  // spotlight.ts (2)
  "/api/v1/spotlight": { file: "spotlight.ts", typeName: "SpotlightListResponse" },
  "/api/v1/spotlight/{id}": { file: "spotlight.ts", typeName: "SpotlightSummary" },
  // jpci.ts (3)
  "/api/v1/questions": { file: "jpci.ts", typeName: "QuestionsResponse" },
  "/api/v1/jp-ci-board": { file: "jpci.ts", typeName: "JpCiBoardResponse" },
  "/api/v1/jp-ci-operators": { file: "jpci.ts", typeName: "OperatorsResponse" },
  // overview.ts / runs.ts / channels.ts / articles.ts / article.ts / eventnews.ts / publicNews.ts / search.ts (11)
  "/api/v1/dashboard/overview": { file: "overview.ts", typeName: "OverviewData" },
  "/api/v1/dashboard/summary": { file: "runs.ts", typeName: "DashboardSummary" },
  "/api/v1/channels": { file: "channels.ts", typeName: "ChannelsResponse" },
  "articles.json": { file: "articles.ts", typeName: "ArticleFeedResponse" },
  "shard:article-detail": {
    file: "article.ts",
    typeName: "ArticleDetailResponse",
    treePath: ["items", "item"],
  },
  "shard:eventnews-detail": {
    file: "eventnews.ts",
    typeName: "EventNewsDetail",
    treePath: ["items", "item"],
  },
  "eventnews.json": {
    file: "eventnews.ts",
    typeName: "EventNewsListItem",
    treePath: ["items"],
  },
  "public:news/{id}": { file: "publicNews.ts", typeName: "PublicNewsDetail" },
  "public:map.json": { file: "publicNews.ts", typeName: "PublicMapResponse" },
  "/api/v1/actor-options": {
    file: "search.ts",
    typeName: "ActorOption",
    treePath: ["actors"],
  },
  "/api/v1/feed-options": {
    file: "search.ts",
    typeName: "FeedOption",
    treePath: ["feeds"],
  },
};

/** 意図して公開面へ出さない欄 (surfaces.md M6「落とす表」と対)。 */
const OMITTED: Record<string, Record<string, string>> = {
  "shard:article-detail": {
    "items.item.note": "private: 個人の作業メモ",
    "items.item.discord_url": "operational: Discord 投稿先の内部 URL",
    "items.item.article.body": "forbidden: 原文の再配布禁止 (§9)",
    "items.item.article.body_ja": "forbidden: 本文和訳の再配布禁止 (§9)",
    "items.item.article.discord_message_id": "operational: 投稿先の id",
    "items.item.article.discord_channel_id": "operational: 投稿先の id",
    "items.item.article.routing_rule_id": "operational: 配信ルール内部 id",
    "items.item.article.routing_rule_label": "operational: 配信ルール名",
    "items.item.article.routing_reason": "operational: 配信判定理由",
    "items.item.article.routing_snapshot": "operational: 配信時点の深刻さスナップショット (AN-06)",
    "items.item.article.extraction_failure_reason": "operational: 抽出失敗理由",
    "items.item.article.body_source": "operational: 本文取得元",
  },
  "/api/v1/dashboard/summary": {
    "recent_runs": "operational: ジョブ実行という「いま」の状態",
    "next_run_at": "operational: 次回実行予定",
    "db_stats.*": "operational: DB テーブル行数 (articles だけ許可木に残す)",
    "summary.total_runs": "operational: 実行回数",
    "summary.extract_failure_rate": "operational: 抽出失敗率",
    "summary.stump_body_rate": "operational: 切り株率",
  },
  "/api/v1/feed-options": {
    "feeds.count": "operational: 収集量",
  },
  "/api/v1/channels": {
    "channels.webhook_env_key": "operational: webhook の環境変数名",
    "channels.push": "operational: Discord 配信設定 (_CHANNEL_PUBLIC_KEYS 外)",
    "channels.fallback": "operational: 配信フォールバック設定 (_CHANNEL_PUBLIC_KEYS 外)",
  },
  "/api/v1/pir": {
    "pending_draft_count": "operational: 承認待ち件数",
  },
  "/api/v1/pir/{id}": {
    "metadata.migrated_from": "unused: 内部の移行メモ",
    "metadata.rationale": "unused: 内部の著述メモ",
  },
  "shard:eventnews-detail": {
    "items.item.news.dropped_lines": "operational: 生成時の診断",
    "items.item.news.facts.kind": "unused: DA-06 保存拡張欄 (表示実装時に許可木へ追加)",
    "items.item.news.facts.source_b": "unused: DA-06 保存拡張欄 (表示実装時に許可木へ追加)",
    "items.item.news.discrepancies.date": "unused: DA-06 保存拡張欄 (表示実装時に許可木へ追加)",
    "items.item.news.discrepancies.date_role": "unused: DA-06 保存拡張欄 (表示実装時に許可木へ追加)",
    "items.item.news.discrepancies.kind": "unused: DA-06 保存拡張欄 (表示実装時に許可木へ追加)",
    "items.item.news.discrepancies.source_b": "unused: DA-06 保存拡張欄 (表示実装時に許可木へ追加)",
    "items.item.news.discrepancies.status": "unused: IN-07 行為状態は facts 行のみに付与",
    "items.item.news.caveats.date": "unused: DA-06 保存拡張欄 (表示実装時に許可木へ追加)",
    "items.item.news.caveats.date_role": "unused: DA-06 保存拡張欄 (表示実装時に許可木へ追加)",
    "items.item.news.caveats.kind": "unused: DA-06 保存拡張欄 (表示実装時に許可木へ追加)",
    "items.item.news.caveats.source_b": "unused: DA-06 保存拡張欄 (表示実装時に許可木へ追加)",
    "items.item.news.caveats.status": "unused: IN-07 行為状態は facts 行のみに付与",
  },
  "/api/v1/intel-graph/daily-briefs/{id}": {
    "brief.discord_text": "forbidden: 運用画面リンクを含む Discord 文面",
  },
};

function isPrimitiveLike(t: ts.Type): boolean {
  const flags = t.getFlags();
  if (
    flags &
    (ts.TypeFlags.StringLike |
      ts.TypeFlags.NumberLike |
      ts.TypeFlags.BooleanLike |
      ts.TypeFlags.BigIntLike |
      ts.TypeFlags.Null |
      ts.TypeFlags.Undefined |
      ts.TypeFlags.Void |
      ts.TypeFlags.Never |
      ts.TypeFlags.Any |
      ts.TypeFlags.Unknown |
      ts.TypeFlags.ESSymbolLike)
  ) {
    return true;
  }
  return false;
}

function isPlainObjectTree(node: AllowNode | undefined): node is AllowTree {
  return typeof node === "object" && node !== null && !Array.isArray(node);
}

function checkTypeAgainstTree(
  checker: ts.TypeChecker,
  type: ts.Type,
  tree: AllowNode,
  family: string,
  relPath: string,
  prefix: string,
  omitted: Record<string, string>,
  errors: string[],
  seen: Set<ts.Type>,
): void {
  if (tree === "**") return;

  if (type.isUnion()) {
    for (const member of type.types) {
      if (member.getFlags() & (ts.TypeFlags.Null | ts.TypeFlags.Undefined | ts.TypeFlags.Void | ts.TypeFlags.Never)) {
        continue;
      }
      checkTypeAgainstTree(checker, member, tree, family, relPath, prefix, omitted, errors, seen);
    }
    return;
  }

  if (isPrimitiveLike(type)) return;

  if (checker.isArrayType(type)) {
    const elem = checker.getTypeArguments(type as ts.TypeReference)[0];
    if (elem) {
      checkTypeAgainstTree(checker, elem, tree, family, relPath, prefix, omitted, errors, seen);
    }
    return;
  }

  if (checker.isTupleType(type)) {
    for (const elem of checker.getTypeArguments(type as ts.TypeReference)) {
      checkTypeAgainstTree(checker, elem, tree, family, relPath, prefix, omitted, errors, seen);
    }
    return;
  }

  // Call signatures / functions are not JSON properties
  if (type.getCallSignatures().length > 0 && type.getProperties().length === 0) return;

  if (seen.has(type)) return;
  const nextSeen = new Set(seen);
  nextSeen.add(type);

  const fullPrefix = (p: string) => (prefix ? (p ? `${prefix}.${p}` : prefix) : p);
  const props = checker.getPropertiesOfType(type);
  const stringIndex = type.getStringIndexType();

  if (props.length === 0 && !stringIndex) return;

  if (stringIndex) {
    const idxFull = fullPrefix(relPath ? `${relPath}.*` : "*");
    if (!omitted[idxFull]) {
      if (isPlainObjectTree(tree) && "*" in tree) {
        checkTypeAgainstTree(
          checker,
          stringIndex,
          tree["*"],
          family,
          relPath ? `${relPath}.*` : "*",
          prefix,
          omitted,
          errors,
          nextSeen,
        );
      } else if (tree === true) {
        // Record<string, primitive> is valid only if values are primitive-like or tree has "*"
        const nonNull = stringIndex.isUnion()
          ? stringIndex.types.filter((m) => !(m.getFlags() & (ts.TypeFlags.Null | ts.TypeFlags.Undefined)))
          : [stringIndex];
        const allPrim = nonNull.every(
          (m) =>
            isPrimitiveLike(m) ||
            (checker.isArrayType(m) &&
              isPrimitiveLike(checker.getTypeArguments(m as ts.TypeReference)[0] ?? m)),
        );
        if (!allPrim) {
          errors.push(`${family}: ${idxFull} requires object allow-tree with "*" (got true)`);
        }
      } else {
        errors.push(`${family}: ${idxFull} missing "*" wildcard in allowlist`);
      }
    }
  }

  for (const sym of props) {
    const propRel = relPath ? `${relPath}.${sym.name}` : sym.name;
    const propFull = fullPrefix(propRel);
    if (omitted[propFull] || omitted[propRel]) continue;

    if (!isPlainObjectTree(tree)) {
      errors.push(`${family}: ${propFull} is a property on TS type but allowlist has ${JSON.stringify(tree)}`);
      continue;
    }

    const childTree = sym.name in tree ? tree[sym.name] : tree["*"];
    if (childTree === undefined) {
      errors.push(`${family}: ${propFull} missing from allowlist (add to allowlist or OMITTED)`);
      continue;
    }
    const propType = checker.getTypeOfSymbol(sym);
    checkTypeAgainstTree(checker, propType, childTree, family, propRel, prefix, omitted, errors, nextSeen);
  }
}

describe("static export contract (TS types vs allowlist)", () => {
  const files = [...new Set(Object.values(FAMILY_TYPES).map((s) => path.join(API_DIR, s.file)))];
  const program = ts.createProgram(files, {
    target: ts.ScriptTarget.ES2022,
    module: ts.ModuleKind.ESNext,
    moduleResolution: ts.ModuleResolutionKind.Bundler,
    strict: true,
    skipLibCheck: true,
    noEmit: true,
  });
  const checker = program.getTypeChecker();

  it("checks all 40 family types against mirror_allow / public_allow", () => {
    expect(Object.keys(FAMILY_TYPES)).toHaveLength(40);
    const errors: string[] = [];

    for (const [family, spec] of Object.entries(FAMILY_TYPES)) {
      const allowRoot = family.startsWith("public:") ? PUBLIC_ALLOW[family] : MIRROR_ALLOW[family];
      if (!allowRoot) {
        errors.push(`${family}: missing from allowlist JSON`);
        continue;
      }
      let tree: AllowNode = allowRoot;
      for (const seg of spec.treePath ?? []) {
        if (!isPlainObjectTree(tree) || !(seg in tree)) {
          errors.push(`${family}: treePath segment "${seg}" missing in allowlist`);
          tree = {};
          break;
        }
        tree = tree[seg];
      }

      const sf = program.getSourceFile(path.join(API_DIR, spec.file));
      if (!sf) {
        errors.push(`${family}: source file ${spec.file} not found`);
        continue;
      }
      const modSym = checker.getSymbolAtLocation(sf);
      const exported = modSym ? checker.getExportsOfModule(modSym) : [];
      const typeSym = exported.find((s) => s.name === spec.typeName);
      if (!typeSym) {
        errors.push(`${family}: type ${spec.typeName} not exported from ${spec.file}`);
        continue;
      }
      const declaredType = checker.getDeclaredTypeOfSymbol(typeSym);
      const prefix = (spec.treePath ?? []).join(".");
      checkTypeAgainstTree(
        checker,
        declaredType,
        tree,
        family,
        "",
        prefix,
        OMITTED[family] ?? {},
        errors,
        new Set(),
      );
    }

    expect(errors).toEqual([]);
  });

  it("fails when a TS type adds a field missing from the allowlist", () => {
    const sf = program.getSourceFile(path.join(API_DIR, "search.ts"));
    expect(sf).toBeDefined();
    const modSym = checker.getSymbolAtLocation(sf!);
    const typeSym = checker.getExportsOfModule(modSym!).find((s) => s.name === "ActorOption");
    expect(typeSym).toBeDefined();
    const declaredType = checker.getDeclaredTypeOfSymbol(typeSym!);
    const errors: string[] = [];
    // name を欠いた許可木を渡すと検知して失敗する
    checkTypeAgainstTree(
      checker,
      declaredType,
      { id: true },
      "/api/v1/actor-options",
      "",
      "actors",
      {},
      errors,
      new Set(),
    );
    expect(errors).toEqual([
      "/api/v1/actor-options: actors.name missing from allowlist (add to allowlist or OMITTED)",
    ]);
  });
});
