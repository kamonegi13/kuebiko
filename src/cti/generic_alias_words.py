"""単独では実質的に識別不能な actor 別名 (一般語) の SSoT。

実害 (2026-07-17 検出): APT10 の旧 Microsoft 名 ``POTASSIUM`` が化学元素カリウムを
扱う記事に誤帰属し、対象 actor の entity の 53% が汚染された。旧 Microsoft の元素名系
actor 名は単独使用が稀で実務では併記が通例のため、辞書 (config/cti/actor_aliases.yaml)
から除去した。

しかし MITRE ATT&CK は同じ名前を group の alias として保持しているため、週次同期
(``src/cti/mitre_sync.py``) が毎週それらを書き戻す**再発ループ**になっていた
(2026-07-21 に 11 件の復活を検出)。除去の意図を 1 箇所に持たせ、同期の取込 filter と
辞書の guard test の双方がこれを参照することで再発を止める。

**例外**: ``ambiguous: true`` (文脈 cue ゲート) を持つ actor は一般語名を保持してよい
(例: Tick)。cue なしでは帰属しないため誤検出しない。ゲートの有無の判定は呼び出し側が行う。
"""

from __future__ import annotations

# 旧 Microsoft actor naming の元素名。単独出現は元素・一般名詞である可能性が高い。
_ELEMENT_NAMES: frozenset[str] = frozenset(
    {
        # 2026-09-27 横断調査で地政学・エネルギー記事への誤帰属を確認した旧元素名系の別名
        "actinium",
        "holmium",
        "plutonium",
        "americium",
        "barium",
        "cerium",
        "chromium",
        "cobalt",
        "copper",
        "gadolinium",
        "krypton",
        "lithium",
        "manganese",
        "mercury",
        "neon",
        "nickel",
        "osmium",
        "palladium",
        "phosphorus",
        "platinum",
        "polonium",
        "potassium",
        "radium",
        "silicon",
        "sodium",
        "thallium",
        "zinc",
        # 2026-12-19 監査: 鉱物・半導体・衛星通信の非サイバー記事への誤爆を確認した旧元素名系
        "europium",
        "iridium",
        "rubidium",
        "tantalum",
        "yttrium",
    }
)

# 頻出一般語。単独では実質識別不能 (動物・気象・匿名集団名など)。
_COMMON_WORDS: frozenset[str] = frozenset(
    {
        "anonymous",
        "bear",
        "cloud",
        "kitten",
        "panda",
        "spider",
        "tick",
        # 2026-09-27 主題判定の盲検で誤帰属: MQ-9A Reaper (無人機) → APT37、
        # ランサムグループ karma → Void Manticore (偽装ペルソナ Karma)。辞書の別名からも外した
        "reaper",
        "karma",
        # 同日の横断調査: 別名「Armageddon」で地政学記事に誤帰属 (gamaredon)
        "armageddon",
        # 2026-12-19 監査: 地政学・防衛記事への誤爆を確認した一般語・略称・兵器名
        "agenda",    # qilin の旧名 (650 行誤爆 + 非サイバー is_ransomware=1 の主因)
        "carr",      # cyber_army_russia_reborn (人名/略称と衝突)
        "fireant",   # mustang_panda (米陸軍 UGV / MetaKit と衝突)
        "patchwork", # ambiguous=true 必須 (一般語 patchwork と衝突)
        "snake",     # turla (一般語 snake と衝突)
    }
)

# サイバー犯罪/APT グループ名が一般英単語・固有名詞と衝突するもの (entity パイプライン棚卸し
# 2026-07-29, docs/entity_pipeline_inventory.md §6)。実データで非 cyber 記事に mention 混入が
# 実証された名前 (play=866中730件が非cyber, gallium=元素で100%非cyber, axiom=Axiom Space 等)。
# これらは ambiguous=true (文脈 cue ゲート) を必須とし、cue 未指定時は resolve_ambiguous_cues が
# CYBERCRIME_CONTEXT_CUES を割り当てる。単語 1 語の canonical を持つものだけ列挙する (2 語名は
# word-boundary 一致で衝突しないため対象外)。
_CYBERCRIME_GROUP_WORDS: frozenset[str] = frozenset(
    {
        "play",
        "deadlock",
        "lynx",
        "interlock",
        "everest",
        "anubis",
        "chimera",
        "axiom",
        "gallium",
        # 既に ambiguous 済だが SSoT 完全性のため列挙 (guard test / mitre filter を効かせる)
        "chaos",
        "cloak",
        "kairos",
        "warlock",
        "morpheus",
        # 2026-08-01 リコール層承認分: termite=シロアリ、akira=アニメ/人名 (いずれも ambiguous 済)
        "termite",
        "akira",
        # 2026-09-27: 正式名が兵器名と衝突し地政学記事に誤帰属 (ambiguous で同一性の証拠を要求)
        "sidewinder",
        # 2026-12-19 監査: 別製品 RCE 等と衝突 (ambiguous で同一性の証拠を要求)
        "dragonfly",
        # 2026-12-19 提案レビュー承認分: 一般英単語・OSS 名・人名衝突 (ambiguous=true 必須)
        "inception",
        "osiris",
        "puppeteer",
        "shard",
        "takahashi",
    }
)

GENERIC_ALIAS_WORDS: frozenset[str] = _ELEMENT_NAMES | _COMMON_WORDS | _CYBERCRIME_GROUP_WORDS


def is_generic_alias(name: str) -> bool:
    """``name`` が単独では actor を識別できない一般語か (大小文字・前後空白を無視)。"""
    return name.strip().lower() in GENERIC_ALIAS_WORDS
