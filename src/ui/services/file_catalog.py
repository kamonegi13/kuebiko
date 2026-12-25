"""プロンプト / 設定ファイルのカタログ (区分・説明の SSoT)。

UI のプロンプト tab / 設定ファイル tab は生ファイル名の羅列で「何をする
ファイルか」が読めない (2026-08-15 利用者指摘)。本モジュールが
**ファイル → 区分 / 表示名 / 説明** の対応を一元管理し、一覧 API が
これを添えて返す (ラベルは backend 配信の単一 SSoT、という既存規約に従う)。

運用規約: prompts/**/*.j2 / config/**/*.yaml を追加する PR は本カタログにも
1 行足すこと (tests/unit/test_file_catalog.py の網羅テストが強制する)。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

# 一覧表示の区分順 (UI はこの順でグループを描画する)
PROMPT_CATEGORY_ORDER: tuple[str, ...] = (
    "ブリーフィング",
    "ダイジェスト",
    "状況総括 (synthesis)",
    "Spotlight",
    "事象ニュース",
    "共有パーツ",
    "その他",
)

CONFIG_CATEGORY_ORDER: tuple[str, ...] = (
    "情報源",
    "パイプライン",
    "CTI 辞書・語彙",
    "配信・PIR",
    "プロンプト",
    "その他",
)


@dataclass(frozen=True)
class FileInfo:
    """カタログ 1 エントリ (表示専用メタデータ)。"""

    category: str
    label: str
    description: str


PROMPT_CATALOG: dict[str, FileInfo] = {
    "prompts/briefing/summarizer.j2": FileInfo(
        "ブリーフィング",
        "記事要約・翻訳",
        "daily-briefing の per-article 要約 + 和訳 + 重要度/カテゴリ判定。"
        "**構造化編集が有効なため本ファイルは rollback 用の据置コピー** "
        "(実際の判定基準はプロンプトタブのカード編集)",
    ),
    "prompts/synthesis/status_synthesis_skeleton.j2": FileInfo(
        "状況総括 (synthesis)",
        "状況総括の骨格 (code 所有)",
        "status_synthesis の Jinja データ注入部 + block マーカー。指示散文 (blocks) は "
        "DB 所有でプロンプトタブから編集 (層分け 2 本目 2026-08-20)。"
        "seed 合成 = legacy .j2 と byte 一致が golden 不変量",
    ),
    "prompts/digest/pir_daily_focus.j2": FileInfo(
        "ダイジェスト",
        "PIR Daily Focus",
        "morning-brief の PIR 別 24h 集約 (PIR ごとに要点 1-2 文を生成)。"
        "**構造化編集が有効なため本ファイルは rollback 用の据置コピー** "
        "(実際の指示散文はプロンプトタブの骨格 + block 編集、層分け 3 本目 2026-08-20)",
    ),
    "prompts/digest/pir_daily_focus_skeleton.j2": FileInfo(
        "ダイジェスト",
        "PIR Daily Focus の骨格 (code 所有)",
        "pir_daily_focus の Jinja データ注入部 + block マーカー。指示散文 (blocks) は "
        "DB 所有でプロンプトタブから編集 (層分け 3 本目 2026-08-20)。"
        "seed 合成 = legacy .j2 と byte 一致が golden 不変量",
    ),
    "prompts/digest/weekly_recap.j2": FileInfo(
        "ダイジェスト",
        "週次リキャップ",
        "weekly-recap の週間総括 narrative。"
        "**構造化編集が有効なため本ファイルは rollback 用の据置コピー** "
        "(実際の指示散文はプロンプトタブの骨格 + block 編集、層分け 3 本目 2026-08-20)",
    ),
    "prompts/digest/weekly_recap_skeleton.j2": FileInfo(
        "ダイジェスト",
        "週次リキャップの骨格 (code 所有)",
        "weekly_recap の Jinja データ注入部 + block マーカー。指示散文 (blocks) は "
        "DB 所有でプロンプトタブから編集 (層分け 3 本目 2026-08-20)。"
        "seed 合成 = legacy .j2 と byte 一致が golden 不変量",
    ),
    "prompts/digest/deep_dive_rubric.j2": FileInfo(
        "ダイジェスト",
        "深掘り選定ルーブリック",
        "週次深掘りダイジェストの対象記事選定基準 (deep_dive_selector)。"
        "**構造化編集が有効なため本ファイルは rollback 用の据置コピー** "
        "(実際の指示散文はプロンプトタブの骨格 + block 編集、層分け 3 本目 2026-08-20)",
    ),
    "prompts/digest/deep_dive_rubric_skeleton.j2": FileInfo(
        "ダイジェスト",
        "深掘り選定ルーブリックの骨格 (code 所有)",
        "deep_dive_rubric の Jinja データ注入部 + block マーカー。指示散文 (blocks) は "
        "DB 所有でプロンプトタブから編集 (層分け 3 本目 2026-08-20)。"
        "seed 合成 = legacy .j2 と byte 一致が golden 不変量",
    ),
    "prompts/synthesis/status_synthesis.j2": FileInfo(
        "状況総括 (synthesis)",
        "状況総括 narrative",
        "Intel Graph の状況総括レポート生成 (synthesis ティア、1 run 1 呼出)",
    ),
    "prompts/synthesis/nominate.j2": FileInfo(
        "状況総括 (synthesis)",
        "情勢候補の指名",
        "台帳更新の対象とする情勢候補を記事群から指名する。"
        "**構造化編集が有効なため本ファイルは rollback 用の据置コピー** "
        "(実際の指示散文はプロンプトタブの骨格 + block 編集、層分け 7〜12 本目 2026-08-20)",
    ),
    "prompts/synthesis/nominate_skeleton.j2": FileInfo(
        "状況総括 (synthesis)",
        "情勢候補の指名の骨格 (code 所有)",
        "nominate の Jinja データ注入部 + block マーカー。指示散文 (blocks) は "
        "DB 所有でプロンプトタブから編集 (層分け 7〜12 本目 2026-08-20)。"
        "seed 合成 = legacy .j2 と byte 一致が golden 不変量",
    ),
    "prompts/synthesis/detect_new.j2": FileInfo(
        "状況総括 (synthesis)",
        "新規情勢の検出",
        "既存台帳に無い新しい情勢の立ち上げを検出する。"
        "**構造化編集が有効なため本ファイルは rollback 用の据置コピー** "
        "(実際の指示散文はプロンプトタブの骨格 + block 編集、層分け 7〜12 本目 2026-08-20)",
    ),
    "prompts/synthesis/detect_new_v2.j2": FileInfo(
        "状況総括 (synthesis)",
        "新規情勢の検出 (実験: 追跡価値の関門)",
        "**本番経路では使わない実験用**。判定基準に「続報で見立てが動くか」の関門を足した版で、"
        "replay ハーネス (scripts/replay_detect_prefilter.py --mode prompt) が明示指定する。"
        "2026-09-19 の A/B では回収が変わらず不採用 (SYNTHESIS §50)",
    ),
    "prompts/synthesis/detect_ml_select.j2": FileInfo(
        "状況総括 (synthesis)",
        "新規情勢の検出 (実験: ML が選定主体)",
        "**本番経路では使わない実験用**。ML が選んだ記事を「開く対象」として渡し、LLM は claim を"
        "書いてまとめるだけにする版。replay ハーネス (--mode select) が明示指定する "
        "(SYNTHESIS §50-51)",
    ),
    "prompts/synthesis/detect_cluster_claim.j2": FileInfo(
        "状況総括 (synthesis)",
        "新規情勢の検出 (分けた形: 塊 → claim)",
        "`DETECT_DECOMPOSE` (既定 0 = 使われない) の書き手。機械的に塊化済みの記事群を "
        "claim 1 文に書く (選び直し・束ねはしない)。shadow は記録のみ、1 で本番の開設に使う "
        "(M2、2026-10-16)",
    ),
    "prompts/synthesis/detect_new_skeleton.j2": FileInfo(
        "状況総括 (synthesis)",
        "新規情勢の検出の骨格 (code 所有)",
        "detect_new の Jinja データ注入部 + block マーカー。指示散文 (blocks) は "
        "DB 所有でプロンプトタブから編集 (層分け 7〜12 本目 2026-08-20)。"
        "seed 合成 = legacy .j2 と byte 一致が golden 不変量",
    ),
    "prompts/synthesis/ground_ach.j2": FileInfo(
        "状況総括 (synthesis)",
        "証拠接地 + ACH (初回)",
        "情勢の初回評価: 証拠接地 → 競合仮説分析 (ACH) → 確度較正。"
        "**構造化編集が有効なため本ファイルは rollback 用の据置コピー** "
        "(実際の指示散文はプロンプトタブの骨格 + block 編集、層分け 7〜12 本目 2026-08-20)",
    ),
    "prompts/synthesis/ground_ach_skeleton.j2": FileInfo(
        "状況総括 (synthesis)",
        "証拠接地 + ACH (初回) の骨格 (code 所有)",
        "ground_ach の Jinja データ注入部 (ソース本文・仮説メニューのループ) + block マーカー。"
        "指示散文 (blocks) は DB 所有でプロンプトタブから編集 (層分け 7〜12 本目 2026-08-20)。"
        "seed 合成 = legacy .j2 と byte 一致が golden 不変量",
    ),
    "prompts/synthesis/ground_incremental.j2": FileInfo(
        "状況総括 (synthesis)",
        "証拠接地 (増分)",
        "既存情勢への増分 ACH 更新 (新規証拠の取込 + 指標の照会)。"
        "**構造化編集が有効なため本ファイルは rollback 用の据置コピー** "
        "(実際の指示散文はプロンプトタブの骨格 + block 編集、層分け 7〜12 本目 2026-08-20)",
    ),
    "prompts/synthesis/ground_incremental_skeleton.j2": FileInfo(
        "状況総括 (synthesis)",
        "証拠接地 (増分) の骨格 (code 所有)",
        "ground_incremental の Jinja データ注入部 (前回判定・新着ソース・仮説メニューのループ) + "
        "block マーカー。指示散文 (blocks) は DB 所有でプロンプトタブから編集 "
        "(層分け 7〜12 本目 2026-08-20)。seed 合成 = legacy .j2 と byte 一致が golden 不変量",
    ),
    "prompts/synthesis/claim_rewrite.j2": FileInfo(
        "状況総括 (synthesis)",
        "見立て反転後の claim 書き直し",
        "台帳の見立てが反転確定したのに結論文 (claim) が前回のままのとき、新しい見立てに合わせて"
        "claim だけを書き直す小さなプロンプト。",
    ),
    "prompts/synthesis/claim_direction_rewrite.j2": FileInfo(
        "状況総括 (synthesis)",
        "見立てと食い違う claim の書き直し",
        "見立てが動いていないのに結論文 (claim) が見立ての向きを否定・肯定しているとき、見立てに"
        "合わせて claim だけを書き直す小さなプロンプト。",
    ),
    "prompts/synthesis/adversarial.j2": FileInfo(
        "状況総括 (synthesis)",
        "対称 adversarial 検証",
        "評価の過確信を防ぐ反対仮説側からの検証パス。"
        "**構造化編集が有効なため本ファイルは rollback 用の据置コピー** "
        "(実際の指示散文はプロンプトタブの骨格 + block 編集、層分け 7〜12 本目 2026-08-20)",
    ),
    "prompts/synthesis/adversarial_skeleton.j2": FileInfo(
        "状況総括 (synthesis)",
        "対称 adversarial 検証の骨格 (code 所有)",
        "adversarial の Jinja データ注入部 (judgments/evidence のループ) + block マーカー。"
        "指示散文 (blocks) は DB 所有でプロンプトタブから編集 (層分け 7〜12 本目 2026-08-20)。"
        "seed 合成 = legacy .j2 と byte 一致が golden 不変量",
    ),
    "prompts/synthesis/render.j2": FileInfo(
        "状況総括 (synthesis)",
        "narrative 射影",
        "canonical estimate から報告 narrative への射影 (状態中心アーキテクチャの出力側)。"
        "**構造化編集が有効なため本ファイルは rollback 用の据置コピー** "
        "(実際の指示散文はプロンプトタブの骨格 + block 編集 (プロンプト id は synthesis_render)、"
        "層分け 7〜12 本目 2026-08-20)",
    ),
    "prompts/synthesis/render_skeleton.j2": FileInfo(
        "状況総括 (synthesis)",
        "narrative 射影の骨格 (code 所有)",
        "render (プロンプト id: synthesis_render) の Jinja データ注入部 "
        "(moved/standing/pir_rollup/relation_lines のループ、headline_mode 分岐) + block マーカー。"
        "指示散文 (blocks) は DB 所有でプロンプトタブから編集 (層分け 7〜12 本目 2026-08-20)。"
        "seed 合成 = legacy .j2 と byte 一致が golden 不変量",
    ),
    "prompts/spotlight/pir_spotlight.j2": FileInfo(
        "Spotlight",
        "PIR Spotlight",
        "PIR 縦断の週次 narrative (headline + key_events + outlook)。"
        "**構造化編集が有効なため本ファイルは rollback 用の据置コピー** "
        "(実際の指示散文はプロンプトタブの骨格 + block 編集、層分け 3 本目 2026-08-20)",
    ),
    "prompts/spotlight/pir_spotlight_skeleton.j2": FileInfo(
        "Spotlight",
        "PIR Spotlight の骨格 (code 所有)",
        "pir_spotlight の Jinja データ注入部 + block マーカー。指示散文 (blocks) は "
        "DB 所有でプロンプトタブから編集 (層分け 3 本目 2026-08-20)。"
        "seed 合成 = legacy .j2 と byte 一致が golden 不変量",
    ),
    "prompts/eventnews/refine_v7.j2": FileInfo(
        "事象ニュース",
        "事象ニュース精製 v7 (anchor つき)",
        "n20 T5。facts・caveats・discrepancies に出典の原文の逐語 anchor を足した版。"
        "旗 FACT_ANCHOR=on / shadow のときだけ使う (既定 off、src/eventnews/fact_anchor.py)",
    ),
    "prompts/eventnews/refine_v8.j2": FileInfo(
        "事象ニュース",
        "事象ニュース精製 v8 (anchor + subject)",
        "帰属の関門 step 2。v7 + 行ごとの subject (言う・する主体の原文の表記)。"
        "旗 EVENTNEWS_SUBJECT_SCHEMA=1 かつ FACT_ANCHOR=on のときだけ使う (既定 0、"
        "src/eventnews/subject_gate.py)",
    ),
    "prompts/eventnews/refine_v9_slim.j2": FileInfo(
        "事象ニュース",
        "事象ニュース精製 v9 slim (discrepancies 分離)",
        "本体生成から discrepancies を外したスリム版。旗 EVENTNEWS_SPLIT_DISCREPANCY=1 のとき"
        "だけ使う (既定 0、src/eventnews/generator.py)。相違点は discrepancy_check.j2 へ分離",
    ),
    "prompts/eventnews/discrepancy_check.j2": FileInfo(
        "事象ニュース",
        "事象ニュース 相違点抽出 (2+ 媒体専用)",
        "異なる媒体が 2 件以上ある事象だけを対象に報告間の事実の食い違いを抽出する専用プロンプト。"
        "旗 EVENTNEWS_SPLIT_DISCREPANCY=1 のときだけ使う (既定 0、"
        "src/eventnews/discrepancy_check.py)",
    ),
    "prompts/synthesis/render_v9.j2": FileInfo(
        "状況総括 (synthesis)",
        "narrative 射影 v9 (節の部品)",
        "n20 T5 (U-B)。判定ごとの world/implication の文だけを書かせ、確度語・反証・対立仮説は"
        "コードが描く。旗 SLOT_RENDER=on / shadow のときだけ使う (既定 off、slot_render.py)",
    ),
    "prompts/synthesis/render_patterns.j2": FileInfo(
        "状況総括 (synthesis)",
        "横断パターン v10 (パターンごとの文)",
        "判定をコードが地域×種別でまとめたパターンごとに 1〜2 文・見出し・注視点だけを書かせる。"
        "横断パターン版の状況総括プロンプト (pattern_render.py)",
    ),
    "prompts/synthesis/overall_assessment.j2": FileInfo(
        "状況総括 (synthesis)",
        "冒頭の総括 (期間全体の判断)",
        "前期間との差・新しい主体と手口・常設の問いの動き・S3・日本の材料 (コードが数えた値) から"
        "総括の 2〜4 文だけを書かせる。旗 SYNTHESIS_OVERALL_ASSESSMENT=1 / shadow のときだけ使う"
        " (既定 0、overall_render.py)",
    ),
    "prompts/spotlight/pir_spotlight_staged_v7.j2": FileInfo(
        "Spotlight",
        "PIR Spotlight 多段 v7",
        "n20 T5 (U-A)。主要事象 → 但し書き・未解明点 → 観点 a・b の 3 段。(c) は対応表、"
        "(d) なし。旗 SPOTLIGHT_STAGED=on / shadow のときだけ使う (既定 off、staged.py)",
    ),
    "prompts/digest/weekly_recap_v3.j2": FileInfo(
        "ダイジェスト",
        "週次リキャップ v3 (要点の構造)",
        "n20 T5。節を要点 {text, article_ids} の並びで書かせ、本文はコードが組む。"
        "旗 DEEP_DIVE_SLOT_RENDER=on / shadow のときだけ使う (既定 off、recap_points.py)",
    ),
    "prompts/eventnews/refine.j2": FileInfo(
        "事象ニュース",
        "事象ニュース精製",
        "群化済みメンバー記事群 (同一事象の複数報道) を 1 本の structured ニュースへ精製する "
        "(headline/BLUF/報じられた事実/ソース間の相違/未確認・不明)。v1 は shadow 運用 "
        "(スケジューラ未接続、docs/event_news_design.md 参照)",
    ),
    "prompts/_persona.j2": FileInfo(
        "共有パーツ",
        "共有ペルソナ (公開版)",
        "読み物系プロンプトが {% include %} する共通ペルソナ文",
    ),
    "prompts/_persona_local.j2": FileInfo(
        "共有パーツ",
        "共有ペルソナ (ローカル上書き)",
        "運用者ローカルのペルソナ上書き (gitignore、存在すれば公開版より優先)",
    ),
}

CONFIG_CATALOG: dict[str, FileInfo] = {
    "config/sources/feeds.yaml": FileInfo(
        "情報源",
        "RSS feed 購読",
        "直接 RSS の購読リスト (初回 seed 専用 — runtime SSoT は DB、UI 編集は購読ソース画面)",
    ),
    "config/sources/watchers.yaml": FileInfo(
        "情報源",
        "sitemap watcher",
        "RSS の無い一次ソースの sitemap 監視 (初回 seed 専用 — runtime SSoT は DB)",
    ),
    "config/sources/scrapers.yaml": FileInfo(
        "情報源",
        "HTML scraper",
        "HTML スクレイパー型ソース (初回 seed 専用 — runtime SSoT は DB)",
    ),
    "config/sources/source_quality.yaml": FileInfo(
        "情報源",
        "ソース品質 (降格・cap)",
        "ソース別の品質補正 (初回 seed 専用 — runtime SSoT は DB)",
    ),
    "config/sources/source_reliability.yaml": FileInfo(
        "情報源",
        "ソース信頼度 (出典バッジ)",
        "出典の信頼度分類 (ICD 203 系バッジの根拠、source_basis が参照)",
    ),
    "config/fetch/hostile_domains.yaml": FileInfo(
        "情報源",
        "敵対的 host の規則 (公開版)",
        "取得ポリシーが厳しめに扱う ccTLD と一覧の形式の例 (hostile_hosts が読む。再起動で反映)。"
        "一覧は公開版が SSoT (ローカル上書きは任意の追加)",
    ),
    # ── 運用者ローカルの上書き層 (config/local/、gitignore。無くてもよい — docs/local_overlay.md)
    "config/local/hostile_domains.yaml": FileInfo(
        "情報源",
        "敵対的 host の一覧 (ローカル上書き)",
        "運用者ローカルの登録ドメイン一覧 (gitignore、公開版に和集合で重なる。再起動で反映)",
    ),
    "config/local/source_reliability.yaml": FileInfo(
        "情報源",
        "ソース信頼度 (ローカル上書き)",
        "運用者ローカルの信頼度分類の追加分 (gitignore、公開版に和集合で重なる)",
    ),
    "config/local/source_reliability_overrides.yaml": FileInfo(
        "情報源",
        "ソース信頼度の上書き",
        "初回 seed 元 (ローカル層、gitignore)。runtime の上書きは DB (config_store) が SSoT",
    ),
    "config/sources/source_reliability_overrides.yaml": FileInfo(
        "情報源",
        "ソース信頼度の上書き (旧・seed 専用)",
        "非推奨。runtime は DB (config_store) で、DB 未投入の初回 seed 元としてだけ読む。"
        "後続コミットで削除予定",
    ),
    "config/runtime_flags.yaml": FileInfo(
        "その他",
        "旗 (環境変数) の registry",
        "旗の既定・本番の現在値・判定期日の SSoT (test_runtime_flags_registry.py が検査)",
    ),
    "config/pipelines.yaml": FileInfo(
        "パイプライン",
        "パイプライン宣言",
        "実行パイプラインの宣言 (bespoke scraper 含む、git 管理のまま = DB 移行対象外)",
    ),
    "config/cti/actor_aliases.yaml": FileInfo(
        "CTI 辞書・語彙",
        "アクター辞書",
        "脅威アクターの canonical + 別名辞書 (actor_normalizer / リコール層の基盤)",
    ),
    "config/cti/actor_aliases.translated.yaml": FileInfo(
        "CTI 辞書・語彙",
        "アクター辞書 和訳",
        "アクター辞書の説明文 和訳キャッシュ (MITRE 同期の LLM 和訳出力)",
    ),
    "config/cti/malware_aliases.yaml": FileInfo(
        "CTI 辞書・語彙",
        "マルウェア別名辞書",
        "マルウェア/ツール名の canonical + 別名",
    ),
    "config/cti/tag_registry.yaml": FileInfo(
        "CTI 辞書・語彙",
        "言及タグ レジストリ",
        "言及タグ層の entity 種別定義 (新 entity_type はここ + テストの両方に追加)",
    ),
    "config/cti/countries.yaml": FileInfo(
        "CTI 辞書・語彙",
        "国語彙 (victim 国)",
        "被害国の正規化語彙 (diamond_model / geo map が参照する SSoT)",
    ),
    "config/cti/victim_sectors.yaml": FileInfo(
        "CTI 辞書・語彙",
        "被害セクタ語彙",
        "被害組織セクタの正規化語彙 (sector ラベルの SSoT)",
    ),
    "config/cti/ttp_evidence.yaml": FileInfo(
        "CTI 辞書・語彙",
        "TTP の裏付け語",
        "LLM の ATT&CK 技術を本文で裏付ける言い回し (日英)。無い技術は取込で落とす",
    ),
    "config/cti/non_adversary_operations.yaml": FileInfo(
        "CTI 辞書・語彙",
        "敵の作戦ではない作戦名",
        "軍事・政策・法執行の作戦名。campaign 指標から外す",
    ),
    "config/cti/pmesii_default_mapping.yaml": FileInfo(
        "CTI 辞書・語彙",
        "PMESII 既定マッピング",
        "カテゴリ → PMESII 軸の既定対応 (taxonomy_normalizer が参照)",
    ),
    "config/delivery/routing_rules.yaml": FileInfo(
        "配信・PIR",
        "配信ルール",
        "チャンネル配信ルール (初回 seed 専用 — runtime SSoT は DB、UI 編集は情報フロー画面)",
    ),
    "config/delivery/pir.yaml": FileInfo(
        "配信・PIR",
        "PIR (優先情報要件)",
        "PIR 定義 (初回 seed 専用 — runtime SSoT は DB、UI 編集は PIR 画面)",
    ),
    "config/prompts/summarizer_rubric.yaml": FileInfo(
        "プロンプト",
        "記事要約の判定基準",
        "summarizer の判定基準 (初回 seed 専用 — runtime SSoT は DB、UI 編集はプロンプトタブ)",
    ),
    "config/prompts/status_synthesis_rubric.yaml": FileInfo(
        "プロンプト",
        "状況総括の編集層 (blocks)",
        "status_synthesis の指示散文 (初回 seed 専用 — runtime SSoT は DB、"
        "UI 編集はプロンプトタブ。層分け 2 本目 2026-08-20)",
    ),
    "config/prompts/weekly_recap_rubric.yaml": FileInfo(
        "プロンプト",
        "週次リキャップの編集層 (blocks)",
        "weekly_recap の指示散文 (初回 seed 専用 — runtime SSoT は DB、"
        "UI 編集はプロンプトタブ。層分け 3 本目 2026-08-20)",
    ),
    "config/prompts/pir_daily_focus_rubric.yaml": FileInfo(
        "プロンプト",
        "PIR Daily Focus の編集層 (blocks)",
        "pir_daily_focus の指示散文 (初回 seed 専用 — runtime SSoT は DB、"
        "UI 編集はプロンプトタブ。層分け 3 本目 2026-08-20)",
    ),
    "config/prompts/pir_daily_focus_rubric_v6_2.yaml": FileInfo(
        "プロンプト",
        "PIR Daily Focus v6.2 (s24c 用の編集層)",
        "s24c のときだけ使う SIR 別の要点の文面 (DB は介さない。モデルが s24c 系、または "
        "PIR_FOCUS_PROMPT_V6=1。2026-10-22)",
    ),
    "config/prompts/pir_daily_focus_rubric_v6_3.yaml": FileInfo(
        "プロンプト",
        "SIR 別の要点 v6.3 (短い答え、学習したモデル用)",
        "model_registry の focus_v63 を立てたモデルにだけ使う文面 "
        "(DB は介さない。v6.2 の 3 節の置き換え、2026-12-11)",
    ),
    "config/prompts/summarizer_rubric_v8r4.yaml": FileInfo(
        "プロンプト",
        "記事要約の判定基準 v8r4 (s24c 用)",
        "SUMMARIZER_RUBRIC_V8R4=1 のとき DB より優先して使う写し (DB は書かない。2026-10-22)",
    ),
    "config/prompts/summarizer_rubric_v8r5.yaml": FileInfo(
        "プロンプト",
        "記事要約の判定基準 v8r5 (s27 の教師用)",
        "v8r4 の写しで importance 節だけ変更 (日本の組織の被害を攻撃か否かで分ける)。"
        "本番の要約は読まない (2026-11-28)",
    ),
    "config/prompts/summarizer_rubric_v8r8.yaml": FileInfo(
        "プロンプト",
        "記事要約の判定基準 v8r8 (s27 の教師用)",
        "v8r7 に日本の組織の被害の節と優先の 1 文を足したもの。s27 の切替で DB へ保存してから"
        " SUMMARIZER_RUBRIC_V8R4=0 にする。それまで本番の要約は読まない (2026-11-28)",
    ),
    "config/prompts/deep_dive_rubric.yaml": FileInfo(
        "プロンプト",
        "深掘り選定ルーブリックの編集層 (blocks)",
        "deep_dive_rubric の指示散文 (初回 seed 専用 — runtime SSoT は DB、"
        "UI 編集はプロンプトタブ。層分け 3 本目 2026-08-20)",
    ),
    "config/prompts/pir_spotlight_rubric.yaml": FileInfo(
        "プロンプト",
        "PIR Spotlight の編集層 (blocks)",
        "pir_spotlight の指示散文 (初回 seed 専用 — runtime SSoT は DB、"
        "UI 編集はプロンプトタブ。層分け 3 本目 2026-08-20)",
    ),
    "config/prompts/ground_ach_rubric.yaml": FileInfo(
        "プロンプト",
        "証拠接地 + ACH (初回) の編集層 (blocks)",
        "ground_ach の指示散文 (初回 seed 専用 — runtime SSoT は DB、"
        "UI 編集はプロンプトタブ。層分け 7〜12 本目 2026-08-20)",
    ),
    "config/prompts/ground_incremental_rubric.yaml": FileInfo(
        "プロンプト",
        "証拠接地 (増分) の編集層 (blocks)",
        "ground_incremental の指示散文 (初回 seed 専用 — runtime SSoT は DB、"
        "UI 編集はプロンプトタブ。層分け 7〜12 本目 2026-08-20)",
    ),
    "config/prompts/nominate_rubric.yaml": FileInfo(
        "プロンプト",
        "情勢候補の指名の編集層 (blocks)",
        "nominate の指示散文 (初回 seed 専用 — runtime SSoT は DB、"
        "UI 編集はプロンプトタブ。層分け 7〜12 本目 2026-08-20)",
    ),
    "config/prompts/detect_new_rubric.yaml": FileInfo(
        "プロンプト",
        "新規情勢の検出の編集層 (blocks)",
        "detect_new の指示散文 (初回 seed 専用 — runtime SSoT は DB、"
        "UI 編集はプロンプトタブ。層分け 7〜12 本目 2026-08-20)",
    ),
    "config/prompts/adversarial_rubric.yaml": FileInfo(
        "プロンプト",
        "対称 adversarial 検証の編集層 (blocks)",
        "adversarial の指示散文 (初回 seed 専用 — runtime SSoT は DB、"
        "UI 編集はプロンプトタブ。層分け 7〜12 本目 2026-08-20)",
    ),
    "config/prompts/synthesis_render_rubric.yaml": FileInfo(
        "プロンプト",
        "narrative 射影の編集層 (blocks)",
        "render (プロンプト id: synthesis_render) の指示散文 (初回 seed 専用 — runtime SSoT は DB、"
        "UI 編集はプロンプトタブ。層分け 7〜12 本目 2026-08-20)",
    ),
    "config/prompts/ioc_llm_verifier_rubric.yaml": FileInfo(
        "プロンプト",
        "IoC LLM 検証の編集層 (blocks)",
        "ioc_llm_verifier の指示散文 (初回 seed 専用 — runtime SSoT は DB、"
        "UI 編集はプロンプトタブ。Python コードが構造を所有する動的プロンプト "
        "= group 4 の 1 本目、2026-08-21)",
    ),
    "config/prompts/ioc_llm_verifier_rubric_v2.yaml": FileInfo(
        "プロンプト",
        "IoC LLM 検証の編集層 版 2 (s27 用の写し)",
        "s27 の教師と同文 (DROP に CVE ID の羅列を 1 行足す)。DB へは切替時に API で保存する "
        "(seed ではない。2026-12-17)",
    ),
    "config/prompts/judgment_rubric.yaml": FileInfo(
        "プロンプト",
        "統合判断分類器の編集層 (blocks)",
        "judgment_classifier の指示散文 (初回 seed 専用 — runtime SSoT は DB、"
        "UI 編集はプロンプトタブ。Python コードが構造を所有する動的プロンプト "
        "= group 4 の 2 本目、2026-08-21)",
    ),
    "config/prompts/triage_rubric.yaml": FileInfo(
        "プロンプト",
        "記事 triage (重要度判定) の編集層 (blocks)",
        "article_triage の PIR-driven 経路の指示散文 (初回 seed 専用 — runtime SSoT は DB、"
        "UI 編集はプロンプトタブ。high/medium 判定基準は PIR レイヤの動的注入のため対象外。"
        "Python コードが構造を所有する動的プロンプト = group 4 の 3 本目・最終、2026-08-21)",
    ),
}

_FALLBACK_CATEGORY = "その他"


def annotate_files(
    files: list[str], catalog: dict[str, FileInfo], category_order: tuple[str, ...]
) -> list[dict[str, Any]]:
    """ファイル一覧を区分ごとのグループ構造に整形する (UI 表示用)。

    カタログ未登録のファイルは「その他」区分にファイル名のまま出す
    (新ファイルが UI から消える事故を防ぐ。登録漏れは網羅テストが検出する)。
    """
    grouped: dict[str, list[dict[str, Any]]] = {}
    for path in files:
        info = catalog.get(path)
        category = info.category if info else _FALLBACK_CATEGORY
        entry: dict[str, Any] = {
            "path": path,
            "label": info.label if info else path.rsplit("/", 1)[-1],
            "description": info.description if info else "",
        }
        grouped.setdefault(category, []).append(entry)
    ordered = [c for c in category_order if c in grouped]
    # category_order 外の区分も落とさない (定義ミス時の可視性優先)
    ordered.extend(c for c in grouped if c not in ordered)
    return [{"category": c, "files": grouped[c]} for c in ordered]
