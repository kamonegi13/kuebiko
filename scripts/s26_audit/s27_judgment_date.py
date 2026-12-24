# ruff: noqa: E501
"""s27 の教師の点検: judgment の event_date / event_date_basis (11-16)。

    .venv/bin/python -m scripts.s26_audit.s27_judgment_date
        → data/mlx/s27_teacher/judgment/{audit,corrections}.jsonl

動機: s26r2 (rb7) の judgment の誤り 18 のうち 14 が日付 (本文に日付が無い勧告・当局発表で null)。
rb5 (s26r) と rb7 (s26r2) の judgment 行は同一 (input_sha・出力とも) なので、教師の側にこの型の
汚れがあるかを全 390 行で確かめる。

規則の正文 (教師行・評価の user プロンプト内の「# 時間軸」、全行で同一の版):
  - event_date は本文に明示された主題の出来事の日付だけ (報道日で埋めない)。月までなら YYYY-MM。
  - 相対表現だけなら null + relative。本文に出来事の日付が無ければ null + null。
  - 例外 = 発表そのものが出来事の 3 種 (当局の発表 / 暴露サイトへの掲載 / ベンダーの勧告):
    本文に日付が無ければ報道日 + basis=disclosed。reported は使わない。
  (src/cti/judgment_classifier.py の _PROMPT_TEMPLATE_LEGACY は旧版で「報道日 + reported」。
   教師・s26r2 の評価のプロンプトは vnext で disclosed。直すときは教師が見たプロンプトに従う。)

行の判定は機械の分類 (日付が本文にあるか・報道日と一致か・種別) + 人の読み (下の READ_* 表)。
本文・教師の出力はログに出さない (行 id・鍵・型だけ)。
"""

from __future__ import annotations

import calendar
import json
import re
from collections import Counter
from typing import Any

from scripts.s26_audit.full_ajx_common import ROOT, read_jsonl, row_key, task_of, user_of
from scripts.s26_audit.full_ajx_det import check_output

DATASET = ROOT / "data" / "mlx" / "dataset_s26_rb7_sirword"
OUT = ROOT / "data" / "mlx" / "s27_teacher" / "judgment"

# 直す行: id → (新しい event_date, 新しい basis, 理由)。他の欄は触らない。
FIXES: dict[str, tuple[str | None, str | None, str]] = {
    "train:1265": (
        "2026-08-24",
        "disclosed",
        "企業の不正アクセスのお知らせで本文に公表日 2026年8月24日が明示されているのに null。同じ型 (適時開示の投稿) の train:1689・train:2344 は公表日 + disclosed で、教師内で不整合",
    ),
    "train:1910": (
        None,
        None,
        "ベンダーの調査レポートの紹介 (research) で本文に日付が無く、発表 3 種に当たらないのに報道日 + disclosed を置いている (報道日で埋めない、の違反)",
    ),
    "train:3482": (
        "2026-05",
        "occurred",
        "event_date 2026-05-15 は本文に無い (本文は May 14 と May 16 の 2 つの立ち上げ)。月までに直す",
    ),
}

# 規則の境界 (直さない)。
BOUNDARY: dict[str, str] = {
    "train:328": "JPCERT/CC 週報 (recap) で本文に発行日があるのに null。同じ週報で disclosed の行 (train:1791・4819・3086) と不揃い。recap の日付は規則に明記なし",
    "train:2489": "JPCERT/CC 週報 (recap) で本文に発行日があるのに null。train:328 と同じ",
    "train:3811": "JPCERT/CC 週報 (recap) で本文に発行日があるのに null。train:328 と同じ",
    "train:4733": "JPCERT/CC 週報 (recap) の要約で null。train:328 と同じ",
    "train:3086": "JPCERT/CC 週報 (recap) を報道日 + disclosed。週報を当局の発表と読めば規則どおり、recap と読めば null",
    "train:1791": "JPCERT/CC 週報の公開告知を報道日 + disclosed。train:3086 と同じ",
    "train:4819": "JPCERT/CC 週報の公開告知を報道日 + disclosed。train:3086 と同じ",
    "train:2541": "日次ランサムウェア集計 (recap、暴露サイトの集計) を報道日 + disclosed。recap の日付は規則に明記なし",
    "train:3409": "日次ランサムウェア集計 (recap) を報道日 + disclosed。train:2541 と同じ",
    "train:4339": "日次ランサムウェア集計 (recap) を報道日 + disclosed。train:2541 と同じ",
    "train:1420": "日次ランサムウェア集計 (recap) を relative + null。train:2541 と不揃い",
    "train:4828": "ベンダーの既知の問題の告知だが本文は「last week」と相対表現。例外 (報道日) と相対表現 (relative) の規則が競合",
    "train:1423": "セキュリティ企業の脆弱性調査の公開で本文に日付なし。ベンダーの勧告 (例外) か研究 (null) か",
    "train:3320": "情報機関 (NIS) とベンダーの共同調査の公開の紹介。当局の発表 (例外) か研究 (null) か",
    "train:3921": "議会委員会の報告書の警告。当局の発表 (例外) か研究 (null) か",
    "train:2589": "セキュリティ企業 (製品ベンダーではない) の悪用の注意喚起。主題は悪用で日付は本文に無い",
    "train:1728": "製品ベンダーが仕様と認めた件の報道 (recap と付いている)。ベンダーの勧告 (例外) か",
    "train:2500": "調査会社の報告 + 当局の訴追の言及を報道日 + disclosed。当局の発表と読めば規則どおり",
    "train:4601": "警察の統計の公表を報道日 + disclosed。当局の発表 (摘発・注意喚起) と読めるか",
    "valid:153": "「去年12月」を報道日から 2025-12 に換算。相対表現として relative + null とも読める",
    "train:639": "「今年7月」を報道日から 2026-07 に換算。相対表現として relative とも読める",
    "valid:154": "組織自身の被害公表で本文に日付なし。発表 3 種に当たらないので null は規則どおりだが、train:1689 型 (公表日 + disclosed) と隣接",
    "train:3270": "日付は規則どおり (本文に 2026年7月4日)。ただし入力の本文が文字化け (Shift_JIS を別の符号で読んだ形) — 日付とは別の入力の汚れ",
}

PUBLICATION_HINT = re.compile(
    r"(CISA|FBI|NCSC|JPCERT|KISA|KrCERT|CERT|JVN|警察|警視庁|IPA|当局|agenc|police|arrest|逮捕|FTC|勧告|注意喚起|advisory|Advisory|security update|セキュリティアップデート|脆弱性|vulnerab|Ransomware Alert|victim|leak|暴露|Bulletin|アドバイザリ)"
)


def _inbody(date: str, body: str) -> bool:
    y, m, *rest = date.split("-")
    mi = int(m)
    pats = [date]
    if rest:
        d = int(rest[0])
        mn, ma = calendar.month_name[mi], calendar.month_abbr[mi]
        pats += [
            f"{y}年{mi}月{d}日",
            f"{mi}月{d}日",
            f"{y}/{mi:02d}/{d:02d}",
            f"{y}/{mi}/{d}",
            f"{y}.{mi:02d}.{d:02d}",
            f"{mn} {d}",
            f"{ma} {d}",
            f"{d} {mn}",
            f"{d} {ma}",
            f"{ma}. {d}",
            f"{mi}/{d}",
            f"{d:02d}/{mi:02d}",
            f"{y}{mi:02d}{d:02d}",
        ]
    else:
        pats += [f"{y}年{mi}月", calendar.month_name[mi]]
    return any(p in body for p in pats)


def _article(user: str) -> tuple[str, str]:
    a = user[user.find("# 記事") :]
    rep = re.search(r"報道日: (\d{4}-\d{2}-\d{2})", a)
    return (rep.group(1) if rep else ""), a[a.find("本文:") + 3 :]


def classify(rid: str, user: str, out: dict[str, Any]) -> tuple[str, str]:
    """(判定, 理由 1 文)。判定 = ok / fixed / boundary。"""
    if rid in FIXES:
        return "fixed", FIXES[rid][2]
    if rid in BOUNDARY:
        return "boundary", BOUNDARY[rid]
    rep, body = _article(user)
    ed, basis, typ = out.get("event_date"), out.get("event_date_basis"), out.get("article_type")
    if ed is None and basis == "relative":
        return "ok", "本文は相対表現だけで日付が定まらない → null + relative (規則どおり)"
    if ed is None:
        if typ in ("recap", "opinion", "research", "tutorial", "press"):
            return (
                "ok",
                f"{typ}: 発表 3 種の具体的な出来事ではなく本文に出来事の日付なし → null (規則どおり)",
            )
        return (
            "ok",
            f"{typ}: 発表 3 種 (当局・暴露サイト・ベンダー勧告) に当たらない出来事で本文に日付なし → null (読んで確認)",
        )
    if _inbody(str(ed), body):
        return "ok", f"本文に明示された日付 ({basis}) (規則どおり)"
    if str(ed) == rep:
        return (
            "ok",
            "発表そのものが出来事 (当局・暴露サイト・ベンダー勧告) で本文に日付なし → 報道日 + disclosed (規則どおり、読んで確認)",
        )
    return "ok", "本文の表記 (タイトル・他言語の月名) に日付あり (読んで確認)"


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    audit, corrections = [], []
    dist: Counter[str] = Counter()
    verdicts: Counter[str] = Counter()
    for split in ("train", "valid"):
        for i, row in enumerate(read_jsonl(DATASET / f"{split}.jsonl")):
            if task_of(row) != "judgment":
                continue
            rid, user = f"{split}:{i}", user_of(row)
            raw = row["messages"][-1]["content"]
            out = json.loads(raw)
            dist[
                f"{'null' if out['event_date'] is None else 'date'}/{out['event_date_basis']}"
            ] += 1
            verdict, reason = classify(rid, user, out)
            verdicts[verdict] += 1
            audit.append(
                {
                    "id": rid,
                    "input_sha": row_key(row),
                    "verdict": verdict,
                    "reason": reason,
                    "event_date": out["event_date"],
                    "event_date_basis": out["event_date_basis"],
                    "article_type": out["article_type"],
                }
            )
            if verdict != "fixed":
                continue
            new_ed, new_basis, _ = FIXES[rid]
            new_out = {**out, "event_date": new_ed, "event_date_basis": new_basis}
            new_raw = json.dumps(new_out, ensure_ascii=False)
            # 元の直列化 (ensure_ascii=False・区切り) と同じ形か: 欄を戻すと元の文字列に一致すること
            assert (
                json.dumps(
                    {
                        **new_out,
                        "event_date": out["event_date"],
                        "event_date_basis": out["event_date_basis"],
                    },
                    ensure_ascii=False,
                )
                == raw
            ), rid
            assert list(new_out) == list(out), rid
            findings = [
                f["code"]
                for f in check_output("judgment", user, new_raw)
                if f["code"].startswith(("schema", "json"))
            ]
            assert not findings, (rid, findings)
            corrections.append(
                {
                    "id": rid,
                    "input_sha": row_key(row),
                    "field_diff": {
                        "event_date": [out["event_date"], new_ed],
                        "event_date_basis": [out["event_date_basis"], new_basis],
                    },
                    "assistant_new": new_raw,
                    "reason": reason,
                }
            )
    missing = (set(FIXES) | set(BOUNDARY)) - {a["id"] for a in audit}
    assert not missing, missing
    (OUT / "audit.jsonl").write_text(
        "".join(json.dumps(a, ensure_ascii=False) + "\n" for a in audit), "utf-8"
    )
    (OUT / "corrections.jsonl").write_text(
        "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in corrections), "utf-8"
    )
    print(
        json.dumps(
            {"rows": len(audit), "dist": dict(dist), "verdicts": dict(verdicts)}, ensure_ascii=False
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
