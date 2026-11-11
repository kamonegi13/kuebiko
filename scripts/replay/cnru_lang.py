"""CNRU-TRANSLATE-BLIND の言語判定 (prereg docs/replay_prereg/cnru_translate.md §2 の 3)。

標本の抽出より前に固定する関数と簡体字・繁体字の固有字の一覧。抽出の後に変えない
(変えるなら新しい事前登録)。DB の `articles` に言語の列は無いので、本文の文字の割合で判定する。

- ru      = キリル文字が本文の文字 (空白・記号・数字を除く) の 30% 以上
- zh-Hans = かなが 0、漢字が本文の文字の 30% 以上、かつ簡体字に固有の字の数 > 繁体字に固有の字の数
- それ以外は "" (母集団に入れない)。ru と zh-Hans の両方を満たすことはない (キリル 30% と漢字 30% は
  同時に満たしうるが、その場合はキリルを優先せず "" にする — 混在の本文は採点の対象にしない)
"""

# ruff: noqa: E501, SIM905
from __future__ import annotations

import hashlib
import unicodedata

LANG_RU = "ru"
LANG_ZH_HANS = "zh-Hans"
SHARE_MIN = 0.30

# 簡体字 → 繁体字の対 (1 字ずつ)。簡体字の側が繁体字の文章でも普通に使われる字 (后・干・台・里・面・
# 云・只・系・才・几・么・制・着・谷・发 以外の多義字) は入れない。かなの無い本文だけを判定するので、
# 日本の新字体と同形の簡体字 (国・会・来 等) を含めてよい。
_PAIRS = (
    "国國 说說 这這 为為 时時 会會 对對 们們 个個 来來 经經 进進 关關 网網 络絡 军軍 战戰 务務 报報 华華 "
    "习習 东東 门門 问問 间間 实實 现現 应應 产產 从從 机機 动動 开開 长長 区區 与與 业業 领領 导導 车車 "
    "电電 话話 认認 识識 计計 议議 论論 设設 读讀 语語 让讓 还還 边邊 过過 运運 远遠 选選 际際 阳陽 陆陸 "
    "队隊 险險 难難 无無 历歷 万萬 两兩 维維 统統 级級 组組 织織 线線 给給 结結 总總 态態 虽雖 点點 热熱 "
    "乌烏 马馬 鸟鳥 鱼魚 龙龍 齐齊 节節 艺藝 药藥 苏蘇 亚亞 罗羅 欧歐 举舉 杂雜 灵靈 卫衛 兴興 广廣 庆慶 "
    "张張 弹彈 归歸 当當 录錄 决決 冲衝 减減 击擊 刘劉 则則 刚剛 创創 别別 势勢 劳勞 单單 卖賣 买買 卢盧 "
    "厂廠 县縣 双雙 变變 号號 叶葉 员員 响響 圣聖 场場 坏壞 块塊 坚堅 处處 备備 头頭 夺奪 奋奮 妇婦 学學 "
    "宁寧 宝寶 审審 宪憲 宽寬 寿壽 将將 尔爾 尽盡 层層 岁歲 岛島 币幣 师師 带帶 帮幫 库庫 废廢 异異 弃棄 "
    "强強 径徑 忆憶 怀懷 恶惡 惊驚 惯慣 户戶 扩擴 扫掃 扬揚 护護 担擔 拥擁 择擇 挥揮 损損 换換 据據 摄攝 "
    "敌敵 数數 断斷 旧舊 显顯 术術 杀殺 权權 条條 构構 枪槍 标標 样樣 档檔 桥橋 检檢 欢歡 气氣 汇匯 汉漢 "
    "没沒 沟溝 济濟 测測 渐漸 温溫 湾灣 灭滅 灾災 炉爐 烟煙 爱愛 犹猶 独獨 环環 画畫 疗療 盖蓋 监監 盘盤 "
    "矿礦 码碼 确確 礼禮 离離 种種 积積 称稱 稳穩 窃竊 竞競 笔筆 简簡 类類 纪紀 约約 纳納 纸紙 练練 细細 "
    "终終 绝絕 继繼 续續 罚罰 职職 联聯 声聲 肃肅 胜勝 脑腦 舰艦 范範 获獲 营營 虑慮 补補 袭襲 观觀 规規 "
    "视視 览覽 觉覺 证證 评評 试試 询詢 详詳 误誤 调調 谈談 谋謀 谍諜 谓謂 贝貝 负負 败敗 质質 费費 资資 "
    "赛賽 赵趙 跃躍 践踐 转轉 软軟 轮輪 载載 输輸 辆輛 辖轄 达達 迁遷 违違 连連 迟遲 递遞 逻邏 遗遺 邮郵 "
    "邻鄰 释釋 针針 钱錢 铁鐵 银銀 链鏈 锁鎖 错錯 键鍵 镇鎮 闭閉 闻聞 阶階 陈陳 隐隱 页頁 项項 须須 预預 "
    "频頻 题題 额額 风風 飞飛 饭飯 驱驅 验驗 鲁魯 黄黃 侦偵 骇駭"
).split()

SIMPLIFIED_ONLY: frozenset[str] = frozenset(p[0] for p in _PAIRS if p[0] != p[1])
TRADITIONAL_ONLY: frozenset[str] = frozenset(p[1] for p in _PAIRS if p[0] != p[1])


def _is_cyrillic(ch: str) -> bool:
    return "Ѐ" <= ch <= "ӿ" or "Ԁ" <= ch <= "ԯ"


def _is_kana(ch: str) -> bool:
    return "぀" <= ch <= "ヿ" or "ㇰ" <= ch <= "ㇿ" or "ｦ" <= ch <= "ﾟ"


def _is_han(ch: str) -> bool:
    return "一" <= ch <= "鿿" or "㐀" <= ch <= "䶿" or "豈" <= ch <= "﫿"


def _is_counted(ch: str) -> bool:
    """本文の文字として数える字 (空白・記号・数字を除く = Unicode の文字 L*)。"""
    return unicodedata.category(ch).startswith("L")


def detect_language(body: str) -> str:
    """ru / zh-Hans / "" (prereg §2 の 3)。"""
    letters = [c for c in body if _is_counted(c)]
    if not letters:
        return ""
    n = len(letters)
    cyr = sum(1 for c in letters if _is_cyrillic(c))
    han = sum(1 for c in letters if _is_han(c))
    kana = sum(1 for c in letters if _is_kana(c))
    is_ru = cyr / n >= SHARE_MIN
    simp = sum(1 for c in letters if c in SIMPLIFIED_ONLY)
    trad = sum(1 for c in letters if c in TRADITIONAL_ONLY)
    is_zh = kana == 0 and han / n >= SHARE_MIN and simp > trad
    if is_ru and is_zh:
        return ""
    if is_ru:
        return LANG_RU
    if is_zh:
        return LANG_ZH_HANS
    return ""


def char_lists_sha256() -> str:
    """固有字の一覧の sha256 (manifest に残す)。"""
    text = "".join(sorted(SIMPLIFIED_ONLY)) + "\x1f" + "".join(sorted(TRADITIONAL_ONLY))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
