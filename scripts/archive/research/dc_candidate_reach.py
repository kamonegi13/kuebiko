"""discrepancy_check 再設計の試作 1 本目: 決定論の候補が正解の conflict に届くかを測る (LLM なし)。

既存の正解 (旧評価 67 件・較正 150 件・SFT 教師) の conflict 項目について:

1. 両側の逐語 (anchor) が持つ数値の型で項目を分ける (値が食い違う / 片側だけ / 同じ値 / 数値なし)
2. 「異なる媒体の 2 文で、互いに相手に無い数値を持つ」候補の対が、正解の項目に届く割合 (到達率)
3. 正解が空・absence だけのクラスタで、同じ規則が出す候補の数 (誤検出の元)

読み取りだけ。出力は標準出力の JSON (本文は出さない)。

    PYTHONPATH=. python scripts/dc_candidate_reach.py --data /path/to/data
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import statistics
import unicodedata
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.eventnews.date_gate import month_days
from src.eventnews.discrepancy_gate import normalize_outlet
from src.eventnews.fact_anchor import numeric_values

_ARTICLE_RE = re.compile(
    r"^\[(\d+)\] \*\*([^\n]*?)\*\* \(([^\n]*), (\d{4}-\d\d-\d\dT[^)\s]*)\)\n"
    r"  要旨: ([^\n]*)\n  抜粋: (.*?)"
    r"(?=\n\n\[\d+\] \*\*|\n+## 参考|\n+## 出力)",
    re.DOTALL | re.MULTILINE,
)
_SENT_SPLIT = re.compile(r"(?<=[。!?！？])|(?<=\.)\s+(?=[A-Z0-9\"“])|\n+")
_LATIN_NAME = re.compile(r"\b(?:[A-Z][A-Za-z0-9]{3,}|[A-Za-z]*\d[A-Za-z0-9-]{3,})\b")
_MIN_SENT_CHARS = 12


@dataclass(frozen=True)
class Sentence:
    article: int
    start: int
    end: int
    nums: frozenset[str]
    days: frozenset[tuple[int, int]]
    names: frozenset[str]


@dataclass(frozen=True)
class Article:
    index: int
    outlet: str
    text: str
    nums: frozenset[str]
    sentences: tuple[Sentence, ...]


@dataclass(frozen=True)
class Cluster:
    source: str
    item_id: str
    label: str
    articles: tuple[Article, ...]
    conflicts: tuple[dict[str, Any], ...]


def _norm(text: str) -> str:
    return unicodedata.normalize("NFKC", text or "")


def _values(text: str) -> frozenset[str]:
    return frozenset(numeric_values(text, checked_only=True))


def _sentences(index: int, text: str) -> tuple[Sentence, ...]:
    out: list[Sentence] = []
    pos = 0
    for piece in _SENT_SPLIT.split(text):
        if not piece:
            continue
        start = text.find(piece, pos)
        if start < 0:
            continue
        pos = start + len(piece)
        if len(piece.strip()) < _MIN_SENT_CHARS:
            continue
        nums = _values(piece)
        days = frozenset(month_days(piece))
        if not nums and not days:
            continue
        names = frozenset(m.group(0).lower() for m in _LATIN_NAME.finditer(piece))
        out.append(Sentence(index, start, pos, nums, days, names))
    return tuple(out)


def parse_articles(prompt: str) -> tuple[Article, ...]:
    arts: list[Article] = []
    for m in _ARTICLE_RE.finditer(prompt):
        idx = int(m.group(1))
        text = _norm(m.group(5) + "\n" + m.group(6))
        arts.append(
            Article(idx, normalize_outlet(m.group(3)), text, _values(text), _sentences(idx, text))
        )
    return tuple(arts)


def _as_list(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, list):
        return value
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            parsed = ast.literal_eval(value)
        if isinstance(parsed, dict):
            parsed = parsed.get("discrepancies", [])
        return list(parsed)
    return []


def _label(items: list[dict[str, Any]]) -> str:
    kinds = {d.get("kind") for d in items}
    if not items:
        return "empty"
    return "conflict" if "conflict" in kinds else "absence"


def _cluster(source: str, item_id: str, prompt: str, items: list[dict[str, Any]]) -> Cluster:
    conflicts = tuple(d for d in items if d.get("kind") == "conflict")
    return Cluster(source, item_id, _label(items), parse_articles(prompt), conflicts)


def load_clusters(data: Path) -> list[Cluster]:
    out: list[Cluster] = []
    strat = data / "eval" / "n21b_stratified_eval"
    for name in ("discrepancy_check.jsonl", "discrepancy_check_empty_extra.jsonl"):
        for line in (strat / name).open():
            r = json.loads(line)
            out.append(
                _cluster("old67", r["item_id"], r["user_prompt"], _as_list(r["discrepancies"]))
            )
    calib = data / "eval" / "n21b_adopt_c_1226"
    gt = {
        r["item_id"]: _as_list(r["discrepancies"])
        for r in map(json.loads, (calib / "dc_calib_150_gt_opus.jsonl").open())
    }
    for line in (calib / "dc_calib_150.jsonl").open():
        r = json.loads(line)
        out.append(_cluster("calib150", r["item_id"], r["user_prompt"], gt.get(r["item_id"], [])))
    seen: set[str] = set()
    for line in (data / "mlx" / "dataset_n21b_mix_v2" / "train.jsonl").open():
        r = json.loads(line)
        user = r["messages"][0]["content"]
        if not user.startswith("[task: discrepancy_check]") or user in seen:
            continue
        seen.add(user)
        out.append(
            _cluster("sft", f"sft-{len(seen)}", user, _as_list(r["messages"][-1]["content"]))
        )
    return out


def anchor_type(item: dict[str, Any]) -> str:
    a, b = _values(_norm(item.get("anchor_a", ""))), _values(_norm(item.get("anchor_b", "")))
    da = frozenset(month_days(item.get("anchor_a", "")))
    db = frozenset(month_days(item.get("anchor_b", "")))
    if (a - b and b - a) or (da - db and db - da):
        return "both_differ"
    if not (a or da) or not (b or db):
        return "no_value_one_side" if (a or da or b or db) else "no_value"
    if a == b and da == db:
        return "same_values"
    return "one_side_extra"


def candidate_pairs(
    cluster: Cluster, *, aligned: bool, absent_in_other: bool
) -> list[tuple[Sentence, Sentence]]:
    """異なる媒体の 2 文で、互いに相手の文に無い数値 (または月日) を持つ対。

    aligned: 2 文が数値か固有名 (ラテン文字) を 1 つ以上共有することを求める。
    absent_in_other: 食い違う値が相手の記事のどこにも無いことを求める (別の文で同じ値を
    書いているなら、対応する文が違うだけで食い違いではない)。
    """
    out: list[tuple[Sentence, Sentence]] = []
    arts = cluster.articles
    for i, a in enumerate(arts):
        for b in arts[i + 1 :]:
            if a.outlet == b.outlet:
                continue
            for s in a.sentences:
                for t in b.sentences:
                    ds, dt = s.nums - t.nums, t.nums - s.nums
                    day_diff = bool(s.days - t.days and t.days - s.days)
                    if not ((ds and dt) or day_diff):
                        continue
                    if absent_in_other and not day_diff and not (ds - b.nums and dt - a.nums):
                        continue
                    if aligned and not ((s.nums & t.nums) or (s.names & t.names)):
                        continue
                    out.append((s, t))
    return out


def _span(article: Article | None, anchor: str) -> tuple[int, int] | None:
    if article is None:
        return None
    needle = _norm(anchor).strip()
    if not needle:
        return None
    at = article.text.find(needle)
    if at < 0 and len(needle) > 24:
        at = article.text.find(needle[:24])
    return (at, at + len(needle)) if at >= 0 else None


def reached(cluster: Cluster, item: dict[str, Any], pairs: list[tuple[Sentence, Sentence]]) -> bool:
    by_idx = {a.index: a for a in cluster.articles}
    ia, ib = int(item.get("source_a") or 0), int(item.get("source_b") or 0)
    sa, sb = (
        _span(by_idx.get(ia), item.get("anchor_a", "")),
        _span(by_idx.get(ib), item.get("anchor_b", "")),
    )
    if sa is None or sb is None:
        return False

    def hit(sent: Sentence, idx: int, span: tuple[int, int]) -> bool:
        return sent.article == idx and sent.start < span[1] and span[0] < sent.end

    return any(
        (hit(s, ia, sa) and hit(t, ib, sb)) or (hit(t, ia, sa) and hit(s, ib, sb)) for s, t in pairs
    )


def _dist(values: list[int]) -> dict[str, float]:
    if not values:
        return {"n": 0}
    ordered = sorted(values)
    return {
        "n": len(values),
        "with_any": sum(1 for v in values if v > 0),
        "median": statistics.median(values),
        "mean": round(statistics.fmean(values), 1),
        "p90": ordered[int(0.9 * (len(ordered) - 1))],
        "max": ordered[-1],
    }


def measure(clusters: list[Cluster]) -> dict[str, Any]:
    report: dict[str, Any] = {}
    for source in ("old67", "calib150", "sft"):
        subset = [c for c in clusters if c.source == source]
        block: dict[str, Any] = {
            "clusters": dict(Counter(c.label for c in subset)),
            "parse_failed": sum(1 for c in subset if len(c.articles) < 2),
        }
        items = [(c, d) for c in subset for d in c.conflicts]
        types = Counter(anchor_type(d) for _, d in items)
        block["conflict_items"] = len(items)
        block["anchor_type"] = dict(types)
        for name, kw in (
            ("all_pairs", {"aligned": False, "absent_in_other": False}),
            ("aligned", {"aligned": True, "absent_in_other": False}),
            ("aligned_absent", {"aligned": True, "absent_in_other": True}),
        ):
            pairs = {c.item_id: candidate_pairs(c, **kw) for c in subset}
            hit = Counter()
            for c, d in items:
                if reached(c, d, pairs[c.item_id]):
                    hit[anchor_type(d)] += 1
            block[name] = {
                "reached_items": sum(hit.values()),
                "reached_by_type": dict(hit),
                "pairs_per_cluster": {
                    label: _dist([len(pairs[c.item_id]) for c in subset if c.label == label])
                    for label in ("empty", "absence", "conflict")
                },
            }
        report[source] = block
    return report


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, required=True)
    args = ap.parse_args()
    print(json.dumps(measure(load_clusters(args.data)), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
