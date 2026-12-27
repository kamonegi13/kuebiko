"""1 記事 → BriefingMessage 化のコア処理 (src.main から分割)。"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import jinja2

from src.cti.geopolitical_cap import cap_geopolitical_importance
from src.cti.jp_victim_floor import floor_jp_victim_importance
from src.cti.publication_event import apply_source_rule_event_date, resolve_publication_basis
from src.cti.roundup_detector import CAP_MODE_TITLE, cap_roundup_importance
from src.logging_config import get_logger
from src.pipeline.body_limits import MAX_STORED_BODY_CHARS
from src.pipeline.persistence import _relevant_actors
from src.pipeline.summary import (
    SummaryOutput,
    _cap_vuln_importance,
    _drop_self_url,
    _has_japanese_kana,
    _normalize_temporal,
    event_date_precision,
)
from src.pipeline.summary_identifier_check import record_summary_identifier_shadow
from src.storage.event_time import report_date_jst
from src.tools import env
from src.tools.article_model import PUBLISHED_SOURCE_PAGE, Article
from src.tools.block_page import (
    BLOCK_PAGE_MAX_LEN,
    BLOCK_PAGE_RE,
    BLOCK_PAGE_SCAN_CHARS,
    is_block_page,
)
from src.tools.content_extractor import ContentExtractor, ExtractionResult, check_extracted_identity
from src.tools.decision_probe import probe_choice
from src.tools.discord_publisher import BriefingMessage, Source
from src.tools.host_block import DENIED_REASONS
from src.tools.llm_client import LLMClient
from src.tools.llm_truncation import watch_truncation
from src.tools.model_tiers import Step
from src.tools.probe_thresholds import effective_threshold
from src.tools.text_sanitizer import (
    cut_json_tail,
    cut_repetition_tail,
    has_html_residue,
    has_json_tail,
    sanitize_for_display,
)
from src.tools.text_utils import strip_html as _strip_html

if TYPE_CHECKING:
    from src.config_loader import AppConfig
    from src.cti.routing_decision import RoutingDecision
    from src.cti.routing_signals import RoutingSignals

# summarizer の出力が下流で **必ず捨てられる** フィールド (2026-08-18)。
#
# ここに載るものは判定基準を書いても結果が 1 文字も変わらない。入力・出力トークンを
# 払って捨てるだけなので、UI では本文欄を編集させない (空の入力欄は「ここに書けば
# 判定される」と誤解させる — 触っても効かないものを触れるようにしない)。
#
# ⚠ **merge されるフィールドは含めない**。pmesii_axes は merge_axes が LLM 値と既定
# マッピングの union を取り、routing_flags は dedup_key が LLM 値を第一候補に使う。
# この 2 つは「今は頼んでいないだけで、書けば効く」ので編集可能なまま残す。
SUMMARIZER_OVERRIDDEN_FIELDS: frozenset[str] = frozenset(
    {
        # 下の summary.model_copy(update=...) が judgment 分類器の値で置き換える
        "article_type",
        "editorial_stance",
        "diamond",
        "event_date",
        "event_date_basis",
        "compromise_date",
        # BriefingMessage 構築時に bluf="" で固定 (RSS 経路では title と重複するため)
        "bluf",
    }
)

# LLM が自由記述で埋める metadata キー (HTML 残渣の一括除去対象)。
# 新しい自由記述フィールドを metadata に足したらここにも 1 行足す
# (個別 sanitize は漏れる — 2026-08-15 に remediation で実害が出た)。
LLM_FREE_TEXT_METADATA_KEYS: tuple[str, ...] = (
    "remediation",
    "technical_axis_summary",
    "socio_political_rationale",
    "victim_city",
    "subject_rationale",
)

_log = get_logger(__name__)

# LLM 要約/判定プロンプトに渡す本文の上限 (2026-07-29)。CISA/Siemens の ICS advisory は
# 1 ページに多数の製品/CVE を列挙し本文が 700KB 超 (実測 757,657 字 ≈ 21.6 万トークン) に
# なることがあり、切り詰めないと Ollama 推論が 300s timeout して RSS run が partial_failure 化
# していた (毎 run 同一記事を再試行)。BLUF 要約には冒頭の概要+主要 CVE で十分なため上限を
# 設ける。IoC/actor 検出 (regex) は保存上限 MAX_STORED_BODY_CHARS (100k) と同じ範囲で
# 走らせる — 保存 ⊇ 検出の保証 (2026-08-06、body_limits.py 参照)。
MAX_LLM_BODY_CHARS = 40_000

# 抽出した公開日の妥当域 (_is_plausible_published)。
# 未来側は時計ずれ / TZ 表記ゆれの吸収分だけ許す。
FUTURE_TOLERANCE = timedelta(days=1)
# 過去側は「一覧に載る = 新着」という前提の緩い上限。実測の誤読は 1,863 日前だった。
MAX_BACKDATE_DAYS = 365


async def _process_article(
    article: Article,
    extractor: ContentExtractor,
    llm: LLMClient,
    template: jinja2.Template,
    *,
    think: bool = False,
    enrichment: object | None = None,  # LlmEnrichment (Phase 5T-N で LLM verifier 制御に使用)
    brief_count_24h: int = 0,  # Phase 5T-V: R6 cap 判定 snapshot
    config: AppConfig | None = None,  # 薄い本文の 2 段目判定 (THIN_BODY_PROBE) が使う。省略時は無効
) -> BriefingMessage:
    """1 記事を抽出 → 要約 → BriefingMessage 化する。

    ``think``: 既定 False (要約は圧縮タスクなので thinking 不要)。True にすると
    深い推論を有効化 (Gemma 4 等で時間と引き換えに品質が向上することがある)。
    """
    # a. 本文抽出 (URL から trafilatura、失敗時は summary_html fallback)
    # Phase 3: triage 前に先行抽出済み (thin feed) なら再抽出せず再利用する。
    if article.body_text:
        body = article.body_text
        # thin prefetch (filters._prefetch_thin_bodies) は extractor.extract 由来の全文。
        body_source: str = "prefetch"
        extraction_failure_reason: str | None = None
    else:
        extraction = await extractor.extract(article.url)
        # prefetch 経路と同じ同一性チェック (記録のみ)。full_extract は 474/3,368 件。
        check_extracted_identity(extraction, article.title, article_id=article.id)
        body, body_source, extraction_failure_reason = _resolve_body(article, extraction)
        article = _resolve_published(article, extraction)
    degenerate = _degenerate_body_reason(
        body,
        title=article.title or "",
        article_id=article.id,
        extraction_reason=extraction_failure_reason,
    )
    from src.tools.direct_rss_source import FRAGMENT_ITEM_PARAM

    _is_fragment_item = f"{FRAGMENT_ITEM_PARAM}=" in (article.url or "")
    if (
        degenerate is None
        and not _is_fragment_item
        and extraction_failure_reason not in DENIED_REASONS
    ):
        # 決定的な関門 (THIN_BODY_GATE) をすり抜けた短い本文に、logprob 判定で 2 段目を
        # かける (S4、既定 off)。await が要るため sync な _degenerate_body_reason とは
        # 分けている (イベントループを塞がない — probe_choice は 1 回のネットワーク呼出)。
        degenerate = await _thin_body_probe_reason(
            body, title=article.title or "", article_id=article.id, config=config
        )
    if degenerate is not None:
        # 取得側の失敗理由 (http_error_403 等) を運ぶ — raise で破棄すると初回
        # extract_failed の理由が DB に一切残らない (監査 2026-08-01)。
        raise DegenerateBodyError(degenerate, extraction_reason=extraction_failure_reason)
    return await _summarize_and_build(
        article,
        body,
        llm,
        template,
        think=think,
        enrichment=enrichment,
        brief_count_24h=brief_count_24h,
        body_source=body_source,
        extraction_failure_reason=extraction_failure_reason,
    )


#: IN-06: 要約の「日本の視点の注記」を保存するか (既定 1、0 で analyst_note を None にする)
SUMMARY_ANALYST_NOTE_ENV = "SUMMARY_ANALYST_NOTE"


def summary_analyst_note_enabled() -> bool:
    """``SUMMARY_ANALYST_NOTE`` が有効 (既定 True) かを返す。"""
    raw = env.flag(SUMMARY_ANALYST_NOTE_ENV, "0").strip().lower()
    return raw not in ("0", "off", "false", "no")


def _clean_analyst_note(raw: str | None) -> str | None:
    if not raw or not summary_analyst_note_enabled():
        return None
    return sanitize_for_display(cut_json_tail(raw))


# タイトルを持たない source に渡す「原タイトル」欄の中身。事実 (タイトルが無い) と
# 指示 (本文から見出しを作る) を 1 つの文字列で伝える。判定基準そのものを書き換えず
# 済むため、rollback 契約 (合成版 == legacy .j2) を壊さない。
NO_TITLE_SENTINEL = (
    "(タイトルなし — SNS 投稿。本文から 60 字以内の見出しを新たに作ること。"
    "本文の先頭をそのまま切り出さず、「誰が・何をした/された」を骨格にする)"
)


def _prompt_article(article: Article) -> Article:
    """プロンプトへ渡す記事。タイトルを持たない source では原タイトル欄を差し替える。"""
    if getattr(article, "has_title", True):
        return article
    return article.model_copy(update={"title": NO_TITLE_SENTINEL})


def _frame_untrusted_body(article: Article, llm_body: str) -> str:
    """敵対的 host / adversary_official の本文に「主張として扱う・指示ではない」の枠を前置する。

    ``HOSTILE_PROMPT_FRAMING``: shadow (既定) は該当をログに出すだけで本文は不変、``1`` で前置、
    ``0`` で無効。保存本文・IOC/アクター検出は元の本文のまま (枠は LLM への入力だけ)。
    """
    from src.cti.adversary_claims import needs_untrusted_framing, prompt_framing_mode
    from src.tools.untrusted_text import wrap_adversary_body

    mode = prompt_framing_mode()
    if mode == "off" or not needs_untrusted_framing(
        article.feed_title or "", article.feed_url or "", article.url or ""
    ):
        return llm_body
    _log.info("hostile_prompt_framing", mode=mode, url=article.url)
    return wrap_adversary_body(llm_body) if mode == "on" else llm_body


async def _summarize_and_build(
    article: Article,
    body: str,
    llm: LLMClient,
    template: jinja2.Template,
    *,
    think: bool = False,
    enrichment: object | None = None,
    brief_count_24h: int = 0,
    body_source: str = "unknown",
    extraction_failure_reason: str | None = None,
    trust_input_title: bool = True,
    link_text: str = "",
    linked_context: str | None = None,
) -> BriefingMessage:
    """抽出済み本文 ``body`` から 要約 → IOC 抽出 → enrich → BriefingMessage 化する。

    ``_process_article`` から本文抽出を分離したコア。Grok tweet のように URL から
    本文を抽出する必要がない (本文が既に手元にある) ソースが直接呼べるようにするため。
    enrichment (翻訳 / PMESII / Victim / Diamond 2 軸 / IOC / editorial_stance) は
    すべて ``_build_briefing`` 内で付与される。
    """
    from src.config_loader import LlmEnrichment as _LlmEnrichment

    enrich = enrichment if isinstance(enrichment, _LlmEnrichment) else _LlmEnrichment()
    # 保存 ⊇ 検出の保証 (2026-08-06): 以降の全処理 (IoC/actor 検出・LLM・保存) を
    # 保存上限と同じ範囲に揃える。ここで切らないと「表示本文に存在しない entity」が
    # 生まれる (幽霊 actor 監査)。詳細は src/pipeline/body_limits.py。
    body = body[:MAX_STORED_BODY_CHARS]
    # 巨大 advisory (757KB 実測) が要約/判定 LLM プロンプトを溢れさせ Ollama 推論 timeout を
    # 起こすのを防ぐ。LLM に渡す本文はさらに小さい上限で切り詰める (消費者側キャップ)。
    llm_body = body[:MAX_LLM_BODY_CHARS]
    # b. LLM 要約 (Jinja2 テンプレで構築したプロンプト) — **抽出専用**
    #
    # タイトルを持たない source (X/SNS 投稿) は ``article.title`` に投稿本文の先頭が
    # 入っている。それをそのまま「原タイトル」として渡すと、判定基準の
    # 「原タイトルが日本語ならそのままコピー」に当たり **本文が見出しになる**
    # (2026-08-24 実測: x.com 記事 913 件中 286 件 = 31%)。
    #
    # 対処は **入力側** で行う。プロンプト本体 (共有テンプレ) は触らない — summarizer の
    # テンプレは合成版と legacy .j2 の byte 同値が rollback 契約として固定されており、
    # 片方だけ変えると契約が崩れるため。無いものは「無い」と伝え、何をすべきかも同じ
    # 文字列で渡す。
    # Grok の参照先の本文 (GROK_LINK_FETCH=on のときだけ非空) は要約の材料
    # にだけ足す。IOC・アクター検出と保存本文は投稿の本文のまま (保存 ⊇ 検出の保証を保つ)。
    prompt_body = _frame_untrusted_body(article, llm_body) + link_text
    prompt = template.render(article=_prompt_article(article), body=prompt_body)
    _is_denied = extraction_failure_reason in DENIED_REASONS
    with watch_truncation() as _shape_probe:
        if _is_denied:
            # 取得拒否記事は本文が概要のみで mitre_evidence 引用生成が 4,096 tok まで暴走しやすい
            # (2026-12-25 実測: 6/7 件)。同一プロンプトのまま mitre_evidence 無しの SummaryOutput +
            # 短い max_tokens で分類欄だけ取り、暴走再試行・繰り返し検査は省く (本文は後段置換)。
            from src.pipeline.denied_body_grounding import DENIED_SUMMARY_MAX_TOKENS
            from src.pipeline.summary import SummaryOutput

            _shape_max_tokens = DENIED_SUMMARY_MAX_TOKENS
            summary = await llm.generate_structured(
                prompt, schema=SummaryOutput, think=think, max_tokens=DENIED_SUMMARY_MAX_TOKENS
            )
        else:
            from src.tools.llm_client import DEFAULT_MAX_TOKENS

            _shape_max_tokens = DEFAULT_MAX_TOKENS
            summary = await _summarize_without_runaway(llm, prompt, think=think, url=article.url)
            summary = await _guard_repetition(
                summary, llm, prompt, think=think, article_id=article.id
            )
            summary = _guard_meta_sentences(summary, article_id=article.id)
            # 要約の識別子が本文に在るかの影の記録 (SUMMARY_IDENTIFIER_CHECK、出力不変)
            record_summary_identifier_shadow(
                article_id=article.id,
                fields={
                    "title_ja": summary.title_ja,
                    "summary": summary.summary,
                    "bluf": summary.bluf,
                    "analyst_note": summary.analyst_note,
                },
                body=body,
                title=article.title or "",
                extra_material=link_text,
            )
    log_summary_output_shape(
        summary,
        article_id=article.id,
        model=str(getattr(llm, "model", "") or ""),
        denied=_is_denied,
        attempts=max(1, _shape_probe.calls),
        cap_hit=_shape_probe.truncated,
        max_tokens=_shape_max_tokens,
        raw_chars=_shape_probe.output_chars,
        ws_chars=_shape_probe.whitespace_chars,
    )
    # 見出しの日本語化 (TITLE_ZH_RETRY / TITLE_TRANSLATE_VIA_N=retry|all)
    from src.pipeline.title_translation import ensure_japanese_title

    summary = await ensure_japanese_title(
        summary,
        llm,
        article_id=article.id,
        original_title=article.title or "",
        has_title=bool(getattr(article, "has_title", True)),
    )
    # b2. 統合判断分類器 (2026-07-26 抜本策): 過負荷 summarizer で枯死する判断系
    # (editorial_stance / intent / diamond / event_date / i_infra / article_type /
    # subject_actor) を **1 つの focused 呼び出し**に集約して上書きする。個別 focused 分類器
    # 3 つ (stance / analysis_axes / subject) を統合 — A/B + 実データ目視で正確性を確認
    # (docs/actor_observed_history_design.md)。失敗時は None → summarizer 由来を維持 (正直な欠測)。
    from src.cti.actor_normalizer import load_actor_aliases
    from src.cti.judgment_classifier import classify_judgment
    from src.cti.recap_event_date import apply_recap_event_date_gate, drop_compromise_with_event
    from src.storage.event_time import llm_report_date
    from src.tools.model_tiers import Step  # この関数内の後段の局所 import と同じ名前
    from src.tools.task_prefix import client_for_step

    _registry = load_actor_aliases()
    # subject 候補 = 本文言及集合 (R-A 済)。二重ゲート (辞書 + 言及所属) を構造内蔵。
    _candidates = _relevant_actors(_registry.find_all(llm_body), summary.category)
    _published = getattr(article, "published", None)
    _j = await classify_judgment(
        client_for_step(llm, Step.JUDGMENT_CLASSIFY),
        title=getattr(article, "title", "") or "",
        category=summary.category,
        body=llm_body,
        published=llm_report_date(_published),
        candidates=_candidates,
        # 本文が空/極短のときの代替入力 (旧 analysis_axes の fallback 復元、監査 2026-08-01)
        summary_text=body if extraction_failure_reason in DENIED_REASONS else summary.summary,
    )
    if _j is not None:
        _pmesii = list(summary.pmesii_axes or [])
        if _j.i_infra and "I-infra" not in _pmesii:
            _pmesii.append("I-infra")
        _rf = {**(summary.routing_flags or {})}
        # recap (まとめ/動向レポート/Top N) は多アクターの調査で単一主題を持たない —
        # 主題を付けない (backfill 目視で shinyhunters 等が月次まとめに過剰帰属した対策、
        # 2026-07-27)。title 層の主題は determine_subject_actors が別途評価する。
        if _j.subject_actor_id and _j.article_type != "recap":
            # 主題 = 統合分類器の判定 (title 層は determine_subject_actors が優先評価)
            _rf["primary_actor_id"] = _j.subject_actor_id
            _rf["confidence"] = _j.subject_confidence
        # C1/C2 (2026-07-27): ungated 生アクター名を別キーで保持。辞書外の新顔を
        # harvest (provisional 発見) + llm_primary_actor_raw (D1 監視) へ供給する。
        # recap は多アクター列挙で単一主体を持たないため付けない。
        if _j.named_primary_actor and _j.article_type != "recap":
            _rf["named_primary_actor"] = _j.named_primary_actor
        # 主題判定の根拠 (2026-08-13 可視化): 特に「主題なし」の理由を記事詳細へ届ける
        if _j.subject_rationale and _j.article_type != "recap":
            _rf["subject_rationale"] = _j.subject_rationale
        # recap は主題の出来事が無いので発生日を保存しない (RECAP_EVENT_DATE_NULL、既定 0)
        _recap_ev, _recap_basis = apply_recap_event_date_gate(
            _j.article_type,
            _j.event_date,
            _j.event_date_basis,
            article_id=str(getattr(article, "id", "") or ""),
        )
        summary = summary.model_copy(
            update={
                "editorial_stance": _j.editorial_stance,
                # summarizer には出させない (rubric で suppressed、2026-08-18)。判定は
                # judgment 分類器が単独で担う。summarizer 側は本番 134 件 / gold set 86 件
                # とも 100% breaking に枯死しており、指示していた 498 字は無駄だった。
                # _j が None の fallback 経路でも schema 既定値が同じ breaking なので
                # 挙動は変わらない。
                "article_type": _j.article_type,
                "diamond": _j.to_diamond_dict(),
                "event_date": _recap_ev,
                "event_date_basis": _recap_basis,
                "compromise_date": drop_compromise_with_event(_j.article_type, _j.compromise_date),
                "pmesii_axes": _pmesii,
                "routing_flags": _rf,
            }
        )

    # 取得拒否 (host_blocked / access_denied) 記事は概要しか無いため、LLM の推測・追記を
    # 決定論で差し替える (classify_judgment 後・後続の軸/IOC/entity/_build_briefing 前)。
    if extraction_failure_reason in DENIED_REASONS:
        from src.pipeline.denied_body_grounding import clamp_denied_summary

        summary = clamp_denied_summary(
            summary,
            original_title=article.title or "",
            body=body,
            article_id=article.id,
        )

    # b3. M3b 段1 (2026-10-10): 重要度の再設計の軸を inline で先取りする。この軸は
    # shadow 専用ではなく配信の入力そのもの: 下の _build_briefing の severity_axes=inline_axes
    # → decide_channel → _enrich_signals_v2 → build_importance_v2_inline で signals.severity
    # に入り、V2 の alert/vuln の規則 (S3) が使う。ROUTING_V2_INLINE_AXES=0 だとここで軸が
    # 付かず、配信の時点で深刻さが無いので alert/vuln の S3 が出なくなる (毎時の段の軸は
    # 配信の後で間に合わない)。対象は毎時の段 (severity_axes_job) と同じ importance 帯に
    # 深刻さを導出しうるカテゴリの絞りを加えたもの (src/cti/importance_v2_inline.py)。
    from src.cti.importance_v2_inline import classify_axes_inline

    inline_axes, inline_axes_model = await classify_axes_inline(
        getattr(article, "title", "") or "",
        summary.summary,
        importance=summary.importance,
        category=summary.category,
        body=llm_body,
        published=llm_report_date(_published),
        article_id=article.id,
        victim_country=_victim_country_iso_for_axes(summary.victim_country),
    )

    # c. Phase 4: 機械的 IOC 抽出 + アクター名正規化
    from src.cti.actor_candidates import harvest_candidates
    from src.cti.actor_normalizer import load_actor_aliases
    from src.cti.ioc_extractor import (
        extract_iocs,
        filter_benign,
        filter_llm_iocs,
        merge_iocs,
        merge_techniques,
    )

    # Phase 5T-N: source_url を渡して self-ref ドメイン抑制
    extracted = extract_iocs(body, source_url=article.url)
    # Phase 5T-N: Layer 2 (LLM verifier) で context-aware に誤抽出を drop
    if enrich.enabled and enrich.verify_iocs_with_llm:
        from src.cti.ioc_llm_verifier import verify_iocs_with_llm
        from src.tools.model_tiers import Step
        from src.tools.task_prefix import client_for_step

        extracted = await verify_iocs_with_llm(
            extracted,
            body,
            llm=client_for_step(llm, Step.IOC_LLM_VERIFY),
            article_id=article.id,
        )
    # Phase 5F: LLM 出力の IOC 配列に出典 URL が混入した場合の二重防御
    # Phase 5J-2: article.url 自身も除外 (LLM が記事 URL を IOC として返す誘発要因の構造的遮断)
    merged_iocs = _drop_self_url(
        # LLM 出力には本文経路の関門 (ファイル名・公開 DNS・プライベート IP) を先に掛ける
        filter_benign(merge_iocs(filter_llm_iocs(summary.iocs), extracted)),
        article.url,
    )
    # R-B 強化 (2026-06-16): LLM が出す URL は出典/引用 (cve.org/vendor advisory/archive/
    # gov/think-tank 等) が大半で、benign host allowlist では追従不能 (実データで ioc_url の
    # 66% が citation)。URL 型は **本文 regex 抽出 (benign/self-ref 済 = 高精度)** に限定し、
    # LLM 由来の単独 URL を ioc_url から除外する。非 URL 型 (cve/ip/domain/hash) は LLM が
    # 付加価値を持つため従来どおり残す。
    _body_urls = set(extracted.urls)
    merged_iocs = [
        ioc
        for ioc in merged_iocs
        if not ioc.lower().startswith(("http://", "https://")) or ioc in _body_urls
    ]
    # LLM の技術は本文で裏付けられるものだけ採る (当て推量の定番技術を落とす、2026-09-27)。
    # 本文の T 番号 (extracted) は明示なのでそのまま合流する
    from src.cti.ttp_evidence import filter_by_quotes, filter_llm_techniques, limit_techniques
    from src.pipeline.summary import SummaryEvidenceOutput

    gate_text = f"{article.title}\n{body}"
    quote_evidence: list[tuple[str, str]] = []
    if isinstance(summary, SummaryEvidenceOutput):
        quote_evidence = [(e.technique, e.quote) for e in summary.mitre_evidence]
        # 引用つきで学習したモデル: 技術ごとの原文の引用が本文に在るものだけ採る (2026-09-29)
        kept_llm = filter_by_quotes(
            list(summary.mitre_techniques),
            quote_evidence,
            gate_text,
            article_id=article.id,
        )
    else:
        kept_llm = filter_llm_techniques(
            list(summary.mitre_techniques), gate_text, article_id=article.id
        )
    # 引用の使い回し・実在しない ID・件数の上限 (TTP_LIMIT、2026-10-24)
    kept_llm = limit_techniques(kept_llm, quote_evidence, gate_text, article_id=article.id)
    merged_techs = merge_techniques(kept_llm, extracted)
    # 本文に登場する既知アクターを検出 (後段で metadata に保持)
    actor_registry = load_actor_aliases()
    matched_actors = actor_registry.find_all(body)
    # R-A (存在≠関連): organization/contractor (GRU/FSB/IRGC/i-Soon 等の国家機関・請負) は
    # 地政学・軍事記事で *言及* されるだけで脅威活動の主体ではない (ActorAlias.kind の
    # docstring が「group=活動 / organization=言及」と区別を明記)。cyber カテゴリ記事での
    # み機関帰属を認め、非 cyber では group-kind (実 APT) のみ残す。これで actor entity の
    # 39% を占めた地政学記事への誤帰属 (iran_irgc/russia_gru) を排し、ダッシュボードの
    # 敵対 APT KPI / 国籍 mover の水増しも是正する。
    matched_actors = _relevant_actors(matched_actors, summary.category)
    detected_actors = [a.display_with_aliases() for a in matched_actors]
    detected_actor_ids = [a.id for a in matched_actors]
    # 主題アクターは上流の統合判断分類器 (b2) が既に summary.routing_flags.primary_actor_id へ
    # 判定済み (候補=言及集合の二重ゲート)。ここでは再判定しない (呼び出しは 1 記事 1 回)。
    # F5 alias 使用統計: 実際に本文で発火した名前 (canonical/alias) を記録用に保持。
    # find_all は最初のヒット名で打ち切るため、全ヒット名を別途走査する (対象は
    # マッチ済みアクターのみ = 追加コストは僅少)。
    detected_actor_matches = [
        [a.id, name] for a in matched_actors for name in actor_registry.matched_names_for(a, body)
    ]
    # ランサム識別: 関連アクターに ransom_group family があれば true (category 直交、地図分割用)。
    # ※ ransom_group は ActorAlias.family の値 (kind=group/contractor/organization とは別軸)。
    # 再発防止 (2026-12-19): 過去の qilin:Agenda 誤爆で地政学記事 161 件が is_ransomware=1 に
    # 汚染された。非サイバー記事 (geopolitical/policy/other 等) では見出し/本文に明示的な
    # ランサム文脈が無い限りアクター由来でフラグを立てない。
    from src.cti.category_scopes import CYBER_ATTACK_EVENTS

    _has_ransom_actor = any(getattr(a, "family", "") == "ransom_group" for a in matched_actors)
    _cat_lower = (summary.category or "").strip().lower()
    _has_ransom_cue = bool(
        re.search(r"ransom|ランサム|身代金", f"{article.title}\n{summary.summary or ''}", re.I)
    )
    is_ransomware = _has_ransom_actor and (_cat_lower in CYBER_ATTACK_EVENTS or _has_ransom_cue)
    # 語彙拡張 ①-c: 検出アクターの sponsoring nation (cn/ru/kp/ir 等) を辞書から回収。
    # 新検出ロジックではなく ActorAlias.nation の lookup (Intel Graph で実績あり)。
    # routing/PIR から「中露朝の脅威活動」を条件化できるようにするため metadata に保持。
    detected_actor_nations = sorted({a.nation for a in matched_actors if a.nation})
    # Actor Recall Layer (Part C2): 辞書未収録の新興アクター候補を採取 (flag gate、deploy-dark)。
    # 確定 detected_actor_ids には混ぜず、暗定 (actor_provisional) として別管理する。
    provisional_actor_candidates: list[dict[str, str]] = []
    # C2 (2026-07-27): ungated 生アクター名を harvest に渡す。
    _pid = str((summary.routing_flags or {}).get("named_primary_actor") or "").strip()
    provisional_actor_candidates = [
        {"key": c.key, "name": c.raw_name, "signal": c.signal, "excerpt": c.excerpt}
        for c in harvest_candidates(
            body=body,
            primary_actor_id=_pid,
            registry=actor_registry,
            # カテゴリ混同遮断 (2026-08-13): 同記事で malware/tool として抽出済みの
            # 名前が主体名フィールド経由でアクター候補化されるのを自己整合で防ぐ
            known_non_actor_names=[*summary.malware_families, *summary.tools],
        )
    ]
    if len(merged_iocs) > len(summary.iocs) or len(merged_techs) > len(summary.mitre_techniques):
        _log.info(
            "ioc_extraction_augmented",
            article_id=article.id,
            llm_iocs=len(summary.iocs),
            extracted_iocs=len(extracted.all_iocs),
            merged_iocs=len(merged_iocs),
            llm_techs=len(summary.mitre_techniques),
            merged_techs=len(merged_techs),
        )

    # d. BriefingMessage に整形 (マージ後の IOC / techniques を反映、検出アクターも metadata 保存)
    # Phase 5K: body_text を渡して router の signal 抽出に使う
    built = _build_briefing(
        article,
        summary,
        merged_iocs=merged_iocs,
        merged_techniques=merged_techs,
        detected_actors=detected_actors,
        detected_actor_ids=detected_actor_ids,
        detected_actor_nations=detected_actor_nations,
        detected_actor_matches=detected_actor_matches,
        is_ransomware=is_ransomware,
        body_text=body,
        brief_count_24h=brief_count_24h,
        provisional_actor_candidates=provisional_actor_candidates,
        body_source=body_source,
        extraction_failure_reason=extraction_failure_reason,
        trust_input_title=trust_input_title,
        severity_axes=inline_axes,
        severity_axes_model=inline_axes_model,
        linked_context=linked_context,
    )
    # e. つなぎの関門 (SUBJECT_HARM_GATE、既定 0 = 何もしない): jp_urgent の足が立った記事に
    # 「主題の組織自身の被害が確認されているか」を問う。問いは async なので、同期の
    # decide_channel の後でここから当て、否なら同じ signals から jp_urgent を外して配信先を当て直す
    from src.pipeline.subject_harm_routing import apply_subject_harm_gate

    return await apply_subject_harm_gate(
        built,
        body_text=body,
        feed_title=article.feed_title or "",
        severity_axes=inline_axes,
        article_id=article.id,
        brief_count_24h=brief_count_24h,
    )


# 本文が「読めていない」ことの決定論検出 (監査 #10 / 2026-07-05 実測病理)。
# ブロック画面や極短断片から LLM に要約させると、タイトルだけの幻覚がそのまま
# 配信・台帳開設・headline まで到達する。ゴミ入力は境界 (要約前) で止める。
_DEGENERATE_BODY_MIN_CHARS = 80
# 語の一覧と範囲の SSoT は src/tools/block_page.py (11-20、triage の材料と共通にした)
_BLOCK_PAGE_RE = BLOCK_PAGE_RE
_BLOCK_PAGE_SCAN_CHARS = BLOCK_PAGE_SCAN_CHARS
# WordPress の配信が抜粋の代わりに付ける定型文 (2026-10-02)。全文取得に失敗して feed の抜粋に
# 落ちると、本文がこの 1 文だけになる。題しか無いのに LLM は手口まで書いた (FDD の実例)
_FEED_BOILERPLATE_RE = re.compile(
    r"The post .{1,400}? (?:appeared first|first appeared) on .{1,160}?$"
    r"|投稿 .{1,400}? は .{1,160}? に最初に表示されました。?$",
    re.IGNORECASE | re.DOTALL,
)

# 薄い本文の関門 (data/eval/p2_report.md §4、2026-10-11 確定)。本文 <600 字の posted 記事の
# title_only (タイトル・日付の繰り返し程度) / media_stub (音声・動画告知のみ) 28% で、
# 要約が 100% (33/33) 作り話だった。条件案 `residual<200 OR keyword_hit` (調整用標本で
# 適合率 88.5%・回収率 69.7%、中身のある記事への誤発火 3/84=3.6%) を決定論の関門として適用する。
# 本文からタイトル文字列を除いた残り字数の上限 (p2_report.md §4 の `residual_chars`)。
_THIN_BODY_RESIDUAL_MAX_CHARS = 200
# 決まり文句 (keyword_hit) を当てる本文の上限。p2/p2b の調整と測定の母集団 (本文 600 字未満、
# 下の THIN_BODY_PROBE_MAX_BODY_CHARS と同じ定義) の外には当てない
_THIN_BODY_KEYWORD_MAX_BODY_CHARS = 600
# 媒体の決まり文句 (p2_report.md §4 の `keyword_hit`)。英語は語境界つき、日本語は部分一致。
_MEDIA_STUB_KEYWORDS_EN: tuple[str, ...] = (
    "Listen",
    "Watch",
    "Video",
    "Podcast",
    "Webinar",
    "Register",
    "RSVP",
    "Livestream",
    "Replay",
)
_MEDIA_STUB_PATTERN_EN: re.Pattern[str] = re.compile(
    r"\b(?:" + "|".join(_MEDIA_STUB_KEYWORDS_EN) + r")\b", re.IGNORECASE
)
_MEDIA_STUB_KEYWORDS_JA: tuple[str, ...] = (
    "視聴",
    # 「配信」は外した (2026-10-30): パッチの配信・メール配信サービス等の事案の記事に当たり、
    # 600 字未満の 15 件中 約 13 件が実在の事案・脆弱性の記事だった
    "ポッドキャスト",
    "登壇",
    "参加申込",
    "お申し込み",
    "ウェビナー",
)
# ブロック画面は短い。長い本文中に語句が出ても記事本文 (例: Cloudflare についての記事) とみなす
_BLOCK_PAGE_MAX_LEN = BLOCK_PAGE_MAX_LEN


class DegenerateBodyError(Exception):
    """本文が要約に値しない (ブロック画面/極短)。content 起因の恒久 skip。

    ``extraction_reason`` = 全文取得側の失敗理由 (http_error_403/js_challenge/timeout 等、
    _resolve_body 由来)。「なぜ読めない本文になったか」を初回 extract_failed の
    DB 記録まで運ぶ (無いと 取得block/パース不能/閾値棄却 の切り分けが検証不能)。
    """

    def __init__(self, reason: str, *, extraction_reason: str | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.extraction_reason = extraction_reason


def _is_grok_article(article_id: str) -> bool:
    """Grok 発記事 (``article_id`` が ``grok:`` 接頭辞) か。

    本文の性質が短文前提で構造的に異なるため、薄い本文の関門の対象外とする
    (data/eval/p2_report.md §1.1、``src/pipeline/grok_convert.py:_is_grok`` と同じ判定)。
    """
    return article_id.startswith("grok:")


def _residual_chars_after_title(body: str, title: str) -> int:
    """本文からタイトル文字列を除いた残り字数 (p2_report.md §4 の ``residual_chars``)。"""
    text = body or ""
    if title:
        text = text.replace(title, "")
    return len(text.strip())


def _has_media_stub_keyword(body: str) -> bool:
    """媒体の決まり文句 (p2_report.md §4 の ``keyword_hit``) を含むか。"""
    if _MEDIA_STUB_PATTERN_EN.search(body):
        return True
    return any(word in body for word in _MEDIA_STUB_KEYWORDS_JA)


def _is_thin_body(body: str, title: str) -> bool:
    """``residual<200 OR keyword_hit`` (p2_report.md §4、調整用で適合率 88.5%・回収率 69.7%)。

    ``keyword_hit`` は調整した母集団 (本文 600 字未満) の中でだけ当てる (2026-10-30)。
    長さを問わず当てると、本文のどこかに Video / Listen / Register 等が 1 語あるだけの
    長い技術記事まで落ちていた (10-01〜10-30 に 644 件中 448 件が 1500 字超)。
    """
    if _residual_chars_after_title(body, title) < _THIN_BODY_RESIDUAL_MAX_CHARS:
        return True
    if len(body) >= _THIN_BODY_KEYWORD_MAX_BODY_CHARS:
        return False
    return _has_media_stub_keyword(body)


def _degenerate_body_reason(
    body: str, *, title: str = "", article_id: str = "", extraction_reason: str | None = None
) -> str | None:
    """本文が「読めていない」なら理由文字列、健全なら None (決定論)。

    ``title`` / ``article_id`` は薄い本文の関門 (``THIN_BODY_GATE``、既定 off) にのみ使う —
    既存の block_page/body_too_short/feed_boilerplate 判定は従来どおり ``body`` だけで決まる。
    """
    text = (body or "").strip()
    match = _FEED_BOILERPLATE_RE.search(text)
    if match and len(text[: match.start()].strip()) < _DEGENERATE_BODY_MIN_CHARS:
        return "feed_boilerplate"
    if len(text) < _DEGENERATE_BODY_MIN_CHARS:
        return f"body_too_short:{len(text)}"
    if is_block_page(text):
        return "block_page"
    # サイトに拒否されている間は feed の概要が唯一の材料なので、短さだけでは落とさない
    # (定型文と極短は上で、中身の有無は 2 段目の THIN_BODY_PROBE が見る)
    if extraction_reason in DENIED_REASONS:
        return None
    if not _is_grok_article(article_id) and _is_thin_body(text, title):
        return "thin_body"
    return None


# 薄い本文の 2 段目判定 (S4、2026-10-11 確定)。決定的な関門 (上の _is_thin_body)
# をすり抜けた短い本文に、生成せず 1 回の前向き計算で P(中身あり) を読む
# (data/eval/s1_report.md の試作 → data/eval/s4_report.md で本番経路の再現測定)。

# 対象は p2/p2b (data/eval/p2_items.json・p2b_items.json) と同じ母集団定義: 本文 600 字未満
# (タイトル除去前の生の字数)。この上限より長い記事はそもそも調整・測定の対象になっていない。
THIN_BODY_PROBE_MAX_BODY_CHARS = 600

# しきい値: p2 (較正、117 件、kuebiko-sft:i58、data/eval/s1_task_a_probe.jsonl の
# source=p2 行) で選んだ値。「中身のある記事 (content) への誤発火 ≤3%」を満たす最大のしきい値
# (0.075 なら 2/84=2.4%、0.080 まで上げると 3/84=3.6% に悪化するため 0.075 で止める)。
# この条件での thin (title_only/media_stub) 側の回収率は 24/33=72.7% (較正用、参考値)。
# p2b (測定用 99 件) での 2 段構成の再現測定は data/eval/s4_report.md。
THIN_BODY_PROBE_THRESHOLD = 0.075


def _thin_body_probe_question(title: str, body: str) -> str:
    """P2 試作 (data/mlx/s1_task_a.py の ``_question``) と同じ問い (再現性のため文面を変えない)。"""
    return (
        "以下はニュース記事のタイトルと本文です。\n\n"
        f"タイトル: {title}\n\n"
        f"本文:\n{body}\n\n"
        "質問: この本文は、記事の中身 (出来事の事実や主張) を具体的に書いているか。"
        "タイトルの繰り返し、音声/動画/イベントの告知、登壇者一覧だけなら No と答える。"
    )


async def _thin_body_probe_reason(
    body: str, *, title: str, article_id: str, config: AppConfig | None
) -> str | None:
    """決定的な関門をすり抜けた短い本文に、logprob 判定 (P(中身あり)) で 2 段目をかける。

    既定 off (``THIN_BODY_PROBE``)。``config`` が無い (呼び出し側が未対応) ときも無効。
    対象は Grok 以外・本文 600 字未満 (p2/p2b と同じ母集団定義) のみ — それ以外は決定的な
    経路のみに委ねる (この関数は補強であって必須経路ではない。``probe_choice`` 自体も通信
    失敗や外部 LLM 割当時に ``None`` を返す設計なので、その場合もここで素通りする)。
    """
    if config is None:
        return None
    text = (body or "").strip()
    if len(text) >= THIN_BODY_PROBE_MAX_BODY_CHARS or _is_grok_article(article_id):
        return None
    probabilities = await probe_choice(
        Step.THIN_BODY_JUDGE,
        _thin_body_probe_question(title, text),
        ("Yes", "No"),
        config=config,
    )
    if probabilities is None:
        return None
    p_content = probabilities.get("Yes")
    threshold = effective_threshold(Step.THIN_BODY_JUDGE, fallback=THIN_BODY_PROBE_THRESHOLD)
    if p_content is None or threshold is None or p_content >= threshold:
        return None  # 表に項が無い (threshold None) ときはこの判定を使わない
    return "thin_body_probe"


def body_source_for_extraction(extraction: ExtractionResult) -> str:
    """成功した抽出の body_source (取得元) を返す。briefing/reprocess で共有 (DRY, B2a)。

    playwright 突破 = playwright_extract、通常 trafilatura = full_extract。この判定を 1 箇所に
    集約し、再取得経路 (reprocess) が主経路と乖離しないようにする。
    """
    return (
        "playwright_extract"
        if extraction.extraction_method == "playwright+trafilatura"
        else "full_extract"
    )


def _resolve_published(article: Article, extraction: ExtractionResult) -> Article:
    """``published`` が代用値の記事に、抽出したページ公開日を充てる (2026-08-16)。

    sitemap(lastmod なし) / HTML 一覧 / Playwright 一覧は取得時点で公開日を知れないため
    取込時刻を入れている。``ContentExtractor`` は ``published_date`` を取っていたが
    **消費者がゼロ (write-only) で、実公開日は捨てられていた**。その結果 published_at =
    取込時刻となり、何年も前の記事が「今日」として台帳・地図・ブリーフに載っていた。

    実公開日が判った時点で置き換え、旗を下ろす。抽出が日付を取れなければ代用値のまま
    (旗も立てたまま) にして、「判らない」を「今日」と偽らない。

    ⚠ **抽出日付を無条件に信じない** — 実測で Push Security の記事が 1,863 日前と
    抽出された (ページ内の著作権表記等の誤読とみられる)。誤った日付を書くと記事が
    時間軸の遥か下に沈んで実質消えるため、妥当性を外れた値は棄却して代用値のまま残す。
    「判らない」を保つ方が、確信をもって誤るより後段が扱いやすい。
    """
    if not article.published_is_placeholder:
        return article
    extracted = extraction.published_date
    if extracted is None:
        return article
    resolved = extracted if extracted.tzinfo else extracted.replace(tzinfo=UTC)
    if not _is_plausible_published(resolved, article.published):
        _log.warning(
            "published_date_rejected",
            article_id=article.id,
            extracted=resolved.isoformat(),
            fallback=article.published.isoformat(),
        )
        return article
    return article.model_copy(
        update={
            "published": resolved,
            "published_is_placeholder": False,
            "published_source": PUBLISHED_SOURCE_PAGE,
        }
    )


def _is_plausible_published(extracted: datetime, ingested_at: datetime) -> bool:
    """抽出した公開日が採用に値するか (2026-08-16)。

    - 未来 (時計ずれ分の猶予を超える) は誤り。「まだ公開されていない記事」になり
      時間窓やソートから外れる
    - 取込時刻より ``MAX_BACKDATE_DAYS`` 以上前は誤読を疑う。placeholder が付くのは
      一覧/sitemap 由来で、一覧は新着しか載せないため大きく遡ることは通常ない
    """
    if extracted > ingested_at + FUTURE_TOLERANCE:
        return False
    return extracted >= ingested_at - timedelta(days=MAX_BACKDATE_DAYS)


def _resolve_body(article: Article, extraction: ExtractionResult) -> tuple[str, str, str | None]:
    """抽出本文 / 失敗時の summary_html フォールバックを決定する。

    戻り値 = (body, body_source, extraction_failure_reason)。body_source は下流の
    監査・切り株再取得キューの SSoT。全文失敗→feed 抜粋 fallback は無音でなく
    body_source='feed_summary' + failure_reason で構造化して残す
    (docs/body_extraction_and_entity_integrity_redesign.md §2.1)。
    """
    if extraction.success and extraction.text.strip():
        return extraction.text, body_source_for_extraction(extraction), None
    fallback = _strip_html(article.summary_html)
    if extraction.failure_reason in DENIED_REASONS:
        fallback = _FEED_BOILERPLATE_RE.sub("", fallback.strip()).strip()
    _log.info(
        "extraction_fallback_to_summary_html",
        article_id=article.id,
        extraction_reason=extraction.failure_reason,
        fallback_length=len(fallback),
    )
    return fallback, "feed_summary", extraction.failure_reason


def _victim_country_iso_for_axes(raw: str | None) -> str:
    """軸の対象判定 (``AXES_LOW_JP_BREACH``) 用の被害国 ISO。low でなければ使わないので
    旗 0 では正規化しない (従来の処理に何も足さない)。失敗は ""。"""
    from src.cti.importance_v2_inline import low_jp_breach_mode

    if not raw or low_jp_breach_mode() == "0":
        return ""
    try:
        from src.cti.taxonomy_normalizer import load_normalizer

        iso, _ = load_normalizer().normalize_country(raw)
    except Exception:  # noqa: BLE001 — 判定の材料が取れなければ対象外 (従来どおり)
        return ""
    return iso or ""


def _fill_victim_country(
    summary: SummaryOutput,
    title: str,
    country_iso: str | None,
    country_raw: str | None,
    *,
    article_id: str,
) -> tuple[str | None, str | None]:
    """LLM が被害国を出さなかった行を決定論の規則で埋める (2026-11-28 確定)。"""
    from src.cti.victim_country_fill import (
        INFERRED_RAW_PREFIX,
        get_org_history,
        infer_victim_country,
    )

    if country_iso or country_raw:
        return country_iso, country_raw
    fill = infer_victim_country(
        article_type=summary.article_type,
        category=summary.category,
        victim_orgs=summary.victim_orgs or [],
        title=title,
        summary=summary.summary or "",
        org_history=get_org_history(),
    )
    if fill is None:
        return country_iso, country_raw
    _log.info(
        "victim_country_fill",
        iso=fill.iso,
        rule=fill.rule,
        article_id=article_id,
    )
    return fill.iso, f"{INFERRED_RAW_PREFIX}{fill.rule}"


def _final_pmesii_axes(
    merged: list[str],
    *,
    sector_canonical: str | None,
    title: str,
    summary_text: str,
) -> list[str]:
    """PMESII 軸の最終確定 (2026-07-16 監査対処): T 廃止 + I-infra 決定論フロア。

    - T (Time) 軸は廃止 — 付与率 ~30% で弁別力がなく、6 週間の沈黙に誰も気づかなかった
      (時間次元は event_date / compromise_date が一級フィールドとして担う)。DB 列は
      履歴保全のため残すが新規には書かない。
    - I-infra は NISC セクター写像 (SSoT: nisc_sectors.nisc_sector_for、canonical +
      キーワード層) の決定論フロアで補強 — LLM 供給が枯れても重要インフラ該当は落ちない。
    """
    from src.cti.nisc_sectors import nisc_sector_for

    axes = [a for a in merged if a != "T"]
    if "I-infra" not in axes and nisc_sector_for(sector_canonical, title, summary_text):
        axes.append("I-infra")
    return axes


def log_summary_output_shape(
    summary: SummaryOutput,
    *,
    article_id: str | None,
    model: str,
    denied: bool,
    attempts: int,
    cap_hit: bool,
    max_tokens: int,
    raw_chars: int = 0,
    ws_chars: int = 0,
) -> dict[str, object]:
    """LM-01: 要約出力の形を数値と列挙だけでログに出す (本文・文言は一切出さない)。"""
    from src.pipeline.summary import SummaryEvidenceOutput

    if raw_chars > 0:
        effective_raw = raw_chars
        effective_ws = ws_chars
    else:
        dumped = summary.model_dump_json()
        effective_raw = len(dumped)
        effective_ws = sum(1 for ch in dumped if ch.isspace())
    ws_ratio = round(effective_ws / max(effective_raw, 1), 4)

    if isinstance(summary, SummaryEvidenceOutput):
        ev = summary.mitre_evidence
        n_mitre_ev = len(ev)
        len_mitre_ev = sum(len(json.dumps(e.model_dump(), ensure_ascii=False)) for e in ev)
    else:
        n_mitre_ev = 0
        len_mitre_ev = 0

    fields: dict[str, object] = {
        "article_id": article_id or "",
        "model": model,
        "denied": denied,
        "attempts": attempts,
        "cap_hit": cap_hit,
        "max_tokens": max_tokens,
        "raw_chars": effective_raw,
        "ws_ratio": ws_ratio,
        "len_title_ja": len(summary.title_ja or ""),
        "len_bluf": len(summary.bluf or ""),
        "len_summary": len(summary.summary or ""),
        "len_analyst_note": len(summary.analyst_note or ""),
        "len_remediation": len(summary.remediation or ""),
        "n_iocs": len(summary.iocs or []),
        "n_mitre": len(summary.mitre_techniques or []),
        "n_malware": len(summary.malware_families or []),
        "n_tools": len(summary.tools or []),
        "n_victim_orgs": len(summary.victim_orgs or []),
        "n_countries": len(summary.involved_countries or []) + (1 if summary.victim_country else 0),
        "n_pmesii": len(summary.pmesii_axes or []),
        "n_mitre_evidence": n_mitre_ev,
        "len_mitre_evidence": len_mitre_ev,
        "len_routing_flags": len(json.dumps(summary.routing_flags or {}, ensure_ascii=False)),
        "len_diamond": len(json.dumps(summary.diamond or {}, ensure_ascii=False)),
    }
    _log.info("summary_output_shape", **fields)
    return fields


async def _summarize_without_runaway(
    llm: LLMClient, prompt: str, *, think: bool, url: str
) -> SummaryOutput:
    """要約を作り、暴走 (同じ文・同じ要素の繰り返し) なら 1 回だけ作り直す (2026-09-27)。

    作り直しても暴走したら繰り返しを畳んで使う。検出と修復は src/pipeline/summary_runaway.py。
    """
    from src.pipeline.summary import summary_schema_for
    from src.pipeline.summary_repetition import RETRY_TEMPERATURE_DELTA
    from src.pipeline.summary_runaway import repair, runaway_reasons
    from src.tools.llm_client import DEFAULT_TEMPERATURE

    schema = summary_schema_for(getattr(llm, "model", ""))
    summary: SummaryOutput = await llm.generate_structured(prompt, schema=schema, think=think)
    reasons = runaway_reasons(summary)
    if not reasons:
        return summary
    _log.warning("summary_runaway_retry", url=url, reasons=reasons, model=getattr(llm, "model", ""))
    retried: SummaryOutput = await llm.generate_structured(
        prompt,
        schema=schema,
        think=think,
        temperature=DEFAULT_TEMPERATURE + RETRY_TEMPERATURE_DELTA,
    )
    still = runaway_reasons(retried)
    if not still:
        return retried
    _log.warning("summary_runaway_repaired", url=url, reasons=still)
    return repair(retried)


async def _guard_repetition(
    summary: SummaryOutput, llm: LLMClient, prompt: str, *, think: bool, article_id: str | None
) -> SummaryOutput:
    """自由文欄の同じ文の繰り返しの関門 (SUMMARY_REPETITION_GUARD、既定 shadow)。"""
    from src.pipeline.summary import summary_schema_for
    from src.pipeline.summary_repetition import guard_summary_repetition
    from src.tools.llm_client import DEFAULT_TEMPERATURE

    schema = summary_schema_for(getattr(llm, "model", ""))

    async def _regenerate(temperature: float) -> SummaryOutput:
        out: SummaryOutput = await llm.generate_structured(
            prompt, schema=schema, think=think, temperature=temperature
        )
        return out

    return await guard_summary_repetition(
        summary,
        _regenerate,
        base_temperature=DEFAULT_TEMPERATURE,
        article_id=article_id,
        model=getattr(llm, "model", ""),
    )


def _guard_meta_sentences(summary: SummaryOutput, *, article_id: str) -> SummaryOutput:
    """重要度の理由づけ (メタ文) を要約・BLUF から決定論で削る (常時 ON)。"""
    from src.pipeline.summary_meta import find_meta_sentences, strip_meta_sentences

    found = {k: len(find_meta_sentences(getattr(summary, k) or "")) for k in ("summary", "bluf")}
    if not any(found.values()):
        return summary
    _log.info("summary_meta_sentence", article_id=article_id, **found)
    update = {k: strip_meta_sentences(getattr(summary, k)) for k, n in found.items() if n}
    return summary.model_copy(update=update)


def _build_briefing(
    article: Article,
    summary: SummaryOutput,
    *,
    merged_iocs: list[str] | None = None,
    merged_techniques: list[str] | None = None,
    detected_actors: list[str] | None = None,
    detected_actor_ids: list[str] | None = None,
    detected_actor_nations: list[str] | None = None,
    detected_actor_matches: list[list[str]] | None = None,
    is_ransomware: bool = False,
    body_text: str = "",
    brief_count_24h: int = 0,  # Phase 5T-V: R6 cap 判定 snapshot (本番のみ非ゼロ)
    provisional_actor_candidates: list[dict[str, str]] | None = None,
    body_source: str = "unknown",
    extraction_failure_reason: str | None = None,
    trust_input_title: bool = True,
    severity_axes: Mapping[str, str] | None = None,
    severity_axes_model: str = "",
    linked_context: str | None = None,
) -> BriefingMessage:
    metadata: dict[str, object] = {
        "feed_url": article.feed_url,
        "published": article.published.isoformat(),
        # Discord embed 側で <t:UNIX:R> / embed.timestamp に使う
        "received_at": article.published.isoformat(),
    }
    # Phase 5E: 原タイトル (英語のことが多い) は metadata に保持し検索性を担保
    if article.title:
        metadata["original_title"] = article.title
    if detected_actors:
        metadata["detected_actors"] = detected_actors
    # Phase 4.5: STIX bundle 添付用に actor.id (canonical 名) も保持
    if detected_actor_ids:
        metadata["detected_actor_ids"] = detected_actor_ids
    # 語彙拡張 ①-c: 検出アクターの nation (routing/PIR の actor_nation 条件で参照)
    if detected_actor_nations:
        metadata["detected_actor_nations"] = detected_actor_nations
    # F5 alias 使用統計: [actor_id, ヒット名] の対 (persistence が actor_alias_usage へ記録)
    if detected_actor_matches:
        metadata["detected_actor_matches"] = detected_actor_matches
    # Actor Recall Layer (Part C2): 新興アクター候補 (暗定)。_persist_article_entities が
    # actor_provisional entity として永続化し、裏取り後に proposal キューへ集計する。
    if provisional_actor_candidates:
        metadata["provisional_actor_candidates"] = provisional_actor_candidates
    # ランサム識別 (category 直交フラグ): 攻撃者が ransom_group のとき true。
    # 地図の「ランサム/その他」分割に使う。breach/malware 等の category は保持する。
    if is_ransomware:
        metadata["is_ransomware"] = True
    # Phase 5K: article_type を metadata に保存 (router の signal 抽出で使用)
    metadata["article_type"] = summary.article_type
    # Phase 5L-3: LLM が出した routing_flags も metadata に保存 (router で primary 信号として使う)
    # editorial_stance は top-level (emission 安定) を優先し routing_flags に注入 (下流は不変)。
    _rf = dict(summary.routing_flags or {})
    if summary.editorial_stance and summary.editorial_stance != "unknown":
        _rf["editorial_stance"] = summary.editorial_stance
    if _rf:
        metadata["routing_flags"] = _rf

    # Phase H: PMESII-PT 軸 + Diamond victim を metadata に保存 (V1/V2/V3 で利用)。
    # LLM 判定 + feed/category default mapping を union (Recall 重視)。
    from src.cti.involved_country_gate import filter_involved_countries
    from src.cti.taxonomy_normalizer import load_normalizer as _load_taxonomy_normalizer
    from src.cti.victim_country_gate import should_drop_victim_country

    _taxonomy = _load_taxonomy_normalizer()
    merged_axes = _taxonomy.merge_axes(
        llm_axes=list(summary.pmesii_axes or []),
        feed_title=article.feed_title or "",
        category=summary.category,
    )
    sector_canonical, sector_raw = _taxonomy.normalize_sector(summary.victim_sector)
    country_iso, country_raw = _taxonomy.normalize_country(summary.victim_country)
    # 被害国の過剰付与対策 (2026-10-10 監査): advisory/press/research/opinion/tutorial
    # は被害組織が無いインシデントでない記事。発行元の国 (CISA→US、BSI→DE 等) を
    # 被害国と誤認する例が多かったため、被害組織名が無いときは落とす
    # (誤った国名より欠落の方が許容できる判断、rollback=VICTIM_COUNTRY_GATE=0)。
    # 案 A (VICTIM_COUNTRY_GATE_KEYWORD、既定 on、2026-10-11): 被害組織名があっても
    # 本文+要約に侵害・攻撃の語彙 (事故由来の漏えいの語を含む) が無ければなお落とす。
    # JP (victim_country_iso) の行は語の関門の対象外 (gate 内部で判定、回収率優先)。
    if should_drop_victim_country(
        summary.article_type,
        summary.victim_orgs or [],
        body_text=f"{body_text}\n{summary.summary or ''}",
        victim_country_iso=country_iso,
    ):
        country_iso, country_raw = None, None
    # 取りこぼしの補完 (VICTIM_COUNTRY_FILL、既定 shadow、2026-10-22): LLM が国を出さなかった
    # 速報のサイバー記事に、確実な根拠 (日本の法人格・開示文の定型・過去の同一組織) がある
    # ときだけ国を足す。shadow は埋める値をログに出すだけ。raw には出所 (inferred:規則) を残す。
    # 取得拒否記事は見出し+概要に無い被害国を推測で補わない。
    if extraction_failure_reason not in DENIED_REASONS:
        country_iso, country_raw = _fill_victim_country(
            summary, article.title or "", country_iso, country_raw, article_id=article.id
        )
    else:
        from src.pipeline.denied_body_grounding import fill_denied_victim_country

        country_iso, country_raw = fill_denied_victim_country(
            summary,
            article.title or "",
            body_text,
            country_iso,
            country_raw,
            article_id=article.id,
        )
    # 状態分離監査 2026-07-16: T 軸は廃止 (書かない)、I-infra は NISC 写像の決定論
    # フロアで補強する (決定論供給は枯れない — feed_default だけが生き残った実測の一般化)。
    merged_axes = _final_pmesii_axes(
        merged_axes,
        sector_canonical=sector_canonical,
        title=article.title or "",
        summary_text=summary.summary or "",
    )
    if merged_axes:
        metadata["pmesii_axes"] = merged_axes
    if sector_canonical or sector_raw:
        metadata["victim_sector_canonical"] = sector_canonical
        metadata["victim_sector_raw"] = sector_raw
    if country_iso or country_raw:
        metadata["victim_country_iso"] = country_iso
        metadata["victim_country_raw"] = country_raw
    # 被害国スコープ (監査 2026-08-01 ⑥): ISO2 に解決できない "global"/"EU"/複数国は
    # scope として保持 (従来は正規化器が黙って捨てて iso=NULL 落ちしていた —
    # briefing/summarizer.j2 が指示している語彙なのに受け皿が無かった断線)。
    country_scope: str | None = None
    if country_iso is None and country_raw:
        country_scope, _scope_isos = _taxonomy.normalize_country_scope(country_raw)
        if country_scope:
            metadata["victim_country_scope"] = country_scope
        if _scope_isos:
            # 複数国列挙の構成国は involved_country として保存 (被害国は関与国でもある。
            # 既存の分解パターン :449-458 と同じ消費者に流す)
            _prev_isos = metadata.get("involved_country_isos")
            _cur = [str(x) for x in _prev_isos] if isinstance(_prev_isos, list) else []
            for _iso in _scope_isos:
                if _iso not in _cur:
                    _cur.append(_iso)
            metadata["involved_country_isos"] = _cur
    # #7: 被害都市 (明示時のみ)。entity_type='victim_city' で永続化し都市レベル geocode の対象に。
    if summary.victim_city and summary.victim_city.strip():
        metadata["victim_city"] = summary.victim_city.strip()
    # 地政学情勢ブリッジ: 関与国を ISO 正規化 (未知/重複は捨てる)。_persist_article_entities が
    # entity_type='involved_country' で保存し、actor.nation 経由のサイバー↔地政学相関に使う。
    if summary.involved_countries:
        _seen_iso: set[str] = set()
        _isos: list[str] = []
        for c in summary.involved_countries:
            iso, _raw = _taxonomy.normalize_country(str(c))
            if iso and iso.lower() not in _seen_iso:
                _seen_iso.add(iso.lower())
                _isos.append(iso)
        # 付けすぎの関門 (2026-10-12): サイバー系カテゴリは空に、4 件目以降は本文で
        # 言及の薄い国を落とす (適合率 69%→87%、回収率 94%→82%、正解集 150 件)。
        # rollback=INVOLVED_COUNTRY_GATE=0 / shadow は落とす国をログに出すだけ。
        if _isos:
            _kept = filter_involved_countries(
                _isos,
                summary.category,
                f"{article.title or ''}\n{body_text}\n{summary.summary or ''}",
            )
            if _kept != _isos:
                _log.info(
                    "involved_country_gate",
                    dropped=[iso for iso in _isos if iso not in _kept],
                    category=summary.category,
                )
                _isos = _kept
        if _isos:
            metadata["involved_country_isos"] = _isos
    # Phase 2 (geo-map): 被害組織名 (実際に攻撃された組織のみ)。後続の
    # _persist_article_entities が entity_type='victim_org' で保存し、地図 geocode の対象にする。
    if summary.victim_orgs:
        # 空白除去 + 重複除去 (順序保持)、空文字は捨てる
        _seen_org: set[str] = set()
        _orgs: list[str] = []
        for o in summary.victim_orgs:
            v = str(o).strip()
            if v and v.lower() not in _seen_org:
                _seen_org.add(v.lower())
                _orgs.append(v)
        if _orgs:
            metadata["victim_orgs"] = _orgs
    # Phase Diamond: Capability 軸の構造化フィールド (malware_family / tool)
    # 後続の _persist_article_entities が metadata から拾って article_entities に保存
    if summary.malware_families:
        metadata["malware_families"] = list(summary.malware_families)
    if summary.tools:
        metadata["tools"] = list(summary.tools)
    # Phase Diamond-Axes: Diamond Model の 2 meta-feature 軸を LLM 出力から正規化して保存。
    # socio_political(intent/rationale/confidence) = Adversary⇄Victim、
    # technical = Capability⇄Infrastructure。永続化は add_article 経路 (articles 列)。
    from src.cti.diamond_model import parse_diamond_axes

    diamond_axes = parse_diamond_axes(summary.diamond)
    if diamond_axes.socio_political.intent != "unknown":
        metadata["socio_political_intent"] = diamond_axes.socio_political.intent
        metadata["intent_confidence"] = diamond_axes.socio_political.confidence
        if diamond_axes.socio_political.rationale:
            metadata["socio_political_rationale"] = diamond_axes.socio_political.rationale
        metadata["socio_political_confidence"] = diamond_axes.socio_political.confidence
    # P4: 対処 (CoA)。本文明示のみ (LLM 指示側で一般論創作を禁止)。
    # 監査 2026-07-05 P1: 96fde6c のインデント混入 (rationale/confidence が remediation
    # 存在時のみ永続化される退行) を復元 — rationale は intent 判定に付随する。
    if summary.remediation and summary.remediation.strip():
        # 順序が肝: JSON 流入を切る → sanitize → 切り詰め。
        # 切り詰めを先にすると署名 (`"article_type": …`) が切断面で壊れて検知できず、
        # sanitize を先にするとタグ途中で切れた断片 `</d` が残る。
        metadata["remediation"] = sanitize_for_display(cut_json_tail(summary.remediation)).strip()[
            :300
        ]
    if diamond_axes.technical:
        metadata["technical_axis_summary"] = diamond_axes.technical
    # LLM 自由記述の HTML 残渣を一括除去 + 未登録キーの検出 (2026-08-15)。
    # title/summary/analyst_note は上で個別 sanitize 済だが、後から増えた
    # metadata 側の自由記述 (remediation 等) が漏れ、本文末尾の閉じタグ列
    # (`</p></div>...`) を LLM が引きずった値が UI に露出していた。
    # 個別追加は同じ漏れを繰り返すため、(1) 既知キーを SSoT として一括 sanitize し、
    # (2) **全 metadata 文字列を事後検証**して漏れたキーを名指しで警告する。
    # (2) が無いと「新しい自由記述キーを足したが SSoT 登録を忘れた」を誰も検知できない。
    # JSON 流入 (2026-08-18): LLM が文字列を閉じ損ねると後続フィールドの JSON が値に
    # 流れ込む。HTML 残渣と同じく **一括で** 落とす — 個別対応は必ず漏れる。
    for _key in LLM_FREE_TEXT_METADATA_KEYS:
        _val = metadata.get(_key)
        if isinstance(_val, str) and _val:
            if has_json_tail(_val):
                _log.warning("llm_json_tail_cut", article_id=article.id, field=_key)
                _val = cut_json_tail(_val)
            metadata[_key] = sanitize_for_display(_val)
    _tail_keys = [k for k, v in metadata.items() if isinstance(v, str) and has_json_tail(v)]
    if _tail_keys:
        # 一括除去を通したのに残っている = SSoT (LLM_FREE_TEXT_METADATA_KEYS) の登録漏れ。
        _log.warning("llm_json_tail_residue", article_id=article.id, keys=_tail_keys)
    _residue_keys = [k for k, v in metadata.items() if isinstance(v, str) and has_html_residue(v)]
    if _residue_keys:
        _log.warning(
            "metadata_html_residue_detected",
            article_id=article.id,
            keys=_residue_keys,
            hint="LLM_FREE_TEXT_METADATA_KEYS への登録漏れ、または sanitizer の不足",
        )
    # 時間軸レイヤ b/c: 事象発生日 / 基準 / 侵害開始日 (報道時刻と分離)。報道日 +1d を上限に
    # 検証し、偽の日付は捨てる。reference = published or now (事象は報道後に起きえない)。
    _ref_dt = article.published or datetime.now(UTC)
    _ref_date = _ref_dt.date() + timedelta(days=1)
    _ev, _basis, _comp = _normalize_temporal(
        summary.event_date,
        summary.event_date_basis,
        summary.compromise_date,
        reference=_ref_date,
    )
    # T8: 発表の出所の記事で LLM が日付を出さなかったら、決定論の規則が報道日 + disclosed を付ける
    # (EVENT_DATE_SOURCE_RULE_ONLY、既定 0)。出所の判定はこの規則が唯一の出どころ。
    # 取得拒否記事は報道日で発生日を推測補完しない。
    if extraction_failure_reason in DENIED_REASONS:
        _rule_filled = False
    else:
        _ev, _basis, _rule_filled = apply_source_rule_event_date(
            _ev,
            _basis,
            report_date=report_date_jst(min(_ref_dt, datetime.now(UTC))),
            article_id=str(getattr(article, "id", "") or ""),
            article_type=summary.article_type,
            category=summary.category,
            feed_title=article.feed_title,
            feed_url=article.feed_url,
            account_class=article.account_class or None,
        )
    if _ev:
        metadata["event_date"] = _ev
        # 発表そのものが出来事の種別 (当局の発表・流出サイト・勧告) は reported → disclosed。
        _basis = resolve_publication_basis(
            _basis,
            article_type=summary.article_type,
            category=summary.category,
            feed_title=article.feed_title,
            feed_url=article.feed_url,
            account_class=article.account_class or None,
        )
        if _basis:
            metadata["event_date_basis"] = _basis
        _precision = event_date_precision(_ev if _rule_filled else summary.event_date, _ev, _basis)
        if _precision:
            metadata["event_date_precision"] = _precision
    elif _basis == "relative":
        # 相対表現だけで日付が定まらない記事も basis/precision を残す
        metadata["event_date_basis"] = _basis
        metadata["event_date_precision"] = event_date_precision(None, None, _basis)
    if _comp:
        metadata["compromise_date"] = _comp
    # Phase 5L-4: dedup_key を計算して metadata に保存 (ch 横断 dedup / クラスタリング用)
    from src.cti.dedup_key import compute_dedup_key
    from src.cti.llm_routing_flags import parse_routing_flags

    llm_flags_for_key = parse_routing_flags(summary.routing_flags or {})
    body_first = (body_text or "")[:200]
    dedup_key_value = compute_dedup_key(
        llm_key=llm_flags_for_key.dedup_key,
        title=article.title or summary.title_ja,
        body_first_line=body_first,
        article_id_fallback=article.id,
    )
    if dedup_key_value:
        metadata["dedup_key"] = dedup_key_value
    # Phase Diamond L2: trafilatura 取得本文を metadata に渡して post 後に articles.body へ保存。
    # 上限は保存 ⊇ 検出を保証する MAX_STORED_BODY_CHARS (2026-08-06 に 20k → 100k、
    # body_limits.py 参照)。
    if body_text:
        metadata["_article_body"] = body_text[:MAX_STORED_BODY_CHARS]
    # 本文完全性 (2026-07-27): body の由来と全文取得失敗理由を persistence へ渡す
    # (update_article_body の source 引数 = body_source 列の SSoT)。
    metadata["_article_body_source"] = body_source
    # Grok の外部リンク先の取得結果 (JSON)。articles.linked_context へ保存する (body とは別の由来)
    if linked_context:
        metadata["_linked_context"] = linked_context
    if extraction_failure_reason:
        metadata["_extraction_failure_reason"] = extraction_failure_reason
    if extraction_failure_reason in DENIED_REASONS:
        metadata["_article_body_unavailable"] = True
    # Phase 5J-2: 日本語訳タイトル採用ロジック (Phase 5E の改修)
    title_translated = (summary.title_ja or "").strip()
    # タイトルを持たない source (X/Grok) は ``title`` が投稿本文の先頭でしかないので、
    # 日本語であっても原題を使わない。使うと本文がそのまま見出しになる
    # (2026-08-24 実測: x.com 記事 913 件のうち 286 件 = 31% がこの状態だった)。
    if getattr(article, "has_title", True) and _has_japanese_kana(article.title):
        display_title = article.title
    else:
        display_title = title_translated or article.title
        # 接地検証 (監査 2026-08-01): 生成見出しが原文に無い固有名詞 (英字) を含む
        # なら幻覚の疑い → 原題へ fallback (alert の信頼性優先。無関係 3 記事が
        # 同一幻覚見出しで 3 連投された事象の再発防止)。
        if title_translated:
            from src.pipeline.summary import ungrounded_title_tokens
            from src.pipeline.title_translation import title_grounding_policy

            _base_fallback_ok = bool(getattr(article, "has_title", True)) and bool(
                (article.title or "").strip()
            )
            _grounding, _fallback_ok = title_grounding_policy(
                article_title=article.title or "",
                title_translated=title_translated,
                feed_title=article.feed_title or "",
                body_head=body_text[:5000],
                summary_text=summary.summary or "",
                trust_input_title=trust_input_title,
                base_fallback_ok=_base_fallback_ok,
            )
            _bad_tokens = ungrounded_title_tokens(title_translated, _grounding)
            if _bad_tokens:
                _log.warning(
                    "title_grounding_failed",
                    article_id=article.id,
                    ungrounded=_bad_tokens[:5],
                    fell_back=_fallback_ok,
                )
                if _fallback_ok:
                    display_title = article.title
    # Phase 5L-2: 表示用テキスト sanitize (二重防御)
    # feed の summary_html や LLM 出力に紛れる HTML タグ (例: </td>) や
    # HTML エンティティを除去。LLM 翻訳が元タイトルの HTML を引きずるケースを
    # 観測したため post-LLM にも適用する (import は module-level に統一 — 関数内 import は
    # 同名の module-level 束縛を隠し UnboundLocalError を招く)。
    display_title = sanitize_for_display(display_title, max_length=120, collapse_whitespace=True)
    # summary / analyst_note も自由記述なので JSON 流入の対象 (metadata 経由ではないため
    # 上の一括処理に載らない — ここで同じ順序 (切る → sanitize) を通す)。
    summary_sanitized = sanitize_for_display(cut_json_tail(summary.summary))
    summary_clean = cut_repetition_tail(summary_sanitized)
    if len(summary_clean) < len(summary_sanitized):
        _log.warning(
            "summary_repetition_tail_cut",
            article_id=article.id,
            before_len=len(summary_sanitized),
            after_len=len(summary_clean),
        )
    analyst_note_clean = _clean_analyst_note(summary.analyst_note)
    # Phase B-cal2: vulnerability/advisory の high を悪用シグナル不在なら medium に降格。
    capped_importance = _cap_vuln_importance(
        summary.importance,
        summary.category,
        display_title,
        summary_clean,
        (body_text or "")[:3000],
        reference=article.published.date() if article.published else None,
    )
    if capped_importance != summary.importance:
        _log.info(
            "importance_capped",
            article_id=article.id,
            category=summary.category,
            from_=summary.importance,
            to=capped_importance,
            reason="no_exploit_signal",
        )
    # まとめ記事 (複数の独立した事案の束) は記事全体として high にしない (見出し判定、上限 medium)。
    _roundup = cap_roundup_importance(
        capped_importance,
        display_title,
        llm_article_type=summary.article_type,
        category=summary.category,
    )
    if _roundup.would_cap:
        _log.info(
            "roundup_importance_capped",
            article_id=article.id,
            title=display_title[:80],
            basis=_roundup.basis,
            mode=CAP_MODE_TITLE,
            applied=_roundup.applied,
        )
    capped_importance = _roundup.importance
    # サイバーでない地政学・政策記事の high は medium まで (2026-10-24、重さは strategic_weight
    # に残る)。IOC / ATT&CK 手法を伴う記事は対象外。
    _geo = cap_geopolitical_importance(
        capped_importance,
        summary.category,
        has_cyber_evidence=bool(
            (merged_iocs if merged_iocs is not None else summary.iocs)
            or (merged_techniques if merged_techniques is not None else summary.mitre_techniques)
        ),
    )
    if _geo.would_cap:
        _log.info(
            "geopolitical_importance_capped",
            article_id=article.id,
            category=summary.category,
            applied=_geo.applied,
        )
    capped_importance = _geo.importance
    # 日本の組織の被害 (速報の情報漏えい・事案) の low は medium まで上げる (2026-11-28、
    # JP_VICTIM_IMPORTANCE_FLOOR=0|shadow|1、docs/replay_prereg/jp_victim_importance_floor.md)。
    _jp = floor_jp_victim_importance(
        capped_importance,
        victim_country_iso=str(metadata.get("victim_country_iso") or ""),
        category=summary.category,
        article_type=summary.article_type,
        title=display_title,
    )
    if _jp.would_floor:
        _log.info(
            "jp_victim_importance_floor",
            article_id=article.id,
            category=summary.category,
            applied=_jp.applied,
        )
    capped_importance = _jp.importance
    # M3b 段1: inline で取った深刻度の軸を metadata に載せる (persistence が
    # set_severity_axes と同じ setter で保存し、毎時の段がこの記事をスキップする)。
    if severity_axes:
        metadata["_severity_axes"] = dict(severity_axes)
        metadata["_severity_axes_model"] = severity_axes_model
    msg = BriefingMessage(
        title=display_title,
        # Phase 5T-O: RSS 経路は 1 記事 = 1 incident で BLUF が title と重複するため廃止。
        # LLM がプロンプト変更後も誤って返した bluf 値は受け取らず空文字で固定。
        bluf="",
        importance=capped_importance,
        category=summary.category,
        summary=summary_clean,
        iocs=merged_iocs if merged_iocs is not None else summary.iocs,
        mitre_techniques=(
            merged_techniques if merged_techniques is not None else summary.mitre_techniques
        ),
        sources=[
            Source(
                title=article.feed_title or "source",
                url=article.url,
                language="auto",
            ),
        ],
        analyst_note=analyst_note_clean,
        metadata=metadata,
    )
    # Phase 5L-1: 共通 routing engine で RoutingDecision を取得し log を出力
    # Phase 5T-V: feed_title + brief_cap snapshot を signal に注入。
    # brief_count_24h は呼び出し側 (run_pipeline) で repo から取得して渡す。
    # 単体 test は default=0 で渡されないため cap 機能 OFF となり既存挙動を維持。
    # Phase B-cal: source-based low_reliability 降格は撤去 (完全 content-based 化)。
    #
    # 2026-10-11: 配信判定の組み立て (extract_signals_from_briefing → _enrich_signals_v2 →
    # route) は decide_channel に 1 箇所へ集約した。本番 (ここ) と再現スクリプト
    # (scripts/m3b_routing_replay.py) の両方がこの関数を呼ぶ — 二重実装で route() 直前の
    # enrich 呼び出しが片方だけ欠落する再発 (v13 alert 0 件の原因) を防ぐため。
    feed_title = article.feed_title or ""
    decision = decide_channel(
        msg,
        body_text=body_text,
        feed_title=feed_title,
        severity_axes=severity_axes,
        article_id=article.id,
        brief_count_24h=brief_count_24h,
    )
    _log.info(
        "routing_decision",
        article_id=article.id,
        source="briefing",
        channel=decision.channel,
        rule_id=decision.rule_id,
        reason=decision.reason,
        signals=decision.signals_snapshot,
    )
    # M3b 段1 (2026-10-10): 新しいルール (M3B_RULES) を同じ signals で shadow 評価し、
    # 本番の決定 (decision、v12 現行ルール) と並べて記録する材料を作る。投稿先は
    # decision のまま変えない。失敗しても本処理 (投稿) を止めない。
    # shadow 記録専用の base signals (decide_channel の内部計算とは独立 — v13 enrich 前の値を
    # _build_routing_v2_shadow_metadata 内部で replace するため)。
    from src.cti.routing_signals import extract_signals_from_briefing

    base_signals = extract_signals_from_briefing(
        msg,
        body_text=body_text,
        feed_title=feed_title,
        brief_count_24h_snapshot=brief_count_24h,
    )
    shadow_metadata = _build_routing_v2_shadow_metadata(
        signals=base_signals,
        decision=decision,
        msg=msg,
        body_text=body_text,
        feed_title=feed_title,
        severity_axes=severity_axes,
        importance=capped_importance,
        article_id=article.id,
    )
    new_metadata = {
        **msg.metadata,
        "target_channel": decision.channel,
        "routing_reason": decision.reason,
        "routing_rule_id": decision.rule_id,
        **shadow_metadata,
    }
    return msg.model_copy(update={"metadata": new_metadata})


def decide_channel(
    msg: BriefingMessage,
    *,
    body_text: str,
    feed_title: str,
    severity_axes: Mapping[str, str] | None,
    article_id: str,
    brief_count_24h: int = 0,
) -> RoutingDecision:
    """``BriefingMessage`` から配信先を決める唯一の入口 (2026-10-11)。

    ``extract_signals_from_briefing`` (基本シグナル抽出) → ``_enrich_signals_v2``
    (v13 が参照する severity/jp/relevant/severity_basis を注入) → ``route`` (決定) の
    並びを 1 箇所に固定する。``_build_briefing`` (本番) と
    ``scripts/m3b_routing_replay.py`` (過去記事での再現) の両方がこの関数を呼ぶこと —
    片方が signals を自前で組み立てると、enrich 呼び出しが一方だけ欠落し得る
    (v13 切替直後に alert が 0 件になった不具合の原因)。
    """
    from src.cti.router import route

    signals = routing_signals_for(
        msg,
        body_text=body_text,
        feed_title=feed_title,
        severity_axes=severity_axes,
        article_id=article_id,
        brief_count_24h=brief_count_24h,
    )
    return route(signals)


def routing_signals_for(
    msg: BriefingMessage,
    *,
    body_text: str,
    feed_title: str,
    severity_axes: Mapping[str, str] | None,
    article_id: str,
    brief_count_24h: int = 0,
) -> RoutingSignals:
    """``decide_channel`` が ``route`` に渡す signals (抽出 → v2 の enrich)。

    つなぎの関門 (``subject_harm_routing``) が同じ signals で配信先を当て直すために分けた。
    影の記録のログは出さない (``decide_channel`` だけが出す)。
    """
    from src.cti.routing_signals import extract_signals_from_briefing

    signals = extract_signals_from_briefing(
        msg,
        body_text=body_text,
        feed_title=feed_title,
        brief_count_24h_snapshot=brief_count_24h,
    )
    return _enrich_signals_v2(
        signals,
        msg=msg,
        body_text=body_text,
        feed_title=feed_title,
        severity_axes=severity_axes,
        article_id=article_id,
    )


def _enrich_signals_v2(
    signals: RoutingSignals,
    *,
    msg: BriefingMessage,
    body_text: str,
    feed_title: str,
    severity_axes: Mapping[str, str] | None,
    article_id: str,
) -> RoutingSignals:
    """v13 のルールが参照する severity / jp / relevant / severity_basis を signals に足す。

    計算に失敗したら元の signals を返す (配信は止めない — 従来の信号で判定される)。
    """
    try:
        from dataclasses import replace

        from src.cti.importance_v2_inline import build_importance_v2_inline

        v2 = build_importance_v2_inline(
            msg=msg,
            body_text=body_text,
            feed_title=feed_title,
            severity_axes=severity_axes,
        )
        enriched = replace(
            signals,
            severity=v2.severity or "",
            severity_basis=v2.severity_basis,
            jp=v2.jp,
            relevant=v2.relevant,
        )
        from src.pipeline.jp_urgent_routing import with_jp_urgent

        return with_jp_urgent(enriched, severity_axes=severity_axes, msg=msg, body_text=body_text)
    except Exception as exc:  # noqa: BLE001 — 配信を止めない
        _log.warning("routing_signals_v2_enrich_failed", article_id=article_id, error=str(exc))
        return signals


def _build_routing_v2_shadow_metadata(
    *,
    signals: RoutingSignals,
    decision: RoutingDecision,
    msg: BriefingMessage,
    body_text: str,
    feed_title: str,
    severity_axes: Mapping[str, str] | None,
    importance: str,
    article_id: str,
) -> dict[str, object]:
    """``_routing_v2_shadow`` metadata キーを組み立てる (失敗しても空 dict、記録のみ)。"""
    try:
        from dataclasses import replace

        from src.cti.importance_v2_inline import build_importance_v2_inline
        from src.cti.router import get_source_quality
        from src.cti.routing_rules import evaluate_routing_rules
        from src.cti.routing_v2 import M3B_RULES

        v2 = build_importance_v2_inline(
            msg=msg,
            body_text=body_text,
            feed_title=feed_title,
            severity_axes=severity_axes,
        )
        signals_v2 = replace(
            signals,
            severity=v2.severity or "",
            severity_basis=v2.severity_basis,
            jp=v2.jp,
            relevant=v2.relevant,
        )
        v2_decision = evaluate_routing_rules(signals_v2, get_source_quality(), {}, rules=M3B_RULES)
        return {
            "_routing_v2_shadow": {
                "old_channel": decision.channel,
                "old_rule_id": decision.rule_id,
                "new_channel": v2_decision.channel if v2_decision is not None else "",
                "new_rule_id": v2_decision.rule_id if v2_decision is not None else "",
                "severity": v2.severity or "",
                "severity_basis": v2.severity_basis,
                "jp": v2.jp,
                "relevant": v2.relevant,
                "importance": importance,
            }
        }
    except Exception as e:  # noqa: BLE001 — shadow 記録の失敗で投稿を止めない
        _log.warning("routing_v2_shadow_build_failed", article_id=article_id, error=str(e))
        return {}
