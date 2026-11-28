"""意味の関門の登録簿 (2026-11-28、docs/dictionary_replacement_design.md)。

手作りの辞書の判断を logprob の問いで置き換える共通の部品。1 関門 = 問い 1 つの宣言
(``spec.GateSpec``)、記録は 1 表 (``store``)、判定は 1 経路 (``runner.decide``)、走らせるのは
毎時保守チェーンの 1 段 (``src/ui/services/semantic_gates_job.py``)、一覧は ``registry.GATES``。
"""
