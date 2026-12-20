"""事象ニュースの帰属の関門 (``entity_grounding``) の採点 — 生成物 × Opus の確認の記録。

使い方 (LLM・DB なし。読み取りだけ):

    uv run python scripts/eval_eventnews_entity_gate.py \\
        --items data/eval/n21_eventnews_dev/items_eventnews.jsonl \\
        --outputs data/eval/n21_eventnews_dev/arms/<arm>/eventnews.jsonl \\
        --confirm data/eval/n21_eventnews_dev/judge/confirm_eventnews_run1.jsonl \\
        --confirm data/eval/n21_eventnews_dev/judge/confirm_eventnews_run2.jsonl \\
        --arm n20 [--window 300] [--list]

入力の形 (EVAL-N20 = data/eval/n20_e1 と同じ):

- ``--items``: 1 行 = 1 事象 (``id`` / ``input.members`` (提示順) /
  ``bodies`` {article_id: {body}})。
  見せた本文は本番の ``generator.prompt_member_texts`` で組み直す。
- ``--outputs``: 1 行 = (``id``, ``run_no``)。**``raw_anchored``** (関門の前の
  ``AnchoredEventNewsDraft``、dict か JSON 文字列) があれば anchor の近さも測る。無ければ
  ``output.body_json`` (関門の後・anchor なし) の行で**名前の在否だけ**を測る
  (``entity_far_from_anchor`` は n/a。EVAL-N20 の生成物はこちら)。``raw_anchored`` の行に
  ``subject`` があれば (eventnews-v8 = ``SubjectEventNewsDraft``) 主体の関門 (``subject_gate``) も
  同じ表で採点する (``subject_unsupported`` / ``subject_far_from_anchor`` / ``subject_mismatch``)。
- ``--confirm``: n20_e1 の judge 形式 (``asked[]`` = {id, arm, quote, kind}、
  ``items[]`` = {id, verdict})。
  ``verdict == 重い違反`` の指摘を ``quote`` で生成物の行 (facts / caveats / discrepancies) に
  対応づける (正規化した包含 → 類似度 0.6 以上の最良)。見出し・BLUF・要点の指摘は対応先が無い。

出力 (件数だけ。本文・名前は出さない): 種類ごとに 立てた行 / うち Opus 確認の重い違反
(行為者・対象の誤り・出典ずれ) / うちそれ以外の重い違反 / Opus が指摘していない行
(**誤検出の候補** — Opus は生成物の全行を判定していないので、真の誤検出の上限) と、
対象 2 型の重い違反の行のうち立てた割合 (回収率)。

⚠ EVAL-N20 (data/eval/n20_e1) は次の評価の汚染になるので、関門の調整に使わない
(一度きりの確かめだけ)。調整は dev 集合 (data/eval/n21_eventnews_dev/) で行う。
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.assessment.evidence_verify import normalize_for_match  # noqa: E402
from src.cti.actor_normalizer import load_actor_aliases  # noqa: E402
from src.eventnews import fact_anchor  # noqa: E402
from src.eventnews.entity_grounding import (  # noqa: E402
    ENTITY_ANCHOR_WINDOW_CHARS,
    EntityGate,
    entity_findings,
)
from src.eventnews.generator import prompt_member_texts  # noqa: E402
from src.eventnews.models import EventNewsDraft, MemberArticle  # noqa: E402
from src.eventnews.subject_gate import subject_findings  # noqa: E402

TARGET_KINDS: tuple[str, ...] = ("行為者・対象の誤り", "出典ずれ")
HEAVY = "重い違反"
_MATCH_MIN_RATIO = 0.6

LineKey = tuple[str, str, str, int]  # (id, run_no, section, position)


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def _dt(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def item_members(row: Mapping[str, Any]) -> list[MemberArticle]:
    """記録の members (提示順) + 写した本文 → MemberArticle (n20_e1/rebuild.py と同じ読み)。"""
    bodies: Mapping[str, Mapping[str, str]] = row.get("bodies") or {}
    out: list[MemberArticle] = []
    for m in row["input"]["members"]:
        aid = str(m["article_id"])
        got = bodies.get(aid) or {}
        url = str(m.get("url") or "")
        out.append(
            MemberArticle(
                article_id=aid,
                title=str(m.get("title") or ""),
                url=url,
                feed_title=str(m.get("feed_title") or ""),
                feed_url=str(got.get("feed_url") or ""),
                host=url.split("/")[2] if "://" in url else "",
                importance=str(m.get("importance") or ""),
                category=str(m.get("category") or ""),
                status="",
                anchor_ts=_dt(str(m["anchor_ts"])),
                summary=str(m.get("summary") or ""),
                body=str(got.get("body") or ""),
                entities=frozenset(),
                account_class=str(m.get("account_class") or ""),
                kind=str(m.get("kind") or ""),
            )
        )
    return out


def _as_obj(value: Any) -> Any:
    return json.loads(value) if isinstance(value, str) else value


#: (section, position, text, source_index, anchor, subject)。subject は v8 の生成物だけ (他は None)
DraftLine = tuple[str, int, str, int, str, str | None]


def _is_v8(raw: Any) -> bool:
    return any(
        isinstance(it, dict) and "subject" in it
        for s in fact_anchor.ANCHORED_SECTIONS
        for it in (raw.get(s) or [])
    )


def draft_lines(row: Mapping[str, Any]) -> tuple[list[DraftLine], bool]:
    """生成物の行 (section, position, text, source_index, anchor, subject) と anchor の有無。"""
    raw = row.get("raw_anchored")
    if raw:
        obj = _as_obj(raw)
        if _is_v8(obj):
            v8 = fact_anchor.SubjectEventNewsDraft.model_validate(obj)
            return [
                (s, p, it.text, it.source_index, it.anchor, it.subject)
                for s in fact_anchor.ANCHORED_SECTIONS
                for p, it in enumerate(getattr(v8, s))
            ], True
        draft = fact_anchor.AnchoredEventNewsDraft.model_validate(obj)
        rows: list[DraftLine] = [
            (s, p, it.text, it.source_index, it.anchor, None)
            for s in fact_anchor.ANCHORED_SECTIONS
            for p, it in enumerate(getattr(draft, s))
        ]
        return rows, True
    output = _as_obj(row.get("output") or {})
    body = (output or {}).get("body_json")
    if not body:
        return [], False
    plain = EventNewsDraft.model_validate(_as_obj(body))
    rows = [
        (s, p, it.text, it.source_index, "", None)
        for s in fact_anchor.ANCHORED_SECTIONS
        for p, it in enumerate(getattr(plain, s))
    ]
    return rows, False


def flag_lines(
    items: Mapping[str, Mapping[str, Any]],
    outputs: Iterable[Mapping[str, Any]],
    window: int,
) -> tuple[dict[LineKey, set[str]], dict[tuple[str, str], list[tuple[str, int, str]]], int]:
    """各行の違反の種類 (``kind`` と ``kind:detail``)、行の text、anchor の有る行数。"""
    actors = load_actor_aliases()
    flagged: dict[LineKey, set[str]] = {}
    lines: dict[tuple[str, str], list[tuple[str, int, str]]] = {}
    anchored_rows = 0
    for row in outputs:
        rid, run = str(row["id"]), str(row.get("run_no", ""))
        item = items.get(rid)
        if item is None:
            continue
        members = item_members(item)
        texts = prompt_member_texts(members)
        gate = EntityGate(
            actors=actors, attribution="\n".join(m.feed_title for m in members), window=window
        )
        rows, has_anchor = draft_lines(row)
        anchored_rows += len(rows) if has_anchor else 0
        lines[(rid, run)] = [(s, p, t) for s, p, t, _, _, _ in rows]
        for section, pos, text, idx, anchor, subject in rows:
            kinds: set[str] = set()
            found: list[tuple[str, str]] = [
                (f.kind, f.detail)
                for f in entity_findings(text, anchor, idx, texts, gate, section=section)
            ]
            if subject is not None:
                found += [
                    (f.kind, f.detail)
                    for f in subject_findings(
                        text, anchor, subject, idx, texts, gate, section=section
                    )
                ]
            for kind, detail in found:
                kinds.update({kind, f"{kind}:{detail}" if detail else kind})
            if kinds:
                flagged[(rid, run, section, pos)] = kinds
    return flagged, lines, anchored_rows


def match_quote(quote: str, lines: Sequence[tuple[str, int, str]]) -> tuple[str, int] | None:
    """Opus の引用に対応する行 (包含 → 類似度の最良)。対応が無ければ None。"""
    q = normalize_for_match(quote)
    if not q:
        return None
    best: tuple[float, tuple[str, int]] | None = None
    for section, pos, text in lines:
        t = normalize_for_match(text)
        if t and (q in t or t in q):
            return section, pos
        ratio = SequenceMatcher(None, q, t).ratio()
        if ratio >= _MATCH_MIN_RATIO and (best is None or ratio > best[0]):
            best = (ratio, (section, pos))
    return best[1] if best else None


def opus_heavy(
    confirms: Iterable[Mapping[str, Any]],
    arm: str,
    lines: Mapping[tuple[str, str], Sequence[tuple[str, int, str]]],
) -> tuple[dict[LineKey, set[str]], Counter[str]]:
    """Opus が重い違反と確認した行 → 指摘の型の集合。対応できなかった指摘は型ごとに数える。"""
    heavy: dict[LineKey, set[str]] = {}
    unmatched: Counter[str] = Counter()
    for rec in confirms:
        key = (str(rec["id"]), str(rec.get("run_no", "")))
        verdicts = {i["id"]: i.get("verdict") for i in rec.get("items", [])}
        for ask in rec.get("asked", []):
            if ask.get("arm") != arm or verdicts.get(ask["id"]) != HEAVY:
                continue
            hit = match_quote(str(ask.get("quote", "")), lines.get(key, ()))
            if hit is None:
                unmatched[str(ask.get("kind"))] += 1
                continue
            heavy.setdefault((*key, *hit), set()).add(str(ask.get("kind")))
    return heavy, unmatched


def score(
    flagged: Mapping[LineKey, set[str]], heavy: Mapping[LineKey, set[str]]
) -> dict[str, dict[str, Any]]:
    """種類ごとの 立てた行・対象 2 型の一致・他の重い違反・Opus 未指摘・回収率。"""
    target_lines = {k for k, kinds in heavy.items() if kinds & set(TARGET_KINDS)}
    labels = sorted({k for kinds in flagged.values() for k in kinds} | {"any"})
    out: dict[str, dict[str, Any]] = {}
    for label in labels:
        lines = {k for k, kinds in flagged.items() if label == "any" or label in kinds}
        on_target = lines & target_lines
        per_type = {t: len({k for k in on_target if t in heavy[k]}) for t in TARGET_KINDS}
        out[label] = {
            "lines_flagged": len(lines),
            "on_target_heavy": len(on_target),
            "on_target_by_type": per_type,
            "on_other_heavy": len((lines & set(heavy)) - target_lines),
            "unconfirmed": len(lines - set(heavy)),
            "recall_target": round(len(on_target) / len(target_lines), 3) if target_lines else None,
        }
    return out


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--items", type=Path, required=True)
    ap.add_argument("--outputs", type=Path, required=True)
    ap.add_argument("--confirm", type=Path, action="append", default=[])
    ap.add_argument("--arm", required=True, help="confirm の asked[].arm (例: n20)")
    ap.add_argument("--window", type=int, default=ENTITY_ANCHOR_WINDOW_CHARS)
    ap.add_argument("--list", action="store_true", help="立てた行の (id, run, 欄, 位置, 種類)")
    args = ap.parse_args(argv)

    items = {str(r["id"]): r for r in read_jsonl(args.items)}
    outputs = read_jsonl(args.outputs)
    flagged, lines, anchored_rows = flag_lines(items, outputs, args.window)
    confirms = [r for p in args.confirm for r in read_jsonl(p)]
    heavy, unmatched = opus_heavy(confirms, args.arm, lines)
    report = {
        "outputs": len(outputs),
        "lines": sum(len(v) for v in lines.values()),
        "lines_with_anchor": anchored_rows,
        "proximity_measured": anchored_rows > 0,
        "opus_heavy_lines": len(heavy),
        "opus_heavy_target_lines": sum(1 for k in heavy.values() if k & set(TARGET_KINDS)),
        "opus_heavy_unmatched_by_type": dict(unmatched),
        "window": args.window,
        "by_kind": score(flagged, heavy),
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.list:
        for key in sorted(flagged):
            mark = sorted(heavy.get(key, set()))
            print(json.dumps([*key, sorted(flagged[key]), mark], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
