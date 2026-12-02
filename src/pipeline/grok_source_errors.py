"""Grok の取得の失敗を run の errors の文にする (orchestrator から分離、2026-12-03)。

Grok の失敗は例外にならず「取得 0」に化けやすい (セッション失効・確認の画面・描画失敗)。
source の計数を読み、run を可視の失敗にする文を返す。Grok 以外の source は計数を
持たないので空のリスト。
"""

from __future__ import annotations


def _int_attr(obj: object, name: str) -> int:
    value = getattr(obj, name, 0)
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def grok_source_errors(source: object, *, fetched_articles: int = 0) -> list[str]:
    """source の Grok の失敗の計数から、run の errors に載せる文を返す。"""
    errors: list[str] = []
    # 監査残項目① (2026-07-05): Grok セッション失効は「🟢 取得 0」に化けていた。
    expired = _int_attr(source, "last_session_expired_count")
    if expired > 0:
        errors.append(
            f"grok: セッション失効で {expired} 件のレポート取得不可 — "
            "Web UI 死活監視の Grok セッションカードから再取得してください"
        )
    # ログインしたまま確認の画面 (年齢等) で塞がれた件数 (2026-10-28)
    blocked = _int_attr(source, "last_blocked_count")
    if blocked > 0:
        errors.append(
            f"grok: 画面が確認のダイアログ (年齢等) で塞がれ {blocked} 件のレポートを"
            "読めない — 普段のブラウザで grok.com を開き、確認に答えてください"
        )
    # レポートの画面は開けたが本文 (会話) が描かれなかった件数 (2026-10-29、run 8740)
    unrendered = _int_attr(source, "last_not_rendered_count")
    if unrendered > 0:
        errors.append(
            f"grok: {unrendered} 件のレポートの本文が画面に描かれなかった — "
            "メールは未読に残し、次の回で取り直す"
        )
    # 描画失敗が続いたため残りを開かなかったメール (2026-12-03: 画面の作り替えで全件が
    # 描画失敗になり、1 通 ~107 秒 × 11 通で段の上限 20 分に当たり理由なく kill されていた)
    aborted = _int_attr(source, "last_aborted_count")
    if aborted > 0:
        errors.append(
            f"grok: 本文の描画失敗が続いたため残り {aborted} 通の取得を打ち切った — "
            "grok.com の画面の作り (DOM) が変わった疑い。src/grok/fetcher.py の "
            "DEFAULT_BODY_SELECTORS を確認してください (メールは未読のまま)"
        )
    # 取得の時間の上限で次の回へ繰り越したメール。何も読めなかった回だけ失敗にする
    skipped = _int_attr(source, "last_budget_skipped_count")
    if skipped > 0 and fetched_articles == 0:
        errors.append(
            f"grok: 取得の時間の上限に達し、1 件も読めないまま {skipped} 通を次の回へ"
            "繰り越した — grok.com の応答が遅い疑い"
        )
    # 描画失敗の取り直しの上限 (2026-10-29 P0-25)。通知は 1 通につき 1 回だけ
    summary = _int_attr(source, "last_unrendered_summary_count")
    if summary > 0:
        errors.append(
            f"grok: {summary} 件のメールは本文が続けて描かれず、まだ取れていない "
            "(毎時の取り直しは続けている) — 取得窓から外れると失われる。"
            "回線・grok.com の画面 (ログイン・待ち時間・DOM) を確認してください"
        )
    expiring = _int_attr(source, "last_expiring_count")
    if expiring > 0:
        errors.append(
            f"grok: 未取得のメール {expiring} 件がまもなく取得窓から外れる — "
            "このままでは取り込まれずに失われる"
        )
    return errors


__all__ = ["grok_source_errors"]
