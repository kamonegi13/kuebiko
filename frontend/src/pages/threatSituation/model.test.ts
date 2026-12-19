import { describe, expect, it } from "vitest";
import type { PostureCard } from "../../api/jpci";
import type { SpotlightSummary } from "../../api/spotlight";
import type { SynthesisResponse } from "../../api/types";
import {
  buildPostureMatrix,
  extractRelatedSynthesisEvents,
  pickTopIndicators,
  questionsForNation,
  resolveCountrySpotlight,
} from "./model";

function card(overrides: Partial<PostureCard> = {}): PostureCard {
  return {
    situation_id: "s-standing-prepos-cn",
    nation: "cn",
    nation_label: "中国",
    question: "中国の国家アクターは日本の重要インフラに対する事前配置を進めているか",
    assessed: true,
    claim: "進行の兆候がある。",
    leading_hypothesis: "posture_active_prepositioning_jp",
    leading_label: "事前配置が進行中",
    confidence: "moderate",
    confidence_basis: "",
    delta_type: "no_change",
    delta_note: "",
    fired_indicators: [],
    missing_evidence: [],
    assessed_at: "2026-12-19T00:00:00Z",
    last_evidence_at: "2026-12-18T00:00:00Z",
    indicators: [],
    evidence_related_30d: 1,
    evidence_direct_30d: 0,
    evidence_proximity_30d: null,
    evidence_counted_30d: 1,
    evidence_counted_direct_30d: 0,
    evidence_assigned_30d: 2,
    evidence_assigned_direct_30d: 0,
    evidence_proximity_counted_30d: null,
    trajectory: [],
    ...overrides,
  };
}

function spot(pir_id: string, pir_title: string): SpotlightSummary {
  return {
    pir_id,
    pir_title,
    period_type: "rolling7",
    period_start: "2026-12-12",
    period_end: "2026-12-19",
    headline: `${pir_title} の見出し`,
    outlook: "",
    key_events: [],
    article_count: 3,
    llm_model: "m",
    generated_at: "2026-12-19T00:00:00Z",
  };
}

describe("buildPostureMatrix", () => {
  it("4 カ国 + 横断を 事前配置 / 平時の水準超え に振り分ける", () => {
    const qs = [
      card({ situation_id: "s-standing-prepos-cn", nation: "cn" }),
      card({ situation_id: "s-standing-elevated-cn", nation: "cn", question: "中国は平時の水準を超えているか" }),
      card({ situation_id: "s-standing-prepos-ir", nation: "ir", nation_label: "イラン" }),
      card({ situation_id: "s-standing-fin", nation: "", nation_label: "", question: "金銭目的の攻撃は平時の水準を超えているか" }),
    ];

    const rows = buildPostureMatrix(qs);
    expect(rows.map((r) => r.key)).toEqual(["cn", "kp", "ru", "ir", "cross"]);
    expect(rows[0].prepos).toHaveLength(1);
    expect(rows[0].baseline).toHaveLength(1);
    expect(rows[3].prepos).toHaveLength(1);
    expect(rows[4].baseline).toHaveLength(1);
  });
});

describe("pickTopIndicators", () => {
  it("発火を優先し、重複を除いて上位 5 件まで返す", () => {
    const qs = [
      card({
        situation_id: "s-a",
        nation: "cn",
        nation_label: "中国",
        fired_indicators: ["兆候 F1", "兆候 F1"],
        indicators: [
          { indicator: "兆候 O1", status: "open", opened_at: "2026-12-18", horizon_days: 30 },
          { indicator: "兆候 O2", status: "open", opened_at: "2026-12-18", horizon_days: 30 },
        ],
      }),
      card({
        situation_id: "s-b",
        nation: "kp",
        nation_label: "北朝鮮",
        indicators: [
          { indicator: "兆候 H1", status: "hit", opened_at: "2026-12-18", horizon_days: 30 },
          { indicator: "兆候 O3", status: "open", opened_at: "2026-12-18", horizon_days: 30 },
          { indicator: "兆候 O4", status: "open", opened_at: "2026-12-18", horizon_days: 30 },
        ],
      }),
    ];

    const top = pickTopIndicators(qs, new Set(["s-b"]), 5);
    expect(top).toHaveLength(5);
    expect(top[0]).toMatchObject({ kind: "fired", indicator: "兆候 H1", moved: true });
    expect(top[1]).toMatchObject({ kind: "fired", indicator: "兆候 F1", moved: false });
    expect(top.slice(2).every((x) => x.kind === "open")).toBe(true);
  });
});

describe("resolveCountrySpotlight", () => {
  it("専用 SIR があればそれを返し、イランは重要インフラ SIR を注記つきで返す", () => {
    const items = [
      spot("pir_china_apt", "中国系 APT 動向"),
      spot("pir_critical_infra", "防衛・政府・重要インフラ標的"),
    ];
    const cn = resolveCountrySpotlight("cn", items);
    expect(cn.isFallback).toBe(false);
    expect(cn.item?.pir_id).toBe("pir_china_apt");

    const ir = resolveCountrySpotlight("ir", items);
    expect(ir.isFallback).toBe(true);
    expect(ir.item?.pir_id).toBe("pir_critical_infra");
    expect(ir.note).toContain("未定義");
  });
});

describe("extractRelatedSynthesisEvents", () => {
  it("国名に一致する関連事案を重複なく抽出する", () => {
    const syn: SynthesisResponse = {
      period_type: "weekly",
      has_data: true,
      axes_evidence: {
        weight: [
          { label: "中国系による侵入", summary: "通信網を標的" },
          { label: "中国系による侵入", summary: "通信網を標的" },
          { label: "ロシア系の偽情報", summary: "影響力工作" },
        ],
      },
    };
    expect(extractRelatedSynthesisEvents("cn", syn)).toHaveLength(1);
    expect(extractRelatedSynthesisEvents("ru", syn)).toHaveLength(1);
    expect(extractRelatedSynthesisEvents("kp", syn)).toHaveLength(0);
  });
});

describe("questionsForNation", () => {
  it("指定国の問いだけを id 昇順で返す", () => {
    const qs = [
      card({ situation_id: "s-2", nation: "cn" }),
      card({ situation_id: "s-1", nation: "CN" }),
      card({ situation_id: "s-3", nation: "ru" }),
    ];
    expect(questionsForNation(qs, "cn").map((q) => q.situation_id)).toEqual(["s-1", "s-2"]);
  });
});
