"""IoC LLM verifier (Phase 5T-N)。

regex で抽出した IoC 候補を LLM に文脈付きで verify させ、
誤抽出 (version 番号 / library 名 / 良性ドメイン / git commit 等) を drop する。

設計:
    - Layer 1 (ioc_extractor.regex) で大半の FP は弾く
    - Layer 2 (本 module) は context-aware な残漏れを LLM 文脈理解で除去
    - 失敗時は regex 結果をそのまま返す (graceful degradation)
    - 全 IoC を 1 つの LLM プロンプトでバッチ verify (per-article 1 call)
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from src.cti.ioc_extractor import ExtractedIocs
from src.logging_config import get_logger
from src.tools import env
from src.tools.llm_client import LLMClient
from src.tools.reason_trim import trim_reason_logged

_log = get_logger(__name__)

# 1 候補あたりの context 切り出し文字数 (前後合わせて)
_CONTEXT_WINDOW = 80
# 1 回の LLM verify 呼出に載せる候補数 (プロンプト肥大化を避ける chunk サイズ)。
# Q2 (2026-06-16): 旧実装はこれを超える候補を未検証で keep していたが、URL 多数の
# advisory 記事で引用 URL が verify を逃れる原因だった。現在は全候補をこのサイズで
# chunk し全件判定する (cap でなく chunk サイズ)。
_VERIFY_CHUNK_SIZE = 40
# LLM 出力 token 上限
# Gemma tokenizer 実測: 判定 1 件 (reason 60 字) ≈ 48 token → 40 件 ≈ 1920。reason が
# 長めになっても途中切れで判定を失わないよう 3000 (旧 2000 は余裕 4%)。
_VERIFY_MAX_TOKENS = 3000
_VERIFY_TEMPERATURE = 0.0  # 決定的にしたいので低 temperature
# CVE 候補の LLM verify 上限 (2026-08-01)。CERT-FR 等の patch-roundup advisory は
# CVE 参照リストを数百件含み、全件 chunk verify だと 1 記事 10+ LLM 呼出 (実測 6-8 分、
# run 3520 の 1800s timeout の主因) になる。数十件を超える CVE 列挙は構造的に
# 「参照リスト」であり LLM 判定も全件 drop に収束する (実測) ため、cap 超過分は LLM を
# 呼ばず決定論的に drop する。Q2 (2026-06-16) の禁止事項は「未検証 **keep** で FP leak」
# であり、drop 方向の cap は矛盾しない。cve 以外の型 (hash/ip/domain) は IoC dump
# レポートで数百件が正当にあり得るため cap しない。env IOC_CVE_VERIFY_CAP で override 可。
_CVE_VERIFY_CAP_DEFAULT = 50


def _cve_verify_cap() -> int:
    """CVE verify cap を解決する (env override → 既定値)。"""
    raw = env.flag("IOC_CVE_VERIFY_CAP", "").strip()
    if raw:
        try:
            value = int(raw)
        except ValueError:
            return _CVE_VERIFY_CAP_DEFAULT
        if value > 0:
            return value
    return _CVE_VERIFY_CAP_DEFAULT


# ---------- LLM 出力スキーマ ----------


_Action = Literal["keep", "drop"]


class IocDecision(BaseModel):
    """1 候補に対する LLM 判定。"""

    model_config = ConfigDict(frozen=True, extra="ignore")

    id: int = Field(ge=0)
    action: _Action
    reason: str = ""

    @field_validator("reason", mode="after")
    @classmethod
    def _trim_reason(cls, v: str) -> str:
        return trim_reason_logged(v, owner="IocDecision")


class IocVerifyOutput(BaseModel):
    """LLM verifier の出力全体。"""

    model_config = ConfigDict(frozen=True, extra="ignore")

    decisions: list[IocDecision] = Field(default_factory=list)


# ---------- public API ----------


@dataclass(frozen=True)
class IocVerifyResult:
    """LLM 検証の詳細結果 (P4-10a-W2: 縮退検知と監査ログ用の drop 内訳を返す)。"""

    extracted: ExtractedIocs
    failed: bool = False
    dropped: tuple[tuple[str, str, str], ...] = ()  # (ioc_type, value, reason)


def current_verifier_rubric_version() -> int:
    """現在の DB ``ioc_llm_verifier_rubric`` 版番号を返す (取得不能時は 1)。"""
    try:
        from src.storage.config_store import list_history

        hist = list_history("ioc_llm_verifier_rubric", limit=1)
        return int(hist[0].version) if hist and hist[0].version > 0 else 1
    except Exception:  # noqa: BLE001 — 監査版取得失敗でパイプラインを止めない
        return 1


async def verify_iocs_with_llm(
    extracted: ExtractedIocs,
    article_body: str,
    *,
    llm: LLMClient,
    article_id: str = "",
) -> ExtractedIocs:
    """各 IoC 候補に文脈を付けて LLM に keep/drop 判定させ、誤抽出を drop。"""
    res = await verify_iocs_with_llm_detailed(
        extracted, article_body, llm=llm, article_id=article_id
    )
    return res.extracted


async def verify_iocs_with_llm_detailed(
    extracted: ExtractedIocs,
    article_body: str,
    *,
    llm: LLMClient,
    article_id: str = "",
) -> IocVerifyResult:
    """各 IoC 候補を LLM 判定し、残存結果・失敗有無・drop 内訳を返す (P4-10a-W2)。"""
    cap = _cve_verify_cap()
    if len(extracted.cves) > cap:
        _log.info(
            "ioc_cve_verify_capped",
            article_id=article_id,
            total_cves=len(extracted.cves),
            kept=cap,
        )
        extracted = extracted.model_copy(update={"cves": extracted.cves[:cap]})

    candidates = _flatten_with_context(extracted, article_body)
    if not candidates:
        return IocVerifyResult(extracted=extracted)

    surviving: list[dict[str, str]] = []
    any_failed = False
    dropped_records: list[tuple[str, str, str]] = []
    for start in range(0, len(candidates), _VERIFY_CHUNK_SIZE):
        batch = candidates[start : start + _VERIFY_CHUNK_SIZE]
        drop_map, failed = await _verify_batch_detailed(batch, llm=llm, article_id=article_id)
        if failed:
            any_failed = True
        for i, t in enumerate(batch):
            if i in drop_map:
                dropped_records.append((t["type"], t["value"], drop_map[i]))
            else:
                surviving.append(t)

    return IocVerifyResult(
        extracted=_reconstruct_extracted(extracted, surviving),
        failed=any_failed,
        dropped=tuple(dropped_records),
    )


async def _verify_batch(
    targets: list[dict[str, str]],
    *,
    llm: LLMClient,
    article_id: str,
) -> set[int]:
    """後方互換ヘルパ: drop すべき index 集合だけを返す。"""
    drop_map, _ = await _verify_batch_detailed(targets, llm=llm, article_id=article_id)
    return set(drop_map)


async def _verify_batch_detailed(
    targets: list[dict[str, str]],
    *,
    llm: LLMClient,
    article_id: str,
) -> tuple[dict[int, str], bool]:
    """1 batch を LLM 判定し ``(drop_idx -> reason, failed)`` を返す。"""
    prompt = _build_prompt(targets)
    from src.tools.provenance import budget_scope, measure_prompt_budget, prompt_scope

    try:
        with (
            prompt_scope("inline:ioc_llm_verifier", "ioc_llm_verifier_rubric"),
            budget_scope(
                measure_prompt_budget("ioc_llm_verify", len(prompt), total_items=len(targets))
            ),
        ):
            output = await llm.generate_structured(
                prompt,
                schema=IocVerifyOutput,
                temperature=_VERIFY_TEMPERATURE,
                max_tokens=_VERIFY_MAX_TOKENS,
                think=False,
            )
        decisions = list(getattr(output, "decisions", []))
    except Exception as e:  # noqa: BLE001
        _log.warning("ioc_verifier_failed", article_id=article_id, error=str(e))
        return {}, True

    drop_map: dict[int, str] = {}
    for d in decisions:
        if d.action == "drop" and 0 <= d.id < len(targets):
            reason = d.reason[:120]
            drop_map[d.id] = reason
            t = targets[d.id]
            _log.info(
                "ioc_dropped_by_llm",
                article_id=article_id,
                ioc_type=t["type"],
                value=t["value"],
                reason=reason,
            )
    return drop_map, False


# ---------- internal helpers ----------


def _flatten_with_context(extracted: ExtractedIocs, body: str) -> list[dict[str, str]]:
    """ExtractedIocs を per-IoC の (type, value, context) の dict list に展開。"""
    out: list[dict[str, str]] = []
    for type_name, values in (
        ("ipv4", extracted.ipv4),
        ("ipv6", extracted.ipv6),
        ("domain", extracted.domains),
        ("url", extracted.urls),
        ("md5", extracted.md5),
        ("sha1", extracted.sha1),
        ("sha256", extracted.sha256),
        ("email", extracted.emails),
        ("cve", extracted.cves),
        ("mitre_tech", extracted.mitre_techniques),
        ("mitre_group", extracted.mitre_groups),
    ):
        for v in values:
            ctx = _find_context(body, v, _CONTEXT_WINDOW)
            out.append({"type": type_name, "value": v, "context": ctx})
    return out


#: defang の許容表記 (教師 build_det17_ioc.SEP と同一。値の 1 文字ずつに当てる)
_DEFANG_SEP = {
    ".": r"(?:\.|\[\.\]|\(\.\)|\[dot\]|\{\.\})",
    ":": r"(?:\:|\[:\]|\[://\])",
    "@": r"(?:@|\[@\]|\[at\])",
}


def _defang_span(body: str, needle: str) -> tuple[int, int] | None:
    """needle の defang 表記も含めた最初の出現位置 (見つからなければ None)。"""
    pattern = "".join(_DEFANG_SEP.get(c, re.escape(c)) for c in needle)
    m = re.search(pattern, body, re.IGNORECASE)
    return m.span() if m else None


def _find_context(body: str, needle: str, window: int) -> str:
    """body 中の最初の needle 出現位置の前後 window 文字を返す (defang 表記にも対応)。"""
    if not body or not needle:
        return ""
    try:
        idx = body.find(needle)
    except (TypeError, ValueError):
        return ""
    if idx >= 0:
        start, end = idx, idx + len(needle)
    else:
        span = _defang_span(body, needle)
        if span is None:
            return ""
        start, end = span
    return body[max(0, start - window) : min(len(body), end + window)].replace("\n", " ").strip()


# ---------- プロンプトの層分け (python_block kind、2026-08-21) ----------
#
# .j2 と違い本関数は Python コードが構造を所有する動的プロンプト (候補リストが実行時に
# 決まるため Jinja ループで表現しない設計判断)。編集可能な指示散文は 3 block に分離し
# DB (config_store) 所有にする (src/prompts/registry.py の PromptSpec、kind="python_block")。
# 見出し行・候補リストの動的生成・JSON 出力形式行は **code 所有のまま** (出力スキーマ
# IocVerifyOutput と結合しているため編集不可が正しい)。
#
# slot id (skeleton が無いため固定表で持つ — prompt_store.python_block_slot_ids が参照)。
SLOT_IDS: tuple[str, ...] = ("intro", "criteria", "rules")

_PROMPT_ID = "ioc_llm_verifier"

# 保存前検証・preview 用のサンプル候補 (各 type を 1 件ずつ含む非空ダミー)。実データを
# 使わず kuebiko.example 系のみ (§4: ログ・応答に本物の記事本文を持ち込まない)。
SAMPLE_TARGETS: list[dict[str, str]] = [
    {
        "type": "ipv4",
        "value": "198.51.100.23",
        "context": "C2 サーバへの接続が観測された 198.51.100.23 (render 検証用)。",
    },
    {
        "type": "ipv6",
        "value": "2001:db8::1",
        "context": "IPv6 経由の C2 通信 2001:db8::1 (render 検証用)。",
    },
    {
        "type": "domain",
        "value": "evil.kuebiko.example",
        "context": "マルウェアの配布元 evil.kuebiko.example (render 検証用)。",
    },
    {
        "type": "url",
        "value": "https://evil.kuebiko.example/payload.exe",
        "context": "初期アクセスの配布 URL (render 検証用)。",
    },
    {
        "type": "md5",
        "value": "abcd1234abcd1234abcd1234abcd1234",
        "context": "検体の MD5 ハッシュ (render 検証用)。",
    },
    {
        "type": "sha1",
        "value": "abcd1234abcd1234abcd1234abcd1234abcd1234",
        "context": "検体の SHA1 ハッシュ (render 検証用)。",
    },
    {
        "type": "sha256",
        "value": "abcd1234abcd1234abcd1234abcd1234abcd1234abcd1234abcd1234abcd1234",
        "context": "検体の SHA256 ハッシュ (render 検証用)。",
    },
    {
        "type": "email",
        "value": "attacker@kuebiko.example",
        "context": "フィッシングの送信元アドレス (render 検証用)。",
    },
    {
        "type": "cve",
        "value": "CVE-2026-00001",
        "context": "悪用された脆弱性 (render 検証用)。",
    },
    {
        "type": "mitre_tech",
        "value": "T1566",
        "context": "観測された ATT&CK technique (render 検証用)。",
    },
    {
        "type": "mitre_group",
        "value": "G0001",
        "context": "帰属候補の ATT&CK group (render 検証用)。",
    },
]


def compose_from_blocks(blocks: Mapping[str, str], targets: list[dict[str, str]]) -> str:
    """blocks (DB 所有の指示散文) + targets (code 所有の動的候補リスト) からプロンプトを合成する。

    レイアウトは ``_build_prompt_legacy`` と同一。blocks が legacy 由来の verbatim テキスト
    なら結果は byte 一致する (golden 不変量、tests/unit で固定)。``blocks`` に
    ``SLOT_IDS`` の欠落があれば ``KeyError`` (呼び出し側の保存前検証 / fail-safe で拾う)。
    """
    lines = [
        blocks["intro"],
        "",
        "## 判定基準",
        blocks["criteria"],
        "",
        "## 候補リスト",
    ]
    for i, t in enumerate(targets):
        lines.append(
            f"{i}. type={t['type']} value={t['value']!r}\n   context: {t['context'][:200]!r}",
        )
    lines.extend(
        [
            "",
            "## 出力 (JSON のみ)",
            '{ "decisions": ['
            ' {"id": <候補番号>, "action": "keep"|"drop", "reason": "<短い理由>"},'
            " ... ] }",
            "",
            "ルール:",
            blocks["rules"],
        ],
    )
    return "\n".join(lines)


def _composed_prompt(targets: list[dict[str, str]]) -> str | None:
    """DB 編集層があればそれで合成する。flag OFF / 編集層不在 / 合成失敗は None (= legacy へ)。"""
    from src.prompts.prompt_store import build_python_block_source
    from src.prompts.registry import get_spec

    spec = get_spec(_PROMPT_ID)
    if spec is None:
        return None
    return build_python_block_source(spec, targets)


def _build_prompt(targets: list[dict[str, str]]) -> str:
    """LLM verifier 用プロンプトを組み立てる (DB 編集層 → legacy の順で fail-safe に解決)。

    graceful degradation (本 module の契約) を下層の例外処理に依存させない — 合成経路が
    どこで raise しても legacy (純 Python・I/O なし) に落ちる構造保証。per-article の
    hot path で prompt 組み立てを新しい crash 点にしないための関門。
    """
    try:
        composed = _composed_prompt(targets)
    except Exception as e:  # noqa: BLE001 — 合成失敗は契約上 legacy へ
        _log.warning("ioc_prompt_compose_failed", error=str(e))
        composed = None
    return composed if composed is not None else _build_prompt_legacy(targets)


def _build_prompt_legacy(targets: list[dict[str, str]]) -> str:
    """rollback 用の frozen 実装 (``IOC_LLM_VERIFIER_COMPOSER=0`` の実体)。

    ⚠ 編集禁止: DB 編集層 (blocks) の内容と独立させるため、この関数は他のどこからも
    import されない自己完結コピーとして維持する (block 方式の legacy .j2 と同じ役割)。
    """
    lines = [
        "あなたは CTI (Cyber Threat Intelligence) 分析の専門家です。",
        "以下は regex で抽出された IoC 候補と各々の周辺文脈です。",
        "**真の Indicator of Compromise (攻撃に関連する識別子) かどうか** を判定してください。",
        "",
        "## 判定基準",
        "- KEEP: 攻撃で実際に観測 / 使用された識別子 (C2 IP / malware hash / 攻撃 domain など)",
        "- DROP: 以下のような誤抽出",
        "  - ソフトウェアバージョン番号 (例: 6.2.10.0)",
        "  - ライブラリ / フレームワーク名 (例: Socket.IO, Node.js)",
        "  - Git commit hash (40-hex、github.com 等の文脈)",
        "  - ATT&CK 解説記事内の technique 参照 (実 incident でなく解説目的)",
        "  - 記事末尾の連絡先 email / 公式機関 contact",
        "  - 良性サービス (Cloudflare/Google DNS、AWS など) の悪用文脈なし言及",
        "  - 記事の引用 / 出典 URL",
        "  - RFC documentation IP (192.0.2.x / 198.51.100.x / 203.0.113.x)",
        "",
        "## 候補リスト",
    ]
    for i, t in enumerate(targets):
        lines.append(
            f"{i}. type={t['type']} value={t['value']!r}\n   context: {t['context'][:200]!r}",
        )
    lines.extend(
        [
            "",
            "## 出力 (JSON のみ)",
            '{ "decisions": ['
            ' {"id": <候補番号>, "action": "keep"|"drop", "reason": "<短い理由>"},'
            " ... ] }",
            "",
            "ルール:",
            "- 全候補 (上の番号 0〜N-1) について必ず判定を 1 件ずつ出力",
            "- 判定迷う場合は keep (false negative よりも false positive を許容)",
            "- reason は 50 字以内の短い日本語",
        ],
    )
    return "\n".join(lines)


def _reconstruct_extracted(
    original: ExtractedIocs,
    surviving: list[dict[str, str]],
) -> ExtractedIocs:
    """surviving の (type, value) から ExtractedIocs を再構築。順序は original を維持。"""
    surviving_set: dict[str, set[str]] = {}
    for s in surviving:
        surviving_set.setdefault(s["type"], set()).add(s["value"])

    def _keep(type_name: str, values: tuple[str, ...]) -> tuple[str, ...]:
        keep_set = surviving_set.get(type_name, set())
        return tuple(v for v in values if v in keep_set)

    # noqa: B008
    return ExtractedIocs(
        cves=_keep("cve", original.cves),
        mitre_techniques=_keep("mitre_tech", original.mitre_techniques),
        mitre_groups=_keep("mitre_group", original.mitre_groups),
        ipv4=_keep("ipv4", original.ipv4),
        ipv6=_keep("ipv6", original.ipv6),
        domains=_keep("domain", original.domains),
        urls=_keep("url", original.urls),
        md5=_keep("md5", original.md5),
        sha1=_keep("sha1", original.sha1),
        sha256=_keep("sha256", original.sha256),
        emails=_keep("email", original.emails),
    )


# 後方互換: 既存 test / コードが import するための named export
__all__ = [
    "SAMPLE_TARGETS",
    "SLOT_IDS",
    "IocDecision",
    "IocVerifyOutput",
    "IocVerifyResult",
    "compose_from_blocks",
    "current_verifier_rubric_version",
    "verify_iocs_with_llm",
    "verify_iocs_with_llm_detailed",
]


# silenced unused import warning (re used in module-level constants below in tests)
_ = re
