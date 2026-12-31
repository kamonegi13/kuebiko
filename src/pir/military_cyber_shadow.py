"""軍事・防衛サイバー PIR (`pir_integrated_cyber_ops`) 案 1 shadow 候補ゲート・ルール定義。

設計: docs/design/north_star_master/05_pir_review_and_lane_separation.md v3 (Opus 再監査・案 1 確定)
- 対象: 軍・国防機関・サイバー軍の侵害/作戦、防衛産業基盤 (DIB) サプライチェーン侵害、
  軍用システム (C4ISR/軍事衛星/自律兵器) へのサイバーまたは信号攻撃 (GPS/衛星妨害 = 案 1)、
  軍のサイバー戦略・組織改編。
- 純粋な動力学戦闘・領空侵犯・ビザ制裁・一般兵器調達は対象外 (Lane A3 担当)。
- 本番 90 日リプレイで特定した 2 大ノイズ (`Eurofighter Typhoon` / ADIZ 領空『侵入』) を
  構造的に遮断し、取りこぼした `バックドア` / `PQC` / `暗号` を補完済み。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from src.logging_config import get_logger

_log = get_logger(__name__)

MILITARY_CYBER_PIR_ID = "pir_integrated_cyber_ops"
MILITARY_CYBER_DISPLAY_NAME = "軍事・防衛サイバー"

#: 初期の通知レート仮上限 (90 日再生と shadow 観察で調整、超過は日次へ退避し破棄しない)
MAX_IMMEDIATE_EVENTS_PER_30D = 8
MAX_DAILY_ITEMS_PER_DAY = 2

LaneBTier = Literal["immediate", "daily", "tag_only", "none"]

# 注意: 単独 "typhoon" は Eurofighter Typhoon で誤発火するため APT 名の接頭辞を必須化。
# 単独 "侵入" は ADIZ 領空侵犯・大使館物理侵入で誤発火するためサイバー文脈に限定する。
_CYBER_RE = re.compile(
    r"(サイバー|不正アクセス|情報流出|データ流出|漏えい|漏洩|ランサム|マルウェア|ワイパー|"
    r"バックドア|トロイの木馬|ボットネット|脆弱性|ゼロデイ|フィッシング|スパイウェア|サイバー諜報|"
    r"ネットワーク侵害|ネットワーク侵入|システム侵害|システム侵入|不正侵入|サイバー侵入|サーバ.{0,6}侵害|"
    r"耐量子|量子脆弱暗号|\bPQC\b|"
    r"\b(?:cyber(?:attack|crime|espionage|security|warfare|com)?|cyber-attack|"
    r"data\s+breach|network\s+breach|breach(?:ed)?|intrusion|hack(?:ed|ing|ers)?|"
    r"ransomware|malware|wiper|backdoor|trojan|botnet|spyware|phishing|zero-day|0-day|"
    r"cve-\d{4}-\d{4,7}|apt\d+|(?:salt|volt|flax|brass|silk)\s+typhoon|"
    r"exfiltrat(?:ed|ion)|vulnerabilit(?:y|ies)|ddos|hacktivis[mt]|bootkit|rootkit|infostealer)\b)",
    re.IGNORECASE,
)

# 案 1 確定: 軍用システムへの信号攻撃 (GPS 妨害/スプーフィング・衛星リンク妨害) を含む
_SIGNAL_ATTACK_RE = re.compile(
    r"(GPS\s*妨害|GPS\s*スプーフィング|衛星妨害|衛星.{0,6}乗っ取り|電波妨害|電子戦|"
    r"\b(?:gps\s*(?:jamming|spoofing)|gnss\s*(?:jamming|spoofing)|"
    r"satellite\s*(?:jamming|hijack(?:ing)?|spoofing)|electronic\s*warfare|counterspace|asat)\b)",
    re.IGNORECASE,
)

_MILITARY_ORG_RE = re.compile(
    r"(国防省|国防総省|防衛省|自衛隊|米空軍|米海軍|米陸軍|米海兵隊|軍測量局|統合参謀|"
    r"サイバー軍|サイバー防衛隊|軍情報機関|国防軍|"
    r"\b(?:dod|pentagon|ministry\s+of\s+defen[cs]e|department\s+of\s+defen[cs]e|"
    r"usaf|u\.s\.\s*(?:air\s+force|navy|army|military)|nato|idf|jsdf|armed\s+forces|military)\b)",
    re.IGNORECASE,
)

_DEFENSE_INDUSTRY_RE = re.compile(
    r"(防衛産業|防衛関連|防衛請負|軍需|航空宇宙|"
    r"\b(?:defen[cs]e\s*(?:industrial|contractor|supplier|supply\s*chain|firm|company|sector)|"
    r"lockheed|raytheon|northrop|bae\s*systems|boeing\s*defen[cs]e|general\s*dynamics|"
    r"l3harris|leonardo|thales|rafael|elbit|mitsubishi\s*heavy|kawasaki\s*heavy|"
    r"aerospace\s+and\s+defen[cs]e)\b)",
    re.IGNORECASE,
)

_MILITARY_SYSTEM_RE = re.compile(
    r"(C4ISR|軍事衛星|偵察衛星|自律兵器|ミサイル防衛|戦術データリンク|軍用衛星|軍用通信|"
    r"\b(?:c4isr|military\s*satellite|reconnaissance\s*satellite|autonomous\s*weapon|"
    r"cloud\s*one|siprnet|niprnet|jwics)\b)",
    re.IGNORECASE,
)

_CYBER_FORCE_RE = re.compile(
    r"(USCYBERCOM|米サイバー軍|サイバー防衛隊|Cybercom\s*2\.0|情報本部|戦略支援部隊|網絡空間部隊|"
    r"\b(?:uscybercom|cyber\s*command|cybercom|pla\s*(?:ssf|unit\s*\d+|cyberspace\s*force)|"
    r"gru\s*unit\s*\d+)\b)",
    re.IGNORECASE,
)

_MIL_SECTORS: frozenset[str] = frozenset({"defense", "space", "national_security"})

#: llm_judge 用の必須 3 条件・除外条件 (v3 Opus 再監査・案 1 準拠)
MILITARY_CYBER_JUDGE_QUESTION = (
    "この記事は以下の 3 条件をすべて満たすか判定してください。\n"
    "(1) 軍・国防機関・防衛産業・軍用システムが被害者・標的・実行主体・政策主体のいずれかである。\n"
    "(2) サイバー事象、軍用システムへの信号攻撃（GPS/衛星妨害・電子戦）、"
    "または軍のサイバー戦略・組織改編が主題である。\n"
    "(3) サイバー・信号攻撃の要素を除くと、記事の主旨が成立しない。\n"
    "除外: 純粋な動力学的戦闘・迎撃・兵力配備・物理破壊工作・ビザ/外交制裁・"
    "兵器や EW 装備の純調達・背景説明だけのサイバー言及・"
    "防衛部門と無関係な複合企業の一般被害。"
)


@dataclass(frozen=True)
class MilitaryCyberMatch:
    """決定論候補ゲート (match) の結果。"""

    matched: bool
    branches: tuple[str, ...]
    has_cyber: bool
    has_signal_attack: bool


def match_military_cyber_candidate(
    title: str,
    summary: str = "",
    *,
    sector: str = "",
    category: str = "",
) -> MilitaryCyberMatch:
    """案 1 に基づく軍事・防衛サイバー PIR の決定論候補ゲート。

    ``category`` による固定除外は行わない（実作戦侵害から戦略政策まで捕捉するため）。
    ``sector`` も必須とせず、`multi_sector`/`manufacturing` 等に分類された軍・DIB 事案を拾う。
    「ミサイル」「ドローン」は NOT 除外しない（ミサイルメーカー侵害を落とさないため）。
    """
    del category  # 意図的に category 固定を禁止 (Opus v3 要件)
    text = f"{title}\n{summary}"
    has_cyber = bool(_CYBER_RE.search(text))
    has_sig = bool(_SIGNAL_ATTACK_RE.search(text))
    sec = sector.strip().lower()

    branches: list[str] = []
    if sec in _MIL_SECTORS and (has_cyber or has_sig):
        branches.append("sector+cyber_or_sig")
    if _MILITARY_ORG_RE.search(text) and has_cyber:
        branches.append("mil_org+cyber")
    if _DEFENSE_INDUSTRY_RE.search(text) and has_cyber:
        branches.append("dib+cyber")
    if _MILITARY_SYSTEM_RE.search(text) and (has_cyber or has_sig):
        branches.append("mil_sys+cyber_or_sig")
    if _CYBER_FORCE_RE.search(text):
        branches.append("cyber_force")

    return MilitaryCyberMatch(
        matched=bool(branches),
        branches=tuple(branches),
        has_cyber=has_cyber,
        has_signal_attack=has_sig,
    )


def log_military_cyber_shadow(
    article_id: str,
    match: MilitaryCyberMatch,
    *,
    tier: LaneBTier = "none",
) -> None:
    """本番通知を変えずに shadow 判定ログのみを記録する。"""
    if not match.matched:
        return
    _log.info(
        "military_cyber_pir_shadow",
        pir_id=MILITARY_CYBER_PIR_ID,
        article_id=article_id,
        branches=list(match.branches),
        has_cyber=match.has_cyber,
        has_signal_attack=match.has_signal_attack,
        shadow_tier=tier,
    )


__all__ = [
    "MAX_DAILY_ITEMS_PER_DAY",
    "MAX_IMMEDIATE_EVENTS_PER_30D",
    "MILITARY_CYBER_DISPLAY_NAME",
    "MILITARY_CYBER_JUDGE_QUESTION",
    "MILITARY_CYBER_PIR_ID",
    "LaneBTier",
    "MilitaryCyberMatch",
    "log_military_cyber_shadow",
    "match_military_cyber_candidate",
]
