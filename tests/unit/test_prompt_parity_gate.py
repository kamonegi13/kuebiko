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
