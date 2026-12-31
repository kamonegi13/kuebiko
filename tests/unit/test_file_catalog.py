"""ファイルカタログ (区分/説明 SSoT) のテスト。

核心は網羅性の強制: prompts/*.j2 / config/*.yaml を追加したら
カタログにも 1 行足す、という運用規約をテストで固定する。
"""

from __future__ import annotations

from pathlib import Path

from src.ui.services.file_catalog import (
    CONFIG_CATALOG,
    CONFIG_CATEGORY_ORDER,
    PROMPT_CATALOG,
    PROMPT_CATEGORY_ORDER,
    annotate_files,
)

_REPO_ROOT = Path(__file__).resolve().parents[2]


# gitignore の生成物 (開発機にだけある。.gitignore の config/cti/actor_aliases.*.yaml)
_GITIGNORED_GENERATED_CONFIG = frozenset(
    {"config/cti/actor_aliases.enriched.yaml", "config/cti/actor_aliases.translated.yaml"}
)


class TestCatalogCompleteness:
    def test_every_prompt_file_is_cataloged(self) -> None:
        # rglob 格上げ (2026-08-16): 区分サブディレクトリ (briefing/ 等) 配下も網羅する。
        # glob("*.j2") はトップレベルしか見ないため、区分サブディレクトリのファイルが
        # 未登録でも検出できなかった (F7)。
        actual = {
            f"prompts/{p.relative_to(_REPO_ROOT / 'prompts').as_posix()}"
            for p in (_REPO_ROOT / "prompts").rglob("*.j2")
            # 運用者ローカルのペルソナ (gitignore) は開発機にだけあるので数えない
            if p.name != "_persona_local.j2"
        }
        # +status_synthesis_skeleton (層分け 2 本目 2026-08-20)
        # +weekly_recap_skeleton / pir_daily_focus_skeleton / deep_dive_rubric_skeleton /
        # pir_spotlight_skeleton (層分け 3 本目 2026-08-20、digest/spotlight 群 4 本)
        # +ground_ach_skeleton / ground_incremental_skeleton / nominate_skeleton /
        # detect_new_skeleton / adversarial_skeleton / render_skeleton
        # (層分け 7〜12 本目 2026-08-20、grounded ACH 群 6 本)
        # +eventnews/refine.j2 (事象単位ニュース §9、2026-08-23)
        # +synthesis/detect_new_v2.j2 / detect_ml_select.j2 (detect の A/B 実験用、2026-09-19)。
        # **本番経路では使わない** (replay ハーネスが --mode prompt / select で明示指定する)。
        # +synthesis/detect_cluster_claim.j2 (DETECT_DECOMPOSE の塊 → claim、既定 off、2026-10-16)。
        # (_persona_local.j2 を数えない形に 2026-10-30 変更。旧 30 はそれを含む開発機の数)
        # +eventnews/refine_v7.j2 / synthesis/render_v9.j2 / spotlight/pir_spotlight_staged_v7.j2 /
        # digest/weekly_recap_v3.j2 (n20 T5、旗の下だけで使う、既定 off、2026-11-02)。
        # +synthesis/render_patterns.j2 (SYNTHESIS_PATTERNS の下だけ、既定 off、2026-11-17)。
        # +synthesis/claim_direction_rewrite.j2 (LEDGER_CLAIM_DIRECTION_GATE=on のみ、11-10)。
        # +synthesis/overall_assessment.j2 (SYNTHESIS_OVERALL_ASSESSMENT の下だけ、既定 0、11-28)。
        # +eventnews/refine_v8.j2 (帰属の関門 step 2、EVENTNEWS_SUBJECT_SCHEMA、既定 0、11-16)。
        # +eventnews/refine_v9_slim.j2 / eventnews/discrepancy_check.j2
        # (EVENTNEWS_SPLIT_DISCREPANCY、既定 0、12-25)。
        # -synthesis/render.j2, synthesis/render_skeleton.j2 (LM-06: 旧 render 経路撤去、2026-12-28)
        # -eventnews/refine.j2 (LM-07: v6 テンプレート撤去、2026-12-28)
        # -synthesis/detect_new_v2.j2 (LM-07: 実験用テンプレート撤去、2026-12-28)
        assert len(actual) == 35
        missing = actual - set(PROMPT_CATALOG)
        assert not missing, f"カタログ未登録のプロンプト: {sorted(missing)}"

    def test_every_config_file_is_cataloged(self) -> None:
        actual = {
            f"config/{p.relative_to(_REPO_ROOT / 'config').as_posix()}"
            for p in (_REPO_ROOT / "config").rglob("*.yaml")
            # 運用者ローカルの上書き層 (gitignore) は開発機にだけあるので数えない
            if p.relative_to(_REPO_ROOT / "config").parts[0] != "local"
        } - _GITIGNORED_GENERATED_CONFIG
        # +status_synthesis_rubric seed (層分け 2 本目 2026-08-20)
        # +weekly_recap_rubric / pir_daily_focus_rubric / deep_dive_rubric /
        # pir_spotlight_rubric seed (層分け 3 本目 2026-08-20)
        # +ground_ach_rubric / ground_incremental_rubric / nominate_rubric /
        # detect_new_rubric / adversarial_rubric / synthesis_render_rubric seed
        # (層分け 7〜12 本目 2026-08-20)
        # +ioc_llm_verifier_rubric seed (group 4 の 1 本目、python_block kind、2026-08-21)
        # +judgment_rubric seed (group 4 の 2 本目、python_block kind、2026-08-21)
        # +triage_rubric seed (group 4 の 3 本目・最終、python_block kind、2026-08-21)
        # +ttp_evidence / non_adversary_operations (TTP の関門・campaign の整理、2026-09-27)
        # +pir_daily_focus_rubric_v6_2 / summarizer_rubric_v8r4 (s24c 切替用の写し、2026-10-22)
        # +fetch/hostile_domains (公開版の規則)。source_reliability_overrides は seed 専用の非推奨
        # として残す (DB へ移行、削除は後続コミット)。生成物 (gitignore) とローカル層を数えない形に
        # (2026-10-30。旧 35 は開発機の生成物 2 本を含む数)
        # +runtime_flags (旗の registry、2026-11-27)
        # +summarizer_rubric_v8r5 (s27 の教師用の写し、2026-11-28)
        # +pir_daily_focus_rubric_v6_3 (短い答え、学習したモデル用、2026-12-11)
        # +ioc_llm_verifier_rubric_v2 (s27 用の写し、2026-12-17)
        # -summarizer_rubric_v8r4/v8r5/v8r8 (FL-12: seed 更新に伴い削除、2026-12-28)
        # +data_registry.yaml (M10: 保存物の台帳、2026-12-28)
        # -synthesis_render_rubric.yaml (LM-06: 旧 render 経路撤去、2026-12-28)
        # +inducements.yaml (M14: 誘発の台帳、2026-12-28)
        # +config/cti/vendors.yaml (KB-0-04 / G-08: ベンダ・AI基盤・非アクター統一辞書、2026-12-29)
        # +kb_wikidata_sector_map / kb_homonym_risk / kb_curated_links (KB-1-02、2026-12-29)
        # +config/cti/lanes_and_theatres.yaml (P0-03: レーン・戦域 SSoT、2026-12-31)
        assert len(actual) == 43
        missing = actual - set(CONFIG_CATALOG)
        assert not missing, f"カタログ未登録の設定ファイル: {sorted(missing)}"

    def test_catalog_has_no_ghost_entries(self) -> None:
        # 削除済みファイルのカタログ残骸を検出 (_persona_local は gitignore のため任意)
        optional = (
            {"prompts/_persona_local.j2"}
            | _GITIGNORED_GENERATED_CONFIG
            | {k for k in CONFIG_CATALOG if k.startswith("config/local/")}
        )
        for key in list(PROMPT_CATALOG) + list(CONFIG_CATALOG):
            if key in optional:
                continue
            assert (_REPO_ROOT / key).exists(), f"実体の無いカタログエントリ: {key}"

    def test_categories_are_known(self) -> None:
        for info in PROMPT_CATALOG.values():
            assert info.category in PROMPT_CATEGORY_ORDER
        for info in CONFIG_CATALOG.values():
            assert info.category in CONFIG_CATEGORY_ORDER

    def test_prompt_category_includes_new_group(self) -> None:
        # summarizer_rubric.yaml の追加に伴う新区分 (2026-08-16)
        assert "プロンプト" in CONFIG_CATEGORY_ORDER


class TestAnnotateFiles:
    def test_groups_follow_category_order(self) -> None:
        files = ["prompts/_persona.j2", "prompts/briefing/summarizer.j2"]
        groups = annotate_files(files, PROMPT_CATALOG, PROMPT_CATEGORY_ORDER)
        assert [g["category"] for g in groups] == ["ブリーフィング", "共有パーツ"]

    def test_unknown_file_falls_back_to_misc(self) -> None:
        groups = annotate_files(["prompts/brand_new.j2"], PROMPT_CATALOG, PROMPT_CATEGORY_ORDER)
        assert groups == [
            {
                "category": "その他",
                "files": [
                    {"path": "prompts/brand_new.j2", "label": "brand_new.j2", "description": ""}
                ],
            }
        ]

    def test_entry_carries_label_and_description(self) -> None:
        groups = annotate_files(
            ["config/sources/feeds.yaml"], CONFIG_CATALOG, CONFIG_CATEGORY_ORDER
        )
        entry = groups[0]["files"][0]
        assert entry["label"] == "RSS feed 購読"
        assert "seed" in entry["description"]
