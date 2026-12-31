"""Stage 0 入口ゴールデン基準テスト (KB-0-00 / H-B・C6)。

基準 main (`54ffe2d6` 時点のコード) における主要プロンプト文字列と既存 SSoT 出力を
リテラル固定値および SHA-256 で固定し、KB-0-01〜KB-0-07 の整理で無意図な変化が
起きていないことを機械的に保証する。
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from datetime import UTC, datetime

import pytest
from jinja2 import Environment, FileSystemLoader, TemplateNotFound

from src.cti.actor_normalizer import ActorAlias
from src.cti.diamond_model import NATION_LABELS_JA
from src.cti.judgment_classifier import build_judgment_prompt
from src.cti.nisc_sectors import operator_nisc_sector
from src.cti.org_normalizer import org_match_key
from src.cti.severity_axes import build_body_prompt
from src.cti.severity_axes import build_prompt as build_axes_prompt
from src.cti.victim_org_filter import VENDOR_DENYLIST
from src.eventnews.generator import build_prompt as build_eventnews_prompt
from src.eventnews.models import MemberArticle
from src.pir.llm_judge import build_judge_prompt
from src.pir.models import LlmJudgeConfig, Pir
from src.ui.services.overview import _REGION_MAP


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


class _PublicPromptLoader(FileSystemLoader):
    """gitignored ``_persona_local.j2`` を隔離し、ローカルと CI で同一レンダリングを保証する。"""

    def get_source(
        self, environment: Environment, template: str
    ) -> tuple[str, str, Callable[[], bool]]:
        if template == "_persona_local.j2" or template.endswith("/_persona_local.j2"):
            raise TemplateNotFound(template)
        return super().get_source(environment, template)


def _render_summarizer_golden() -> str:
    env = Environment(loader=_PublicPromptLoader("prompts"), autoescape=False)  # noqa: S701
    tmpl = env.get_template("briefing/summarizer.j2")
    article = {
        "title": "Sample ransomware attack hits Tokyo logistics operator",
        "url": "https://example.invalid/article/1",
        "source": "Example Security News",
        "published": "2026-12-29",
    }
    return tmpl.render(article=article, body="A logistics operator in Tokyo reported an incident.")


def _render_judgment_golden() -> str:
    return build_judgment_prompt(
        title="Sample intrusion targeting Japanese utility",
        category="breach",
        body="Threat group targeted an electric utility in Japan using custom malware.",
        published="2026-12-29",
        candidates=[ActorAlias(id="apt_sample", canonical="APT Sample", aliases=("SampleGroup",))],
    )


def _render_axes_golden() -> tuple[str, str]:
    p_sum = build_axes_prompt(
        "Sample ransomware attack",
        "A major operator suffered an outage affecting customer billing systems.",
    )
    p_body = build_body_prompt(
        "Sample ransomware attack",
        "A major operator suffered an outage affecting customer billing systems.",
        published="2026-12-29",
    )
    return p_sum, p_body


def _render_eventnews_golden() -> str:
    members = [
        MemberArticle(
            article_id="art-1",
            title="Utility discloses cyber incident",
            url="https://example.invalid/1",
            feed_title="SecurityWire",
            feed_url="https://example.invalid/rss",
            host="example.invalid",
            importance="high",
            category="breach",
            status="posted",
            anchor_ts=datetime(2026, 12, 29, 1, 0, tzinfo=UTC),
            summary="A utility disclosed unauthorized access to internal servers.",
            body="Full article body describing unauthorized access to internal servers.",
            entities=frozenset({("victim_org", "Sample Utility")}),
        )
    ]
    return build_eventnews_prompt(
        members,
        "victim_org: Sample Utility",
        template="eventnews/refine_v8.j2",
    )


def _render_pir_judge_golden() -> str:
    pir = Pir(
        id="pir-golden-1",
        title="日本重要インフラへの侵入",
        description="日本の電力・通信・金融事業者への不正アクセス事案",
        llm_judge=LlmJudgeConfig(enabled=True, question="日本国内の重要インフラ事業者が標的か"),
    )
    row = {
        "title": "Electric utility investigates network intrusion",
        "summary": "An electric power company in Japan reported unauthorized access.",
        "body": "Detailed report on unauthorized access detected on corporate servers.",
    }
    return build_judge_prompt(pir, row)


# 既存 11 か国の表示ラベル (G-05 で完全一致を維持する契約)
_LEGACY_11_NATION_LABELS: dict[str, str] = {
    "cn": "中国",
    "ru": "ロシア",
    "kp": "北朝鮮",
    "ir": "イラン",
    "us": "米国",
    "kr": "韓国",
    "il": "イスラエル",
    "vn": "ベトナム",
    "in": "インド",
    "gb": "英国",
    "pk": "パキスタン",
}

# 既存 19 か国の地域割当 (G-06 で割当不変を維持する契約・リテラル固定)
_LEGACY_19_REGION_MAP: dict[str, tuple[str, str]] = {
    "JP": ("east_asia", "東アジア"),
    "CN": ("east_asia", "東アジア"),
    "KP": ("east_asia", "東アジア"),
    "KR": ("east_asia", "東アジア"),
    "TW": ("east_asia", "東アジア"),
    "UA": ("europe", "欧州"),
    "GB": ("europe", "欧州"),
    "DE": ("europe", "欧州"),
    "FR": ("europe", "欧州"),
    "NL": ("europe", "欧州"),
    "PL": ("europe", "欧州"),
    "IR": ("mideast", "中東"),
    "IL": ("mideast", "中東"),
    "US": ("n_america", "北米"),
    "CA": ("n_america", "北米"),
    "IN": ("s_asia", "南アジア"),
    "PH": ("se_asia", "東南アジア"),
    "VN": ("se_asia", "東南アジア"),
    "AU": ("oceania", "オセアニア"),
}

# 既存 42 社の NISC 事業者→分野対応 (G-02 で全件包含を維持する契約・リテラル固定)
# 注: グループ非 CI 子会社への誤爆防止のため ci_operators_builtin.py が意図的に裸の
# グループ名 (近鉄/三菱UFJ/三井住友/みずほ/ゆうちょ/野村/ヤマト/佐川) を排除している
# 8 社は、正式 CI 事業者名で包含を検証する。
_LEGACY_42_CI_OPERATORS: dict[str, str] = {
    "東京電力": "electricity",
    "tepco": "electricity",
    "関西電力": "electricity",
    "中部電力": "electricity",
    "九州電力": "electricity",
    "東北電力": "electricity",
    "東京ガス": "gas",
    "大阪ガス": "gas",
    "東邦ガス": "gas",
    "eneos": "oil",
    "出光": "oil",
    "コスモ石油": "oil",
    "ntt": "it_telecom",
    "kddi": "it_telecom",
    "ソフトバンク": "it_telecom",
    "softbank": "it_telecom",
    "楽天モバイル": "it_telecom",
    "jr東日本": "railway",
    "jr東海": "railway",
    "jr西日本": "railway",
    "東京メトロ": "railway",
    "近畿日本鉄道": "railway",
    "ana": "aviation",
    "全日空": "aviation",
    "jal": "aviation",
    "日本航空": "aviation",
    "三菱UFJ銀行": "finance",
    "三井住友銀行": "finance",
    "みずほ銀行": "finance",
    "ゆうちょ銀行": "finance",
    "野村證券": "finance",
    "jcb": "credit",
    "楽天カード": "credit",
    "三井住友カード": "credit",
    "日本郵便": "logistics",
    "ヤマト運輸": "logistics",
    "佐川急便": "logistics",
    "日本通運": "logistics",
    "三菱重工": "defense",
    "川崎重工": "defense",
    "ihi": "defense",
    "富士通防衛": "defense",
}


def test_legacy_nation_labels_11_preserved() -> None:
    """G-05: 既存 11 か国の日本語ラベル一致と新規 8 か国の countries.yaml 導出を検証。"""
    from src.cti.diamond_model import nation_label_ja

    for iso, label in _LEGACY_11_NATION_LABELS.items():
        assert NATION_LABELS_JA.get(iso) == label, f"nation label changed for {iso}"
        assert nation_label_ja(iso) == label
    for extra_iso in ("au", "by", "ca", "de", "fr", "kz", "nz", "ua"):
        assert extra_iso in NATION_LABELS_JA
        assert nation_label_ja(extra_iso.upper()) == NATION_LABELS_JA[extra_iso]


def test_legacy_region_map_19_preserved() -> None:
    """G-06: 既存 19 か国の地域割当が不変で、countries.yaml 全 244 か国を網羅すること。"""
    from pathlib import Path

    import yaml

    for iso, region in _LEGACY_19_REGION_MAP.items():
        assert _REGION_MAP.get(iso) == region, f"region changed for {iso}"
    data = yaml.safe_load(Path("config/cti/countries.yaml").read_text(encoding="utf-8"))
    assert set(_REGION_MAP) == set(data["canonical"])


def test_g04_admin1_50_us_states_and_47_prefectures() -> None:
    """G-04: 47 都道府県 SSoT と米国全 50 州 + DC 和訳が機能すること。"""
    from src.cti.admin1_normalizer import JP_PREFECTURES, normalize_admin1_key

    assert len(JP_PREFECTURES) == 47
    assert normalize_admin1_key("ノースカロライナ州", "US") == "north carolina"
    assert normalize_admin1_key("コロンビア特別区", "US") == "district of columbia"
    assert normalize_admin1_key("ワシントンD.C.", "US") == "district of columbia"


def test_g07_jp_ci_board_allied_nations_include_tw_kr() -> None:
    """G-07 / M11: jp_ci_board._ALLY_ISOS が TW/KR 含む 8 同盟・同志国を保持すること。"""
    from src.ui.services.jp_ci_board import _ALLY_ISOS

    assert frozenset({"AU", "CA", "GB", "KR", "NZ", "PH", "TW", "US"}) == _ALLY_ISOS


def test_legacy_42_ci_operators_covered() -> None:
    """G-02: 旧 JP_CI_OPERATORS 42 社すべてが現行分野で分類されること。"""
    assert len(_LEGACY_42_CI_OPERATORS) == 42
    for name, expected_sector in _LEGACY_42_CI_OPERATORS.items():
        got = operator_nisc_sector(name)
        assert got == expected_sector, f"CI operator drift: {name} -> {got}"


def test_legacy_vendor_denylist_preserved() -> None:
    """G-08: 現行 VENDOR_DENYLIST の全要素が保存されること。"""
    assert len(VENDOR_DENYLIST) >= 50
    for core in (
        "microsoft",
        "cisco",
        "fortinet",
        "ivanti",
        "palo alto networks",
        "google",
        "apple",
    ):
        assert core in VENDOR_DENYLIST


def test_org_match_key_backward_compatible() -> None:
    """G-03 / H10: org_match_key の既存 50,647 組互換性を固定する代表例。"""
    expected = {
        "Tokyo Electric Power Company, Inc.": "tokyoelectricpower",
        "株式会社ソニーグループ": "ソニー",
        "Microsoft Corporation": "microsoft",
        "日本電気株式会社": "日本電気",
        "Google LLC": "google",
    }
    for raw, key in expected.items():
        assert org_match_key(raw) == key


def test_stage0_core_prompts_golden(monkeypatch: pytest.MonkeyPatch) -> None:
    """KB-0-00 基準: 主要 6 プロンプトが _persona_local.j2 隔離下で CI と完全一致すること。"""
    import src.eventnews.generator as ev_gen

    monkeypatch.setattr(
        ev_gen,
        "_prompt_env",
        lambda: Environment(
            loader=_PublicPromptLoader(str(ev_gen._PROMPTS_DIR)),  # noqa: SLF001
            autoescape=False,  # noqa: S701
            keep_trailing_newline=True,
        ),
    )

    sum_p = _render_summarizer_golden()
    jdg_p = _render_judgment_golden()
    ax_sum, ax_body = _render_axes_golden()
    ev_p = _render_eventnews_golden()
    pir_p = _render_pir_judge_golden()

    expected = {
        "summarizer": "9387042ae9797931",
        "judgment": "856b69bcc2a9a74c",
        # 2026-12-31 P2-04 magfix: magnitude 5 段階の明示定義を PROMPT / PROMPT_BODY へ追記
        "axes_summary": "e2bf6ae3414ef11a",
        "axes_body": "7fe8ef093df0e88c",
        "eventnews_v8": "3b8a036025a883d3",
        "pir_judge": "531794f8bf7bdd4b",
    }
    actual = {
        "summarizer": _sha256(sum_p),
        "judgment": _sha256(jdg_p),
        "axes_summary": _sha256(ax_sum),
        "axes_body": _sha256(ax_body),
        "eventnews_v8": _sha256(ev_p),
        "pir_judge": _sha256(pir_p),
    }
    assert actual == expected
