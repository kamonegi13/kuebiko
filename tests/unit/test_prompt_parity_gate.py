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
