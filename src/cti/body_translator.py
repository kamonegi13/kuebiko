"""記事本文のオンデマンド日本語訳 (2026-07-25 記事詳細 UI)。

英語原文のまま保存されている ``articles.body`` を、利用者が記事詳細画面で
「日本語訳」を押した時 + 毎時のバックログ翻訳ジョブで LLM 全訳する。
結果は ``articles.body_ja`` にキャッシュされ、以後は DB から返す。
呼び出し元は ``src/ui/api/article_ops.py`` / ``src/ui/services/body_translate_backlog.py``。

チャンク分割の根拠 (本番実測 2026-07-25): body は p50 ~2.8k / p90 ~9k 字。
段落境界 (空行) を跨がずに詰め、単一段落が上限を超える場合のみ強制分割する。

2026-08-06 resumable 化: 保存本文の上限が 20k → 100k 字
(``src/pipeline/body_limits.py``) に拡大されたため、一括 all-or-nothing では
長文 (最大 20 チャンク) の失敗率と再試行コストが複利で悪化する。
``translate_body_resumable`` はチャンク 1 つ訳すごとに store (body_ja_chunks) へ
確定保存し、失敗・時間切れ後は未訳チャンクだけを続きから処理する。
部分訳を ``body_ja`` として**キャッシュしない**原則は不変 (完訳時のみ確定)。

2026-10-12 決定論関門 (``TRANSLATE_FIDELITY_GATE`` = on/ident/shadow/off): 外来語の固有名詞・
識別子・数字が 1〜数文字だけ挿入/置換/脱落する化け (data/eval/c2c_x_report.md、
例: Gitea→Gite0) を原文との対称照合で**検出**する (``src.cti.translation_fidelity``)。
修復はしない (誤修復が多いため)。on = 化けた訳は保存せず (body_ja='' = 翻訳なし) 画面は原文を出す。
ident = 識別子の化けだけで同様に保存しない (語・数字はログのみ)。
同じ位置で化けるため再試行はしない。
"""

from __future__ import annotations

import hashlib
import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from src.cti.translate_json_shape import JSON_MAPPING_RE, is_json_mapping_broken
from src.cti.translate_passthrough import (
    PASSTHROUGH_SYSTEM_SUFFIX,
    ProtectedChunk,
    RestoreResult,
    count_lost_in_output,
    passthrough_mode,
    protect_chunk,
    restore_chunk,
    verify_token_integrity,
)
from src.cti.translate_retain_rules import classify_lines, retain_lines_v2_mode
from src.cti.translate_slots import (
    IDENTIFIER_SYSTEM_SUFFIX,
    QUANTITY_SYSTEM_SUFFIX,
    SlottedChunk,
    apply_slots,
    identifier_slots_mode,
    quantity_slots_mode,
    restore_slots,
)
from src.cti.translation_fidelity import GarbleReport, detect_garbling
from src.logging_config import get_logger
from src.tools.llm_client import LLMClient, LLMError
from src.tools.script_leak import (
    find_cjk_residue,
    find_hangul_leaks,
    has_invented_markdown_bold,
)

_log = get_logger(__name__)

# 決定論関門 (化け検出、2026-10-12)。on / ident / shadow / off、既定 shadow。
# 詳細は data/eval/p1_report.md と CLAUDE.md §7。
TRANSLATE_FIDELITY_GATE_ENV = "TRANSLATE_FIDELITY_GATE"

# 本番の翻訳温度 (サンプリングあり、低温で安定重視)。
_TRANSLATE_TEMPERATURE = 0.2

# 1 チャンクの最大文字数。26B (FAST/DIALOG 既定) の 1 呼出で全訳が
# max_tokens 内に収まり、かつ step timeout (300s) に余裕がある規模。
_CHUNK_MAX_CHARS = 5000

# 5k 字の英文チャンク → 日本語全訳 (~4-5k 字) を余裕込みで収める出力上限。
_TRANSLATE_MAX_TOKENS = 6144

BODY_TRANSLATE_SYSTEM_PROMPT = (
    "あなたは CTI (サイバー脅威インテリジェンス) アナリスト向けの英日翻訳者です。"
    "記事本文を段落構成を保ったまま日本語に全訳します。以下のルールを厳守してください:\n"
    "- 要約・省略をせず全文を訳す\n"
    "- 脅威アクター名・マルウェア名・ツール名・作戦名・民間企業名・製品名・サービス名などの"
    "固有名詞は翻訳せず原文表記のまま残す\n"
    "- 政府機関・軍・国際機関・公的機関の名称は定着した日本語訳を使ってよい "
    "(初出で原語や略称を括弧で添えてよい。"
    "例: 米国サイバーセキュリティ・インフラストラクチャセキュリティ庁 (CISA))\n"
    "- MITRE ATT&CK ID (G/T/S 番号)・CVE 番号・IoC (IP/ドメイン/ハッシュ/URL) は"
    "そのまま維持する\n"
    "- 技術用語は定訳があれば日本語 (例: lateral movement → 横展開)、なければ原文のまま\n"
    "- 原文に無い Markdown の強調記法 (**) を付けない\n"
    "- 出力は翻訳文のみとし、前置き・注釈・修飾を一切付けない"
)

_PARAGRAPH_SPLIT_RE = re.compile(r"\n\s*\n")

# ひらがな/カタカナ。かな存在は日本語テキストの強いシグナル (中国語=漢字のみ /
# 韓国語=ハングル にはかなが無いため、中韓ソースは正しく「要翻訳」側に落ちる)。
_KANA_RE = re.compile(r"[ぁ-んァ-ヶ]")

# 日本語判定のかな比率しきい値。日本語文は通常 20%+ がかな。英文が引用等で
# かなを含んでも 5% には届かない。
_JAPANESE_KANA_RATIO = 0.05


def is_probably_japanese(text: str) -> bool:
    """本文が既に日本語かをかな比率で判定する (日本語原文は翻訳不要)。

    security-next 等の日本語ソース記事を「日本語に翻訳」すると LLM が逆方向
    (日→英) に翻訳して壊れるため、翻訳経路の入口で必ずこの判定を通す。
    """
    stripped = text.strip()
    if not stripped:
        return False
    kana = len(_KANA_RE.findall(stripped))
    return kana / len(stripped) >= _JAPANESE_KANA_RATIO


def split_for_translation(text: str, max_chars: int = _CHUNK_MAX_CHARS) -> list[str]:
    """本文を段落境界で ``max_chars`` 以下のチャンクへ貪欲に分割する。

    段落 (空行区切り) は跨がずに結合する。単一段落が ``max_chars`` を超える
    場合のみ、行→固定幅の順で強制分割する (全文が失われないことを保証)。
    """
    normalized = text.strip()
    if not normalized:
        return []
    paragraphs = [p.strip() for p in _PARAGRAPH_SPLIT_RE.split(normalized) if p.strip()]

    chunks: list[str] = []
    buf: list[str] = []
    for para in paragraphs:
        pieces = _split_oversize(para, max_chars) if len(para) > max_chars else [para]
        for piece in pieces:
            if buf and len("\n\n".join([*buf, piece])) > max_chars:
                chunks.append("\n\n".join(buf))
                buf = []
            buf.append(piece)
    if buf:
        chunks.append("\n\n".join(buf))
    return chunks


def _split_oversize(paragraph: str, max_chars: int) -> list[str]:
    """``max_chars`` を超える単一段落を、行境界を優先して強制分割する。"""
    out: list[str] = []
    current = ""
    for line in paragraph.splitlines():
        # 1 行だけで上限を超える場合は固定幅で切る (改行の無い長文対策)
        while len(line) > max_chars:
            if current:
                out.append(current)
                current = ""
            out.append(line[:max_chars])
            line = line[max_chars:]
        candidate = f"{current}\n{line}" if current else line
        if len(candidate) > max_chars:
            out.append(current)
            current = line
        else:
            current = candidate
    if current:
        out.append(current)
    return out


class ChunkStore(Protocol):
    """翻訳チャンク永続化の seam (storage 実装は ``TranslationChunksMixin``)。

    cti 層から storage 層への直接依存を避け、テストでは in-memory 実装を使う。
    """

    def get_body_ja_chunks(self, article_id: str, body_hash: str) -> dict[int, str]: ...

    def save_body_ja_chunk(
        self, article_id: str, seq: int, total: int, body_hash: str, text: str
    ) -> None: ...


@dataclass(frozen=True)
class TranslationProgress:
    """resumable 翻訳の結果。``text`` は全チャンク完了時のみ非 None。

    ``partial_text`` は先頭から連続して訳せている部分の連結 (進捗表示用、
    未完了でも読み始められる)。
    """

    text: str | None
    partial_text: str
    done_chunks: int
    total_chunks: int

    @property
    def is_complete(self) -> bool:
        return self.text is not None


def body_hash_for_translation(text: str) -> str:
    """分割元本文の指紋 (SHA-256 先頭 16 桁)。本文差し替えの検知に使う。"""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


#: 出力が JSON の対応表になっている形。定義は ``translate_json_shape`` (教師の関門
#: data/mlx/n20_teacher/tr_gate.py がこの名前で読む)
_JSON_MAPPING_RE = JSON_MAPPING_RE
#: 原文がそのまま写っているとみなす長さ (英字の連続した一節)
_ECHO_MIN_CHARS = 80

#: 「原文の写し」判定から、正しく訳しても原文のまま残る行 (URL・タグ等) を除く旗 (既定 off)。
#: 本番のプロンプトは URL・IoC・コードを「そのまま維持」させるので、そうした行を含む記事は
#: **正しい訳でも**判定が発火する (2026-10-18: 失敗 65 chunk のうち 62 は保持すべき行を含み、
#: 散文だけの chunk の失敗は 1/164。data/eval/N20C_report.md)。
ECHO_EXEMPT_ENV = "TRANSLATE_ECHO_EXEMPT_RETAINABLE"

_RETAIN_URL_RE = re.compile(r"https?://|hxxps?://|www\.", re.IGNORECASE)
_RETAIN_HASH_RE = re.compile(r"\b[0-9a-f]{32,}\b", re.IGNORECASE)
_RETAIN_CODE_RE = re.compile(r"[{}<>\\]|\w\([^)]*\)\s*;")
_RETAIN_CVE_RE = re.compile(r"CVE-\d{4}-\d+")
_RETAIN_MIN_TITLE_WORDS = 6


def retainable_head_kind(head: str) -> str | None:
    """段落の先頭 80 字が、正しく訳しても原文のまま残る種類なら名前、そうでなければ None。"""
    if _RETAIN_URL_RE.search(head):
        return "url"
    if _RETAIN_HASH_RE.search(head):
        return "hash"
    if head.count("#") >= 3:
        return "hashtags"
    if _RETAIN_CODE_RE.search(head):
        return "code"
    if head.count(" ") / max(1, len(head)) < 0.08:
        return "token_like"
    if head[:1] in "-*" and _RETAIN_CVE_RE.search(head):
        return "cve_list"
    letters = [c for c in head if c.isalpha()]
    if letters and sum(c.isupper() for c in letters) / len(letters) > 0.7:
        return "allcaps"
    words = re.findall(r"[A-Za-z][A-Za-z'&-]*", head)
    if (
        len(words) >= _RETAIN_MIN_TITLE_WORDS
        and sum(w[0].isupper() for w in words) / len(words) >= 0.8
    ):
        return "titlecase_label"
    return None


def _echo_exempt_enabled() -> bool:
    return os.environ.get(ECHO_EXEMPT_ENV, "0").strip().lower() in ("1", "true", "on")


ECHO_REASON = "原文がそのまま写っている"


@dataclass(frozen=True)
class EchoMatch:
    """写しと判定された段落の形 (本文・訳文は持たない — CLAUDE.md §4)。"""

    paragraph_index: int
    paragraph_chars: int
    ascii_ratio: float  # 段落全体の ASCII 英字の割合 (0〜1)


def find_echo_match(source: str, output: str) -> EchoMatch | None:
    """原文のどこかの段落の先頭が訳文にそのまま含まれていれば、その段落の形を返す。

    判定条件は ``broken_translation_reason`` が使うもの (2026-10-29 P0-24 では緩めない)。
    返すのは長さと英字率だけで、緩めるかの判断材料 (製品名の並び・コード・URL か否か) に使う。
    """
    exempt = _echo_exempt_enabled()
    v2_mode = retain_lines_v2_mode()
    lines = source.split("\n")
    v2_kinds = classify_lines(lines) if v2_mode != "0" else [None] * len(lines)
    index = -1
    for line, v2_kind in zip(lines, v2_kinds, strict=True):
        para = line.strip()
        if not para:
            continue
        index += 1
        head = para[:_ECHO_MIN_CHARS]
        letters = sum(c.isascii() and c.isalpha() for c in head)
        if len(para) >= _ECHO_MIN_CHARS and letters >= _ECHO_MIN_CHARS // 2 and head in output:
            if exempt and retainable_head_kind(head):
                continue
            if v2_kind:
                _log.info("translate_retain_lines_v2", mode=v2_mode, kind=v2_kind, chars=len(para))
                if v2_mode == "1":
                    continue
            ascii_letters = sum(c.isascii() and c.isalpha() for c in para)
            return EchoMatch(index, len(para), round(ascii_letters / len(para), 3))
    return None


def broken_translation_reason(source: str, output: str) -> str | None:
    """訳文が壊れていれば理由、問題なければ None (純粋関数)。

    ⚠ 2026-10-02: 翻訳の担当を s21 (JSON で答える課題を学習) にした 09-29 から、訳文に
    ``{"原文": "訳文"}`` の形と英語の原文の写しが混ざり、ほぼ全件が壊れていた。関門で弾いて
    保存させない (壊れた訳がキャッシュされ続けるのを防ぐ)。

    ``TRANSLATE_ECHO_EXEMPT_RETAINABLE=1`` のとき、原文の写しの判定は URL・ハッシュタグ・コード等の
    「そのまま維持すべき行」を見ない (既定 off。理由は ``ECHO_EXEMPT_ENV``)。
    ``TRANSLATE_JSON_SOURCE_EXEMPT=1`` のとき、原文にある JSON をそのまま残しただけの訳は
    JSON の形の判定から外す (``translate_json_shape``)。
    """
    if is_json_mapping_broken(source, output):
        return "JSON の形が混ざっている"
    if find_echo_match(source, output) is not None:
        return ECHO_REASON
    return None


def fidelity_gate_mode() -> str:
    """``TRANSLATE_FIDELITY_GATE`` (on / ident / shadow / off、既定 shadow)。未知の値は shadow。

    - on: 語・識別子・数字のどれかの化けで訳を保存しない
    - ident: 識別子 (CVE・ハッシュ等) の化けだけで訳を保存しない。語・数字はログのみ
    - shadow: 検出をログに出すだけ / off: 検出しない
    旧値 ``1`` は on、``0`` は off として読む (旧 flag との互換)。
    既定 shadow の理由 (2026-10-12): 標本 150 件で on にすると約 26% の記事で訳が出なくなり、
    重い問題の回収は 24/46 に留まる (軽微のみの記事 13/64・問題なしの 2/40 も巻き込む)。
    本番の発火の内訳を見てから on / ident を判断する。
    """
    raw = os.environ.get(TRANSLATE_FIDELITY_GATE_ENV, "shadow").strip().lower()
    if raw in ("0", "false", "off"):
        return "off"
    if raw in ("1", "true", "on"):
        return "on"
    if raw == "ident":
        return "ident"
    return "shadow"


def should_block_translation(mode: str, report: GarbleReport) -> bool:
    """モードと検出結果から「この訳を保存しないか」を決める (純粋関数)。"""
    if mode == "on":
        return report.is_garbled
    if mode == "ident":
        return bool(report.identifier_hits)
    return False


class TranslationBrokenError(LLMError):
    """訳の中身が原因の失敗 (空・JSON の形・原文の写し)。接続や timeout の失敗とは別。

    翻訳キューの失敗の印 (P0-24) はこの型だけを数える。
    """


class TranslationEchoError(TranslationBrokenError):
    """原文の写しの判定に当たった (形は長さと英字率のみ、本文は持たない)。"""

    def __init__(self, message: str, *, paragraph_chars: int = 0, ascii_ratio: float = 0.0) -> None:
        super().__init__(message)
        self.paragraph_chars = paragraph_chars
        self.ascii_ratio = ascii_ratio


class TranslationGarbledError(LLMError):
    """訳に固有名詞・識別子・数字の化けを検出した (同じ位置で化けるので再試行しない)。

    呼び出し側は訳を保存せず ``body_ja=''`` (翻訳なし扱い、画面は原文) で処理済みにする。
    """


async def _generate_translation(
    llm: LLMClient,
    chunk: str,
    temperature: float,
    system: str = BODY_TRANSLATE_SYSTEM_PROMPT,
) -> str:
    # 入力チャンク長に比例した出力上限を設け、短文チャンクでの 6144 tok 暴走 (86s) を抑える。
    # 英語→日本語は 1 文字あたり ~0.7〜1.0 tok のため 1.2 倍 + 512 tok で十分な余裕を確保。
    budget = min(_TRANSLATE_MAX_TOKENS, max(1024, int(len(chunk) * 1.2) + 512))
    resp = await llm.generate(
        prompt=f"次の記事本文を日本語に翻訳してください:\n\n{chunk}",
        system=system,
        temperature=temperature,
        max_tokens=budget,
        think=False,  # 翻訳は単純タスク。thinking ブロックで本文圧迫されるのを防ぐ
    )
    return resp.text.strip()


async def _translate_chunk(llm: LLMClient, chunk: str, index: int, total: int) -> str:
    """1 チャンクを翻訳する。枠の旗 (識別子・数量) が 0 なら従来の経路そのまま。"""
    ident, qty = identifier_slots_mode(), quantity_slots_mode()
    if ident == "0" and qty == "0":
        return await _translate_chunk_passthrough(llm, chunk, index, total)
    if "1" in (ident, qty):
        return await _translate_slotted(llm, chunk, index, total, (ident, qty))
    _log_slots_shadow(chunk, ident, qty)
    return await _translate_chunk_passthrough(llm, chunk, index, total)


def _slot_input(chunk: str) -> str:
    """枠の検出の入力。素通しが有効ならその保護後の文面、無ければ原文。"""
    return protect_chunk(chunk).text if passthrough_mode() != "0" else chunk


def _slot_counts(
    text: str, modes: tuple[str, str], applied: SlottedChunk | None = None
) -> dict[str, int | None]:
    """旗が 0 でない種別ごとの枠の件数 (shadow は種別単独で数える。0 は None)。"""
    ident, qty = modes
    counts: dict[str, int | None] = {"identifiers": None, "quantities": None}
    for key, kind, mode in (("identifiers", "I", ident), ("quantities", "Q", qty)):
        if mode == "0":
            continue
        if mode == "1" and applied is not None:
            counts[key] = applied.count(kind)
        else:
            only = apply_slots(text, identifiers=kind == "I", quantities=kind == "Q")
            counts[key] = only.count(kind)
    return counts


def _log_slots_shadow(chunk: str, ident: str, qty: str) -> None:
    """shadow: 枠にした場合の件数だけ (LLM の入力は不変、本文は出さない)。失敗は握る。"""
    try:
        counts = _slot_counts(_slot_input(chunk), (ident, qty))
    except Exception:  # noqa: BLE001 - 計測が本番の翻訳を落とさない
        _log.warning("translate_identifier_slots_failed", stage="shadow", exc_info=True)
        return
    _log.info("translate_identifier_slots", identifier_mode=ident, quantity_mode=qty, **counts)


async def _translate_slotted(
    llm: LLMClient, chunk: str, index: int, total: int, modes: tuple[str, str]
) -> str:
    """識別子・数量を枠にして訳し、コードが原文 (数量は換算値) を戻す。

    枠の処理 (置換・復元) が例外を上げたら従来の経路へ倒す (ジョブを落とさない)。
    """
    use_pass = passthrough_mode() == "1"
    letters = sum(c.isalpha() for c in chunk)
    protected = protect_chunk(chunk) if use_pass else ProtectedChunk(chunk, (), (), letters, 0)
    if protected.should_skip_llm:
        _log_passthrough("1", protected, None, RestoreResult(chunk, 0, 0))
        return chunk
    try:
        slotted = apply_slots(
            protected.text, identifiers=modes[0] == "1", quantities=modes[1] == "1"
        )
    except Exception:  # noqa: BLE001 - 枠の失敗は従来の経路へ
        _log.warning("translate_identifier_slots_failed", stage="apply", exc_info=True)
        return await _translate_chunk_passthrough(llm, chunk, index, total)
    if not slotted.slots:
        return await _translate_chunk_passthrough(llm, chunk, index, total)
    system = BODY_TRANSLATE_SYSTEM_PROMPT
    if protected.has_tokens:
        system += PASSTHROUGH_SYSTEM_SUFFIX
    if slotted.count("I"):
        system += IDENTIFIER_SYSTEM_SUFFIX
    if slotted.count("Q"):
        system += QUANTITY_SYSTEM_SUFFIX
    out = await _generate_translation(llm, slotted.text, _TRANSLATE_TEMPERATURE, system)
    if not out:
        raise TranslationBrokenError(f"翻訳結果が空です (chunk {index + 1}/{total})")
    why = broken_translation_reason(slotted.text, out)
    if why == ECHO_REASON:
        _raise_echo(slotted.text, out, index, total, llm.model)
    if why:
        raise TranslationBrokenError(
            f"翻訳結果が壊れている: {why} (chunk {index + 1}/{total}, model={llm.model})"
        )
    try:
        text = _restore_slotted(protected, slotted, out, modes)
    except Exception:  # noqa: BLE001 - 復元の失敗も従来の経路へ
        _log.warning("translate_identifier_slots_failed", stage="restore", exc_info=True)
        return await _translate_chunk_passthrough(llm, chunk, index, total)
    _check_fidelity(chunk, text, index, total, llm.model)
    return text


def _restore_slotted(
    protected: ProtectedChunk, slotted: SlottedChunk, out: str, modes: tuple[str, str]
) -> str:
    """枠 → 素通しの順に戻し、件数だけログに出す。"""
    restored = restore_slots(slotted, out)
    text = restored.text
    if protected.has_tokens:
        passed = restore_chunk(protected, text)
        text = passed.text
        _log_passthrough("1", protected, None, passed)
    _log.info(
        "translate_identifier_slots",
        identifier_mode=modes[0],
        quantity_mode=modes[1],
        **_slot_counts(protected.text, modes, slotted),
    )
    if restored.lost_identifiers or restored.lost_quantities:
        _log.warning(
            "translate_identifier_slots_lost",
            identifiers=restored.lost_identifiers,
            quantities=restored.lost_quantities,
        )
    return text


async def _translate_chunk_passthrough(llm: LLMClient, chunk: str, index: int, total: int) -> str:
    """素通し (``TRANSLATE_RETAIN_PASSTHROUGH``) の旗で経路を選ぶ従来の経路。"""
    mode = passthrough_mode()
    if mode == "0":
        return await _translate_chunk_plain(llm, chunk, index, total)
    protected = protect_chunk(chunk)
    if mode == "1" and protected.has_tokens:
        return await _translate_protected(llm, chunk, protected, index, total)
    try:
        out = await _translate_chunk_plain(llm, chunk, index, total)
    except LLMError:
        _log_passthrough("shadow", protected, None, None)
        raise
    _log_passthrough("shadow", protected, out, None)
    return out


def _log_passthrough(
    mode: str, protected: ProtectedChunk, old_out: str | None, restored: RestoreResult | None
) -> None:
    """件数だけのログ (本文・URL は出さない)。shadow は旧経路の出力で「落ちた数」を数える。"""
    lost_runs, lost_urls = (
        count_lost_in_output(protected, old_out) if old_out is not None else (None, None)
    )
    _log.info(
        "translate_retain_passthrough",
        mode=mode,
        kept_lines=protected.kept_lines,
        runs=len(protected.runs),
        inline_urls=len(protected.inline_urls),
        would_skip_llm=protected.should_skip_llm,
        old_lost_runs=lost_runs,
        old_lost_urls=lost_urls,
        missing_tokens_restored=restored.restored_runs if restored else 0,
        missing_inline_url=restored.missing_urls if restored else 0,
    )


async def _translate_protected(
    llm: LLMClient, chunk: str, protected: ProtectedChunk, index: int, total: int
) -> str:
    """保持行・URL をトークンにして訳し、原文のまま戻す (mode 1)。"""
    if protected.should_skip_llm:
        _log_passthrough("1", protected, None, RestoreResult(chunk, 0, 0))
        return chunk  # 散文がほぼ無い窓は訳さず原文のまま (LLM に創作させない)
    system = BODY_TRANSLATE_SYSTEM_PROMPT + PASSTHROUGH_SYSTEM_SUFFIX
    out = await _generate_translation(llm, protected.text, _TRANSLATE_TEMPERATURE, system)
    if not out:
        raise TranslationBrokenError(f"翻訳結果が空です (chunk {index + 1}/{total})")
    # 写し・JSON の判定はトークン入りの原文に対して行う (戻した原文の行を写しと誤認しない)
    why = broken_translation_reason(protected.text, out)
    if why == ECHO_REASON:
        _raise_echo(protected.text, out, index, total, llm.model)
    if why:
        raise TranslationBrokenError(
            f"翻訳結果が壊れている: {why} (chunk {index + 1}/{total}, model={llm.model})"
        )
    integrity_issues = verify_token_integrity(protected, out)
    if integrity_issues:
        _log.warning(
            "translate_passthrough_integrity_issue",
            missing=sum(i.startswith("token_missing:") for i in integrity_issues),
            duplicated=sum(i.startswith("token_duplicated:") for i in integrity_issues),
            order_changed="token_order_changed" in integrity_issues,
            filename_missing=sum(i.startswith("filename_missing:") for i in integrity_issues),
            chunk_index=index,
            chunk_total=total,
            model=llm.model,
        )
    restored = restore_chunk(protected, out)
    _log_passthrough("1", protected, None, restored)
    _check_fidelity(chunk, restored.text, index, total, llm.model)
    return restored.text


async def _translate_chunk_plain(llm: LLMClient, chunk: str, index: int, total: int) -> str:
    """従来の経路。空・壊れた訳は ``LLMError``、化けは ``TranslationGarbledError``。

    決定論関門 (``TRANSLATE_FIDELITY_GATE``) は化けの検出のみ (修復・再試行なし)。
    """
    out = await _generate_translation(llm, chunk, _TRANSLATE_TEMPERATURE)
    if not out:
        raise TranslationBrokenError(f"翻訳結果が空です (chunk {index + 1}/{total})")
    why = broken_translation_reason(chunk, out)
    if why == ECHO_REASON:
        _raise_echo(chunk, out, index, total, llm.model)
    if why:
        raise TranslationBrokenError(
            f"翻訳結果が壊れている: {why} (chunk {index + 1}/{total}, model={llm.model})"
        )
    _check_fidelity(chunk, out, index, total, llm.model)
    return out


def _raise_echo(chunk: str, out: str, index: int, total: int, model: str) -> None:
    """写しの判定に当たった形 (長さ・英字率のみ) をログに残して送出する。"""
    match = find_echo_match(chunk, out)
    chars = match.paragraph_chars if match else 0
    ratio = match.ascii_ratio if match else 0.0
    _log.warning(
        "translate_echo_detected",
        paragraph_chars=chars,
        ascii_ratio=ratio,
        chunk_index=index,
        chunk_total=total,
        model=model,
    )
    raise TranslationEchoError(
        f"翻訳結果が壊れている: {ECHO_REASON} (chunk {index + 1}/{total}, model={model})",
        paragraph_chars=chars,
        ascii_ratio=ratio,
    )


def _check_fidelity(chunk: str, out: str, index: int, total: int, model: str) -> None:
    """化けを検出。保存しない判定 (``should_block_translation``) なら ``TranslationGarbledError``。

    ログ (本文・訳文は出さない) は種類別の件数 (word/ident/number) と適用の有無 (blocked) を持つ。
    チャンク単位の判定 (毎時ジョブも記事詳細の翻訳も ``_translate_chunk`` を通る)。
    """
    mode = fidelity_gate_mode()
    hangul = find_hangul_leaks(out, chunk)
    cjk = find_cjk_residue(out, chunk)
    invented_bold = has_invented_markdown_bold(out, chunk)
    if hangul or cjk or invented_bold:
        _log.warning(
            "translate_script_or_format_leak",
            hangul=len(hangul),
            cjk_residue=len(cjk),
            invented_bold=invented_bold,
            chunk_index=index,
            chunk_total=total,
            model=model,
        )
    if mode == "off":
        return
    report = detect_garbling(chunk, out)
    if not report.is_garbled:
        return
    blocked = should_block_translation(mode, report)
    _log.warning(
        "translate_fidelity_garbled",
        mode=mode,
        blocked=blocked,
        words=len(report.word_hits),
        identifiers=len(report.identifier_hits),
        numbers=len(report.number_flags),
        chunk_index=index,
        chunk_total=total,
        model=model,
    )
    if blocked:
        raise TranslationGarbledError(
            f"訳に固有名詞・識別子・数字の化けを検出 (chunk {index + 1}/{total}, model={model})"
        )


async def translate_body(llm: LLMClient, text: str) -> str:
    """本文全体を日本語に翻訳して返す (in-memory 一括版)。

    チャンクごとに 1 LLM 呼出。いずれかが失敗 (例外 / 空応答) したら
    ``LLMError`` を送出し、部分訳は返さない (キャッシュ側の不整合防止)。
    永続 store を使う resumable 版は ``translate_body_resumable``。
    """
    chunks = split_for_translation(text)
    if not chunks:
        raise LLMError("翻訳対象の本文が空です")
    parts: list[str] = []
    for i, chunk in enumerate(chunks):
        parts.append(await _translate_chunk(llm, chunk, i, len(chunks)))
    _log.info(
        "body_translated",
        chunks=len(chunks),
        input_chars=len(text),
        output_chars=sum(len(p) for p in parts),
        model=llm.model,
    )
    return "\n\n".join(parts)


async def translate_body_resumable(
    llm: LLMClient,
    text: str,
    *,
    article_id: str,
    store: ChunkStore,
    deadline_seconds: float | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> TranslationProgress:
    """チャンク単位で確定保存しながら翻訳する (失敗・時間切れから再開可能)。

    - 各チャンクの訳は成功した時点で ``store`` に保存する。途中で LLM が失敗
      (``LLMError`` 送出) しても進捗は残り、次回呼び出しが続きから処理する。
    - ``deadline_seconds`` を超えたら**チャンク境界で**中断し、未完了の
      ``TranslationProgress`` を返す (例外ではない)。毎時ジョブの時間予算と
      HTTP リクエストの応答上限の両方がこの 1 つの仕組みで守られる。
    - 全チャンク完了で連結訳文を返す。``articles.body_ja`` への確定保存と
      チャンク行の削除は**呼び出し側の責務** (store は途中状態のみ持つ)。
    """
    chunks = split_for_translation(text)
    if not chunks:
        raise LLMError("翻訳対象の本文が空です")
    body_hash = body_hash_for_translation(text)
    parts: dict[int, str] = dict(store.get_body_ja_chunks(article_id, body_hash))
    resumed_from = len(parts)
    started = clock()
    for i, chunk in enumerate(chunks):
        if i in parts:
            continue
        if deadline_seconds is not None and clock() - started >= deadline_seconds:
            break
        out = await _translate_chunk(llm, chunk, i, len(chunks))
        store.save_body_ja_chunk(article_id, i, len(chunks), body_hash, out)
        parts[i] = out

    prefix: list[str] = []
    for i in range(len(chunks)):
        if i not in parts:
            break
        prefix.append(parts[i])
    partial_text = "\n\n".join(prefix)

    if len(parts) < len(chunks):
        return TranslationProgress(
            text=None,
            partial_text=partial_text,
            done_chunks=len(parts),
            total_chunks=len(chunks),
        )
    _log.info(
        "body_translated",
        chunks=len(chunks),
        resumed_from=resumed_from,
        input_chars=len(text),
        output_chars=len(partial_text),
        model=llm.model,
    )
    return TranslationProgress(
        text=partial_text,
        partial_text=partial_text,
        done_chunks=len(chunks),
        total_chunks=len(chunks),
    )
