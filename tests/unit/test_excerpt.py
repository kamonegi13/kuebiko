"""構造を見た本文の抜粋関数 (src/tools/excerpt.py, IS-03) の単体テスト。"""

from __future__ import annotations

from src.tools.excerpt import OMISSION_MARK, select_excerpt


def test_short_text_unchanged() -> None:
    text = "短い記事の本文です。\n\n2 段落目です。"
    assert select_excerpt(text, cap=200) == text


def test_keeps_update_paragraph_at_end() -> None:
    intro = "Lead paragraph describing an incident."
    filler = "\n\n".join(
        f"Background filler paragraph number {i} " + ("x" * 120) for i in range(10)
    )
    update = "Update: The vendor confirmed no customer data was exposed."
    tail = "Closing note from the editor."
    body = f"{intro}\n\n{filler}\n\n{update}\n\n{tail}"

    out = select_excerpt(body, cap=400)
    assert len(out) <= 400
    assert intro in out
    assert update in out
    assert tail in out
    assert OMISSION_MARK in out


def test_keeps_paragraph_with_cve_after_cap() -> None:
    intro = "Initial overview of the security advisory."
    filler = "\n\n".join(f"General context sentence {i} " + ("a" * 140) for i in range(8))
    cve_para = "Researchers tracked active exploitation of CVE-2026-99999 targeting AcmeGateway."
    tail = "Further monitoring continues."
    body = f"{intro}\n\n{filler}\n\n{cve_para}\n\n{tail}"

    out = select_excerpt(body, cap=420, keywords=("AcmeGateway",))
    assert len(out) <= 420
    assert "CVE-2026-99999" in out
    assert intro in out
    assert tail in out


def test_never_exceeds_cap() -> None:
    # 1 段落が cap を超えるケースも含めて上限を超えない
    long_single = "This is a sentence. " * 100
    out_single = select_excerpt(long_single, cap=120)
    assert len(out_single) <= 120
    assert out_single.endswith(".")

    multi = "\n\n".join(f"Paragraph {i}: " + ("word " * 40) for i in range(25))
    for cap in (80, 200, 500, 1000):
        out = select_excerpt(multi, cap=cap, keywords=("Paragraph 12",))
        assert len(out) <= cap


def test_order_preserved_with_omission_mark() -> None:
    p0 = "First paragraph."
    p1 = "Filler one " + ("z" * 180)
    p2 = "KeywordTarget denied any breach with no evidence found."
    p3 = "Filler two " + ("z" * 180)
    p4 = "Update: Patch released for CVE-2026-12345."
    p5 = "Final summary line."
    body = "\n\n".join([p0, p1, p2, p3, p4, p5])

    out = select_excerpt(body, cap=300, keywords=("KeywordTarget",))
    assert len(out) <= 300
    assert OMISSION_MARK in out
    pos0 = out.index(p0)
    pos2 = out.index(p2)
    pos4 = out.index(p4)
    pos5 = out.index(p5)
    assert pos0 < pos2 < pos4 < pos5
