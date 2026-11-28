"""件数の抽出を被害組織自身の漏えいに絞る (``VICTIM_COUNT_SCOPED``、2026-11-28) のテスト。

監査 P10 の 3 件 (委託先全体の件数・運営元の宛先総数・会員総数を拾って S3) を型で写した合成の文
(実名なし) を回帰の組にする。
"""

from __future__ import annotations

import pytest

from src.cti.importance_v2 import stated_victim_count
from src.cti.victim_count_scope import is_scale_count, is_third_party_sentence, scoped_best

#: 監査 57663 の型: 被害組織自身は約 1,828 件、委託先 (メール配信サービス) 全体は約 11 万 1 千件
CONTRACTOR_TOTAL = (
    "A法律事務所、約1,828件の個人情報漏えい 委託先のメール配信サービスへの不正アクセスで\n"
    "A法律事務所は11月25日、外部メール配信サービスへの不正アクセスにより、約1,828件の個人情報が"
    "漏えいしたと発表した。\n"
    "配信サービスは11月13日の第2報で、配信先リスト約11万1千件と、利用企業170社の管理画面の"
    "認証情報に漏えいのおそれがあると公表していた。\n"
    "配信サービスを運営するB社は、配信先リスト約11万1千件に漏えいのおそれがあると公表していました。"
)
#: 監査 57945 の型: 被害組織自身は 14,074 件、運営元の宛先アドレス全体は約 100 万件
OPERATOR_TOTAL = (
    "C大学、学生・教職員9,756名のメールアドレス1万4,074件が情報漏えい\n"
    "C大学は、安否確認システムを通じて計9,756名のメールアドレス14,074件が漏えいしたと発表した。\n"
    "システムの運営元は11月3日に判断を訂正し、宛先アドレス約100万件の漏えいを明らかにした。"
)
#: 監査 58195 の型: 漏えい件数は調査中、会員総数 150 万人
MEMBERSHIP_TOTAL = (
    "チケット販売サイトがサイバー攻撃で個人情報漏洩、対象件数調査中\n"
    "会員数は150万人とされるが、漏洩件数は調査中である。\n"
    "同社の公表する会員数は150万人になりますが、被害対象件数は調査中としています。"
)


@pytest.fixture
def scoped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VICTIM_COUNT_SCOPED", "1")


class TestAuditRegressionSet:
    @pytest.mark.parametrize(
        ("text", "legacy", "expected"),
        [
            (CONTRACTOR_TOTAL, 111_000, 1_828),
            (OPERATOR_TOTAL, 1_000_000, 14_074),
            (MEMBERSHIP_TOTAL, 1_500_000, 0),
        ],
    )
    def test_scoped_reads_the_victims_own_count(
        self, monkeypatch: pytest.MonkeyPatch, text: str, legacy: int, expected: int
    ) -> None:
        monkeypatch.delenv("VICTIM_COUNT_SCOPED", raising=False)
        assert stated_victim_count(text) == legacy

        monkeypatch.setenv("VICTIM_COUNT_SCOPED", "1")
        assert stated_victim_count(text) == expected

    def test_shadow_returns_legacy(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("VICTIM_COUNT_SCOPED", "shadow")
        assert stated_victim_count(MEMBERSHIP_TOTAL) == 1_500_000


@pytest.mark.usefixtures("scoped")
class TestScopedKeepsRealCounts:
    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            # 運営元・委託先自身が被害組織の記事 (件数がその文にしか無い) は数える
            ("配信サービスの運営元は、配信先リスト約11万件が漏えいしたと公表した", 110_000),
            # 被害の語の後の規模の語は被害の件数
            ("今回漏えいした会員数は3万2千人にのぼる", 32_000),
            ("ECサイトを運営するD社は、会員約3万人分の個人情報が漏えいしたと発表した", 30_000),
            ("約31万2000件の個人情報が流出した可能性がある", 312_000),
            ("The breach exposed 3.2 million customer records.", 3_200_000),
        ],
    )
    def test_reads(self, text: str, expected: int) -> None:
        assert stated_victim_count(text) == expected


class TestParts:
    def test_scale_word_before_number(self) -> None:
        s = "会員数は150万人とされるが、漏洩件数は調査中"
        assert is_scale_count(s, s.index("150"))

    def test_harm_word_before_scale_word_is_victim_count(self) -> None:
        s = "漏えいした会員数は3万人"
        assert not is_scale_count(s, s.index("3"))

    def test_third_party_sentence(self) -> None:
        assert is_third_party_sentence("運営元は宛先約100万件の漏えいを明らかにした")
        assert not is_third_party_sentence("E社は顧客3万人の情報が漏えいしたと発表した")

    def test_scoped_best_prefers_own(self) -> None:
        assert scoped_best([1_828], [111_000]) == 1_828
        assert scoped_best([], [111_000]) == 111_000
        assert scoped_best([], []) == 0
