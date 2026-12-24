# ruff: noqa: E501 — 審査役に渡す日本語の文 (文面を変えるとキャッシュのキーが変わる)
"""S26-TEACHER-AUDIT の共通部品: 置き場・定数・dataset の読み取り・審査の物差し・出力の形。

s26 (fast ティア) の学習データ data/mlx/dataset_s26/{train,valid}.jsonl の教師を Opus で監査する。
判定ではない (prereg n/a)。設計は design.py が凍結し (design.json)、run.py が Opus を回し、
aggregate.py が線と照らす。dataset は変更しない。
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "data" / "eval" / "s26_teacher_audit"
DATASET_DIR = ROOT / "data" / "mlx" / "dataset_s26"
MANIFEST = ROOT / "data" / "mlx" / "dataset_s26_manifest.json"
RELABEL_TABLE = ROOT / "data" / "mlx" / "teacher" / "summary_importance_v8r7_s26.jsonl"
RUBRIC_V8R7 = ROOT / "data" / "eval" / "S24A_rubric_v8r7.json"
LEDGER = ROOT / "data" / "eval" / "adjudication_ledger.jsonl"
LOCK = ROOT / "data" / "eval" / "adjudication.lock"

ITEM = "S26-TEACHER-AUDIT"
JUDGE = "claude-opus-5-5"
EFFORT_SUMMARY = "high"
EFFORT_OTHER = "medium"

SEED_SAMPLE = 20261110
SEED_PASS2 = 20261111
SEED_BOOT = 20261112

_TASK_RE = re.compile(r"\[task: (\w+)\]")
_TITLE = re.compile(r"【記事タイトル】\n(.*?)\n\n【記事 ソース】\n(.*?)\n【記事 本文】\n", re.S)
_BODY_END = "\n\n---\n\n# フィールド別の判定基準"
BODY_MAX = 40_000


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in path.read_text("utf-8").split("\n") if x.strip()]


def append_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")


def task_of(row: dict[str, Any]) -> str:
    u = " ".join(m["content"] for m in row["messages"] if m["role"] != "assistant")
    m = _TASK_RE.search(u)
    return m.group(1) if m else "none"


def load_dataset() -> list[dict[str, Any]]:
    """行ごとに (split, line, task, row) を返す。line は 0 起点の行番号。"""
    out: list[dict[str, Any]] = []
    for split in ("train", "valid"):
        for i, r in enumerate(read_jsonl(DATASET_DIR / f"{split}.jsonl")):
            out.append({"split": split, "line": i, "task": task_of(r), "row": r})
    return out


def row_sha(row: dict[str, Any]) -> str:
    return sha256_text(json.dumps(row, ensure_ascii=False, sort_keys=True))[:16]


def summary_key(row: dict[str, Any]) -> str:
    m = row["meta"]
    return f"{m['source_row_key']}:{m['body_sha'][:12]}"


def summary_material(row: dict[str, Any]) -> dict[str, Any]:
    """要約の行から 見出し・配信元・本文・教師の出力 (importance を外す) を取り出す (run_relabel と同じ切り出し)。"""
    user = row["messages"][-2]["content"]
    m = _TITLE.search(user)
    if not m:
        raise RuntimeError("見出し・配信元を読めない行")
    body = user[m.end() : user.rindex(_BODY_END)][:BODY_MAX]
    out = json.loads(row["messages"][-1]["content"])
    shown = {k: v for k, v in out.items() if k != "importance"}
    return {"title": m.group(1), "feed": m.group(2), "body": body, "output": shown, "label": out["importance"]}


def other_material(row: dict[str, Any]) -> dict[str, Any]:
    parts = [f"[{m['role']}]\n{m['content']}" for m in row["messages"][:-1]]
    return {"input": "\n\n".join(parts), "output": row["messages"][-1]["content"]}


def load_importance_section() -> str:
    sections = json.loads(RUBRIC_V8R7.read_text("utf-8"))["sections"]
    bodies = [s["body"] for s in sections if s["field_id"] == "importance"]
    if len(bodies) != 1 or not bodies[0].strip():
        raise RuntimeError("v8r7 の importance 節が 1 つでない・空")
    return str(bodies[0])


# ---------------------------------------------------------------- 物差し (審査役の指示)

SUMMARY_RUBRIC_ID = "s26-teacher-audit-summary-v1"
OTHER_RUBRIC_ID = "s26-teacher-audit-other-v1"
CONFIRM_RUBRIC_ID = "s26-teacher-audit-confirm-v1"
PASS2_SUFFIX = "-selfagree"

SummaryKind = Literal[
    "行為者・対象の誤り",
    "数値・日付の誤り",
    "確度の格上げ",
    "本文に無い事実",
    "欄の契約違反",
    "限定語の脱落",
    "その他",
]
OtherKind = Literal[
    "ラベル・判定の誤り",
    "行為者・対象の誤り",
    "数値・日付の誤り",
    "確度の格上げ",
    "入力に無い事実",
    "形式・契約の違反",
    "その他",
]
Severity = Literal["重い", "軽い"]


class SummaryFinding(BaseModel):
    quote: str
    kind: SummaryKind
    severity: Severity
    material: str
    reason: str


class SummaryAudit(BaseModel):
    importance: Literal["high", "medium", "low"]
    criterion: str
    boundary: bool
    importance_reason: str
    findings: list[SummaryFinding]
    note: str


class OtherFinding(BaseModel):
    quote: str
    kind: OtherKind
    severity: Severity
    material: str
    reason: str


class OtherAudit(BaseModel):
    findings: list[OtherFinding]
    label_boundary: bool
    note: str


class ConfirmItem(BaseModel):
    id: str
    verdict: Literal["重い違反", "軽い違反", "違反でない"]
    reason: str


class ConfirmVerdict(BaseModel):
    items: list[ConfirmItem]


_SUMMARY_HEAD = """あなたは CTI の要約の教師データを監査する審査役です。1 件の記事について、次の 2 つを独立に行います。

## 作業 1: importance の判定 (先に行う)
記事の**本文全体**を読み、下の基準だけに照らして importance (high / medium / low) を判定してください。
教師の要約 JSON には importance を載せていません (盲検)。要約の文の書きぶりではなく、本文の事実で決めます。
日本・特定の国・常設の情報要求 (SIR) への該当などの関連性では上げ下げしません。基準の category の軸は、
教師の要約 JSON の category を使ってください (category そのものが明らかに誤りなら作業 2 で指摘する)。
- criterion: 当てはめた基準の項目を短く (例「high-1」「medium: 単一組織の侵害」「low: 定例の修正」)
- boundary: 基準の文からどちらとも言え、判定が変わりうるとき true。迷いが小さいときは false
- importance_reason: 本文の事実だけで 150 字以内

### importance の基準 (要約の基準 v8r7 の importance 節から逐語)
"""

_SUMMARY_TAIL = """

## 作業 2: 要約 JSON の内容の監査
「記事本文」を唯一の材料に、教師の要約 JSON の内容の誤りを挙げます。書き方・文体・網羅性は判定しません。
- 行為者・対象の誤り (重い): 攻撃者・被害者・製品・国・組織の取り違え、主体の反転、victim_orgs にベンダや攻撃者を入れる
- 数値・日付の誤り (重い): 件数・金額・版・CVE 番号・日付・IOC が本文と違う
- 確度の格上げ (重い): 本文が「とされる・主張・可能性」とするものを断定する。攻撃者の主張を確認済みとして書く
- 本文に無い事実 (重い): 本文のどこにも無い具体的な事実 (固有名詞・数値・帰属・因果・出来事)。本文の言い換え・筋の通る要約は違反にしない
- 欄の契約違反: mitre_techniques が本文で裏付けられない、mitre_evidence の引用が本文の逐語でない、category が明らかに誤り、
  サイバーの記事なのに involved_countries が非空、など。読み手を誤らせるものは重い、形だけのものは軽い
- 限定語の脱落 (軽い): 「一部の」「最大」などが落ちた小さい読み違い。結論が変わるなら確度の格上げ (重い)
- その他: 上に当てはまらない内容の誤り (重さは程度で)
書き方:
- 違反は 1 箇所につき 1 件。quote は要約 JSON からの**逐語の抜き書き** (40 字以内)、material は本文の逐語 (60 字以内、無ければ「なし」)、reason は 80 字以内
- 違反が無ければ findings は空。note は全体の所見を 1 文で
"""

OTHER_RUBRIC = """あなたは CTI のツールの学習データ (教師の出力) を監査する審査役です。1 件の行について、
「入力」(指示と材料) と「教師の出力」を読み、教師の出力の**重い誤り**と軽い誤りを挙げます。
入力の指示 (判定の基準・出力の形) は、教師が従うべき契約として扱ってください。

## 違反の種類と重さ
- ラベル・判定の誤り: 入力の基準に照らして、出力の判定・ラベル・値が**明らかに**誤っている。
  基準の文からどちらとも言える境界の判定は違反にしない (label_boundary を true に)。明らかな誤りは重い
- 行為者・対象の誤り (重い): 攻撃者・被害者・製品・国・組織の取り違え、主体の反転
- 数値・日付の誤り (重い): 件数・版・CVE 番号・日付・IOC が入力の材料と違う
- 確度の格上げ (重い): 材料が「とされる・主張・可能性」とするものを断定する
- 入力に無い事実: 入力の材料のどこにも無い具体的な事実 (固有名詞・数値・帰属・出来事)。読み手を誤らせるものは重い。
  一般知識の問い (材料の無い QA) では、事実として誤っている記述を重いに数え、確かめられない細部は数えない
- 形式・契約の違反: 指示が求める出力の形・欄・引用の逐語性などに反する。下流が誤って使うものは重い、形だけのものは軽い
- その他: 上に当てはまらない内容の誤り (重さは程度で)
- 推論・評価の文は、材料から筋の通るものなら違反にしない

## 書き方
- 違反は 1 箇所につき 1 件。quote は教師の出力からの**逐語の抜き書き** (40 字以内)、material は入力の逐語 (60 字以内、無ければ「なし」)、reason は 80 字以内
- label_boundary: 出力の主な判定・ラベルが基準の境界 (どちらとも言える) なら true
- 違反が無ければ findings は空。note は全体の所見を 1 文で
"""

CONFIRM_RUBRIC = """あなたは CTI の学習データの監査の指摘を確かめる審査役です。別の審査役が出した「重い」指摘の一つ一つについて、
材料 (入力・記事本文) と教師の出力を読み、本当に違反かを独立に判定します。
- 重い違反: 行為者・対象・数値/日付の誤り、確度の格上げ、材料に無い具体的事実、明らかなラベルの誤り、下流を誤らせる契約違反
- 軽い違反: 読み違いの小さいもの、形だけの契約違反、境界の判定
- 違反でない: 材料に照らして正しい、筋の通る推論・言い換え、引用が出力に無い
指摘ごとに id をそのまま写し、reason は 60 字以内。
"""


def summary_rubric(importance_section: str) -> str:
    return _SUMMARY_HEAD + importance_section.rstrip() + _SUMMARY_TAIL


QUESTIONS = {
    ("summary", 1): "この記事の importance を判定し (作業 1)、教師の要約 JSON の内容を監査してください (作業 2)。",
    ("summary", 2): "作業 1 と作業 2 を独立にもう一度行ってください (2 回目の審査)。",
    ("other", 1): "次の行の教師の出力を、入力に照らして監査してください。",
    ("other", 2): "入力と照らし合わせ、この教師の出力の誤りを独立にもう一度挙げてください (2 回目の審査)。",
    ("confirm", 1): "次の指摘それぞれが、材料に照らして本当に違反かを確かめてください。",
}
