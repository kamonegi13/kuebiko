"""本番 rubric / prompt と教師データの一致検査 (LM-10 / IS-07 / IS-09) の単体テスト。"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any


def _load_parity() -> Any:
    script = Path(__file__).resolve().parents[2] / "scripts" / "check_prompt_parity.py"
    spec = importlib.util.spec_from_file_location("check_prompt_parity", script)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["check_prompt_parity"] = mod
    spec.loader.exec_module(mod)
    return mod


parity = _load_parity()


def _write_train(path: Path, rows: list[dict[str, object]]) -> None:
    path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
        encoding="utf-8",
    )


def test_prompt_parity_gate_fails_on_missing_line(tmp_path: Path) -> None:
    """rubric の静的テキスト行が教師の user 文に欠けていれば終了コード 1 を返す。"""
    train_file = tmp_path / "train.jsonl"
    rubric_file = tmp_path / "judgment.json"
    _write_train(
        train_file,
        [
            {
                "messages": [
                    {
                        "role": "user",
                        "content": (
                            "[task: judgment]\n"
                            "この記事の種別と主体を本文の記載のみから判定すること。\n"
                            "本文: example"
                        ),
                    },
                    {"role": "assistant", "content": "{}"},
                ]
            }
        ],
    )
    rubric_file.write_text(
        json.dumps(
            {
                "intro": "この記事の種別と主体を本文の記載のみから判定すること。",
                "sections": [
                    {
                        "body": "教師には存在しない本番専用の長い指示行をここに入れる。",
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    rc = parity.main(
        [
            "--train",
            str(train_file),
            "--rubric-json",
            f"judgment_rubric={rubric_file}",
            "--only",
            "judgment_rubric",
        ]
    )
    assert rc == 1


def test_prompt_parity_gate_passes_when_all_static_lines_present(tmp_path: Path) -> None:
    """全静的ラインが min_ratio 以上で一致すれば終了コード 0 を返す。"""
    train_file = tmp_path / "train.jsonl"
    rubric_file = tmp_path / "summary.json"
    static_line = "この記事の重要な事実を日本語で簡潔に要約して出力すること。"
    _write_train(
        train_file,
        [
            {
                "messages": [
                    {
                        "role": "user",
                        "content": f"[task: summary]\n{static_line}\n本文: {{body}}",
                    },
                    {"role": "assistant", "content": "{}"},
                ]
            }
        ],
    )
    rubric_file.write_text(
        json.dumps({"intro": f"{static_line}\n{{variable_placeholder}}"}, ensure_ascii=False),
        encoding="utf-8",
    )

    rc = parity.main(
        [
            "--train",
            str(train_file),
            "--rubric-json",
            f"summarizer_rubric={rubric_file}",
            "--only",
            "summarizer_rubric",
        ]
    )
    assert rc == 0


def test_prefix_placement_and_system_check() -> None:
    """印が system 側にずれている場合や期待 system 文が欠けている場合を検出する。"""
    msgs = [
        ("[task: summary]", "この記事の重要な事実を日本語で簡潔に要約して出力すること。"),
    ]
    rep = parity.check_task_parity(
        key="summarizer_rubric",
        task_prefix="[task: summary]",
        static_lines=["この記事の重要な事実を日本語で簡潔に要約して出力すること。"],
        messages=msgs,
        expect_system=False,
        expected_prefix_role="user",
    )
    assert not rep.ok
    assert any("system instead of user" in w for w in rep.system_warnings)
    assert any("unexpected system prompt" in w for w in rep.system_warnings)


def test_is13_all_eight_steps_registered() -> None:
    """IS-13 の 8 step がすべて検査レジストリに登録されている。"""
    expected = {
        "judgment",
        "ioc_verify",
        "ach",
        "deep_dive_select",
        "event_news",
        "synthesis",
        "translate",
        "spotlight",
    }
    assert set(parity.IS13_STEP_SPECS) == expected


def test_is13_step_fixtures_pass_and_detect_drift(tmp_path: Path) -> None:
    """IS-13 の 8 step ごとの fixture で、一致時は成功し欠落/旧文言混入で失敗する。"""
    good_rows: list[dict[str, object]] = [
        {
            "messages": [
                {
                    "role": "user",
                    "content": "[task: judgment]\narticle_type と event_date を判定せよ",
                },
                {"role": "assistant", "content": "{}"},
            ]
        },
        {
            "messages": [
                {"role": "user", "content": "[task: ioc_verify]\nKEEP または DROP を返せ"},
                {"role": "assistant", "content": "{}"},
            ]
        },
        {
            "messages": [
                {
                    "role": "user",
                    "content": "[task: ach]\nkey_assumptions と missing_evidence を記述せよ",
                },
                {"role": "assistant", "content": "{}"},
            ]
        },
        {
            "messages": [
                {
                    "role": "user",
                    "content": "[task: deep_dive_select]\ndeep_dive の採点基準に従う",
                },
                {"role": "assistant", "content": "{}"},
            ]
        },
        {
            "messages": [
                {"role": "user", "content": "[task: event_news]\n## 識別子カタログ を参照せよ"},
                {"role": "assistant", "content": "{}"},
            ]
        },
        {
            "messages": [
                {
                    "role": "user",
                    "content": "[task: synthesis]\npattern_note / entity_note / japan_note を出力",
                },
                {"role": "assistant", "content": "{}"},
            ]
        },
        {
            "messages": [
                {"role": "user", "content": "[task: translate]\n以下の本文を日本語に翻訳せよ"},
                {"role": "assistant", "content": "訳文"},
            ]
        },
        {
            "messages": [
                {
                    "role": "user",
                    "content": "[task: spotlight]\n台帳と矛盾させない範囲で要約せよ",
                },
                {"role": "assistant", "content": "{}"},
            ]
        },
    ]
    good_train = tmp_path / "good.jsonl"
    _write_train(good_train, good_rows)
    assert parity.main(["--train", str(good_train), "--steps"]) == 0

    # 各 step で 1 つずつ欠落または禁止語混入すると落ちる
    bad_spotlight = tmp_path / "bad_spotlight.jsonl"
    _write_train(
        bad_spotlight,
        [
            {
                "messages": [
                    {"role": "user", "content": "[task: spotlight]\n古い教師プロンプト"},
                    {"role": "assistant", "content": "{}"},
                ]
            }
        ],
    )
    assert parity.main(["--train", str(bad_spotlight), "--step-only", "spotlight"]) == 1

    bad_translate = tmp_path / "bad_translate.jsonl"
    _write_train(
        bad_translate,
        [
            {
                "messages": [
                    {
                        "role": "user",
                        "content": "[task: translate]\n識別子スロット を保持して翻訳せよ",
                    },
                    {"role": "assistant", "content": "訳文"},
                ]
            }
        ],
    )
    assert parity.main(["--train", str(bad_translate), "--step-only", "translate"]) == 1


def test_kb_fact_card_parity_passes_on_clean_sft_dataset_and_manifest(tmp_path: Path) -> None:
    """KB-4-03: 生産同一ヘッダ + 空カード >= 30% + 凍結スナップショット manifest で 0 件違反。"""
    from src.kb.fact_card import FACT_CARD_HEADER
    from src.kb.sft_parity import build_kb_sft_manifest

    card = f"{FACT_CARD_HEADER}\n- 東京電力 (TEPCO): 日本 / 重要インフラ(電力・energy)"
    rows: list[dict[str, object]] = []
    # 7 card rows + 3 empty rows => 30% empty
    for i in range(7):
        rows.append(
            {
                "messages": [
                    {"role": "user", "content": f"{card}\n\n[task: severity_axes]\n記事 {i}"},
                    {"role": "assistant", "content": "{}"},
                ]
            }
        )
    for i in range(3):
        rows.append(
            {
                "messages": [
                    {"role": "user", "content": f"[task: severity_axes]\n空カード記事 {i}"},
                    {"role": "assistant", "content": "{}"},
                ]
            }
        )

    train_file = tmp_path / "kb_train.jsonl"
    _write_train(train_file, rows)

    manifest_file = tmp_path / "sft_manifest.json"
    manifest = build_kb_sft_manifest(
        snapshot_id="kb-20261229-f836aca1838a",
        combined_sha256="f836aca1838a28fe3a136a34b0f84c539c7d7fbda97f03f067eac218564f2e27",
        archive_path="data/kb/snapshots/kb-20261229-f836aca1838a.sqlite.gz",
        steps=["severity_axes", "judgment", "event_news", "synthesis", "pir_llm_judge"],
        total_rows=100,
        empty_card_rows=35,
        counterexample_rows=8,
        unrelated_mention_rows=7,
        kb_provenance_gold_excluded=True,
    )
    manifest_file.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    rc = parity.main(["--train", str(train_file), "--kb-manifest", str(manifest_file)])
    assert rc == 0


def test_kb_fact_card_parity_fails_on_ratio_leak_overflow_and_bad_manifest(
    tmp_path: Path,
) -> None:
    """KB-4-03: 空カード < 30%・local: 漏えい・300 字超・H14 汚染許可 manifest をすべて検出。"""
    from src.kb.fact_card import FACT_CARD_HEADER
    from src.kb.sft_parity import build_kb_sft_manifest

    card = f"{FACT_CARD_HEADER}\n- 東京電力: 日本 / 重要インフラ(電力・energy)"

    # 1. 空カード < 30% (1/10 = 10%)
    low_empty = tmp_path / "low_empty.jsonl"
    low_rows: list[dict[str, object]] = []
    for i in range(9):
        low_rows.append(
            {"messages": [{"role": "user", "content": f"{card}\n\n[task: severity_axes]\n{i}"}]}
        )
    low_rows.append({"messages": [{"role": "user", "content": "[task: severity_axes]\nempty"}]})
    _write_train(low_empty, low_rows)
    assert parity.main(["--train", str(low_empty), "--kb-fact-card"]) == 1

    # 2. local: ID 漏えい (M-a)
    leak_file = tmp_path / "leak.jsonl"
    _write_train(
        leak_file,
        [
            {
                "messages": [
                    {
                        "role": "user",
                        "content": f"{card}\n- local:private_org: 非公開\n\n[task: severity_axes]",
                    }
                ]
            },
            {"messages": [{"role": "user", "content": "[task: severity_axes]\nempty"}]},
        ],
    )
    assert parity.main(["--train", str(leak_file), "--kb-fact-card"]) == 1

    # 3. 300 字超過
    long_card = FACT_CARD_HEADER + "\n" + "\n".join(f"- 組織{i}: " + ("あ" * 70) for i in range(4))
    overflow_file = tmp_path / "overflow.jsonl"
    _write_train(
        overflow_file,
        [
            {"messages": [{"role": "user", "content": f"{long_card}\n\n[task: event_news]"}]},
            {"messages": [{"role": "user", "content": "[task: event_news]\nempty"}]},
        ],
    )
    assert parity.main(["--train", str(overflow_file), "--kb-fact-card"]) == 1

    # 4. H14 違反 manifest (kb_provenance_gold_excluded=False / snapshot_id 欠落)
    clean_file = tmp_path / "clean.jsonl"
    _write_train(
        clean_file,
        [
            {"messages": [{"role": "user", "content": f"{card}\n\n[task: synthesis]"}]},
            {"messages": [{"role": "user", "content": "[task: synthesis]\nempty"}]},
        ],
    )
    bad_manifest = tmp_path / "bad_manifest.json"
    bad_payload = build_kb_sft_manifest(
        snapshot_id="",
        combined_sha256="not-a-sha",
        archive_path="",
        steps=["synthesis"],
        total_rows=100,
        empty_card_rows=20,
        counterexample_rows=2,
        unrelated_mention_rows=15,
        kb_provenance_gold_excluded=False,
    )
    bad_manifest.write_text(json.dumps(bad_payload), encoding="utf-8")
    assert parity.main(["--train", str(clean_file), "--kb-manifest", str(bad_manifest)]) == 1


def test_kb_sft_helpers_inject_and_provenance_filter() -> None:
    """`inject_fact_card_for_teacher` と `filter_non_kb_provenance_gold_ids` の契約確認。"""
    import sqlite3
    from unittest.mock import MagicMock

    from src.kb.models import KBResolution, MergedEntity
    from src.kb.sft_parity import (
        filter_non_kb_provenance_gold_ids,
        inject_fact_card_for_teacher,
    )

    ent = MergedEntity(
        cluster_id="wd:Q333718",
        entity_ids=("wd:Q333718",),
        entity_kind="organization",
        canonical_name="東京電力",
        canonical_name_ja="東京電力",
        canonical_name_en="TEPCO",
        country_iso="JP",
        sector_canonical="energy",
        nisc_sector="electric",
        is_critical_infra=True,
        is_systemic_node=False,
        website_hosts=(),
        website_reg_domains=(),
        aliases=(),
        hq_lat=None,
        hq_lon=None,
        sources=frozenset({"wikidata"}),
    )
    resolver = MagicMock()
    resolver.resolve_org.return_value = KBResolution(
        query="東京電力",
        norm_key="東京電力",
        kind="entity",
        confidence="high",
        entity=ent,
    )

    prompt = "[task: severity_axes]\n本文"
    injected = inject_fact_card_for_teacher(prompt, resolver, orgs=["東京電力"])
    assert injected.startswith("[参考: 確認済み基本情報")
    assert injected.endswith(prompt)
    # drop_card=True で空カード枠を再現
    assert (
        inject_fact_card_for_teacher(prompt, resolver, orgs=["東京電力"], drop_card=True) == prompt
    )

    # article_kb_provenance 循環汚染除外テスト (H14)
    con = sqlite3.connect(":memory:")
    con.execute(
        """
        CREATE TABLE article_kb_provenance (
            article_id TEXT,
            field_name TEXT,
            reverted_at TEXT
        )
        """
    )
    con.execute("INSERT INTO article_kb_provenance VALUES ('a1', 'victim_country_iso', NULL)")
    con.execute(
        "INSERT INTO article_kb_provenance VALUES ('a2', 'victim_country_iso', '2026-12-30')"
    )
    con.execute("INSERT INTO article_kb_provenance VALUES ('a3', 'victim_sector_canonical', NULL)")
    excluded = filter_non_kb_provenance_gold_ids(con, ["a1", "a2", "a3", "a4"])
    con.close()
    assert excluded == {"a1", "a3"}
