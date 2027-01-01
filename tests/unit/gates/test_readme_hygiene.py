"""公開入口ドキュメント (README / SECURITY / CONTRIBUTING 等) の腐敗・誤記を防ぐ関門。"""

from __future__ import annotations

import re
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[3]
_README_MAX_LINES = 320

_PUBLIC_DOCS: tuple[str, ...] = (
    "README.md",
    "SECURITY.md",
    "CONTRIBUTING.md",
    "docs/README.md",
    "docs/model_tier_architecture.md",
    ".env.example",
)

# 中国系/中華系モデル禁止の文脈で denylist を誤って whitelist と書く再発を防止
_DENYLIST_MISNOMER_RE = re.compile(
    r"(?:中華系|中国系|FORBIDDEN_MODEL_PREFIXES|禁止モデル)[^\n]{0,50}\bwhitelist\b"
    r"|\bwhitelist\b[^\n]{0,50}(?:FORBIDDEN_MODEL_PREFIXES|除外)",
    re.IGNORECASE,
)


def test_readme_line_budget_and_no_private_sft_tags() -> None:
    """README.md が肥大化せず、非公開 SFT タグを直書きしないこと。"""
    text = (_REPO_ROOT / "README.md").read_text(encoding="utf-8")
    lines = text.splitlines()
    assert len(lines) <= _README_MAX_LINES, (
        f"README.md が上限 {_README_MAX_LINES} 行を超えています ({len(lines)} 行)。"
        "詳細や一覧は docs/ またはコード SSoT へ分離してください。"
    )
    assert "kuebiko-sft:" not in text, (
        "README.md に非公開 SFT モデルタグ (kuebiko-sft:) を直書きしないでください。"
    )


def test_no_chinese_model_whitelist_misnomer_in_public_docs() -> None:
    """公開ドキュメントおよび .env.example で denylist を whitelist と誤記しないこと。"""
    violations: list[str] = []
    for rel in _PUBLIC_DOCS:
        path = _REPO_ROOT / rel
        text = path.read_text(encoding="utf-8")
        for lineno, line in enumerate(text.splitlines(), start=1):
            if _DENYLIST_MISNOMER_RE.search(line):
                violations.append(f"{rel}:{lineno}: {line.strip()}")
    assert not violations, (
        "モデル禁止リスト (denylist) を whitelist と誤記している箇所があります:\n"
        + "\n".join(violations)
    )
