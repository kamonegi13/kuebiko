"""抽出 fill-rate の供給網ヘルス監査 (有機的結合監査 2026-07-12 の恒久対処 R1)。

「プロンプト/コード変更が抽出フィールドを沈黙崩壊させても数週間気づけない」病理
(intent 2 週間 / technical_axis 2 週間 / event_date 進行中 — すべて発見が人力・偶発)
への常設装置。audit_triage_calibration (importance 較正) と同じ「カテゴリ内で測る」
原則で、全分析列 + 主要 entity_type の週次被覆を監視し、直近週の急落を WARN する。

- 週次ジョブ (weekly-fill-rate-audit、月曜) が前週 vs 過去 4 週中央値で判定し
  ops チャンネルへ必ず 1 通投稿 (「届くこと」自体が監査の生存証明)
- 日次 heartbeat には番兵 3 指標 (intent / technical / event_date) の 7 日被覆を 1 行添付

判定は決定論 (LLM 不使用)。SQL は SQLite/PG 両対応 (substr + EXISTS + CASE WHEN のみ)。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from src.cti.category_scopes import COVERAGE_CYBER as _CYBER
from src.cti.category_scopes import COVERAGE_CYBER_EVENT as _CYBER_EVENT
from src.cti.category_scopes import COVERAGE_VULN as _VULN
from src.logging_config import get_logger
from src.storage.event_time import occurred_date_clause
from src.ui.services.fill_rate_sections import (  # 分離した節 (2026-09-27、名前は再公開)
    _FULL_BODY_COND,
    _actor_skew_lines,
    _eventnews_fidelity_line,
    _scan_duplicate_situations,
    build_duplicate_body_lines,
    detect_duplicate_body_warns,
    fetch_duplicate_body_rows,
)

_log = get_logger(__name__)

# カテゴリ分母の定義は src/cti/category_scopes.py が SSoT (複製を作らない)。

# WARN 判定: 過去週中央値がこの被覆以上のとき (=元々供給がある指標のみ監視)
_BASELINE_MIN_PCT = 10.0
# 直近週が中央値の半分未満に落ちたら WARN
_COLLAPSE_RATIO = 0.5
# 週の母数がこれ未満なら判定しない (ノイズ)
_MIN_WEEK_N = 30
# 比較対象の過去週数
_BASELINE_WEEKS = 4

# 緩慢劣化 (トレンド) 検知 (監査 2026-08-01): collapse 比 0.5 は「基準の 44% 未満」まで
# 沈黙するため、intent cyber 系が 6 週かけて 87%→68% (-20pt) 落ちても検知できなかった。
# 「直近 3 週すべてが遠い基準から -15pt 以上」で WARN する (単発の谷は騒がせない)。
# 基準は直近 3 週を除いた過去週の中央値 — rolling 基準だと基準自体がドリフトに追従して
# しまうため、劣化前の水準を保持する遠い窓で組む。
_DRIFT_RECENT_WEEKS = 3
_DRIFT_BASELINE_MAX_WEEKS = 8
_DRIFT_MIN_DROP_PCT = 15.0


# 撤去済み・恒久停止した shadow 旗の指標 (登録は残すが、週次の急落/劣化 WARN 対象から外す)。
_RETIRED_SHADOW_METRIC_KEYS: frozenset[str] = frozenset(
    {
        "triage_shadow",
        "geo_rescue_learned_shadow",
        "pair_judge_v2_shadow",
    }
)


def _skipped_metric_keys() -> frozenset[str]:
    """週次監査の対象外にする指標 key (撤去済み shadow + 旗 0 で停止中の項目)。"""
    from src.pipeline.briefing import summary_analyst_note_enabled

    if not summary_analyst_note_enabled():
        return _RETIRED_SHADOW_METRIC_KEYS | {"analyst_note"}
    return _RETIRED_SHADOW_METRIC_KEYS


@dataclass(frozen=True)
class FillMetric:
    """監視する抽出指標 1 つ (列 or entity)。"""

    key: str
    label: str
    condition: str  # articles alias `a` に対する SQL boolean 式
    categories: tuple[str, ...] | None  # None = posted 全件
    # 母集団の追加条件 (a に対する SQL boolean 式)。例: X 由来の記事だけ (2026-09-27)。
    # ⚠ LIKE の % は %% と書く (PG のパラメータ付き実行)
    population: str | None = None
    # 母集団の articles.status (既定 posted)。ransomware.live の global 行のように
    # 'collected' でしか存在しない母集団を監視するときだけ変える (2026-11 V1-FILLRATE-POP)。
    status: str = "posted"


# 本文を持たない・持たせない取込経路 (Grok 投稿 / ransomware.live の構造化レジストリ)。
# 全文取得率の母集団から外す (源の別の日次行 fetch_feed_body_health_rows と同じ除外)。
_NON_FEED_BODY_POPULATION = (
    "a.article_id NOT LIKE 'grok:%%'"
    " AND COALESCE(LOWER(a.feed_title), '') NOT IN ('grok', 'ransomware.live')"
)


def _entity_cond(entity_type: str) -> str:
    return (
        "EXISTS (SELECT 1 FROM article_entities e"
        f" WHERE e.article_id = a.article_id AND e.entity_type = '{entity_type}')"
    )


def _entity_cond_any(*entity_types: str) -> str:
    types = ", ".join(f"'{t}'" for t in entity_types)
    return (
        "EXISTS (SELECT 1 FROM article_entities e"
        f" WHERE e.article_id = a.article_id AND e.entity_type IN ({types}))"
    )


# 監視対象の SSoT。**新しい分析列 / entity_type を追加する PR はここにも 1 行追加する**
# (CLAUDE.md §7 の規約)。
METRICS: tuple[FillMetric, ...] = (
    FillMetric(
        # 公開時刻の出どころ (2026-11-28、docs/article_time_contract.md T4)。旧行は NULL
        # (遡及しない) なので導入直後は低く、新規行で 100% に近づくのが正常。低下は
        # 「出どころを付けない経路が増えた」。消費者は記事詳細 API の published_at_source
        "published_at_source",
        "公開時刻の出どころ",
        "a.published_at_source IS NOT NULL",
        None,
    ),
    FillMetric(
        # 分析専用の行 (articles.analysis_only、2026-10-30 GEO_RESCUE_MODE=analysis) の要約。
        # 配信しない行は要約が唯一の読み物 (PIR 評価・台帳・群化の入力) — 欠けたら分析で使えない。
        # 消費者は PIR 評価 (evaluator) と日次の要点の除外 (pir_daily_focus)
        "analysis_only_summary",
        "分析専用の行の要約",
        "a.summary IS NOT NULL AND a.summary <> ''",
        None,
        population="a.analysis_only IS NOT NULL",
    ),
    FillMetric(
        # Grok 投稿が貼った外部リンク先の本文取得 (2026-10-24 GROK_LINK_FETCH)。消費者は
        # GROK_LINK_FETCH=on のときの要約の材料と裏付けの照合範囲。母集団は参考 URL を持つ
        # Grok 投稿 — 低下は「取得が崩れた (SSRF 関門・UA ブロック・予算切れ)」
        "grok_linked_context",
        "Grok の参照先の本文",
        "a.linked_context IS NOT NULL AND a.linked_context LIKE '%%\"ok\": true%%'",
        None,
        population="a.body_source = 'grok' AND a.body LIKE '%%参考 URL:%%'",
    ),
    FillMetric(
        # 常設の問いの根拠の直接/間接の印 (2026-10-22)。被害国から導出するので、被害国が
        # 空だと印が「不明」になる。消費者は posture カードの evidence_proximity_30d。
        # 母集団は常設の問いの根拠になった記事だけ — 低下は「根拠の被害国抽出が崩れた」
        "standing_evidence_victim_country",
        "常設の根拠の被害国",
        "a.victim_country_iso IS NOT NULL AND a.victim_country_iso <> ''",
        None,
        population=(
            "EXISTS (SELECT 1 FROM situation_evidence se WHERE se.article_id = a.article_id"
            " AND se.assigned_by IN ('standing', 'standing_declarative'))"
        ),
    ),
    FillMetric(
        # 記事種別 (event_kind、2026-09-03)。群化 ML の特徴量。判定に使った記事にだけ
        # 付く (遅延分類) ので、母集団全体では低くても正常 — 見るのは急落だけ
        "event_kind",
        "記事種別",
        "EXISTS (SELECT 1 FROM article_kinds k WHERE k.article_id = a.article_id)",
        None,
    ),
    FillMetric(
        # 深刻度の軸 (2026-09-25)。detect ML の特徴量。配信済み high/medium にだけ毎時付ける
        # (low / geo_rescue / duplicate_of は対象外。2026-12-23 に分母を実対象へ正規化)
        "severity_axes",
        "深刻度の軸",
        "EXISTS (SELECT 1 FROM article_severity_axes s WHERE s.article_id = a.article_id)",
        None,
        population="a.importance IN ('high', 'medium')"
        " AND (a.analysis_only IS NULL OR a.analysis_only = '')"
        " AND (a.duplicate_of IS NULL OR a.duplicate_of = '')",
    ),
    FillMetric(
        # s23 本文由来の 5 欄 (2026-10-08、``AXES_FROM_BODY=1`` のときだけ埋まる)。消費者は
        # importance_v2.derive_severity の distribution_compromise 規則 (``.9``)。既定 OFF の
        # 間は 0% が正常 — 見るのはフラグを立てた後の急落だけ
        "axes_distribution_compromise",
        "配布経路の汚染欄 (s23)",
        "EXISTS (SELECT 1 FROM article_severity_axes s WHERE s.article_id = a.article_id"
        " AND s.distribution_compromise IS NOT NULL)",
        None,
    ),
    FillMetric(
        # 消費者: 記事詳細の「被害組織の規模」1 行表示 (articles_feed の victim_size →
        # ArticleReadView。標準・アドバンスドも同じ API 経由)。旧消費者 large_org_disruption
        # (.9) は .12 (P1) で撤去済み。AXES_FROM_BODY が off の間は 0% が正常 (10-24 実測 0/9040)。
        # 深刻さ C の ML 特徴への追加は、欄が埋まって評価標本 (sevc_v5 の 604 件) に 100 件超
        # 揃ってから model_zoo の CV AUC で測る (10-24 時点の重なりは約 40 件で測れない)
        "axes_victim_size",
        "被害組織の規模欄 (s23)",
        "EXISTS (SELECT 1 FROM article_severity_axes s WHERE s.article_id = a.article_id"
        " AND s.victim_size IS NOT NULL)",
        None,
    ),
    FillMetric(
        # 重要度の再設計の記録 (2026-10-03、記録のみ)。2026-10-04 に深刻度の軸の有無を
        # 問わず投稿済み全件を対象化 (「日本との関係」フィルタの母数)。軸は無くても
        # jp/relevant は計算できるため上限は posted 全件 (= severity_axes の充足率に
        # 縛られない)。低いままなら毎時の段 (PER_RUN_LIMIT) が未記録分を消化しきれていない
        "importance_v2",
        "新しい重要度",
        "EXISTS (SELECT 1 FROM article_importance_v2 v WHERE v.article_id = a.article_id)",
        None,
    ),
    FillMetric(
        "intent",
        "intent",
        "a.socio_political_intent IS NOT NULL AND a.socio_political_intent NOT IN ('', 'unknown')",
        None,
    ),
    # 発信者種別 (2026-08-24): Grok/X の account_class の充足率。裏取り内訳の
    # 「著名研究者 / アグリゲータ」表示と tier 判定がこの列に依存する。空のまま
    # 増えていくと X は一律 social に戻り、専門家の一次情報が埋もれる。
    # 母集団は X 由来の記事のみ (非 X は定義上 NULL なので全件で測ると常に低く出る)。
    # ⚠ 2026-09-27 まで母集団の条件が無く、実際は「全記事に占める X の割合」を測っていた
    FillMetric(
        "account_class",
        "発信者種別(X)",
        "a.account_class IS NOT NULL AND a.account_class <> ''",
        None,
        population="a.article_id LIKE 'grok:%%'",
    ),
    # 主題アクター層 (2026-07-17): 取込時判定の実施率 (NULL = 判定が走っていない)。
    # 'none' (評価済み・主題なし) は正常値として被覆に数える — 監視対象は層の死活。
    FillMetric(
        "subject_actor",
        "主題actor評価",
        "a.subject_actor_source IS NOT NULL AND a.subject_actor_source <> ''",
        None,
    ),
    # アクター辞書 D1 (2026-07-26): 主題判定 LLM 層の生入力 (summarizer 出力) の供給監視。
    # 主題 311 件が全て title 層で LLM 層寄与ゼロと判明 — 生出力の充足率を常設監視して
    # 「summarizer が出していない/確度が低い/ゲートで落ちている」を切り分ける。
    # 非 cyber 記事は primary が出なくて正常のため cyber 系のみ対象。
    # C1 (2026-07-27) で judgment_classifier の ungated named_primary_actor 由来に置換し蘇生。
    FillMetric(
        "llm_primary_actor",
        "LLM主題出力",
        "a.llm_primary_actor_raw IS NOT NULL AND a.llm_primary_actor_raw <> ''",
        _CYBER,
    ),
    # 主題判定の根拠文 (2026-08-13 可視化、新分析列の 3 点セット規約): 消費者=記事詳細の
    # 判定根拠表示。プロンプトは「主題なし時は必須」— 供給が枯れると「正しい未帰属」が
    # また取りこぼしと区別できなくなるため充足率を常設監視する。cyber 系のみ対象
    # (判定分類器の走る母集団に合わせる)。
    FillMetric(
        "subject_rationale",
        "主題判定根拠",
        "a.subject_actor_rationale IS NOT NULL AND a.subject_actor_rationale <> ''",
        _CYBER,
    ),
    # 本文完全性 (2026-07-27, docs/body_extraction_and_entity_integrity_redesign.md §2.3):
    # 全文取得の成功率を常設監視。切り株 (feed_summary) が「生まれつき 0%」(GBHackers 型) の
    # 供給断や、UA 陳腐化による急落を検出する。full=全文取得済 (full/playwright/prefetch/scraper)。
    FillMetric(
        "full_body",
        "本文全文取得",
        "a.body_source IN ('full_extract','playwright_extract','prefetch','scraper')",
        _CYBER,
        # 母集団は feed 記事だけ。Grok 投稿 (本文は投稿そのもの) と ransomware.live を含めると
        # 実測 94% が 61.8% に希釈される (V1-FILLRATE-POP、v1 §4 #12)
        population=_NON_FEED_BODY_POPULATION,
    ),
    FillMetric(
        "technical_axis",
        "技術結線",
        "a.technical_axis_summary IS NOT NULL AND a.technical_axis_summary <> ''",
        _CYBER,
    ),
    FillMetric(
        "event_date_vuln",
        "event_date(vuln)",
        "a.event_date IS NOT NULL AND a.event_date <> ''",
        _VULN,
    ),
    FillMetric(
        "event_date_cyber",
        "event_date(cyber)",
        # basis=reported (報道日の写し) は発生日として数えない (約束 §5 T14): reported の廃止
        # (改善) を後退として出さず、報道日の写しが被覆を水増しもしない。
        occurred_date_clause("a."),
        _CYBER_EVENT,
    ),
    # scope は侵入事案系のみ (監査 2026-08-01): advisory/vulnerability には「初期侵害
    # 開始日」という概念が構造的に無く (CVE 公表に侵入日はない)、_CYBER 分母の 41% を
    # 占めて fill を 8% に希釈 → baseline 10% 未満で監視から永久に外れていた。
    # 侵入事案系では 18-30% 取れており、この scope なら沈黙崩壊を検知できる。
    FillMetric(
        "compromise_date",
        "compromise_date",
        "a.compromise_date IS NOT NULL AND a.compromise_date <> ''",
        _CYBER_EVENT,
    ),
    FillMetric(
        "remediation",
        "remediation",
        "a.remediation IS NOT NULL AND a.remediation <> ''",
        _VULN,
    ),
    FillMetric(
        "analyst_note",
        "analyst_note",
        "a.analyst_note IS NOT NULL AND a.analyst_note <> ''",
        None,
    ),
    FillMetric(
        "editorial_stance",
        "editorial_stance",
        "a.editorial_stance IS NOT NULL AND a.editorial_stance <> 'unknown'",
        None,
        # geo_rescue / duplicate_of には stance を付けないため分母から除外 (2026-12-23)
        population="(a.analysis_only IS NULL OR a.analysis_only = '')"
        " AND (a.duplicate_of IS NULL OR a.duplicate_of = '')",
    ),
    FillMetric(
        "victim_sector",
        "victim_sector",
        "a.victim_sector_canonical IS NOT NULL"
        " AND a.victim_sector_canonical NOT IN ('', 'uncategorized')",
        # 2026-08-19: _CYBER → _CYBER_EVENT。advisory 8 件精読で全件がベンダパッチ告知で
        # 被害組織の概念が構造的に無い (advisory 23.1% / vulnerability 12.1% が全体を
        # 51.3% まで希釈、実質母集団では 67.8%)。compromise_date と同型の是正。
        # ⚠ victim_country / victim_org は同型の疑いがあるが実測してから (外形から推定しない)。
        _CYBER_EVENT,
    ),
    FillMetric("ent_actor", "actor", _entity_cond("actor"), _CYBER),
    FillMetric("ent_cve", "cve", _entity_cond("cve"), _VULN),
    # ⚠ 2026-09-27 に TTP の関門 (本文の裏付け) を入れた。この週から被覆は下がる (意図した低下)
    FillMetric("ent_ttp", "ttp", _entity_cond("ttp"), _CYBER),
    FillMetric("ent_malware_family", "malware_family", _entity_cond("malware_family"), _CYBER),
    # malware_type の読み手は記事詳細・事象詳細の entity 一覧のみ (STIX の malware_types は
    # 辞書から直接引く)。書き込みの停止は表示が変わるため別バッチ (P0-03 の調査、2026-10-29)
    FillMetric("ent_malware_type", "malware_type", _entity_cond("malware_type"), _CYBER),
    FillMetric("ent_affected_vendor", "affected_vendor", _entity_cond("affected_vendor"), _VULN),
    FillMetric("ent_victim_org", "victim_org", _entity_cond("victim_org"), _CYBER),
    # 2026-09-27 監査: tool / 影響製品は書くだけで沈黙の見張りが無かった
    FillMetric("ent_tool", "tool", _entity_cond("tool"), _CYBER),
    FillMetric("ent_affected_product", "affected_product", _entity_cond("affected_product"), _VULN),
    # 国は当事国 (involved_country、LLM) ∪ 言及国 (mentioned_country、当事国に無い分の補完) で見る。
    # 補完側だけを見ると、LLM が当事国をよく拾うほど減って「急落」に見える (2026-09-27: 42%→14% の
    # 警告の実態は当事国 13%→58% への移動で、国の網羅は 50%→61% に上がっていた)
    FillMetric(
        "ent_country",
        "国 (当事国∪言及)",
        _entity_cond_any("involved_country", "mentioned_country"),
        None,
    ),
    FillMetric("ent_campaign", "campaign", _entity_cond("campaign"), _CYBER),
    # 2026-09-27 監査の続き: IOC・暫定アクター・当事国 (単独) も書くだけで見張りが無かった。
    # 当事国は上の和集合では言及国の補完に隠れる — LLM の抽出が落ちても和集合は落ちない
    FillMetric(
        "ent_ioc",
        "IOC (いずれか)",
        _entity_cond_any("ioc_ip", "ioc_domain", "ioc_url", "ioc_sha256", "ioc_sha1", "ioc_md5"),
        _CYBER,
    ),
    FillMetric("ent_actor_provisional", "暫定アクター", _entity_cond("actor_provisional"), _CYBER),
    FillMetric("ent_involved_country", "当事国 (LLM)", _entity_cond("involved_country"), None),
    # PMESII 7 軸 (監査 2026-07-16: T/I-infra が 6 週間沈黙しても検知できなかった盲点の
    # 閉鎖。T 軸は廃止済みのため登録しない)。boolean 軸の「付与 share」を fill として監視。
    FillMetric("pmesii_p", "PMESII P", "a.pmesii_p = 1", None),
    FillMetric("pmesii_m", "PMESII M", "a.pmesii_m = 1", None),
    FillMetric("pmesii_e", "PMESII E", "a.pmesii_e = 1", None),
    FillMetric("pmesii_s", "PMESII S", "a.pmesii_s = 1", None),
    FillMetric("pmesii_i_infra", "PMESII I-infra", "a.pmesii_i_infra = 1", None),
    FillMetric("pmesii_i_cyber", "PMESII I-cyber", "a.pmesii_i_cyber = 1", None),
    FillMetric("pmesii_p_env", "PMESII P-env", "a.pmesii_p_env = 1", None),
    # 監査 2026-08-01: 未登録列の沈黙断線 (article_type が 07-28 から 4 日間 0 件でも
    # 無警告) の実証を受けて登録。judgment_classifier 由来、posted なら常に付くはず。
    FillMetric(
        "article_type",
        "article_type",
        "a.article_type IS NOT NULL AND a.article_type <> ''",
        None,
    ),
    # victim_sector だけ登録され country が非対称に未登録だった穴 (監査 2026-08-01)。
    # scope 列 (global/regional/multi) も「国スコープが判定できた」として fill に数える。
    FillMetric(
        "victim_country",
        "victim_country",
        "((a.victim_country_iso IS NOT NULL AND a.victim_country_iso <> '')"
        " OR (a.victim_country_scope IS NOT NULL AND a.victim_country_scope <> ''))",
        _CYBER,
    ),
    # ランサム識別フラグ。breach カテゴリ内 share で監視 (全カテゴリでは希釈されて
    # baseline 10% を割り、永久 skip になるため)。
    FillMetric("is_ransomware", "is_ransomware(breach)", "a.is_ransomware = 1", ("breach",)),
    # 表示テキストの清浄率 (2026-08-15)。他の指標と違い「充足」でなく「汚染されていない」を
    # 数える (常時 100% が正常、低下 = HTML 残渣の混入経路が生えた)。
    # remediation に本文末尾の閉じタグ列が 61 件混入していた実害を受けて常設監視化する。
    # runtime 側 (briefing.py の metadata_html_residue_detected) が取込時に検知し、
    # 本指標は **取込経路を通らない書込 (backfill / 直接更新)** も含めた保存後の網。
    # ⚠ LIKE の % は %% と書く: PG (psycopg) はパラメータ付き実行で生の % を placeholder と
    #    解釈して落ちる。SQLite の LIKE では %% も同じワイルドカード (2026-09-27)
    FillMetric(
        "text_clean",
        "表示テキスト清浄率",
        "(a.summary IS NULL OR (a.summary NOT LIKE '%%</%%' AND a.summary NOT LIKE '%%<p>%%'))"
        " AND (a.remediation IS NULL OR (a.remediation NOT LIKE '%%</%%'"
        " AND a.remediation NOT LIKE '%%<p>%%'))"
        " AND (a.technical_axis_summary IS NULL OR a.technical_axis_summary NOT LIKE '%%</%%')"
        " AND (a.socio_political_rationale IS NULL"
        " OR a.socio_political_rationale NOT LIKE '%%</%%')",
        None,
    ),
    # triage 影子記録 (2026-10-08、M4、docs/importance_relevance_redesign.md §6)。
    # 既定で全 posted 記事の一部 (停止前の影子記録) にしか付かないため
    # 被覆率そのものは低くて正常 — 監視対象は**完全な沈黙** (供給が止まったこと)。
    # rejected (非 posted) の影子記録はこの母集団 (articles.status='posted') に出ないため、
    # この指標は「記録が生きているか」の生存証明に限る (件数の目安は API 側で見る)。
    FillMetric(
        "triage_shadow",
        "triage影子記録",
        "EXISTS (SELECT 1 FROM triage_shadow s WHERE s.article_id = a.article_id)",
        None,
    ),
    # (daily_brief_discord_text は 2026-11 に撤去: daily_briefs の列で記事の指標ではなく、
    #  「その日に保存されたか」を記事行の分母に載せていた = 母集団の欠陥。V1-FILLRATE-POP)
    # 地政学の救済の判定 v2 の影の記録 (2026-10-31、GEO_RESCUE_JUDGED_SHADOW=1)。救済の候補は
    # 落選した記事 (articles に無い) が主なので、記事単位ではなく「その日 (UTC) に記録が 1 件でも
    # あるか」を日の代理にする (日の代理の形)。消費者は
    # GET /api/v1/geo-rescue-shadow/summary。監視対象は**完全な沈黙** (記録の経路の断線)。
    # 旗が 0 の間は 0% が正常
    FillMetric(
        "geo_rescue_shadow",
        "地政学の救済v2影の記録",
        "EXISTS (SELECT 1 FROM geo_rescue_shadow g"
        " WHERE substr(CAST(g.created_at AS TEXT), 1, 10)"
        " = substr(CAST(a.created_at AS TEXT), 1, 10))",
        None,
    ),
    # ransomware.live の global 行 (status='collected') は posted の母集団に出ず、どの指標でも
    # 見えなかった (14 日で 3,361 件)。消費者は地図 (geo_cyber_map: 被害国のある行を拾う)。
    # 監視対象は被害国の充足 — 取込・国コード解決の断線で崩れる
    FillMetric(
        "ransomware_collected_country",
        "ransomware.live(collected)被害国",
        "a.victim_country_iso IS NOT NULL AND a.victim_country_iso <> ''",
        None,
        population="a.feed_title = 'ransomware.live'",
        status="collected",
    ),
    # 同じ影の記録の行に判定の入力 (本文プレビュー) が保存されているか
    # (正解付けの入力の断線の検知)。日の代理は上と同じ。上より低ければ入力の保存が欠けている。
    # 11-28 に判定の段を止めた (旗撤去済 → 行は pending → expired) ため
    # status は問わない
    FillMetric(
        "geo_rescue_shadow_input",
        "地政学の救済v2影の入力の保存",
        "EXISTS (SELECT 1 FROM geo_rescue_shadow g"
        " WHERE substr(CAST(g.created_at AS TEXT), 1, 10)"
        " = substr(CAST(a.created_at AS TEXT), 1, 10)"
        " AND COALESCE(g.input_text, '') <> '')",
        None,
    ),
    # 地政学の救済の学習版の影の記録 (2026-11-17、GEO_RESCUE_LEARNED=shadow)。日の代理は上と同じ。
    # 消費者は GET /api/v1/geo-rescue-shadow/summary の learned。監視対象は**完全な沈黙**
    # (問い・埋め込み・モデル JSON の断線)。旗が 0 の間は 0% が正常
    FillMetric(
        "geo_rescue_learned_shadow",
        "地政学の救済学習版影の記録",
        "EXISTS (SELECT 1 FROM geo_rescue_learned_shadow g"
        " WHERE substr(CAST(g.created_at AS TEXT), 1, 10)"
        " = substr(CAST(a.created_at AS TEXT), 1, 10))",
        None,
    ),
    # 意味の関門の記事の範囲 (2026-11-28、ARTICLE_SCOPE_GATE=shadow)。記事ごとに判定の記録があるか。
    # 消費者は群化の scope 欄と、まとめ・日報・掲載の辞書の置き換えの判定
    # (docs/dictionary_replacement_design.md)。
    # 毎時の段は直近 48 時間の要約のある記事だけを見るので、旗が 0 の間・要約の無い記事は 0% が正常
    FillMetric(
        "semantic_gate_article_scope",
        "意味の関門 記事の範囲",
        "EXISTS (SELECT 1 FROM semantic_gate_decisions g"
        " WHERE g.gate = 'article_scope' AND g.subject_id = a.article_id)",
        None,
    ),
    # 群化の対の判定 v2 の影の記録 (2026-11-27、PAIR_JUDGE_V2=shadow)。日の代理は記事の取り込み日。
    # 消費者は判定の切替の評価 (docs/eventnews_grouping_plan_v2.md §15)。監視対象は**完全な沈黙**
    # (問い・モデル JSON の断線)。旗が 0 の間は 0% が正常
    FillMetric(
        "pair_judge_v2_shadow",
        "群化の対の判定v2影の記録",
        "EXISTS (SELECT 1 FROM pair_judge_v2_shadow g"
        " WHERE substr(CAST(g.observed_at AS TEXT), 1, 10)"
        " = substr(CAST(a.created_at AS TEXT), 1, 10))",
        None,
    ),
    # 深刻さ C の影の記録 (severity_c_shadow) は 2026-11-28 に停止・旗撤去済。
    # 稼働監視と停止を混同しないよう METRICS からは外した (過去記録は閲覧 API と保持期限のみ)。
    # 導いた事象の線の日次の写し (2026-11-02 GRAPH-G0、EVENT_EDGES_RECORD=1)。列ではないので
    # 「その日 (UTC) の写しが 1 件でもあるか」を日の代理にする。消費者は線の tier の定数
    # (graph/edge_tiers) と G1 の点検。監視対象は**完全な沈黙** (日次の段の断線)。
    # 旗が 0 の間は 0% が正常
    FillMetric(
        "event_edge_records",
        "事象の線の日次の写し",
        "EXISTS (SELECT 1 FROM event_edge_records r"
        " WHERE r.derived_at = substr(CAST(a.created_at AS TEXT), 1, 10))",
        None,
    ),
    # 生きた事象 (吸収されていない) のうち、その日の写しで線を 1 本以上持つ割合。事象単位なので
    # 構成記事経由 (記事 → event_item_members → event_items) で数える。母集団は生きた事象の構成記事
    FillMetric(
        "event_edge_coverage",
        "生きた事象の線の被覆",
        "EXISTS (SELECT 1 FROM event_item_members m JOIN event_items i ON i.id = m.item_id"
        " JOIN event_edge_records r ON r.derived_at = substr(CAST(a.created_at AS TEXT), 1, 10)"
        " AND (r.item_a = i.id OR r.item_b = i.id)"
        " WHERE m.article_id = a.article_id)",
        None,
        population=(
            "EXISTS (SELECT 1 FROM event_item_members m JOIN event_items i ON i.id = m.item_id"
            " WHERE m.article_id = a.article_id AND i.origin = 'live'"
            " AND (i.merged_into IS NULL OR i.merged_into = ''))"
        ),
    ),
    # detect ML の候補ごとの確率の記録 (2026-11、P0-17、DETECT_SCORE_RECORD=1)。列ではないので
    # 「その日 (UTC) に記録が 1 件でもあるか」を日の代理にする (geo_rescue_shadow と同じ形)。
    # 消費者は detect_candidate_records を読む閾値・top_k の再校正と前段で落ちた記事の事後検証。
    # 監視対象は**完全な沈黙** (採点・記録の断線)。旗が 0 の間は 0% が正常
    FillMetric(
        "detect_candidate_records",
        "detect候補の確率の記録",
        "EXISTS (SELECT 1 FROM detect_candidate_records d"
        " WHERE substr(CAST(d.run_at AS TEXT), 1, 10)"
        " = substr(CAST(a.created_at AS TEXT), 1, 10))",
        None,
    ),
    # 本文の訳 (body_ja、2026-10-29 P0-24)。消費者は translate_attempts のバックオフ付き
    # 未訳キュー (list_articles_untranslated) と記事詳細の訳表示。母集団は本文のある記事 —
    # 低下は「翻訳キューが詰まった (先頭詰まり・写しの判定の過敏化)」。日本語原文は ''
    # (処理済) なので IS NOT NULL で数える
    FillMetric(
        "body_ja",
        "本文の訳の処理",
        "a.body_ja IS NOT NULL",
        None,
        population="a.body IS NOT NULL AND a.body <> ''",
    ),
    # ローカル LLM の step 別の使用量 (2026-10-29、P0-16)。列ではないので「その日 (UTC) に
    # step つきのローカル記録があったか」を日の代理にする。消費者は
    # GET /api/v1/llm-usage/local-summary。監視対象は**完全な沈黙** (recorder・書き込みの断線)
    FillMetric(
        "local_llm_usage",
        "ローカルLLM使用量の記録",
        "EXISTS (SELECT 1 FROM llm_usage u WHERE u.provider = 'ollama' AND u.step IS NOT NULL"
        " AND substr(CAST(u.ts AS TEXT), 1, 10) = substr(CAST(a.created_at AS TEXT), 1, 10))",
        None,
    ),
    # Ollama の時間の内訳 (2026-10-30)。消費者は local-summary の median_eval_tok_s 等。
    # 監視対象は「応答の欄を読む経路の断線」(その日 eval_ms つきのローカル記録があったか)
    FillMetric(
        "ollama_timing",
        "Ollama時間内訳の記録",
        "EXISTS (SELECT 1 FROM llm_usage u WHERE u.provider = 'ollama' AND u.eval_ms IS NOT NULL"
        " AND substr(CAST(u.ts AS TEXT), 1, 10) = substr(CAST(a.created_at AS TEXT), 1, 10))",
        None,
    ),
    # 生成物の入力 (P0-18、2026-10-31)。消費者は local-summary の generation_inputs (件数)。
    # 監視対象は完全な沈黙 (その日 prompt が 1 件でも記録されたか)。本文は持ち出さない
    FillMetric(
        "generation_inputs",
        "生成物の入力の記録",
        "EXISTS (SELECT 1 FROM generation_inputs g"
        " WHERE substr(CAST(g.recorded_at AS TEXT), 1, 10)"
        " = substr(CAST(a.created_at AS TEXT), 1, 10))",
        None,
    ),
)

# heartbeat 用の番兵 (今回の H1/H2 と同型の沈黙断線を 1 日で露見させる)
SENTINEL_KEYS: tuple[str, ...] = ("intent", "technical_axis", "event_date_cyber")


@dataclass(frozen=True)
class WeekCell:
    """(指標, 週) の被覆セル。"""

    metric_key: str
    week_start: date
    n: int
    filled: int

    @property
    def pct(self) -> float:
        return 100.0 * self.filled / self.n if self.n else 0.0


@dataclass(frozen=True)
class FillWarn:
    """急落 1 件。"""

    metric_key: str
    label: str
    baseline_pct: float
    current_pct: float
    current_n: int


def _week_start(d: date) -> date:
    """ISO 週の月曜を返す。"""
    return d - timedelta(days=d.weekday())


def fetch_daily_rows(con: Any, metric: FillMetric, since_iso: str) -> list[tuple[str, int, int]]:
    """指標 1 つの (day, n, filled) 日次行を返す (posted のみ、カテゴリ内)。"""
    cat_clause = ""
    params: list[object] = [metric.status, since_iso]
    if metric.categories:
        placeholders = ", ".join("?" for _ in metric.categories)
        cat_clause = f" AND a.category IN ({placeholders})"
        params.extend(metric.categories)
    if metric.population:
        cat_clause += f" AND ({metric.population})"
    sql = (
        # ⚠ 集計列には必ず別名を付ける — PG は名前の無い COUNT を両方 count にし、
        #    dict 行で列が潰れて r[2] が範囲外になる (2026-09-27 まで PG で毎回失敗していた)
        "SELECT substr(CAST(a.created_at AS TEXT), 1, 10) AS day, COUNT(*) AS n,"
        f" COUNT(CASE WHEN {metric.condition} THEN 1 END) AS filled"
        " FROM articles a"
        " WHERE a.status = ? AND a.created_at >= ?"
        f"{cat_clause}"
        " GROUP BY substr(CAST(a.created_at AS TEXT), 1, 10)"
    )
    rows = con.execute(sql, params).fetchall()
    return [(str(r[0]), int(r[1]), int(r[2])) for r in rows]


def bucket_weekly(metric_key: str, daily_rows: list[tuple[str, int, int]]) -> list[WeekCell]:
    """日次行を ISO 週 (月曜開始) に束ねる (週開始日昇順)。"""
    acc: dict[date, tuple[int, int]] = {}
    for day_str, n, filled in daily_rows:
        try:
            d = date.fromisoformat(day_str[:10])
        except ValueError:
            continue
        wk = _week_start(d)
        cur = acc.get(wk, (0, 0))
        acc[wk] = (cur[0] + n, cur[1] + filled)
    return [
        WeekCell(metric_key=metric_key, week_start=wk, n=n, filled=filled)
        for wk, (n, filled) in sorted(acc.items())
    ]


def _median(values: list[float]) -> float:
    s = sorted(values)
    mid = len(s) // 2
    return s[mid] if len(s) % 2 == 1 else (s[mid - 1] + s[mid]) / 2.0


def detect_fill_collapse(
    cells: list[WeekCell], *, eval_week: date, label: str, min_week_n: int = _MIN_WEEK_N
) -> FillWarn | None:
    """直近完了週 (eval_week) の被覆が過去 4 週中央値の半分未満なら WARN を返す。

    - 中央値 < 10% の指標は監視対象外 (元々供給が無い列を騒がせない)
    - 直近週 n < min_week_n は判定しない (母数ノイズ)。feed 単位監査は標本が小さいため下げる。
    """
    current = next((c for c in cells if c.week_start == eval_week), None)
    if current is None or current.n < min_week_n:
        return None
    baseline_cells = [c for c in cells if c.week_start < eval_week and c.n >= min_week_n][
        -_BASELINE_WEEKS:
    ]
    if not baseline_cells:
        return None
    baseline = _median([c.pct for c in baseline_cells])
    if baseline < _BASELINE_MIN_PCT:
        return None
    if current.pct < baseline * _COLLAPSE_RATIO:
        return FillWarn(
            metric_key=current.metric_key,
            label=label,
            baseline_pct=baseline,
            current_pct=current.pct,
            current_n=current.n,
        )
    return None


def detect_fill_drift(
    cells: list[WeekCell], *, eval_week: date, label: str, min_week_n: int = _MIN_WEEK_N
) -> FillWarn | None:
    """緩慢劣化: 直近 3 週すべてが「劣化前の基準」から -15pt 以上低いとき WARN を返す。

    collapse (比 0.5) は基準の 44% 未満まで沈黙するため、intent cyber 系の
    87%→68% (-20pt / 6 週) 型の単調ドリフトを検知できなかった (監査 2026-08-01)。
    基準は直近 3 週を **除いた** 過去週の中央値 — rolling 基準は自身がドリフトに
    追従するため、劣化前の水準を保つ遠い窓で組む。単発の谷 (直近 1 週だけの低下)
    では発火しない。
    """
    recent_weeks = [eval_week - timedelta(weeks=i) for i in range(_DRIFT_RECENT_WEEKS)]
    recent = [next((c for c in cells if c.week_start == wk), None) for wk in recent_weeks]
    if any(c is None or c.n < min_week_n for c in recent):
        return None
    oldest_recent = recent_weeks[-1]
    baseline_cells = [c for c in cells if c.week_start < oldest_recent and c.n >= min_week_n][
        -_DRIFT_BASELINE_MAX_WEEKS:
    ]
    if len(baseline_cells) < 3:
        return None
    baseline = _median([c.pct for c in baseline_cells])
    if baseline < _BASELINE_MIN_PCT:
        return None
    # recent の None は上で除外済みだが、型 narrow のため再確認する
    recent_ok = [c for c in recent if c is not None]
    if all(c.pct <= baseline - _DRIFT_MIN_DROP_PCT for c in recent_ok):
        current = recent_ok[0]
        return FillWarn(
            metric_key=current.metric_key,
            label=label,
            baseline_pct=baseline,
            current_pct=current.pct,
            current_n=current.n,
        )
    return None


def build_drift_lines(drifts: list[FillWarn]) -> list[str]:
    """weekly 監査投稿に足す緩慢劣化セクション (OK 時は空 = 投稿を短く保つ)。"""
    if not drifts:
        return []
    lines = [
        f"fill 緩慢劣化: ⚠️ {len(drifts)} 指標が持続低下"
        f" (基準比 -{_DRIFT_MIN_DROP_PCT:.0f}pt 以上が {_DRIFT_RECENT_WEEKS} 週継続)"
    ]
    for w in sorted(drifts, key=lambda x: x.current_pct - x.baseline_pct):
        lines.append(f"- {w.label}: {w.baseline_pct:.0f}% → {w.current_pct:.0f}% (n={w.current_n})")
    return lines


def build_audit_report(
    warns: list[FillWarn], *, eval_week: date, metrics_checked: int
) -> tuple[str, str, str]:
    """週次監査の (title, body, importance) を組み立てる (純粋関数)。"""
    week_label = eval_week.strftime("%m/%d")
    if not warns:
        body = f"{week_label} 週: 全 {metrics_checked} 指標 OK (急落なし)"
        return ("📊 抽出 fill-rate 週次監査", body, "low")
    lines = [f"{week_label} 週: ⚠️ {len(warns)}/{metrics_checked} 指標が急落"]
    for w in warns:
        lines.append(f"- {w.label}: {w.baseline_pct:.0f}% → {w.current_pct:.0f}% (n={w.current_n})")
    lines.append("抽出プロンプト/コードの直近変更を確認 (沈黙断線の疑い)")
    return ("📊 抽出 fill-rate 週次監査", "\n".join(lines), "medium")


def _connect_default(db_path: Path | None = None) -> Any:
    from src.storage.db_backend import connect
    from src.storage.run_history import DEFAULT_DB_PATH

    return connect(db_path if db_path is not None else DEFAULT_DB_PATH)


def collect_weekly_cells(
    con: Any,
    *,
    now: datetime,
    weeks: int = _BASELINE_WEEKS + 2,
    failures: list[str] | None = None,
) -> dict[str, list[WeekCell]]:
    """全指標の週次セルを収集する。

    指標ごとに try する (2026-11-28): 1 指標の SQL 失敗で監査全体が止まり、4 週間通知が
    出なかった。失敗した指標の key は ``failures`` に足し、その指標は結果から外す。
    PG は失敗でトランザクションが中断するので rollback してから次へ進む。
    """
    since = (_week_start(now.date()) - timedelta(weeks=weeks)).isoformat()
    out: dict[str, list[WeekCell]] = {}
    skipped = _skipped_metric_keys()
    for metric in METRICS:
        if metric.key == "analyst_note" and metric.key in skipped:
            continue
        try:
            daily = fetch_daily_rows(con, metric, since)
        except Exception as e:  # noqa: BLE001 — 1 指標の失敗で全体を止めない
            _log.warning("fill_rate_metric_failed", metric=metric.key, error=str(e)[:160])
            if failures is not None:
                failures.append(metric.key)
            rollback = getattr(con, "rollback", None)
            if callable(rollback):
                rollback()
            continue
        out[metric.key] = bucket_weekly(metric.key, daily)
    return out


# ---------- B4: source (feed) 単位の本文取得健全性 (body-health) 急落監査 ----------
# 列単位の full_body 監査 (METRICS) は category 横断で「どのソースが崩れたか」を切り分けられない。
# feed_title 単位で全文取得率の週次急落を検知し ops に通知する。denominator は posted でなく
# 全ステータス (抽出失敗=body NULL も分母) — 切り株率では見えない取得断を捉える (docs/
# body_source_state_machine_design.md §6)。
_FEED_MIN_WEEK_N = 20  # 週あたり標本下限 (小さいソースを騒がせない)


def fetch_feed_body_health_rows(con: Any, since_iso: str) -> list[tuple[str, str, int, int]]:
    """feed_title 単位の (feed, day, n, full) 日次行 (全ステータス、grok/ransomware 除く)。"""
    # カウント列は別名必須: PG は COUNT(*)/COUNT(CASE) を両方 "count" と名付け、db_backend
    # の dict-row で列名衝突して潰れる (positional r[3] が範囲外) ため n_total/n_full と区別。
    sql = (
        "SELECT COALESCE(feed_title,'(不明)') AS feed,"
        " substr(CAST(created_at AS TEXT), 1, 10) AS day,"
        " COUNT(*) AS n_total,"
        f" COUNT(CASE WHEN {_FULL_BODY_COND} THEN 1 END) AS n_full"
        " FROM articles"
        " WHERE created_at >= ?"
        " AND (feed_title IS NULL OR LOWER(feed_title) NOT IN ('grok','ransomware.live'))"
        " GROUP BY COALESCE(feed_title,'(不明)'), substr(CAST(created_at AS TEXT), 1, 10)"
    )
    rows = con.execute(sql, [since_iso]).fetchall()
    return [(str(r[0]), str(r[1]), int(r[2]), int(r[3])) for r in rows]


def collect_feed_body_health_cells(
    con: Any, *, now: datetime, weeks: int = _BASELINE_WEEKS + 2
) -> dict[str, list[WeekCell]]:
    """feed 単位の body-health 週次セルを収集する。"""
    since = (_week_start(now.date()) - timedelta(weeks=weeks)).isoformat()
    by_feed: dict[str, list[tuple[str, int, int]]] = {}
    for feed, day, n, full in fetch_feed_body_health_rows(con, since):
        by_feed.setdefault(feed, []).append((day, n, full))
    return {feed: bucket_weekly(feed, daily) for feed, daily in by_feed.items()}


def detect_feed_body_health_collapses(
    cells_by_feed: dict[str, list[WeekCell]], *, eval_week: date
) -> list[FillWarn]:
    """feed 単位で全文取得率の急落を検知する (detect_fill_collapse を feed 別に適用)。"""
    warns: list[FillWarn] = []
    for feed, cells in cells_by_feed.items():
        w = detect_fill_collapse(
            cells, eval_week=eval_week, label=feed, min_week_n=_FEED_MIN_WEEK_N
        )
        if w is not None:
            warns.append(w)
    return warns


def build_feed_body_health_lines(warns: list[FillWarn], *, feeds_checked: int) -> list[str]:
    """weekly 監査投稿に足す source 別本文取得の急落セクション (OK 時は空=投稿を短く保つ)。"""
    if not warns:
        return []
    lines = [f"本文取得 (source別): ⚠️ {len(warns)}/{feeds_checked} ソースが急落"]
    for w in sorted(warns, key=lambda x: x.current_pct)[:8]:
        lines.append(f"- {w.label}: {w.baseline_pct:.0f}% → {w.current_pct:.0f}% (n={w.current_n})")
    return lines


async def run_weekly_fill_rate_audit() -> Any:
    """週次 fill-rate 監査: 前週の被覆急落 + routing ルール発火を判定し ops へ必ず 1 通投稿する。

    ルール発火監査 (routing_rule_audit、2026-07-18) を同じ投稿の 1 セクションとして
    同梱する — routing rules は UI からいつでも編集できるため、編集起因の沈黙
    (R0 病理) を常設で検知する必要がある (編集時に監視を「同時導入」する機会は無い)。
    失敗しても例外は上げない (scheduler job を殺さない)。
    """
    from src.scheduler.job_outcome import JobOutcome

    try:
        now = datetime.now(UTC)
        eval_week = _week_start(now.date()) - timedelta(weeks=1)
        rule_lines: list[str] = []
        rule_warn_count = 0
        section_errors = 0
        collected_rule_warns: list[Any] = []
        collected_dup_pairs: list[Any] = []
        collected_dup_body_warns: list[Any] = []
        con = _connect_default()
        try:
            # drift 判定は「劣化前の基準」を要するため、collapse 用の 6 週より長い
            # 窓 (直近 3 週 + 基準最大 8 週 + 1) で収集する。collapse 判定は
            # eval_week 直前 4 週しか見ないため窓拡大の影響は受けない。
            metric_failures: list[str] = []
            by_metric = collect_weekly_cells(
                con,
                now=now,
                weeks=_DRIFT_BASELINE_MAX_WEEKS + _DRIFT_RECENT_WEEKS + 1,
                failures=metric_failures,
            )
            # routing ルール発火監査 (失敗しても fill 監査は生かす)
            try:
                from src.ui.services.routing_rule_audit import (
                    build_rule_section,
                    collect_rule_warns,
                )

                rule_warns, rules_checked = collect_rule_warns(
                    con, now_date=now.date(), eval_week=eval_week
                )
                collected_rule_warns = list(rule_warns)
                rule_warn_count = len(rule_warns)
                rule_lines = build_rule_section(rule_warns, rules_checked=rules_checked)
            except Exception as e:  # noqa: BLE001
                _log.warning("routing_rule_audit_failed", error=str(e))
                rule_lines = ["ルール発火: 監査失敗 (ログ確認)"]
                section_errors += 1
        finally:
            con.close()
        # 経路別主題被覆 (R3、2026-07-26): アクター言及ありなのに主題被覆が極端に低い
        # 取込経路を検出する。列単位の急落監査 (上の by_metric) は「生まれつき 0%」の
        # 新経路を捕らえられない (ransomware.live が 5 週沈黙した穴) — 絶対欠落を見張る。
        try:
            from src.storage.run_history import RunHistoryRepository

            repo = RunHistoryRepository()
            cov = repo.subject_coverage_by_pipeline(now - timedelta(days=14))
            for c in cov:
                if c["mentioned"] < 20:
                    continue  # 標本過少な経路は判定しない
                rate = c["with_subject"] / c["mentioned"]
                if rate < 0.05:
                    rule_lines.append(
                        f"⚠️ 経路 {c['pipeline']}: アクター言及 {c['mentioned']} 件中"
                        f" 主題 {c['with_subject']} 件 ({rate:.0%}) — 供給欠落の疑い"
                    )
                    rule_warn_count += 1
        except Exception as e:  # noqa: BLE001
            _log.warning("subject_coverage_audit_failed", error=str(e))
            section_errors += 1
        # 証拠の引用実在 (2026-08-22 の関門の可観測化)。関門は逐語照合に落ちた引用を
        # **黙って空にする**ため、落下率を常設監視しないと「証拠が減った」ことに
        # 気付けない。実在しない参照は 0 が正常 (書込 seam が弾く)。
        try:
            from src.storage.run_history import RunHistoryRepository

            ev = RunHistoryRepository().evidence_citation_stats()
            if ev["total"] > 0:
                quote_rate = ev["with_excerpt"] / ev["total"]
                mark = " ⚠️" if ev["dangling"] > 0 else ""
                rule_lines.append(
                    f"証拠の引用: {ev['total']} 件 / 引用あり {ev['with_excerpt']}"
                    f" ({quote_rate:.0%}) / 実在しない参照 {ev['dangling']} 件{mark}"
                )
                if ev["dangling"] > 0:
                    rule_warn_count += 1
        except Exception as e:  # noqa: BLE001
            _log.warning("evidence_citation_audit_failed", error=str(e))
            section_errors += 1
        # 重複して開設された情勢 (2026-09-22)。規則 (match_claim) は誤って繋ぐ一方で
        # **本当の重複を取りこぼす** — 実測で 10 組が二重に追跡されていた
        # (Claude/OpenAI のリポジトリアクセスが余弦 0.997 で 2 件 等)。
        # ⚠ 自動統合はしない (誤統合は追跡を消す)。検知して人の確認へ回す。
        try:
            from src.assessment.situation_dup_scan import audit_line

            dup_pairs = await _scan_duplicate_situations()
            collected_dup_pairs = list(dup_pairs)
            rule_lines.append(audit_line(dup_pairs))
            if dup_pairs:
                rule_warn_count += 1
        except Exception as e:  # noqa: BLE001 — 検査の失敗で監査全体を落とさない
            _log.warning("situation_dup_scan_failed", error=str(e)[:160])
            section_errors += 1
        # 概念 PIR の LLM 主題判定 backlog (規約 3 点セット: 消費者なき沈黙を常設検知)。
        # backlog が積み上がる = 夜間 judge バッチの沈黙 → 該当 PIR の照合が空白化する。
        try:
            from src.pir.llm_judge import judge_backlog_stats

            backlog = judge_backlog_stats()
            total_backlog = sum(v["backlog"] for v in backlog.values())
            if backlog:
                mark = " ⚠️" if total_backlog > 50 else ""
                rule_lines.append(
                    f"PIR LLM判定: 対象 {len(backlog)} PIR / "
                    f"未判定 backlog {total_backlog} 件{mark}"
                )
                if total_backlog > 50:
                    rule_warn_count += 1
            # 空振り・飢餓の両方向監視 (監査 2026-08-01 ③): match 率 < 5% = 候補ゲートが
            # 緩すぎて LLM を空振りさせている / 判定 < 10 件/週 = 候補側の飢餓。
            # backlog 監視だけではどちらも見えなかった。
            from src.storage.run_history import RunHistoryRepository as _Repo

            since7 = (now - timedelta(days=7)).isoformat()
            rates = _Repo().pir_judgment_rates_since(since7)
            for pir_id, (judged, matched) in sorted(rates.items()):
                if judged >= 30 and matched / judged < 0.05:
                    rule_lines.append(
                        f"⚠️ PIR {pir_id}: 7日 {judged} 判定中 適合 {matched} 件"
                        f" ({100.0 * matched / judged:.0f}%) — 候補ゲートが緩すぎる疑い"
                    )
                    rule_warn_count += 1
                elif pir_id in backlog and judged < 10:
                    rule_lines.append(f"⚠️ PIR {pir_id}: 7日 判定 {judged} 件のみ — 候補飢餓の疑い")
                    rule_warn_count += 1
        except Exception as e:  # noqa: BLE001
            _log.warning("pir_llm_judge_backlog_audit_failed", error=str(e))
            section_errors += 1
        # B4: source 単位の本文取得急落 (feed_title 別 full_body 率の週次崩壊)。
        # 列単位の full_body 監査は「どのソースが崩れたか」を切り分けられないため補完する。
        try:
            con2 = _connect_default()
            try:
                feed_cells = collect_feed_body_health_cells(con2, now=now)
            finally:
                con2.close()
            feed_warns = detect_feed_body_health_collapses(feed_cells, eval_week=eval_week)
            feed_lines = build_feed_body_health_lines(feed_warns, feeds_checked=len(feed_cells))
            if feed_lines:
                rule_lines.extend(feed_lines)
                rule_warn_count += len(feed_warns)
        except Exception as e:  # noqa: BLE001
            _log.warning("feed_body_health_audit_failed", error=str(e))
            section_errors += 1
        # 本文同一性 (2026-08-21): 同一 feed で同一 body の多重出現 = 改装によるナビ/枠抽出の
        # 疑い (取得成立・非空・長さ妥当のまま沈黙する故障モード。The Register の実例)。
        try:
            con3 = _connect_default()
            try:
                dup_rows = fetch_duplicate_body_rows(con3, (now - timedelta(days=7)).isoformat())
            finally:
                con3.close()
            dup_warns = detect_duplicate_body_warns(dup_rows)
            collected_dup_body_warns = list(dup_warns)
            dup_lines = build_duplicate_body_lines(dup_warns)
            if dup_lines:
                rule_lines.extend(dup_lines)
                rule_warn_count += len(dup_warns)
        except Exception as e:  # noqa: BLE001
            _log.warning("duplicate_body_audit_failed", error=str(e))
            section_errors += 1
        # 事象ニュースの固有情報の網羅率 (2026-09-26)。モデル・プロンプトの入れ替えで要約が
        # 痩せたら週平均で気づく (較正: n17m30 → n17c の劣化が約 5pt)。LLM を使わない決定論
        try:
            line, fid_warn = _eventnews_fidelity_line(now)
            rule_lines.append(line)
            rule_warn_count += int(fid_warn)
        except Exception as e:  # noqa: BLE001 — 検査の失敗で監査全体を落とさない
            _log.warning("eventnews_fidelity_audit_failed", error=str(e)[:160])
            section_errors += 1
        # 統合の判断記録の被覆 (2026-10-22)。記録が欠けた統合は根拠を辿れず戻せない
        try:
            from src.storage.run_history import RunHistoryRepository
            from src.ui.services.fill_rate_merge_section import (
                collect_merge_audit_stats,
                merge_decision_line,
            )

            merge_line, merge_warn = merge_decision_line(
                collect_merge_audit_stats(RunHistoryRepository(), since=now - timedelta(days=7))
            )
            rule_lines.append(merge_line)
            rule_warn_count += int(merge_warn)
        except Exception as e:  # noqa: BLE001 — 検査の失敗で監査全体を落とさない
            _log.warning("merge_decision_audit_failed", error=str(e)[:160])
            section_errors += 1
        # 事象の焦点の被覆 (2026-10-24 F0)。焦点が空の事象が多いと照合 (F1) が効かない
        try:
            from src.storage.run_history import RunHistoryRepository
            from src.ui.services.fill_rate_focus_section import (
                collect_focus_audit_stats,
                focus_line,
            )

            focus_text, focus_warn = focus_line(collect_focus_audit_stats(RunHistoryRepository()))
            rule_lines.append(focus_text)
            rule_warn_count += int(focus_warn)
        except Exception as e:  # noqa: BLE001 — 検査の失敗で監査全体を落とさない
            _log.warning("focus_audit_failed", error=str(e)[:160])
            section_errors += 1
        # 被害組織名の別名辞書の鮮度 (2026-10-31 ORG-D-IMPL)。dict 運用のときだけ WARN
        try:
            from src.storage.run_history import RunHistoryRepository
            from src.ui.services.fill_rate_org_alias_section import (
                collect_org_alias_stats,
                org_alias_line,
            )

            alias_line, alias_warn = org_alias_line(
                collect_org_alias_stats(RunHistoryRepository()), now=now
            )
            rule_lines.append(alias_line)
            rule_warn_count += int(alias_warn)
        except Exception as e:  # noqa: BLE001 — 検査の失敗で監査全体を落とさない
            _log.warning("org_alias_audit_failed", error=str(e)[:160])
            section_errors += 1
        # アクター単位の汚染 (2026-09-27)。主題判定の平均精度は集中した誤りを隠す
        # (APT37 は主題 26 記事中 17 記事が無人機の記事 = 別名の衝突)
        try:
            skew_con = _connect_default()
            try:
                lines, skew_warn = _actor_skew_lines(skew_con, now)
            finally:
                skew_con.close()
            rule_lines.extend(lines)
            rule_warn_count += int(skew_warn)
        except Exception as e:  # noqa: BLE001 — 検査の失敗で監査全体を落とさない
            _log.warning("actor_skew_audit_failed", error=str(e)[:160])
            section_errors += 1
        labels = {m.key: m.label for m in METRICS}
        skipped_keys = _skipped_metric_keys()
        warns = [
            w
            for key, cells in by_metric.items()
            if key not in skipped_keys
            and (w := detect_fill_collapse(cells, eval_week=eval_week, label=labels[key]))
        ]
        # 緩慢劣化 (トレンド)。collapse で既に警告した指標は二重報告しない
        # (collapse の方が重い信号)。
        collapsed_keys = {w.metric_key for w in warns}
        drifts = [
            d
            for key, cells in by_metric.items()
            if key not in skipped_keys
            and key not in collapsed_keys
            and (d := detect_fill_drift(cells, eval_week=eval_week, label=labels[key]))
        ]
        drift_lines = build_drift_lines(drifts)
        if drift_lines:
            rule_lines.extend(drift_lines)
            rule_warn_count += len(drifts)
        title, body, importance = build_audit_report(
            warns, eval_week=eval_week, metrics_checked=len(by_metric)
        )
        if metric_failures:
            rule_lines.append(
                f"⚠️ 計算できなかった指標 {len(metric_failures)}/{len(METRICS)}: "
                + ", ".join(metric_failures)
            )
            rule_warn_count += 1
        if rule_lines:
            body = body + "\n" + "\n".join(rule_lines)
        if rule_warn_count and importance == "low":
            importance = "medium"
        from src.ui.services.ops_notify import post_ops_message

        sent = await post_ops_message(title=title, body=body, importance=importance)
        _log.info("fill_rate_audit", sent=sent, warns=len(warns), rule_warns=rule_warn_count)
        # M3 移行3 (週次監査): 週次 fill-rate の所見を run_monitors 経由で記録
        try:
            from src.ops.finding_runner import run_monitors
            from src.ops.findings import Finding, Monitor
            from src.storage.run_history import RunHistoryRepository

            weekly_findings: list[Finding] = []
            for w in warns:
                weekly_findings.append(
                    Finding(
                        key=f"data.fill_rate:{w.metric_key}",
                        severity="warn",
                        title=(
                            f"週次抽出急落 ({w.label}): "
                            f"{w.current_pct:.0f}% (基準 {w.baseline_pct:.0f}%)"
                        ),
                        detail={"ratio": round(w.current_pct / 100.0, 3)},
                    )
                )
            for rw in collected_rule_warns:
                rid = str(getattr(rw, "rule_id", rw))
                w_days = int(getattr(rw, "window_days", 28))
                weekly_findings.append(
                    Finding(
                        key=f"data.rule_never_fired:{rid}",
                        severity="info",
                        title=f"ルーティング規則が未発火: {rid} ({w_days} 日)",
                        detail={"window_days": w_days},
                    )
                )
            if collected_dup_pairs:
                max_sim = max(float(getattr(p, "similarity", 0.0)) for p in collected_dup_pairs)
                weekly_findings.append(
                    Finding(
                        key="data.duplicate_situations",
                        severity="info",
                        title=f"重複情勢の候補が {len(collected_dup_pairs)} 組あります",
                        detail={"pairs": len(collected_dup_pairs), "max_sim": round(max_sim, 3)},
                    )
                )
            for dw in collected_dup_body_warns:
                feed = str(getattr(dw, "feed_title", dw))
                cnt = int(getattr(dw, "count", getattr(dw, "duplicate_count", 1)))
                weekly_findings.append(
                    Finding(
                        key=f"data.duplicate_body:{feed}",
                        severity="info",
                        title=f"同一本文の多重出現: {feed} ({cnt} 件)",
                        detail={"count": cnt},
                    )
                )
            run_monitors(
                RunHistoryRepository(),
                [Monitor(name="weekly_fill_rate", check=lambda _r, _n: weekly_findings)],
                now=now,
            )
        except Exception as fe:  # noqa: BLE001 — 所見記録の失敗で週次監査を落とさない
            _log.warning("weekly_fill_rate_findings_failed", error=str(fe)[:160])
        total_section_errors = section_errors + len(metric_failures)
        counts = {
            "findings": len(warns) + rule_warn_count,
            "section_errors": total_section_errors,
        }
        if total_section_errors > 0:
            return JobOutcome("degraded", counts=counts, reason="section_errors")
        return JobOutcome("ok", counts=counts)
    except Exception as e:  # noqa: BLE001 — 監査自体の失敗で scheduler を汚さない
        err = f"{type(e).__name__}: {e}"
        _log.error("fill_rate_audit_failed", error=str(e))
        # 沈黙しない: 失敗も ops へ 1 通出す (本文は例外の型名だけ、2026-11-28)
        try:
            from src.ui.services.ops_notify import post_ops_message

            await post_ops_message(
                title="📊 抽出 fill-rate 週次監査",
                body=(
                    f"⚠️ 監査が失敗しました ({type(e).__name__})。ログ fill_rate_audit_failed を確認"
                ),
                importance="medium",
            )
        except Exception as notify_error:  # noqa: BLE001
            _log.warning("fill_rate_audit_failure_notice_failed", error=str(notify_error)[:80])
        return JobOutcome("failed", counts={"findings": 0, "section_errors": 1}, reason=err[:200])


def build_heartbeat_fill_line(db_path: Path | None = None) -> str | None:
    """heartbeat 用: 番兵 3 指標の直近 7 日被覆 1 行 (取得失敗は None)。

    直近 7 日が過去 28 日被覆の半分未満なら ⚠️ を付ける (沈黙断線を 1 日で露見させる)。
    """
    try:
        con = _connect_default(db_path)
        try:
            now = datetime.now(UTC)
            since = (now - timedelta(days=35)).date().isoformat()
            cutoff_recent = (now - timedelta(days=7)).date().isoformat()
            parts: list[str] = []
            warned = False
            for metric in METRICS:
                if metric.key not in SENTINEL_KEYS:
                    continue
                daily = fetch_daily_rows(con, metric, since)
                rec_n = sum(n for d, n, _ in daily if d >= cutoff_recent)
                rec_f = sum(f for d, _, f in daily if d >= cutoff_recent)
                base_n = sum(n for d, n, _ in daily if d < cutoff_recent)
                base_f = sum(f for d, _, f in daily if d < cutoff_recent)
                rec_pct = 100.0 * rec_f / rec_n if rec_n else 0.0
                base_pct = 100.0 * base_f / base_n if base_n else 0.0
                mark = ""
                if base_pct >= _BASELINE_MIN_PCT and rec_pct < base_pct * _COLLAPSE_RATIO:
                    mark = "⚠️"
                    warned = True
                parts.append(f"{metric.label} {rec_pct:.0f}%{mark}")
            prefix = "⚠️ 抽出7日" if warned else "抽出7日"
            return f"{prefix}: " + " / ".join(parts)
        finally:
            con.close()
    except Exception as e:  # noqa: BLE001 — heartbeat 本体を壊さない
        _log.warning("heartbeat_fill_line_failed", error=str(e)[:80])
        return None
