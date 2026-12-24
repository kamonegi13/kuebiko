"""日本語出力への他言語文字混入・創作 Markdown 強調を検出する純粋関数ヘルパ。

翻訳 (``body_translator`` / ``mitre_sync``)・事象ニュース (``eventnews``)・
SFT 品質関門 (``gate_n21``) が共有する。本文をログに出さず、該当した語句・件数のみ返す。
"""

from __future__ import annotations

import re

#: ハングル音節・互換字母・字母 (日本語本文に残ってはならない)
_HANGUL_RUN_RE = re.compile(r"[\uac00-\ud7af\u1100-\u11ff\u3130-\u318f]+")

#: 日本語本文に残りやすい簡体字・繁体字特有の定型語・機能語 (固有名詞の引用と紛れにくい語のみ)
_CJK_RESIDUE_TOKENS: tuple[str, ...] = (
    "根據",
    "根据",
    "關於印發",
    "关于印发",
    "圖片來源",
    "图片来源",
    "開源",
    "开源",
    "版權歸",
    "版权归",
    "轉載目的",
    "转载目的",
    "現將",
    "现将",
    "予以公布",
    "予以公佈",
)

#: 原文の引用括弧内 (《…》・『…』・「…」) にある中国語法令名等を誤検出しないための除外用
_QUOTED_TITLE_RE = re.compile(r"[《『「][^》』」]*[》』」]")
_BOLD_RE = re.compile(r"\*\*[^*\n]+\*\*")


def find_hangul_leaks(text: str, source: str = "") -> tuple[str, ...]:
    """``text`` に含まれるハングル列のうち、``source`` にそのまま無いものを返す。

    ``source`` を空で渡した場合は ``text`` 中のハングル列をすべて返す (日本語限定欄向け)。
    """
    hits: list[str] = []
    for m in _HANGUL_RUN_RE.finditer(text):
        tok = m.group(0)
        if not source or tok not in source:
            hits.append(tok)
    return tuple(dict.fromkeys(hits))


def find_cjk_residue(text: str, source: str = "") -> tuple[str, ...]:
    """``text`` に残った簡体字・繁体字特有の機能語/定型語を返す (引用括弧内は除外)。

    ``source`` にその語がそのまま現れるかどうかにかかわらず、日本語訳の本文としては
    未訳残存となる語だけを対象とする (法令名などの引用括弧 ``《…》`` 内は除外)。
    """
    del source  # 将来の拡張余地のためシグネチャを揃える
    stripped = _QUOTED_TITLE_RE.sub("", text)
    return tuple(tok for tok in _CJK_RESIDUE_TOKENS if tok in stripped)


def has_invented_markdown_bold(text: str, source: str) -> bool:
    """原文 ``source`` に ``**`` が無いのに ``text`` が Markdown 太字を持つなら True。"""
    return "**" not in source and bool(_BOLD_RE.search(text))


__all__ = [
    "find_cjk_residue",
    "find_hangul_leaks",
    "has_invented_markdown_bold",
]
