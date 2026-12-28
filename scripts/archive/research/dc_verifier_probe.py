"""discrepancy_check 再設計の試作 2 本目: 対の検証役 (Jev 型の問い + 軽い分類器) が効くかを測る。

「2 つの別媒体の文の対」を入力に、S 枠へ 1 トークンの問いを 4 つ当てて logprob を読む。

- 正例: 裁定済みの正解の conflict 項目 (旧評価 67・較正 150・SFT 教師)
- 負例 (LLM): n20rd が、正解に conflict の無いクラスタで出した conflict
- 負例 (候補): 正解に conflict の無いクラスタで、決定論の規則が出した「値の食い違う文の対」

文体の近道を避けるため、どの項目も**原文の文そのもの**だけを見せる (提案の説明文は見せない)。
点数のファイルは項目 ID と確率だけ。items.jsonl は判定に使う 2 文を持つ (git 管理外に置く)。
途中再開可。毎時 :00-:20 は待つ。

    PYTHONPATH=. python scripts/dc_verifier_probe.py build --data DATA --out OUT
    PYTHONPATH=. python scripts/dc_verifier_probe.py probe --out OUT --model kuebiko-sft:s27det28c
    PYTHONPATH=. python scripts/dc_verifier_probe.py report --out OUT
"""

from __future__ import annotations

import argparse
import json
import math
import random
import re
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
import jinja2
import numpy as np

from scripts.archive.research.dc_candidate_reach import (
    Article,
    Cluster,
    _as_list,
    _span,
    anchor_type,
    candidate_pairs,
    load_clusters,
    parse_articles,
)
from src.tools.decision_probe import _extract_choice_probabilities, _json_biased_prompt

OLLAMA_URL = "http://127.0.0.1:11434/api/generate"
CHOICES = ("はい", "いいえ")
SEED = 1226
NEG_CAND_PER_CLUSTER = 2
SENT_CAP = 240
BUSY_MINUTES = range(0, 20)
ENSEMBLE_KEYS = ("fs", "fs_swap", "branch", "conflict")
ENSEMBLE_MODEL = "n21b_sft"
RETRIES = 5
RETRY_WAIT_SECONDS = 30
BRANCH_PREFIX = '{"discrepancies":'
BRANCH_EMPTY = " []"
BRANCH_NONEMPTY = ' [{"'
QUESTIONS: dict[str, str] = {
    "same": (
        "A と B は、同じ対象の同じ事柄 (同じ数・同じ日付・同じ主体・同じ出来事) に"
        "ついて述べていますか。"
    ),
    "compat": "A と B の記述は、両方とも正しいということがあり得ますか。",
    "detail": "A と B の違いは、片方がより詳しい・より新しい・言い方が違うというだけですか。",
    "conflict": "A と B は、同じ事柄について互いに矛盾する内容を報じていますか。",
}
#: 例示つきの問い (例はすべて作り物。評価・学習の事象から取らない)
FEW_SHOT = (
    "次の例にならって判定します。\n"
    "例1 A「攻撃は 11 月 18 日に始まった」 B「攻撃は 11 月中旬に始まった」 → いいえ (粗さの違い)\n"
    "例2 A「約 1,000 台が影響を受けた」 B「1,024 台が感染した」 → いいえ (概数)\n"
    "例3 A「被害は 3 万件」 B「その後の調査で被害は 5 万件に増えた」 → いいえ (続報)\n"
    "例4 A「流出は 200 万人分」 B「攻撃者は金銭目的の集団とみられる」 → いいえ (別の事柄)\n"
    "例5 A「同社は顧客情報の流出を確認した」 "
    "B「同社は顧客情報の流出は確認されていないと述べた」 → はい\n"
    "例6 A「影響を受けるのは 6.17 以前の版」 B「6.17 は影響を受けない」 → はい\n"
    "例7 A「現地時間の土曜に停止した」 B「米東部時間の金曜深夜に停止した」 → いいえ (時差)\n\n"
)
FS_QUESTION = "A と B は、同じ事柄について、両方が正しいことはあり得ない内容を報じていますか。"
_BOUNDARY = re.compile(r"[。!?！？\n]|\.\s")
_HEADER_RE = re.compile(
    r"^\[(\d+)\] \*\*([^\n]*?)\*\* \(([^\n]*), (\d{4}-\d\d-\d\dT[^)\s]*)\)$", re.M
)


def _sentence_at(text: str, span: tuple[int, int]) -> str:
    """span を含む文 (前後の文末まで広げる)。長すぎれば span を中心に切る。"""
    left = 0
    for m in _BOUNDARY.finditer(text, 0, span[0]):
        left = m.end()
    m = _BOUNDARY.search(text, span[1])
    right = m.end() if m else len(text)
    sent = text[left:right].strip()
    if len(sent) <= SENT_CAP:
        return sent
    mid = (span[0] + span[1]) // 2
    start = max(left, mid - SENT_CAP // 2)
    return text[start : start + SENT_CAP].strip()


def _headers(prompt: str) -> dict[int, tuple[str, str]]:
    return {int(m.group(1)): (m.group(3), m.group(4)[:10]) for m in _HEADER_RE.finditer(prompt)}


def _item(
    kind: str,
    cluster: Cluster,
    heads: dict[int, tuple[str, str]],
    ia: int,
    span_a: tuple[int, int],
    ib: int,
    span_b: tuple[int, int],
    extra: dict[str, Any],
) -> dict[str, Any] | None:
    arts = {a.index: a for a in cluster.articles}
    if ia not in arts or ib not in arts or arts[ia].outlet == arts[ib].outlet:
        return None
    return {
        "kind": kind,
        "source": cluster.source,
        "cluster": cluster.item_id,
        "label": cluster.label,
        "a": {
            "idx": ia,
            "outlet": heads.get(ia, ("", ""))[0],
            "date": heads.get(ia, ("", ""))[1],
            "sent": _sentence_at(arts[ia].text, span_a),
        },
        "b": {
            "idx": ib,
            "outlet": heads.get(ib, ("", ""))[0],
            "date": heads.get(ib, ("", ""))[1],
            "sent": _sentence_at(arts[ib].text, span_b),
        },
        **extra,
    }


def _from_items(
    kind: str, cluster: Cluster, prompt: str, items: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    arts: dict[int, Article] = {a.index: a for a in cluster.articles}
    heads = _headers(prompt)
    out = []
    for d in items:
        ia, ib = int(d.get("source_a") or 0), int(d.get("source_b") or 0)
        sa, sb = (
            _span(arts.get(ia), d.get("anchor_a", "")),
            _span(arts.get(ib), d.get("anchor_b", "")),
        )
        if sa is None or sb is None:
            continue
        row = _item(kind, cluster, heads, ia, sa, ib, sb, {"typed": anchor_type(d)})
        if row:
            out.append(row)
    return out


def build(data: Path, out: Path) -> None:
    rng = random.Random(SEED)
    prompts = _prompts_by_cluster(data)
    rows: list[dict[str, Any]] = []
    for c in load_clusters(data):
        prompt = prompts[(c.source, c.item_id)]
        rows += _from_items("pos", c, prompt, list(c.conflicts))
        if c.label == "conflict":
            continue
        pairs = candidate_pairs(c, aligned=True, absent_in_other=True)
        heads = _headers(prompt)
        for s, t in rng.sample(pairs, min(NEG_CAND_PER_CLUSTER, len(pairs))):
            row = _item(
                "neg_cand",
                c,
                heads,
                s.article,
                (s.start, s.end),
                t.article,
                (t.start, t.end),
                {"typed": "both_differ"},
            )
            if row:
                rows.append(row)
    rows += _n20rd_negatives(data)
    rows += _n20rd_in_conflict_clusters(data)
    for i, r in enumerate(rows):
        r["id"] = i
    out.mkdir(parents=True, exist_ok=True)
    with (out / "items.jsonl").open("w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    counts = Counter(f"{r['source']}/{r['kind']}" for r in rows)
    print(json.dumps({"items": dict(counts)}, ensure_ascii=False))


def _prompts_by_cluster(data: Path) -> dict[tuple[str, str], str]:
    out: dict[tuple[str, str], str] = {}
    strat = data / "eval" / "n21b_stratified_eval"
    for name in ("discrepancy_check.jsonl", "discrepancy_check_empty_extra.jsonl"):
        for line in (strat / name).open():
            r = json.loads(line)
            out[("old67", r["item_id"])] = r["user_prompt"]
    for line in (data / "eval" / "n21b_adopt_c_1226" / "dc_calib_150.jsonl").open():
        r = json.loads(line)
        out[("calib150", r["item_id"])] = r["user_prompt"]
    seen: set[str] = set()
    for line in (data / "mlx" / "dataset_n21b_mix_v2" / "train.jsonl").open():
        user = json.loads(line)["messages"][0]["content"]
        if user.startswith("[task: discrepancy_check]") and user not in seen:
            seen.add(user)
            out[("sft", f"sft-{len(seen)}")] = user
    return out


def _n20rd_negatives(data: Path) -> list[dict[str, Any]]:
    """n20rd が、正解に conflict の無いクラスタ (空・absence のみ) で出した conflict。"""
    rows: list[dict[str, Any]] = []
    path = data / "eval" / "n20rd_baseline_1226" / "ab_outputs.jsonl"
    for line in path.open():
        r = json.loads(line)
        if r.get("task") != "discrepancy_check" or r.get("label") not in ("empty", "absence"):
            continue
        try:
            items = [d for d in _as_list(r["output_text"]) if d.get("kind") == "conflict"]
        except (ValueError, SyntaxError):
            continue
        cluster = Cluster(
            "old67", r["item_key"].split(":", 1)[-1], r["label"], parse_articles(r["prompt"]), ()
        )
        rows += _from_items("neg_llm", cluster, r["prompt"], items)
    return rows


def _n20rd_in_conflict_clusters(data: Path) -> list[dict[str, Any]]:
    """n20rd が、正解に conflict の在るクラスタで出した conflict。

    両側の文が正解の項目と重なれば ``llm_pos`` (正しい提案)、重ならなければ ``llm_unk``
    (正解に無い提案。誤りとは限らないので、評価では別枠で数える)。
    """
    gold = {c.item_id: c for c in load_clusters(data) if c.source == "old67"}
    rows: list[dict[str, Any]] = []
    path = data / "eval" / "n20rd_baseline_1226" / "ab_outputs.jsonl"
    for line in path.open():
        r = json.loads(line)
        if r.get("task") != "discrepancy_check" or r.get("label") != "conflict":
            continue
        try:
            items = [d for d in _as_list(r["output_text"]) if d.get("kind") == "conflict"]
        except (ValueError, SyntaxError):
            continue
        ref = gold.get(r["item_key"].split(":", 1)[-1])
        if ref is None:
            continue
        cluster = Cluster("old67", ref.item_id, "conflict", parse_articles(r["prompt"]), ())
        wanted = {
            frozenset({(g["a"]["idx"], g["a"]["sent"]), (g["b"]["idx"], g["b"]["sent"])})
            for g in _from_items("pos", ref, r["prompt"], list(ref.conflicts))
        }
        for row in _from_items("llm_unk", cluster, r["prompt"], items):
            key = frozenset(
                {(row["a"]["idx"], row["a"]["sent"]), (row["b"]["idx"], row["b"]["sent"])}
            )
            rows.append({**row, "kind": "llm_pos" if key in wanted else "llm_unk"})
    return rows


def _context(item: dict[str, Any]) -> str:
    a, b = item["a"], item["b"]
    return (
        "同じ事象を報じる 2 つの別媒体の記事から、それぞれ 1 か所を抜き出しました。\n"
        f"A ({a['outlet']}, {a['date']}): 「{a['sent']}」\n"
        f"B ({b['outlet']}, {b['date']}): 「{b['sent']}」\n\n"
    )


def _post(client: httpx.Client, payload: dict[str, Any]) -> dict[str, Any]:
    """Ollama への 1 回の呼び出し。モデルの入れ替えと重なった一時的な失敗は待って繰り返す。"""
    for attempt in range(RETRIES):
        try:
            resp = client.post(OLLAMA_URL, json=payload)
            resp.raise_for_status()
            return dict(resp.json())
        except (httpx.HTTPStatusError, httpx.TransportError):
            if attempt == RETRIES - 1:
                raise
            time.sleep(RETRY_WAIT_SECONDS)
    raise RuntimeError("unreachable")


def _wait_if_busy() -> None:
    while datetime.now().minute in BUSY_MINUTES:
        time.sleep(30)


def _ask(client: httpx.Client, model: str, question: str) -> float | None:
    data = _post(
        client,
        {
            "model": model,
            "prompt": _json_biased_prompt(question, CHOICES, "", gemma4=True),
            "raw": True,
            "stream": False,
            "logprobs": True,
            "top_logprobs": 20,
            "options": {"num_predict": 1, "temperature": 0},
        },
    )
    entries = data.get("logprobs") or []
    if not entries:
        return None
    cands = [(t["token"], float(t["logprob"])) for t in entries[0].get("top_logprobs", [])]
    probs = _extract_choice_probabilities(cands, CHOICES)
    return None if probs is None else probs["はい"]


def _branch_prompt(item: dict[str, Any], prompts_dir: Path) -> str:
    """学習済みの discrepancy_check の形に、2 文だけを記事として入れた raw プロンプト。"""
    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(str(prompts_dir)),
        autoescape=False,
        keep_trailing_newline=True,
    )
    articles = [
        {
            "index": i,
            "title": "",
            "outlet": x["outlet"],
            "anchor": f"{x['date']}T00:00:00+00:00",
            "summary": "",
            "body": x["sent"],
        }
        for i, x in enumerate((item["a"], item["b"]), start=1)
    ]
    body = env.get_template("eventnews/discrepancy_check.j2").render(
        articles=articles, diff_lines=[]
    )
    return (
        f"<bos><|turn>user\n[task: discrepancy_check]\n{body}<turn|>\n<|turn>model\n{BRANCH_PREFIX}"
    )


def _ask_branch(client: httpx.Client, model: str, prompt: str) -> float | None:
    data = _post(
        client,
        {
            "model": model,
            "prompt": prompt,
            "raw": True,
            "stream": False,
            "logprobs": True,
            "top_logprobs": 20,
            "options": {"num_predict": 1, "temperature": 0},
        },
    )
    entries = data.get("logprobs") or []
    if not entries:
        return None
    cands = {t["token"]: float(t["logprob"]) for t in entries[0].get("top_logprobs", [])}
    if BRANCH_EMPTY not in cands and BRANCH_NONEMPTY not in cands:
        return None
    floor = min(cands.values())
    return cands.get(BRANCH_NONEMPTY, floor) - cands.get(BRANCH_EMPTY, floor)


def probe_branch(out: Path, model: str, limit: int, prompts_dir: Path) -> None:
    items = [json.loads(line) for line in (out / "items.jsonl").open()]
    path = out / f"branch_{model.split(':')[-1]}.jsonl"
    done = {json.loads(line)["id"] for line in path.open()} if path.exists() else set()
    todo = [it for it in items if it["id"] not in done][: limit or None]
    with httpx.Client(timeout=120) as client, path.open("a") as f:
        for n, it in enumerate(todo, 1):
            _wait_if_busy()
            score = _ask_branch(client, model, _branch_prompt(it, prompts_dir))
            f.write(json.dumps({"id": it["id"], "branch": score}) + "\n")
            f.flush()
            if n % 100 == 0:
                print(json.dumps({"done": n, "total": len(todo)}), flush=True)


def _swapped(item: dict[str, Any]) -> dict[str, Any]:
    return {**item, "a": item["b"], "b": item["a"]}


def _score_plain(client: httpx.Client, model: str, item: dict[str, Any]) -> dict[str, float | None]:
    ctx = _context(item)
    return {name: _ask(client, model, ctx + q) for name, q in QUESTIONS.items()}


def _score_few_shot(
    client: httpx.Client, model: str, item: dict[str, Any]
) -> dict[str, float | None]:
    return {
        "fs": _ask(client, model, FEW_SHOT + _context(item) + FS_QUESTION),
        "fs_swap": _ask(client, model, FEW_SHOT + _context(_swapped(item)) + FS_QUESTION),
    }


def probe(out: Path, model: str, limit: int, *, few_shot: bool = False) -> None:
    items = [json.loads(line) for line in (out / "items.jsonl").open()]
    stem = "probefs" if few_shot else "probe"
    path = out / f"{stem}_{model.split(':')[-1]}.jsonl"
    done = {json.loads(line)["id"] for line in path.open()} if path.exists() else set()
    todo = [it for it in items if it["id"] not in done][: limit or None]
    score = _score_few_shot if few_shot else _score_plain
    with httpx.Client(timeout=120) as client, path.open("a") as f:
        for n, it in enumerate(todo, 1):
            _wait_if_busy()
            f.write(json.dumps({"id": it["id"], **score(client, model, it)}) + "\n")
            f.flush()
            if n % 100 == 0:
                print(json.dumps({"done": n, "total": len(todo)}), flush=True)


def _auc(pos: list[float], neg: list[float]) -> float:
    if not pos or not neg:
        return float("nan")
    wins = sum((p > n) + 0.5 * (p == n) for p in pos for n in neg)
    return round(wins / (len(pos) * len(neg)), 4)


def _logit(p: float) -> float:
    p = min(max(p, 1e-6), 1 - 1e-6)
    return math.log(p / (1 - p))


def _fit_lr(x: np.ndarray, y: np.ndarray, *, l2: float = 1.0, steps: int = 3000) -> np.ndarray:
    w = np.zeros(x.shape[1])
    for _ in range(steps):
        p = 1 / (1 + np.exp(-x @ w))
        grad = x.T @ (p - y) / len(y) + l2 * np.r_[0.0, w[1:]] / len(y)
        w -= 0.3 * grad
    return w


def report(out: Path, model: str) -> None:
    items = {json.loads(line)["id"]: json.loads(line) for line in (out / "items.jsonl").open()}
    merged: dict[int, dict[str, float]] = {}
    names: list[str] = []
    for path in sorted(out.glob("probe*_*.jsonl")) + sorted(out.glob("branch_*.jsonl")):
        tag = path.stem.split("_", 1)[1]
        for line in path.open():
            s = json.loads(line)
            for key, value in s.items():
                if key == "id" or value is None:
                    continue
                name = f"{key}@{tag}"
                merged.setdefault(s["id"], {})[name] = _logit(value) if key != "branch" else value
                if name not in names:
                    names.append(name)
    rows = [{**items[i], **v} for i, v in merged.items() if all(n in v for n in names)]
    scores = merged

    def feats(r: dict[str, Any]) -> list[float]:
        return [1.0, *(r[q] for q in names)]

    train = [r for r in rows if r["source"] == "sft"]
    test = [r for r in rows if r["source"] != "sft"]
    result: dict[str, Any] = {
        "model": model,
        "scored": len(rows),
        "skipped": len(scores) - len(rows),
        "counts": {
            f"{s}/{k}": n for (s, k), n in Counter((r["source"], r["kind"]) for r in rows).items()
        },
    }
    if train and test:
        w = _fit_lr(
            np.array([feats(r) for r in train]),
            np.array([r["kind"] == "pos" for r in train], float),
        )
        result["lr_weights"] = dict(
            zip(["bias", *names], [round(float(v), 3) for v in w], strict=True)
        )
        for r in rows:
            r["lr"] = float(np.array(feats(r)) @ w)
    for split_name, split in (
        ("train_sft", train),
        ("test_old67", [r for r in test if r["source"] == "old67"]),
        ("test_calib150", [r for r in test if r["source"] == "calib150"]),
        ("test_all", test),
    ):
        pos = [r for r in split if r["kind"] == "pos"]
        block: dict[str, Any] = {"pos": len(pos)}
        for neg_kind in ("neg_cand", "neg_llm"):
            neg = [r for r in split if r["kind"] == neg_kind]
            if not neg:
                continue
            block[neg_kind] = {"n": len(neg)}
            for key in (*names, "lr"):
                if pos and key in pos[0]:
                    sign = -1 if key.split("@")[0] in ("compat", "detail") else 1
                    block[neg_kind][key] = _auc(
                        [sign * r[key] for r in pos], [sign * r[key] for r in neg]
                    )
            if pos and "lr" in pos[0]:
                block[neg_kind]["pass_rate_at_recall"] = _operating_points(pos, neg)
        typed = [r for r in pos if r.get("typed") == "both_differ"]
        block["pos_typed"] = len(typed)
        result[split_name] = block
    result["mean_ensemble"] = _mean_ensemble(rows, names)
    (out / "report.json").write_text(json.dumps(result, ensure_ascii=False, indent=1))
    print(json.dumps(result, ensure_ascii=False, indent=1))


def _mean_ensemble(rows: list[dict[str, Any]], names: list[str]) -> dict[str, Any]:
    """重みを学習しない平均 (n21b_sft の矛盾系の問い 4 つ)。学習側で標準化だけする。

    少数の例で重みを学習した回帰は候補の負例に寄りすぎたので、こちらを主に読む。
    """
    used = [n for n in names if n.split("@")[0] in ENSEMBLE_KEYS and n.endswith(ENSEMBLE_MODEL)]
    train = [r for r in rows if r["source"] == "sft"]
    if not used or not train:
        return {}
    mu = {n: float(np.mean([r[n] for r in train])) for n in used}
    sd = {n: float(np.std([r[n] for r in train])) or 1.0 for n in used}

    def score(r: dict[str, Any]) -> float:
        return float(np.mean([(r[n] - mu[n]) / sd[n] for n in used]))

    test = [r for r in rows if r["source"] != "sft"]
    pos = sorted((score(r) for r in test if r["kind"] == "pos"), reverse=True)
    if not pos:
        return {}
    thr = pos[max(0, math.ceil(0.3 * len(pos)) - 1)]
    out: dict[str, Any] = {"features": used, "pos": len(pos)}
    for kind in ("neg_cand", "neg_llm", "llm_pos", "llm_unk"):
        vals = [score(r) for r in test if r["kind"] == kind]
        if vals:
            out[kind] = {
                "n": len(vals),
                "auc": _auc(pos, vals),
                "passed_at_recall_0.3": sum(1 for v in vals if v >= thr),
            }
    return out


def _operating_points(pos: list[dict[str, Any]], neg: list[dict[str, Any]]) -> dict[str, Any]:
    """正例の再現率を決めたときに、負例が通る割合。"""
    ordered = sorted((r["lr"] for r in pos), reverse=True)
    out: dict[str, Any] = {}
    for recall in (0.3, 0.5, 0.7):
        thr = ordered[max(0, math.ceil(recall * len(ordered)) - 1)]
        passed = sum(1 for r in neg if r["lr"] >= thr)
        out[f"recall_{recall}"] = {"neg_passed": passed, "neg_n": len(neg)}
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=("build", "probe", "probefs", "branch", "report"))
    ap.add_argument("--data", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--model", default="kuebiko-sft:s27det28c")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--prompts", type=Path, default=Path("prompts"))
    args = ap.parse_args()
    if args.cmd == "build":
        build(args.data, args.out)
    elif args.cmd == "probe":
        probe(args.out, args.model, args.limit)
    elif args.cmd == "probefs":
        probe(args.out, args.model, args.limit, few_shot=True)
    elif args.cmd == "branch":
        probe_branch(args.out, args.model, args.limit, args.prompts)
    else:
        report(args.out, args.model)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
