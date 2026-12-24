"""事象ニュース eventnews-v8 の主体の関門 (EVENTNEWS_SUBJECT_SCHEMA、subject_gate)。LLM は fake。"""

from __future__ import annotations

import hashlib
import json
from typing import Any

import pytest
import structlog

from src.cti.actor_normalizer import ActorAlias, ActorAliasRegistry
from src.eventnews import anchored_generator, fact_anchor, runner
from src.eventnews.entity_grounding import EntityGate
from src.eventnews.fact_anchor import SubjectEventNewsDraft, SubjectFactItem
from src.eventnews.generator import build_prompt
from src.eventnews.subject_gate import (
    SUBJECT_ARTICLE,
    SUBJECT_FAR_FROM_ANCHOR,
    SUBJECT_MISMATCH,
    SUBJECT_UNSUPPORTED,
    has_article_marker,
    primary_name,
    subject_findings,
    subject_head,
)
from tests.unit.n20_t5_fixtures import ALLOWED, members

FILLER = "Filler sentence about unrelated background matters. " * 40
#: 記事 1: 被害企業の公表 (冒頭) → 長い地の文 → アナリストの発言 → 記事自身の助言 (末尾)
SRC_1 = (
    "Acme Corp disclosed a breach on Monday. "
    + FILLER
    + "Mandiant analyst John Doe said the intrusion used stolen credentials. "
    + "Users are advised to reset their passwords and enable MFA."
)
SRC_2 = "Globex Inc reported a separate outage. Volt Typhoon was blamed by officials."
TEXTS = {1: SRC_1, 2: SRC_2}
ANCHOR_BREACH = "Acme Corp disclosed a breach on Monday"
ANCHOR_QUOTE = "the intrusion used stolen credentials"
ANCHOR_ADVICE = "Users are advised to reset their passwords"


def _registry() -> ActorAliasRegistry:
    return ActorAliasRegistry(
        actors=(
            ActorAlias(
                id="volt_typhoon", canonical="Volt Typhoon", aliases=("ボルト・タイフーン",)
            ),
        )
    )


GATE = EntityGate(actors=_registry(), attribution="BleepingComputer")


def _kinds(
    text: str, anchor: str, subject: str, idx: int = 1, section: str = "facts"
) -> list[tuple[str, str]]:
    found = subject_findings(text, anchor, subject, idx, TEXTS, GATE, section=section)
    return [(f.kind, f.detail) for f in found]


class TestHelpers:
    def test_primary_name_drops_parenthetical(self) -> None:
        assert primary_name("John Doe (Mandiant)") == "John Doe"
        assert primary_name("John Doe（Mandiant）") == "John Doe"
        assert primary_name("Acme Corp") == "Acme Corp"

    def test_head_ignores_research_marker(self) -> None:
        # 「の研究者」で切ると勤務先が主語に見える — は・が・によると だけで切る
        assert (
            subject_head("Mandiant の研究者 John Doe 氏は述べた") == "Mandiant の研究者 John Doe 氏"
        )
        assert subject_head("影響を受ける") is None

    def test_head_drops_identifier_tokens(self) -> None:
        assert subject_head("{I1} は悪用された") == "  "

    def test_article_marker_and_outlet_name(self) -> None:
        assert has_article_marker("記事は変更を促している", "")
        assert has_article_marker("…と報じられている", "")
        assert has_article_marker("BleepingComputer は変更を促した", "BleepingComputer")
        assert not has_article_marker("同社は変更を呼びかけている", "BleepingComputer")


class TestPasses:
    def test_named_subject_near_anchor(self) -> None:
        assert _kinds("Acme Corp は月曜に侵害を公表した。", ANCHOR_BREACH, "Acme Corp") == []

    def test_analyst_with_employer_in_parenthesis(self) -> None:
        text = "Mandiant の研究者 John Doe 氏は、盗んだ認証情報が使われたと述べている。"
        assert _kinds(text, ANCHOR_QUOTE, "John Doe (Mandiant)") == []

    def test_anaphor_in_head_is_accepted(self) -> None:
        assert _kinds("同社は月曜に侵害を公表した。", ANCHOR_BREACH, "Acme Corp") == []

    def test_article_subject_with_report_form(self) -> None:
        text = "記事は、利用者にパスワードの変更を促している。"
        assert _kinds(text, ANCHOR_ADVICE, SUBJECT_ARTICLE) == []

    def test_empty_subject_is_not_checked(self) -> None:
        assert _kinds("Globex は何かをした。", ANCHOR_BREACH, "") == []

    def test_actor_alias_in_text_matches_subject(self) -> None:
        text = "ボルト・タイフーンが関与したとされる。"
        assert _kinds(text, "Volt Typhoon was blamed by officials", "Volt Typhoon", idx=2) == []

    def test_acronym_of_subject_in_head(self) -> None:
        assert _kinds("AC は月曜に侵害を公表した。", ANCHOR_BREACH, "Acme Corp") == []

    def test_person_of_org_is_not_employer_swap(self) -> None:
        text = "Mandiant の広報担当者は、盗んだ認証情報が使われたと述べた。"
        assert _kinds(text, ANCHOR_QUOTE, "John Doe (Mandiant)") == []

    def test_name_in_modifier_position_is_not_subject(self) -> None:
        text = "Globex の調査対象には盗んだ認証情報が含まれる。"
        assert _kinds(text, ANCHOR_QUOTE, "John Doe (Mandiant)") == []

    def test_article_subject_without_speech_is_not_judged(self) -> None:
        # 報道としての地の文 (教師の [記事] の大半) は、発言・助言の述語が無ければ見ない
        assert _kinds("Acme Corp は月曜に侵害を受けた。", ANCHOR_BREACH, SUBJECT_ARTICLE) == []

    def test_head_without_names_is_not_judged(self) -> None:
        assert _kinds("攻撃者は認証情報を使った。", ANCHOR_QUOTE, "John Doe (Mandiant)") == []

    def test_discrepancy_subject_may_be_in_any_source(self) -> None:
        text = "Globex は別の障害を報告した。"
        assert _kinds(text, ANCHOR_BREACH, "Globex Inc", idx=0, section="discrepancies") == []


class TestViolations:
    def test_unsupported_nowhere(self) -> None:
        text = "Initech は侵害を公表した。"
        assert _kinds(text, ANCHOR_BREACH, "Initech") == [(SUBJECT_UNSUPPORTED, "nowhere")]

    def test_corporate_suffix_alone_is_not_a_match(self) -> None:
        text = "Globex Corp は月曜に侵害を公表した。"
        assert _kinds(text, ANCHOR_BREACH, "Acme Corp") == [(SUBJECT_MISMATCH, "other_name")]

    def test_unsupported_other_source(self) -> None:
        # 主体は記事 2 にしか無いのに、出典 [1] の行として書いた (出典ずれ)
        text = "Globex Inc は障害を報告した。"
        assert _kinds(text, ANCHOR_BREACH, "Globex Inc") == [(SUBJECT_UNSUPPORTED, "other_source")]

    def test_far_from_anchor(self) -> None:
        # 主体 Acme は冒頭にだけ在り、anchor (末尾の助言) から遠い
        text = "Acme Corp は利用者にパスワードの変更を呼びかけている。"
        assert _kinds(text, ANCHOR_ADVICE, "Acme Corp") == [(SUBJECT_FAR_FROM_ANCHOR, "")]

    def test_analyst_rewritten_as_employer(self) -> None:
        text = "Mandiant は、盗んだ認証情報が使われたと述べている。"
        assert _kinds(text, ANCHOR_QUOTE, "John Doe (Mandiant)") == [
            (SUBJECT_MISMATCH, "other_name")
        ]

    def test_outlet_advice_written_as_victim_notice(self) -> None:
        """報道側の助言 (subject [記事]) を被害企業の告知として書いた型 (n20rd の重い違反)。"""
        for text in (
            "同社は利用者にパスワードの変更と多要素認証の有効化を呼びかけている。",
            "Acme Corp は利用者にパスワードの変更を呼びかけている。",
        ):
            assert _kinds(text, ANCHOR_ADVICE, SUBJECT_ARTICLE) == [(SUBJECT_MISMATCH, "article")]


#: 記事 3: 冒頭で主体を名乗り、以後は照応語で受ける (anaphor_chain) / 話者が替わる (speaker_change)
SRC_CHAIN = (
    "Acme Corp disclosed a breach on Monday. "
    + FILLER
    + "The company advised users to reset their passwords. "
    + FILLER
)
SRC_SPEAKER = (
    "Acme Corp disclosed a breach on Monday. "
    + FILLER
    + "Mandiant analyst John Doe said the intrusion used stolen credentials. "
    + "The company advised users to reset their passwords. "
    + FILLER
)
SRC_CONTINUOUS = (
    "Acme Corp disclosed a breach on Monday. "
    + FILLER
    + "Users are advised to reset their passwords and enable MFA. "
)


def _far_kinds(src: str, text: str, anchor: str, subject: str = "Acme Corp") -> list[str]:
    found = subject_findings(text, anchor, subject, 1, {1: src}, GATE)
    return [f.kind for f in found]


class TestFarFromAnchorAllowances:
    """教師の誤検出 (pronoun_chain) の許容。真の違反 (別の話者への付け替え) は残す。"""

    def test_anaphor_before_anchor_after_speaker_change(self) -> None:
        # 別の話者 (Mandiant) が挟まっても、anchor の直前に「The company」で主体を受け直している
        kinds = _far_kinds(
            SRC_SPEAKER,
            "同社は利用者にパスワードの変更を促している。",
            "advised users to reset their passwords",
        )
        assert kinds == []

    def test_no_speaker_change_between_subject_and_anchor(self) -> None:
        kinds = _far_kinds(
            SRC_CONTINUOUS,
            "Acme Corp は利用者にパスワードの変更を呼びかけている。",
            "Users are advised to reset their passwords",
        )
        assert kinds == []

    def test_speaker_change_without_anaphor_is_still_far(self) -> None:
        # 別の名前の話者 (John Doe said) が挟まり、anchor の周りに照応語も無い
        src = SRC_SPEAKER.replace("The company advised users", "Users are advised")
        kinds = _far_kinds(
            src, "Acme Corp は利用者にパスワードの変更を促している。", "Users are advised to reset"
        )
        assert kinds == [SUBJECT_FAR_FROM_ANCHOR]

    def test_person_anaphor_in_text_continues_the_chain(self) -> None:
        src = SRC_SPEAKER.replace("The company advised users", "Users are advised")
        kinds = _far_kinds(
            src,
            "研究者は利用者にパスワードの変更を促している。",
            "Users are advised to reset",
            subject="John Doe (Mandiant)",
        )
        assert kinds == []


#: 名前の変種を並べた記事 (subject が出典に在ることが前提)
SRC_NAMES = (
    "Acme Corp disclosed a breach on Monday. The Federal Security Service (FSB) and "
    "@AcmeResearch commented, as did Dr. Acme and US Central Command. 西門子 also commented."
)
ANCHOR_NAMES = "Acme Corp disclosed a breach on Monday"


def _name_kinds(text: str, subject: str, anchor: str = ANCHOR_NAMES) -> list[tuple[str, str]]:
    found = subject_findings(text, anchor, subject, 1, {1: SRC_NAMES}, GATE)
    return [(f.kind, f.detail) for f in found]


class TestMismatchAllowances:
    """教師の誤検出 (name_variant・product_subject・role_word・conditional) の許容。"""

    def test_leading_source_is_not_the_subject(self) -> None:
        # 「<出典> によると、Acme は…」の出典 (Mandiant) は主語ではない
        text = "Mandiant によると、Acme Corp は月曜に侵害を公表した。"
        assert _kinds(text, ANCHOR_BREACH, "Acme Corp") == []

    def test_source_head_still_mismatch_without_embedded_subject(self) -> None:
        text = "Mandiant は、盗んだ認証情報が使われたと述べている。"
        assert _kinds(text, ANCHOR_QUOTE, "John Doe (Mandiant)") == [
            (SUBJECT_MISMATCH, "other_name")
        ]

    def test_outlet_reports_embedded_subject(self) -> None:
        text = "Globex は、Acme Corp が月曜に侵害を公表したと報じた。"
        assert _kinds(text, ANCHOR_BREACH, "Acme Corp") == []

    def test_parenthetical_abbreviation_is_an_alias(self) -> None:
        text = "FSB は月曜に侵害を公表した。"
        assert _name_kinds(text, "Federal Security Service (FSB)") == []

    def test_employer_in_parenthesis_is_not_an_alias(self) -> None:
        # 個人名の括弧は勤務先 — 別名に数えない (アナリスト → 勤務先の付け替えを止める)
        text = "Mandiant は、盗んだ認証情報が使われたと述べている。"
        assert _kinds(text, ANCHOR_QUOTE, "John Doe (MANDIANT)") == [
            (SUBJECT_MISMATCH, "other_name")
        ]

    def test_handle_and_title_are_aliases(self) -> None:
        assert _name_kinds("Acme は月曜に侵害を公表した。", "@AcmeResearch") == []
        assert _name_kinds("Acme 氏は月曜に侵害を公表した。", "Dr. Acme") == []

    def test_abbreviation_built_from_word_prefixes(self) -> None:
        text = "CENTCOM は月曜に侵害を公表した。"
        assert _name_kinds(text, "US Central Command") == []

    def test_product_or_malware_as_grammatical_subject(self) -> None:
        for text in (
            "LockBit は月曜に侵害を公表した。",
            "AcmeLoader は月曜に侵害を公表した。",
            "Windows 11 は月曜に侵害を公表した。",
        ):
            assert _name_kinds(text, "Acme Corp") == [], text

    def test_other_organization_is_still_a_mismatch(self) -> None:
        assert _kinds("Globex は月曜に侵害を公表した。", ANCHOR_BREACH, "Acme Corp") == [
            (SUBJECT_MISMATCH, "other_name")
        ]

    def test_different_script_subject_is_not_judged(self) -> None:
        assert _name_kinds("Siemens は月曜に侵害を公表した。", "西門子") == []

    def test_role_words_extended(self) -> None:
        text = "Globex の次長は、盗んだ認証情報が使われたと述べた。"
        assert _kinds(text, ANCHOR_QUOTE, "John Doe (Mandiant)") == []

    def test_competing_name_inside_conditional_is_skipped(self) -> None:
        text = "Globex が要求を撤回しなければ、情報を公開すると脅したと報じられている。"
        assert _kinds(text, ANCHOR_BREACH, "Acme Corp") == []

    def test_passive_speech_is_not_an_article_swap(self) -> None:
        text = "同社が除去した不正なプログラムの種類は公表されておらず、断定できない。"
        assert _kinds(text, ANCHOR_ADVICE, SUBJECT_ARTICLE) == []

    def test_product_as_article_head_is_not_an_article_swap(self) -> None:
        text = "Acme Server は利用者に変更を呼びかけている。"
        assert _kinds(text, ANCHOR_ADVICE, SUBJECT_ARTICLE) == []

    def test_discrepancy_with_article_subject_is_not_judged(self) -> None:
        text = "Acme Corp は侵害と述べたのに対し、Globex Inc は障害と述べた。"
        assert _kinds(text, ANCHOR_BREACH, SUBJECT_ARTICLE, idx=0, section="discrepancies") == []

    def test_outlet_advice_as_victim_notice_still_blocked(self) -> None:
        text = "同社は利用者にパスワードの変更を呼びかけている。"
        assert _kinds(text, ANCHOR_ADVICE, SUBJECT_ARTICLE) == [(SUBJECT_MISMATCH, "article")]


def _row(text: str, anchor: str, subject: str, idx: int = 1) -> SubjectFactItem:
    return SubjectFactItem(
        text=text, source_index=idx, paragraph=1, section="what", anchor=anchor, subject=subject
    )


def _v8_draft() -> SubjectEventNewsDraft:
    return SubjectEventNewsDraft(
        headline="h",
        bluf="b",
        facts=[
            _row("Acme Corp は月曜に侵害を公表した。", ANCHOR_BREACH, "Acme Corp"),
            _row(
                "同社は利用者にパスワードの変更を呼びかけている。", ANCHOR_ADVICE, SUBJECT_ARTICLE
            ),
        ],
    )


class TestApplyAnchorGate:
    def test_drops_violating_rows_and_strips_subject(self) -> None:
        res = fact_anchor.apply_anchor_gate(_v8_draft(), TEXTS, drop=True, subject_gate=GATE)
        assert res.dropped == 1
        assert [(i.kind, i.detail) for i in res.issues] == [(SUBJECT_MISMATCH, "article")]
        assert "subject" not in res.draft.facts[0].model_dump()
        assert isinstance(res.anchored.facts[0], SubjectFactItem)
        assert fact_anchor.entity_issue_counts(res.issues) == {"subject_mismatch:article": 1}

    def test_without_subject_gate_is_unchanged(self) -> None:
        res = fact_anchor.apply_anchor_gate(_v8_draft(), TEXTS, drop=True)
        assert res.dropped == 0

    def test_v8_completion_has_subject_after_anchor(self) -> None:
        row = json.loads(fact_anchor.completion_json(_v8_draft()))["facts"][0]
        assert list(row) == ["text", "source_index", "paragraph", "section", "anchor", "subject"]

    def test_schema_requires_subject(self) -> None:
        schema = SubjectEventNewsDraft.model_json_schema()
        item = schema["$defs"]["SubjectFactItem"]
        assert "subject" in item["required"]


# --- 旗 -----------------------------------------------------------------------

#: 旗を足す前 (feat/eventnews-attribution-gate 4ebadf09) の v7 の build_prompt の sha256
#: (公開版 persona、FACT_ANCHOR=on、fixtures の 2 記事 / 1 記事)
GOLDEN_V7_MULTI = "4692408941e604dd91c4a7100aaa89c213d48162b67a5cf691aeb11219627c65"
GOLDEN_V7_SOLO = "52ef0798de2177a04d46b2da151c2cb085b79b727116ef99575a58428293b874"


@pytest.fixture
def public_persona_only(monkeypatch: pytest.MonkeyPatch) -> None:
    import jinja2

    original = jinja2.FileSystemLoader.get_source

    def get_source(self: jinja2.FileSystemLoader, environment: Any, template: str) -> Any:
        if template.endswith("_persona_local.j2"):
            raise jinja2.TemplateNotFound(template)
        return original(self, environment, template)

    monkeypatch.setattr(jinja2.FileSystemLoader, "get_source", get_source)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.mark.usefixtures("public_persona_only")
@pytest.mark.parametrize("value", ["unset", "0", "off", "shadow", "bogus"])
def test_flag_off_keeps_v7_prompt_byte_identical(
    value: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FACT_ANCHOR", "1")
    if value == "unset":
        monkeypatch.delenv("EVENTNEWS_SUBJECT_SCHEMA", raising=False)
    else:
        monkeypatch.setenv("EVENTNEWS_SUBJECT_SCHEMA", value)
    assert _sha(build_prompt(members(), ALLOWED)) == GOLDEN_V7_MULTI
    assert _sha(build_prompt(members()[:1], ALLOWED)) == GOLDEN_V7_SOLO
    assert runner._prompt_version() == "eventnews-v7"


@pytest.mark.parametrize("anchor_mode", ["0", "shadow"])
def test_flag_requires_fact_anchor_on(anchor_mode: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FACT_ANCHOR", anchor_mode)
    monkeypatch.setenv("EVENTNEWS_SUBJECT_SCHEMA", "1")
    assert "subject" not in build_prompt(members(), ALLOWED).split("## 出力", 1)[1][:400]
    assert runner._prompt_version() == "eventnews-v6"


def test_flag_on_uses_v8(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FACT_ANCHOR", "1")
    monkeypatch.setenv("EVENTNEWS_SUBJECT_SCHEMA", "1")
    prompt = build_prompt(members(), ALLOWED)
    assert '"subject":' in prompt and "[記事]" in prompt
    assert runner._prompt_version() == "eventnews-v8"


class _FakeLLM:
    def __init__(self, outputs: list[Any]) -> None:
        self.outputs = list(outputs)
        self.schemas: list[type] = []
        self.prompts: list[str] = []

    async def generate_structured(self, *, prompt: str, schema: type, **_: Any) -> Any:
        self.schemas.append(schema)
        self.prompts.append(prompt)
        return self.outputs.pop(0)


#: fixtures の BODY_1 に在る anchor (記事の地の文の主体は Researchers / The vendor)
_ANCHOR_VENDOR = "The vendor confirmed that versions up to 9.1 are affected"


def _gen_draft() -> Any:
    from src.eventnews.v8_rows import DiscrepancyV8, EventNewsDraftV8, FactRowV8

    return EventNewsDraftV8(
        headline="h",
        bluf="b",
        facts=[
            FactRowV8(
                text="ベンダーは 9.1 までの版が影響を受けると確認した。",
                source_index=1,
                paragraph=1,
                section="what",
                anchor=_ANCHOR_VENDOR,
                subject="The vendor",
                date="",
                date_role="",
            ),
            FactRowV8(
                text="Initech は 9.1 までの版の影響を確認した。",
                source_index=1,
                paragraph=2,
                section="what",
                anchor=_ANCHOR_VENDOR,
                subject="Initech",
                date="",
                date_role="",
            ),
            FactRowV8(
                text="2026-01-01 に影響が確認された。",
                source_index=1,
                paragraph=3,
                section="what",
                anchor=_ANCHOR_VENDOR,
                subject="The vendor",
                date="2026-01-01",
                date_role="event",
            ),
        ],
        discrepancies=[
            DiscrepancyV8(
                text="同じ記事での食い違い",
                kind="conflict",
                source_a=1,
                anchor_a=_ANCHOR_VENDOR,
                source_b=1,
                anchor_b=_ANCHOR_VENDOR,
                subject="The vendor",
                paragraph=1,
                section="what",
            )
        ],
    )


async def test_generate_v8_drops_subject_violations(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.eventnews.v8_rows import EventNewsDraftV8

    monkeypatch.setenv("FACT_ANCHOR", "1")
    monkeypatch.setenv("EVENTNEWS_SUBJECT_SCHEMA", "1")
    monkeypatch.setenv("EVENTNEWS_ENTITY_GATE", "0")
    llm = _FakeLLM([_gen_draft()])
    with structlog.testing.capture_logs() as logs:
        draft = await anchored_generator.generate_anchored_draft(members(), ALLOWED, llm)  # type: ignore[arg-type]
    assert llm.schemas == [EventNewsDraftV8]
    assert '"subject":' in llm.prompts[0]
    assert '"date_role":' in llm.prompts[0]
    assert '"source_b":' in llm.prompts[0]
    assert len(draft.facts) == 1
    assert len(draft.discrepancies) == 0
    gate_log = next(e for e in logs if e["event"] == "eventnews_fact_anchor_gate")
    assert gate_log["prompt_version"] == "eventnews-v8"
    assert gate_log["issues"]["subject_unsupported"] == 1
    assert gate_log["dropped"] == 3
    assert "Initech" not in json.dumps(gate_log, ensure_ascii=False)


async def test_generate_v7_when_flag_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FACT_ANCHOR", "1")
    monkeypatch.delenv("EVENTNEWS_SUBJECT_SCHEMA", raising=False)
    monkeypatch.setenv("EVENTNEWS_ENTITY_GATE", "0")
    plain = fact_anchor.AnchoredEventNewsDraft(
        headline="h",
        bluf="b",
        facts=[
            fact_anchor.AnchoredFactItem(
                text="9.1 までの版が影響を受ける。",
                source_index=1,
                paragraph=1,
                section="what",
                anchor=_ANCHOR_VENDOR,
            )
        ],
    )
    llm = _FakeLLM([plain])
    draft = await anchored_generator.generate_anchored_draft(members(), ALLOWED, llm)  # type: ignore[arg-type]
    assert llm.schemas == [fact_anchor.AnchoredEventNewsDraft]
    assert len(draft.facts) == 1


def test_anaphor_as_subject_field_is_rejected() -> None:
    from src.eventnews.subject_gate import SUBJECT_ANAPHOR

    assert _kinds("同社は月曜に侵害を公表した。", ANCHOR_BREACH, "同社") == [(SUBJECT_ANAPHOR, "")]
    assert _kinds("同団体は該当ファイルを削除した。", ANCHOR_BREACH, "同団体") == [
        (SUBJECT_ANAPHOR, "")
    ]
    # text 内の照応語は引き続き許可
    assert _kinds("同社は月曜に侵害を公表した。", ANCHOR_BREACH, "Acme Corp") == []
