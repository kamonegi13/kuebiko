import { describe, expect, it } from "vitest";
import { parseSynthesisRows } from "./SynthesisProse";

describe("parseSynthesisRows", () => {
  it("確度括弧のコロンを残さず補足注記と確度レベルを分離する", () => {
    const groups = parseSynthesisRows(
      "今期は動いた事案 19 件のうち、海外の侵害・情報漏えいが 7 件で最も多かった (帰属・見立ての確度中央値: 低確度)。",
    );
    expect(groups).toHaveLength(1);
    expect(groups[0]).toHaveLength(1);
    expect(groups[0][0].conf).toBe("low");
    expect(groups[0][0].confNote).toBe("帰属・見立ての確度中央値");
    expect(groups[0][0].text).not.toContain(":");
  });

  it("全角コロン付きも同様に除去する", () => {
    const groups = parseSynthesisRows("補足付きの判定 (中央値：中確度)。");
    expect(groups[0][0].conf).toBe("moderate");
    expect(groups[0][0].confNote).toBe("中央値");
  });
});
