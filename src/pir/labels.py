"""利用者に見える情報要求ラベルの定義元 (SF-17)。

2026-09-16 の改名で、コード上の `pir` は収集要求 (SIR)、常設の問いが PIR。
利用者に見える文字列はここから引く。識別子・環境変数・API path・LLM プロンプトは変えない。
"""

from __future__ import annotations

SIR_NAME = "SIR"
PIR_NAME = "PIR"
SIR_FOCUS_TITLE = "SIR Daily Focus"
SIR_ACHIEVEMENT_TITLE = "SIR 達成度"
