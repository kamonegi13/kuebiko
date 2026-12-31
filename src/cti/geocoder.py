"""イベントの地理座標解決 (Phase 1a: 国 / 地域 の代表点)。

**非 API・オフライン gazetteer 方式**。お金・egress・rate limit・ToS 制約ゼロ。
- Phase 1a (本ファイル): 国の代表点 (首都座標) + 地域重心を curated 定数で解決。
  既存 victim_country / 地政事象を即「国/地域レベル」でプロットできる。
- Phase 1b/1c (後続): GeoNames (都市/行政区) と Wikidata 組織本社サブセットを
  DB gazetteer に取込み、city / org_hq / facility tier を ``_resolve_db`` 経由で追加。

設計原則 ([[geo_map_design_discussion]]): **精度を Tier で明示**し「点が分かる時だけ
鋭いピン、国しか分からなければ国レベル」と正直に符号化する (首都に鋭いピンを刺して
精度を捏造しない)。
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from src.cti.admin1_normalizer import normalize_admin1_key
from src.cti.org_normalizer import org_match_key
from src.cti.taxonomy_normalizer import TaxonomyNormalizer, load_normalizer
from src.logging_config import get_logger

_log = get_logger(__name__)


class GeoPrecision(StrEnum):
    """プロット点の精度 Tier (地図で見た目を変える根拠)。"""

    FACILITY = "facility"  # 施設名一致 (最精密、鋭いピン)
    ORG_HQ = "org_hq"  # 組織本社 (代理点、"本社" と明示)
    CITY = "city"  # 都市
    ADMIN1 = "admin1"  # 州・県 (州内最大都市を代表点にする。都市より粗い)
    COUNTRY = "country"  # 国 (国スケール事象 or 詳細不明 → 国バブル)
    REGION = "region"  # 地域 (地政事象等)


@dataclass(frozen=True)
class GeoPoint:
    """解決された地理座標 + 精度メタ。"""

    lat: float
    lon: float
    precision: GeoPrecision
    matched_name: str  # 何に一致したか (監査・表示用)
    source: str  # "centroid" / "geonames" / "wikidata" / "manual"


# 主要国の代表点 = 首都座標 (国スケール事象 / 詳細不明時の honest な点)。
# **config/cti/countries.yaml の canonical 全件と 1:1 で同期する** (drift は
# tests/unit/test_geocoder.py の guard で検知)。GeoNames 取込後も国レベルはこの定数を正と
# する (決定的・再現可能)。IL は係争のため代表点として用いる。
_COUNTRY_CENTROIDS: dict[str, tuple[float, float]] = {
    # 東アジア
    "JP": (35.68, 139.69),  # 東京
    "CN": (39.90, 116.40),  # 北京
    "TW": (25.03, 121.57),  # 台北
    "KR": (37.57, 126.98),  # ソウル
    "KP": (39.02, 125.75),  # 平壌
    "HK": (22.32, 114.17),  # 香港
    "MN": (47.92, 106.92),  # ウランバートル
    # 東南アジア
    "VN": (21.03, 105.85),  # ハノイ
    "PH": (14.60, 120.98),  # マニラ
    "TH": (13.75, 100.50),  # バンコク
    "ID": (-6.21, 106.85),  # ジャカルタ
    "MY": (3.14, 101.69),  # クアラルンプール
    "SG": (1.35, 103.82),  # シンガポール
    "KH": (11.56, 104.92),  # プノンペン
    "MM": (19.75, 96.10),  # ネピドー
    "LA": (17.97, 102.60),  # ビエンチャン
    # 南アジア
    "IN": (28.61, 77.21),  # ニューデリー
    "PK": (33.69, 73.06),  # イスラマバード
    "BD": (23.81, 90.41),  # ダッカ
    "LK": (6.93, 79.86),  # コロンボ
    "NP": (27.72, 85.32),  # カトマンズ
    "AF": (34.53, 69.17),  # カブール
    # 中央アジア
    "KZ": (51.17, 71.45),  # アスタナ
    "KG": (42.87, 74.59),  # ビシュケク
    "UZ": (41.31, 69.24),  # タシュケント
    "TJ": (38.56, 68.79),  # ドゥシャンベ
    "TM": (37.95, 58.38),  # アシガバート
    # 中東
    "IR": (35.69, 51.39),  # テヘラン
    "IL": (31.78, 35.22),  # エルサレム
    "SA": (24.71, 46.68),  # リヤド
    "AE": (24.45, 54.38),  # アブダビ
    "QA": (25.29, 51.53),  # ドーハ
    "KW": (29.38, 47.99),  # クウェート市
    "OM": (23.59, 58.41),  # マスカット
    "BH": (26.23, 50.59),  # マナーマ
    "JO": (31.95, 35.93),  # アンマン
    "LB": (33.89, 35.50),  # ベイルート
    "SY": (33.51, 36.29),  # ダマスカス
    "IQ": (33.31, 44.36),  # バグダッド
    "YE": (15.37, 44.19),  # サナア
    "PS": (31.90, 35.20),  # ラマッラ
    "TR": (39.93, 32.86),  # アンカラ
    # ヨーロッパ
    "GB": (51.51, -0.13),  # ロンドン
    "DE": (52.52, 13.40),  # ベルリン
    "FR": (48.85, 2.35),  # パリ
    "NL": (52.37, 4.90),  # アムステルダム
    "PL": (52.23, 21.01),  # ワルシャワ
    "IT": (41.90, 12.50),  # ローマ
    "ES": (40.42, -3.70),  # マドリード
    "PT": (38.72, -9.13),  # リスボン
    "BE": (50.85, 4.35),  # ブリュッセル
    "CH": (46.95, 7.45),  # ベルン
    "AT": (48.21, 16.37),  # ウィーン
    "SE": (59.33, 18.07),  # ストックホルム
    "NO": (59.91, 10.75),  # オスロ
    "DK": (55.68, 12.57),  # コペンハーゲン
    "FI": (60.17, 24.94),  # ヘルシンキ
    "IE": (53.35, -6.26),  # ダブリン
    "IS": (64.15, -21.94),  # レイキャビク
    "LU": (49.61, 6.13),  # ルクセンブルク
    "CZ": (50.08, 14.44),  # プラハ
    "SK": (48.15, 17.11),  # ブラチスラバ
    "HU": (47.50, 19.04),  # ブダペスト
    "RO": (44.43, 26.10),  # ブカレスト
    "BG": (42.70, 23.32),  # ソフィア
    "GR": (37.98, 23.73),  # アテネ
    "HR": (45.81, 15.98),  # ザグレブ
    "SI": (46.06, 14.51),  # リュブリャナ
    "RS": (44.79, 20.45),  # ベオグラード
    "ME": (42.44, 19.26),  # ポドゴリツァ
    "EE": (59.44, 24.75),  # タリン
    "LV": (56.95, 24.11),  # リガ
    "LT": (54.69, 25.28),  # ビリニュス
    "BY": (53.90, 27.57),  # ミンスク
    "MD": (47.01, 28.86),  # キシナウ
    "MC": (43.74, 7.42),  # モナコ
    "UA": (50.45, 30.52),  # キーウ
    "RU": (55.75, 37.62),  # モスクワ
    # コーカサス
    "GE": (41.72, 44.79),  # トビリシ
    "AM": (40.18, 44.51),  # エレバン
    "AZ": (40.41, 49.87),  # バクー
    # アフリカ
    "EG": (30.04, 31.24),  # カイロ
    "ZA": (-25.75, 28.19),  # プレトリア
    "NG": (9.08, 7.40),  # アブジャ
    "DZ": (36.75, 3.06),  # アルジェ
    "MA": (34.02, -6.83),  # ラバト
    "TN": (36.81, 10.18),  # チュニス
    "LY": (32.89, 13.19),  # トリポリ
    "SD": (15.50, 32.56),  # ハルツーム
    "ET": (9.03, 38.74),  # アディスアベバ
    "KE": (-1.29, 36.82),  # ナイロビ
    "TZ": (-6.16, 35.75),  # ドドマ
    "CD": (-4.32, 15.31),  # キンシャサ
    "CF": (4.39, 18.56),  # バンギ
    "GQ": (3.75, 8.78),  # マラボ
    "GH": (5.56, -0.20),  # アクラ
    "ML": (12.65, -8.00),  # バマコ
    "BW": (-24.65, 25.91),  # ハボローネ
    # 北米
    "US": (38.90, -77.04),  # ワシントン DC
    "CA": (45.42, -75.70),  # オタワ
    "MX": (19.43, -99.13),  # メキシコシティ
    # 中南米
    "BR": (-15.79, -47.88),  # ブラジリア
    "AR": (-34.60, -58.38),  # ブエノスアイレス
    "CL": (-33.45, -70.67),  # サンティアゴ
    "CO": (4.71, -74.07),  # ボゴタ
    "PE": (-12.05, -77.04),  # リマ
    "VE": (10.48, -66.90),  # カラカス
    "BO": (-16.50, -68.13),  # ラパス
    "EC": (-0.18, -78.47),  # キト
    "CU": (23.11, -82.37),  # ハバナ
    "PA": (8.98, -79.52),  # パナマ市
    "PY": (-25.28, -57.63),  # アスンシオン
    "UY": (-34.90, -56.19),  # モンテビデオ
    "DO": (18.49, -69.90),  # サントドミンゴ
    "HN": (14.07, -87.21),  # テグシガルパ
    # オセアニア
    "AU": (-35.28, 149.13),  # キャンベラ
    "NZ": (-41.29, 174.78),  # ウェリントン
    # ===== 一括拡充 (2026-08-19) =====
    # ⚠ 上の 117 件は首都点だが、ここは **最大人口都市** (gazetteer に首都フラグが
    # 無いため)。国バブルの代表点としては同等に使える。
    "AD": (42.51, 1.52),  # アンドラ
    "AG": (17.12, -61.84),  # アンティグア・バーブーダ
    "AI": (18.22, -63.06),  # アンギラ
    "AL": (41.33, 19.82),  # アルバニア
    "AO": (-8.84, 13.23),  # アンゴラ
    "AS": (-14.28, -170.7),  # 米領サモア
    "AW": (12.52, -70.03),  # アルバ
    "AX": (60.1, 19.93),  # オーランド諸島
    "BA": (43.85, 18.36),  # ボスニア・ヘルツェゴビナ
    "BB": (13.11, -59.62),  # バルバドス
    "BF": (12.37, -1.53),  # ブルキナファソ
    "BI": (-3.38, 29.36),  # ブルンジ
    "BJ": (6.37, 2.42),  # ベナン
    "BL": (17.9, -62.85),  # サン・バルテルミー
    "BM": (32.29, -64.78),  # バミューダ
    "BN": (4.89, 114.94),  # ブルネイ
    "BQ": (12.15, -68.27),  # オランダ領カリブ
    "BS": (25.06, -77.34),  # バハマ
    "BT": (27.47, 89.64),  # ブータン
    "BZ": (17.5, -88.2),  # ベリーズ
    "CC": (-12.16, 96.82),  # ココス(キーリング)諸島
    "CG": (-4.27, 15.28),  # コンゴ共和国(ブラザビル)
    "CI": (5.35, -4.0),  # コートジボワール
    "CK": (-21.21, -159.78),  # クック諸島
    "CM": (4.05, 9.7),  # カメルーン
    "CR": (9.93, -84.08),  # コスタリカ
    "CV": (14.93, -23.51),  # カーボベルデ
    "CW": (12.12, -68.89),  # キュラソー
    "CX": (-10.42, 105.68),  # クリスマス島
    "CY": (35.17, 33.35),  # キプロス
    "DJ": (11.59, 43.15),  # ジブチ
    "DM": (15.3, -61.39),  # ドミニカ国
    "EH": (27.14, -13.19),  # 西サハラ
    "ER": (15.34, 38.93),  # エリトリア
    "FJ": (-18.07, 178.51),  # フィジー
    "FK": (-51.69, -57.86),  # フォークランド諸島
    "FM": (6.92, 158.16),  # ミクロネシア連邦
    "FO": (62.01, -6.77),  # フェロー諸島
    "GA": (0.39, 9.45),  # ガボン
    "GD": (12.05, -61.75),  # グレナダ
    "GF": (4.94, -52.33),  # 仏領ギアナ
    "GG": (49.46, -2.54),  # ガーンジー
    "GI": (36.14, -5.35),  # ジブラルタル
    "GL": (64.18, -51.72),  # グリーンランド
    "GM": (13.44, -16.68),  # ガンビア
    "GN": (9.54, -13.68),  # ギニア
    "GP": (16.27, -61.51),  # グアドループ
    "GS": (-54.28, -36.51),  # サウスジョージア・サウスサンドウィッチ諸島
    "GT": (14.64, -90.51),  # グアテマラ
    "GU": (13.52, 144.84),  # グアム
    "GW": (11.86, -15.6),  # ギニアビサウ
    "GY": (6.8, -58.16),  # ガイアナ
    "HT": (18.54, -72.34),  # ハイチ
    "IM": (54.15, -4.48),  # マン島
    "JE": (49.19, -2.1),  # ジャージー
    "JM": (18.0, -76.79),  # ジャマイカ
    "KI": (1.33, 172.98),  # キリバス
    "KM": (-11.7, 43.26),  # コモロ
    "KN": (17.3, -62.72),  # セントクリストファー・ネーヴィス
    "KY": (19.29, -81.37),  # ケイマン諸島
    "LC": (14.07, -60.95),  # セントルシア
    "LI": (47.14, 9.52),  # リヒテンシュタイン
    "LR": (6.3, -10.8),  # リベリア
    "LS": (-29.32, 27.48),  # レソト
    "MF": (18.07, -63.08),  # サン・マルタン
    "MG": (-18.91, 47.54),  # マダガスカル
    "MH": (7.09, 171.38),  # マーシャル諸島
    "MK": (42.0, 21.43),  # 北マケドニア
    "MO": (22.2, 113.55),  # 中華人民共和国マカオ特別行政区
    "MP": (15.21, 145.75),  # 北マリアナ諸島
    "MQ": (14.6, -61.07),  # マルティニーク
    "MR": (18.09, -15.98),  # モーリタニア
    "MS": (16.79, -62.21),  # モントセラト
    "MT": (35.95, 14.42),  # マルタ
    "MU": (-20.16, 57.5),  # モーリシャス
    "MV": (4.18, 73.51),  # モルディブ
    "MW": (-13.97, 33.79),  # マラウイ
    "MZ": (-25.97, 32.58),  # モザンビーク
    "NA": (-22.56, 17.08),  # ナミビア
    "NC": (-22.27, 166.45),  # ニューカレドニア
    "NE": (13.51, 2.11),  # ニジェール
    "NF": (-29.05, 167.97),  # ノーフォーク島
    "NI": (12.13, -86.25),  # ニカラグア
    "NR": (-0.55, 166.93),  # ナウル
    "NU": (-19.05, -169.92),  # ニウエ
    "PF": (-17.56, -149.6),  # 仏領ポリネシア
    "PG": (-9.48, 147.15),  # パプアニューギニア
    "PM": (46.78, -56.18),  # サンピエール島・ミクロン島
    "PN": (-25.07, -130.1),  # ピトケアン諸島
    "PR": (18.47, -66.11),  # プエルトリコ
    "PW": (7.5, 134.62),  # パラオ
    "RE": (-20.88, 55.45),  # レユニオン
    "RW": (-1.95, 30.06),  # ルワンダ
    "SB": (-9.43, 159.95),  # ソロモン諸島
    "SC": (-4.62, 55.46),  # セーシェル
    "SH": (-15.92, -5.72),  # セントヘレナ
    "SJ": (78.22, 15.65),  # スバールバル諸島・ヤンマイエン島
    "SL": (8.49, -13.24),  # シエラレオネ
    "SM": (43.94, 12.45),  # サンマリノ
    "SN": (14.69, -17.44),  # セネガル
    "SO": (2.04, 45.34),  # ソマリア
    "SR": (5.87, -55.17),  # スリナム
    "SS": (4.85, 31.58),  # 南スーダン
    "ST": (0.34, 6.73),  # サントメ・プリンシペ
    "SV": (13.69, -89.19),  # エルサルバドル
    "SX": (18.03, -63.05),  # シント・マールテン
    "SZ": (-26.5, 31.38),  # エスワティニ
    "TC": (21.78, -72.25),  # タークス・カイコス諸島
    "TD": (12.11, 15.04),  # チャド
    "TF": (-49.35, 70.22),  # 仏領極南諸島
    "TG": (6.13, 1.22),  # トーゴ
    "TL": (-8.56, 125.57),  # 東ティモール
    "TO": (-21.14, -175.2),  # トンガ
    "TT": (10.52, -61.42),  # トリニダード・トバゴ
    "TV": (-8.52, 179.19),  # ツバル
    "UG": (0.32, 32.58),  # ウガンダ
    "VA": (41.9, 12.45),  # バチカン市国
    "VC": (13.16, -61.23),  # セントビンセント及びグレナディーン諸島
    "VG": (18.43, -64.62),  # 英領ヴァージン諸島
    "VI": (17.73, -64.75),  # 米領ヴァージン諸島
    "VU": (-17.74, 168.31),  # バヌアツ
    "WF": (-13.28, -176.17),  # ウォリス・フツナ
    "WS": (-13.83, -171.77),  # サモア
    "XK": (42.67, 21.17),  # コソボ
    "YT": (-12.78, 45.23),  # マヨット
    "ZM": (-15.41, 28.29),  # ザンビア
    "ZW": (-17.83, 31.05),  # ジンバブエ
}

# 地域重心 (overview.py の _REGION_MAP の region_id に対応)。地政事象の地域マーカ用。
_REGION_CENTROIDS: dict[str, tuple[float, float]] = {
    "east_asia": (34.0, 121.0),
    "europe": (50.0, 10.0),
    "mideast": (31.0, 45.0),
    "n_america": (40.0, -100.0),
    "s_asia": (22.0, 78.0),
    "se_asia": (12.0, 105.0),
    "c_asia": (43.0, 67.0),
    "africa": (2.0, 21.0),
    "latam": (-14.0, -60.0),
    "oceania": (-25.0, 134.0),
}


class Geocoder:
    """オフライン gazetteer による座標解決。DB 接続指定時は city/admin1/org も解決。"""

    def __init__(
        self, normalizer: TaxonomyNormalizer | None = None, con: object | None = None
    ) -> None:
        self._normalizer = normalizer or load_normalizer()
        self._con = con

    def country(self, iso: str | None) -> GeoPoint | None:
        """ISO 3166-1 alpha-2 → 国代表点 (首都)。"""
        if not iso:
            return None
        c = _COUNTRY_CENTROIDS.get(iso.strip().upper())
        if c is None:
            return None
        return GeoPoint(c[0], c[1], GeoPrecision.COUNTRY, iso.strip().upper(), "centroid")

    def region(self, region_id: str | None) -> GeoPoint | None:
        """region_id (east_asia 等) → 地域重心。"""
        if not region_id:
            return None
        c = _REGION_CENTROIDS.get(region_id.strip().lower())
        if c is None:
            return None
        return GeoPoint(c[0], c[1], GeoPrecision.REGION, region_id.strip().lower(), "centroid")

    def _lookup_kb_coords(
        self,
        con: object,
        keys: tuple[str, ...],
        *,
        entity_kinds: tuple[str, ...],
        country_iso: str | None = None,
    ) -> tuple[float, float] | None:
        """P4-06a: ``local_kb`` (``kb_entities`` / ``kb_aliases``) から座標を優先検索する。"""
        uniq_keys = tuple(dict.fromkeys(k for k in keys if k))
        if not uniq_keys or not entity_kinds:
            return None
        k_ph = ",".join("?" for _ in uniq_keys)
        e_ph = ",".join("?" for _ in entity_kinds)
        params: list[object] = [*entity_kinds, *uniq_keys]
        cc_clause = ""
        if country_iso:
            cc_clause = " AND UPPER(e.country_iso) = ?"
            params.append(country_iso.upper())
        try:
            row = con.execute(  # type: ignore[attr-defined]
                "SELECT e.hq_lat AS lat, e.hq_lon AS lon "
                "FROM kb_aliases a "
                "JOIN kb_entities e ON e.entity_id = a.entity_id "
                f"WHERE e.entity_kind IN ({e_ph}) "  # noqa: S608
                "AND e.hq_lat IS NOT NULL AND e.hq_lon IS NOT NULL "
                f"AND a.norm_key IN ({k_ph}){cc_clause} "
                "ORDER BY e.source_priority ASC LIMIT 1",
                tuple(params),
            ).fetchone()
            if row is not None:
                return float(row["lat"]), float(row["lon"])
        except Exception:  # noqa: BLE001 — KB 未取込環境は従来の geo_* へフォールバック
            return None
        return None

    def admin1(self, con: object, name: str | None, country_iso: str | None) -> GeoPoint | None:
        """州・県名 + 国 ISO → 州の代表点 (``local_kb`` 優先、未収載時 ``geo_admin1``)。"""
        if not name or not name.strip() or not country_iso or not country_iso.strip():
            return None
        key = normalize_admin1_key(name, country_iso)
        if not key:
            return None
        cc = country_iso.strip().upper()
        kb_hit = self._lookup_kb_coords(con, (key,), entity_kinds=("admin1",), country_iso=cc)
        if kb_hit is not None:
            return GeoPoint(kb_hit[0], kb_hit[1], GeoPrecision.ADMIN1, name.strip(), "local_kb")
        try:
            row = con.execute(  # type: ignore[attr-defined]
                "SELECT lat, lon FROM geo_admin1 WHERE country_code=? AND name_lower=?",
                (cc, key),
            ).fetchone()
        except Exception as e:  # noqa: BLE001 — gazetteer 未取込でも地図を壊さない
            _log.debug("geo_admin1_lookup_failed", error=str(e))
            return None
        if row is None:
            return None
        return GeoPoint(
            float(row["lat"]), float(row["lon"]), GeoPrecision.ADMIN1, name.strip(), "geonames"
        )

    def city(self, con: object, name: str | None, country_iso: str | None) -> GeoPoint | None:
        """都市名 + 国 ISO → 都市代表点 (``local_kb`` 優先、未収載時 ``geo_cities``)。"""
        if not name or not name.strip() or not country_iso or not country_iso.strip():
            return None
        cc = country_iso.strip().upper()
        nm = name.strip().lower()
        kb_hit = self._lookup_kb_coords(con, (nm,), entity_kinds=("city",), country_iso=cc)
        if kb_hit is not None:
            return GeoPoint(kb_hit[0], kb_hit[1], GeoPrecision.CITY, name.strip(), "local_kb")
        try:
            row = con.execute(  # type: ignore[attr-defined]
                "SELECT lat, lon FROM geo_cities WHERE country_code=? AND name_lower=? "
                "ORDER BY population DESC LIMIT 1",
                (cc, nm),
            ).fetchone()
        except Exception as e:  # noqa: BLE001 — gazetteer 未取込/query 失敗は国 fallback
            _log.debug("geo_cities_lookup_failed", error=str(e))
            return None
        if row is None:
            return None
        return GeoPoint(
            float(row["lat"]), float(row["lon"]), GeoPrecision.CITY, name.strip(), "geonames"
        )

    def org(self, con: object, name: str | None) -> GeoPoint | None:
        """組織名 → 本社代表点 (``local_kb`` 優先、未収載時 ``geo_orgs`` フォールバック)。"""
        if not name or not name.strip():
            return None
        nm = name.strip().lower()
        mkey = org_match_key(name)
        kb_hit = self._lookup_kb_coords(
            con,
            (nm, mkey) if mkey else (nm,),
            entity_kinds=("organization", "government", "vendor"),
        )
        if kb_hit is not None:
            return GeoPoint(kb_hit[0], kb_hit[1], GeoPrecision.ORG_HQ, name.strip(), "local_kb")
        try:
            row = con.execute(  # type: ignore[attr-defined]
                "SELECT lat, lon FROM geo_orgs WHERE name_lower=? LIMIT 1", (nm,)
            ).fetchone()
            if row is None and mkey and mkey != nm:
                row = con.execute(  # type: ignore[attr-defined]
                    "SELECT lat, lon FROM geo_orgs WHERE name_lower=? LIMIT 1", (mkey,)
                ).fetchone()
        except Exception as e:  # noqa: BLE001 — gazetteer 未取込/query 失敗は fallback
            _log.debug("geo_orgs_lookup_failed", error=str(e))
            return None
        if row is None:
            return None
        return GeoPoint(
            float(row["lat"]), float(row["lon"]), GeoPrecision.ORG_HQ, name.strip(), "wikidata"
        )

    def resolve(
        self,
        name: str | None,
        *,
        kind: str = "auto",
        country_hint: str | None = None,
    ) -> GeoPoint | None:
        """名前 → GeoPoint。精度の高い tier から順に試す。

        kind: "country" / "region" / "city" / "org" / "facility" / "auto"。
        country_hint: city/org 解決の曖昧性を絞る ISO (後続 DB tier で使用)。
        1a では city/org/facility は DB 未取込のため None (国 fallback は呼び出し側で
        victim_country を country() に渡す)。
        """
        if not name or not name.strip():
            return None
        cleaned = name.strip()

        if kind == "region":
            return self.region(cleaned)
        if kind == "country":
            iso, _ = self._normalizer.normalize_country(cleaned)
            return self.country(iso)

        # city / org / facility: 後続 (GeoNames / Wikidata) で DB から解決する seam。
        db = self._resolve_db(cleaned, kind=kind, country_hint=country_hint)
        if db is not None:
            return db

        # auto: 国名として解決できれば国レベルで返す (地名が国名のケース)。
        if kind in ("auto", "city"):
            iso, _ = self._normalizer.normalize_country(cleaned)
            if iso:
                return self.country(iso)
        return None

    def _resolve_db(self, name: str, *, kind: str, country_hint: str | None) -> GeoPoint | None:
        """city / admin1 / org_hq の DB gazetteer 解決 (G-10、con 未指定時は常に None)。

        geo_cyber_map からの org_hq 呼出は Stage 1 旗 ``KB_GEO_ORG_HQ`` まで未変更。
        """
        if self._con is None:
            return None
        if kind in ("city", "auto") and country_hint:
            pt = self.city(self._con, name, country_hint)
            if pt is not None:
                return pt
            pt = self.admin1(self._con, name, country_hint)
            if pt is not None:
                return pt
        if kind == "org":
            return self.org(self._con, name)
        return None

    @staticmethod
    def org_from_kb(
        name: str,
        *,
        country_hint: str | None = None,
        kb: Any = None,
    ) -> GeoPoint | None:
        """消費者 #9: ローカル KB (`kb_entities.hq_lat/hq_lon`) から公開組織本社座標を解決。

        M-a: `allow_local_override=False` で私的上書きを完全除外する。
        """
        if kb is None or not name or not name.strip():
            return None
        from src.kb.models import ResolutionContext

        res = kb.resolve_org(name.strip(), ctx=ResolutionContext(allow_local_override=False))
        if (
            res.kind != "entity"
            or res.confidence != "high"
            or res.entity is None
            or res.entity.has_local_override
            or res.entity.country_iso is None
            or res.entity.hq_lat is None
            or res.entity.hq_lon is None
        ):
            return None
        hint_iso = (country_hint or "").strip().upper() or None
        if hint_iso and res.entity.country_iso != hint_iso:
            return None
        return GeoPoint(
            lat=res.entity.hq_lat,
            lon=res.entity.hq_lon,
            precision=GeoPrecision.ORG_HQ,
            matched_name=res.entity.canonical_name,
            source="kb_org_hq",
        )
