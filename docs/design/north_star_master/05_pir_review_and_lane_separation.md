# PIR 内容見直し・レーン A / B 役割再編案 v2（Phase 0 実測＋Opus 客観監査反映）

> **作成日**: 2026-12-31（v2: Claude Opus 独立客観監査反映）
> **根拠データ**: 2026-12-01〜12-30（30 日・11,682 記事）の実測＋`P0-05b` Opus 盲検 580 件＋Opus 設計監査。
> **上位設計**: [00_overview.md](00_overview.md)（2 レーン独立昇格：`Lane A (日本 CTI 必読) OR Lane B (組織固有 PIR/SIR)`）。

---

## 1. Opus 客観監査の総合判定と v1 からの重大修正点

- **総合判定**: **条件付き Go**
  - **Go**: 2 レーン分離、`medium` 受け皿の昇格停止、Spotlight 削減、「軍事一般」を PIR 化せず Lane A3 へ委任する判断。
  - **v1 の No-Go 指摘（今回 v2 で是正）**:
    1. **③の一括廃止は危険**: 廃止候補側に全 `hi/cr` 延べ 813 件中 **約 518 件（64%）** が含まれていた。負荷削減は「削除」ではなく、**まず Spotlight OFF ＋ タグのみ付与（Lane B 昇格・Spotlight 非対象）への降格**で達成可能（`high` のみで 15.64%、LLM 確認済で 2.41%）。
    2. **廃止候補 4 本の救済・再判定**:
       - `pir_new_poc_vuln`（`hi/cr` 23%・**199 件で全 PIR 最多**）: A2 は KEV/悪用中中心のため「PoC 公開→悪用確認」の空白が穴になる → **国内普及の境界機器・国産製品の悪用前 PoC へ縮小して維持**。
       - `pir_minor_supply_chain`（22%・100 件）/`pir_minor_security_vendor_breach`（25%・39 件）: 維持側の `supply_chain_broad`（19%）より高率かつ非停止ベンダー侵害は A4 (S3) に該当しない → **削除せず既存 ID `pir_supply_chain_broad` へ条件明記で統合**（新規 ID は作らない）。
       - `pir_ally_cyber_event`（14%・93 件）: 台湾・韓国等の民間（半導体・通信）は政府 PIR でも A4 でも拾えない → **台湾・同盟国の重要民間/戦略標的へ縮小して維持**。
       - `pir_general_agency_alert`（22%・16 件）: 共同アドバイザリ・公的帰属は `pir_apt_intel_disclosure` へ移管。
    3. **境界の穴 3 件の補修**:
       - **イラン系 APT の穴**: `geo_iran` 廃止後に隙間へ落ちる → `pir_russia_apt` を **「ロシア・イラン・その他国家系 APT」** へ拡張。
       - **ICS 脆弱性の穴**: 3 項 AND で「被害者・直接標的」を必須にすると被害者不在の ICS/OT 脆弱性が落ちる → **「被害者・標的 OR ICS/OT 製品の重大脆弱性」** へ修正。
       - **防衛 PIR の粒度**: A 外 `hi/med` は 16 件/30d のため、独立新設ではなく **「政府・安保 PIR」傘下の SIR として開始**（`pir_integrated_cyber_ops` を統合）し、実績を見て独立判断。
    4. **数値・用語の厳密化**:
       - 30 日日平均換算: `46.86% ≈ 182 件/日`（中央値 195）、`2.41% ≈ 9.4 件/日`（中央値 7.5）。
       - `pir_critical_infra` の `11.8%` は適合率ではなく **`hi/cr` 比率**。
       - 戦略系 PIR（`geopolitical_cyber` / `disinfo`）はサイバー実害の `hi/cr` 尺度と合わないため、KPI は「純増 `hi/cr`」に加え **「アナリスト採用件数」** を併用する。

---

## 2. 重要 4 セクター（防衛産業・政府・軍事・重要インフラ）の最終評価

| セクター | 30d 実測 (`hi/cr` / `push` / `A内` / `A外 hi・med`) | Lane A に任せる領域 | Lane B (PIR/SIR) で狙う盲点と処置 |
|---|---|---|---|
| **防衛産業** (`defense` 95 + `national_security` 8 + `space` 3) | 95 件 (`8` / `2` / `73 (77%)` / `A外 hi=4, med=12`) | 国内防衛実害 (`A1`)・KEV (`A2`)・S3 (`A4`) | **独立新設せず「政府・安保 PIR」傘下の SIR として開始**（`pir_integrated_cyber_ops` を統合）。下請け侵害・技術窃取・宇宙/C4ISR/EW・人材標的を捕捉 |
| **政府関係** (`government`) | 434 件 (`75` / `102` / `217 (50%)` / `A外 hi=15, med=90`) | 国内中央/自治体実害 (`A1`)・S3 (`A4`) | **専用 PIR「政府・安保（防衛 SIR 含む）」**: 中央省庁・外交/安保・同盟国政府への諜報・委託先侵害に絞り、海外小規模自治体ランサム・一般広報は除外 |
| **軍事関係** (旧 `pir_geo_*` 4 本) | 1,765 件 (`hi/cr=0`), `geo_cue` 棄却見逃し **8.67% (13/150)** | **100% Lane A3 (`QW/QC/QD`＋10 戦域)** へ委任し `geo_cue` を是正 | **PIR 化しない**（ただし `geo_cue` 是正完了まで旧 4 本はタグ専用で残し最後に廃止）。物理ハイブリッド工作は A3、認知戦/情報操作は `disinfo` PIR |
| **重要インフラ** (`pir_critical_infra` 現行) | 936 件 (`hi/cr=111`, `hi/cr`率 11.8%, SQ 8 本依存)。`energy` 168 / `telecom` 66 / `financial` 467 / `healthcare` 493 | 国内 CI 実害 (`A1`)・KEV (`A2`) | **既存 ID `pir_critical_infra` を維持（SQ 8 本保全）**: OT/ICS/SCADA・事前潜伏 (Volt Typhoon 型)・基幹停止/波及・**ICS 製品重大脆弱性**へ厳格化（医療・金融は広域停止/決済基盤のみ） |

- **重複時の主担当ルール**（複数タグ許可、通知・Spotlight の主担当を 1 本に固定）:
  - 重要インフラ × `china_apt`（Volt Typhoon 型）→ OT/基幹潜伏は重要インフラ、アクター動向は APT
  - 政府・防衛 × `jp_targeted` → 国内の官公庁・防衛は政府・安保 PIR、それ以外の国内標的は `jp_targeted`
  - 委託先 × サプライチェーン → 特定組織標的はセクター、多数顧客波及はサプライチェーン
  - `geopolitical_cyber` × A3 `QD` → サイバー戦略・法制度は PIR、軍事ドクトリンは A3
  - `disinfo` × A3 → 情報操作・認知戦は `disinfo` PIR、物理的破壊工作は A3

---

## 3. Opus 監査反映後の推奨最終構成（12 コア PIR）

| # | 推奨 PIR（既存 ID 維持優先） | 位置付け | Spotlight | 変更内容 |
|---:|---|---|---:|---|
| 1 | `pir_china_apt` | 国家系 APT | **ON** | 維持 |
| 2 | `pir_dprk_apt` | 国家系 APT | **ON** | 維持 |
| 3 | `pir_russia_apt`（拡張: ロシア・イラン・他国家系） | 国家系 APT | **差分 ON** | イラン系 APT・その他国家系を吸収し境界穴を解消 |
| 4 | `pir_jp_targeted` | 対日高度標的 | **ON** | 国家系・高度標的型対日に特化（国内一般被害は A1 へ） |
| 5 | `pir_gov_national_security`（新設・防衛/宇宙/軍事サイバー SIR 含む） | 重要セクター | **ON** | 中央省庁・外交安保・同盟国政府諜報＋防衛産業/宇宙/C4ISR（`integrated_cyber_ops` 統合） |
| 6 | `pir_critical_infra` | 重要セクター | **ON** | 既存 ID 維持（SQ 8 本保全）。OT/ICS 脆弱性・事前潜伏・基幹停止へ厳格化 |
| 7 | `pir_supply_chain_broad` | 侵入経路 | **ON** | 既存 ID 維持。`sw_supply_chain`・`minor_supply_chain`・`minor_security_vendor_breach` を条件明記で統合・ノイズ除外 |
| 8 | `pir_geopolitical_cyber` | 戦略・政策 | **差分 ON** | 国家サイバー戦略・法制度に特化（軍事ドクトリンは A3） |
| 9 | `pir_disinfo` | 影響工作 | **差分 ON** | 認知戦・情報操作に特化（物理工作は A3） |
| 10 | `pir_apt_intel_disclosure`（`apt_leak`＋`apt_attribution`＋共同勧告統合） | 希少開示 | **OFF** | 毎日 Spotlight 不要、発生時ブリーフ |
| 11 | `pir_ally_cyber_event`（縮小維持） | 同盟国重要民間 | **OFF** | 台湾・韓国等の半導体・通信など重要民間標的へ大幅縮小 |
| 12 | `pir_new_poc_vuln`（縮小維持） | 悪用前脆弱性 | **OFF** | 国内普及境界機器・国産製品の悪用前 PoC のみに縮小（A2 KEV 前の空白を埋める） |

- **廃止候補（段階移行後）**: `pir_jp_company_breach`（日系海外子会社の A1 捕捉確認後）、`pir_emergency_alerts`、`pir_general_agency_alert`（共同勧告は #10 へ移管）、`pir_state_ransomware`（A1/A4/#6 で網羅確認後）、`pir_geo_china/russia/dprk/iran` 4 本（**最後に廃止**：`geo_cue` 8.67% 見逃し是正完了までタグ専用で残置）。

---

## 4. DB 反映前の必須 3 検証（Opus 監査による Go 条件）

1. **廃止・縮小側の延べ `hi/cr` 518 件の再判定**: 重複排除した全件を Lane A＋新 12 PIR に通し、どこにも拾われない記事を全件目視（＋`medium` 以下脱落分から無作為 150 件目視）。合格条件：**必読記事の脱落 0 件**。
2. **Standing Questions 22 参照の前後比較**: SQ ごとに過去 30 日の根拠記事を新旧条件で比較。合格条件：**参照切れ 0 件・重要根拠欠落 0 件**（特に `pir_critical_infra` の `hi/cr` 111 件の除外分すべてに理由記録、`jp_company_breach` の SQ 1 件の適切な付替先確定）。
3. **14 日以上の新旧並走と復元テスト**: 48h ではなく **14 日以上**（低頻度 PIR の検証に必須）並走し、日次提示件数・A3 上限 10 溢れ件数・保留滞留数（週次上限＋自動失効付）を記録。`config-history/pir/revert` 時に `P1-06b` の再評価トリガで旧 PIR タグ再付与まで復元できることを確認。

---

## 5. 安全な 5 段階適用順（DB 未変更・完全可逆）

1. **Step 1（即時・低リスク）**: Spotlight 対象を `20 → 7〜8 本` へ絞り、`SPOTLIGHT_DIFF_SKIP=1` を有効化（PIR 削除なしで GPU `-70%`）。
2. **Step 2（Lane A 稼働後）**: 旧 `medium` PIR 群を「タグ付与のみ（Lane B 昇格・Spotlight 非対象）」へ降格。
3. **Step 3**: 上記「必須 3 検証（1〜3）」をオフライン＋14 日並走で実施。
4. **Step 4（検証合格・承認後）**: `POST /api/v1/pir` へ 12 本構成（統合・縮小・新設）を適用。
5. **Step 5（`P1-11` `geo_cue` 是正完了後）**: `pir_geo_*` 4 本を最終的に廃止。
