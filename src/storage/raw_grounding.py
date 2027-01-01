"""識別子検証用の一次テキスト専用バッチ取得口 (Phase 2 Commit 2)。

``get_article_bodies`` は LLM 翻訳の ``body_ja`` を優先するため識別子検証には使えない。
本モジュールは LLM 派生列 (``summary`` / ``body_ja``) を一切読まず、一次テキスト
(``original_title``・生 ``body``。かな 10 文字以上の一次日本語記事のみ ``title`` 補完)
のみを返す。
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from src.storage.repo_base import RunHistoryRepositoryBase

#: ペイウォール冒頭切れ等を「本文あり」と誤判定しない最小文字数。
RAW_GROUNDING_MIN_BODY_CHARS = 100
_KANA_RE = re.compile(r"[ぁ-んァ-ヶ]")
_KANA_MIN_CHARS = 10


@dataclass(frozen=True)
class RawGroundingText:
    """識別子検証用の一次テキスト (LLM 派生列 summary / body_ja を一切含まない)。"""

    article_id: str
    raw_titles: tuple[str, ...]
    raw_bodies: tuple[str, ...]

    @property
    def has_body(self) -> bool:
        return any(len(b.strip()) >= RAW_GROUNDING_MIN_BODY_CHARS for b in self.raw_bodies)

    def combined(self) -> str:
        return "\n".join((*self.raw_titles, *self.raw_bodies))


class RawGroundingMixin(RunHistoryRepositoryBase):
    """一次テキスト専用バッチ取得 mixin。"""

    def get_article_raw_grounding_texts(
        self, article_ids: Sequence[str]
    ) -> dict[str, RawGroundingText]:
        """article_id 群の一次テキスト (original_title / 生 body) のみを 1 クエリで返す。

        同一 article_id の複数行をすべて統合し、``original_title`` が空の行は生 body に
        ひらがな・カタカナが 10 文字以上ある一次日本語記事のときのみ ``title`` を補う (R2)。
        """
        if not article_ids:
            return {}
        uniq = list(dict.fromkeys(article_ids))
        placeholders = ", ".join("?" for _ in uniq)
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT article_id, original_title, title, body FROM articles"  # noqa: S608
                f" WHERE article_id IN ({placeholders})",
                uniq,
            ).fetchall()
        titles_by_id: dict[str, list[str]] = {}
        bodies_by_id: dict[str, list[str]] = {}
        for r in rows:
            aid = str(r["article_id"])
            orig = str(r["original_title"] or "").strip()
            body = str(r["body"] or "").strip()
            t_list = titles_by_id.setdefault(aid, [])
            b_list = bodies_by_id.setdefault(aid, [])
            if orig:
                if orig not in t_list:
                    t_list.append(orig)
            elif body and len(_KANA_RE.findall(body)) >= _KANA_MIN_CHARS:
                ja_title = str(r["title"] or "").strip()
                if ja_title and ja_title not in t_list:
                    t_list.append(ja_title)
            if body and body not in b_list:
                b_list.append(body)
        return {
            aid: RawGroundingText(
                article_id=aid,
                raw_titles=tuple(titles_by_id.get(aid, ())),
                raw_bodies=tuple(bodies_by_id.get(aid, ())),
            )
            for aid in uniq
            if aid in titles_by_id or aid in bodies_by_id
        }


__all__ = [
    "RAW_GROUNDING_MIN_BODY_CHARS",
    "RawGroundingMixin",
    "RawGroundingText",
]
