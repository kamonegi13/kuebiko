# PIR 内容見直し・レーン A / B 役割再編案（Phase 0 実測反映）

> **作成日**: 2026-12-31 / **根拠データ**: 2026-12-01〜12-30（30 日・11,682 記事）の `article_entities(entity_type='pir')`、`pir_llm_judgments`、`articles`、`standing_questions` 実測。
> **上位設計**: [00_overview.md](00_overview.md)（2 レーン独立昇格：`Lane A (日本 CTI 必読) OR Lane B (組織固有 PIR/SIR)`）。

---

## 1. 実測で判明した現行 24 PIR の 4 つの構造問題

1. **「トリアージ分類枠」時代の `medium` 受け皿 10 本が残存し、`Lane B` が 46.86% (5,474 件/30d) に肥大**
   - 現行 24 PIR は `target_importance=high` 14 本＋`medium` 10 本で構成される。
   - このうち `medium` 10 本（`pir_jp_company_breach` 1,168 件、`pir_new_poc_vuln` 849 件、`pir_geo_china` 747 件、`pir_ally_cyber_event` 675 件、`pir_geo_russia` 652 件、`pir_minor_supply_chain` 458 件等）は、**`triage_rubric` と 2 レーン分離の導入前に「medium を拾うための網」として作られた残骸**であり、現在は **Lane A (`A1〜A4`) と役割が丸被り**している。
   - 実際、`high` PIR 14 本だけに絞ると `B_high = 1,827 件 (15.64%)`、さらに LLM 確認済の `B_llm = 282 件 (2.41%, 7.5 件/日)` まで締まる。
2. **地政学・軍事・影響工作系 6 本で `high/critical = 0 件 / 2,089 件`**
   - `pir_geo_china` (747), `pir_geo_russia` (652), `pir_geo_dprk` (170), `pir_geo_iran` (196), `pir_geopolitical_cyber` (214), `pir_disinfo` (110) は 30 日間で `high/critical` 判定が **完全ゼロ**。
   - 理由: サイバー実害中心のトリアージ尺度と PIR が噛み合っておらず、「地政学・軍事の重要事案は PIR に入れても浮上しない」構造になっていた。これは **Lane A3（戦域別＋`QW/QC/QD` 独立昇格）** が本来担う領域。
3. **Spotlight が 24 本中 20 本で ON（GPU 7.16h/30d 消費）**
   - 30 日 3〜13 件しかない極低頻度 PIR（`pir_apt_leak` 3 件、`pir_emergency_alerts` 5 件、`pir_apt_attribution` 7 件、`pir_russia_apt` 11 件、`pir_integrated_cyber_ops` 13 件）や、`minor_*`・`general_agency_alert` 等の雑多な受け皿まで毎日 Spotlight 生成が走っている。
4. **`pir_critical_infra` (936 件/30d) が過広だが Standing Questions 8 本に紐付いている**
   - 単純削除は不可。**`sq=8` の参照を保ったまま、マッチ条件（重要インフラ実害・侵入・OT/ICS に限定し、一般報道・宣伝記事を除外）を絞り込む**必要がある。

---

## 2. 現行 24 PIR の全件棚卸しと再編推奨（24 本 → 11〜12 本のコア PIR へ収束）

| 区分 | PIR ID | 30d 件数 (`hi/cr`) | Spotlight | SQ 参照 | 推奨処置 | 理由・役割の帰属 |
|---|---|---:|:---:|:---:|---|---|
| **① 中核維持 (そのまま or 精度調整)** | `pir_china_apt` | 58 (22) | ON → **ON** | 3 | **維持** | 国家系 APT 継続追跡（Lane B の主軸） |
| | `pir_dprk_apt` | 85 (23) | ON → **ON** | 2 | **維持** | 同上（金融・IT 労働者・対日） |
| | `pir_russia_apt` | 11 (5) | ON → **差分 ON** | 0 | **維持** | 低頻度のため P1-15c 差分スキップで GPU 節約 |
| | `pir_critical_infra` | 936 (111) | ON → **ON** | 8 | **維持＋条件厳格化** | SQ 8 本が依存。OT/ICS・実害・侵入へ絞り 30d を ~200 件以下へ |
| | `pir_supply_chain_broad` | 477 (92) | ON → **ON** | 1 | **維持＋`sw` 統合検討** | 認証基盤/MSSP/広域 SW 連鎖を `pir_supply_chain_major` へ統合可 |
| | `pir_sw_supply_chain` | 92 (34) | ON → 統合 | 1 | **上へ統合 or 維持** | `pir_supply_chain_broad` と境界が曖昧。1 本化で重複削減 |
| | `pir_geopolitical_cyber` | 214 (0) | ON → **ON** | 0 | **維持（A3 と連携）** | 国家サイバー戦略・ドクトリン分析（A3 `QD` の受け皿・LLM 判定済） |
| | `pir_disinfo` | 110 (0) | ON → **週次/差分 ON** | 0 | **維持（低頻度枠）** | 認知戦・影響力工作（サイバー実害と独立の戦略軸） |
| | `pir_integrated_cyber_ops` | 13 (1) | ON → **OFF (必要時)** | 0 | **維持（Spotlight OFF）** | AI/宇宙/電磁波・軍事先端技術。件数が少なく毎日 Spotlight 不要 |
| **② 統合・縮小** | `pir_jp_targeted` | 47 (4) | ON → **ON** | 2 | **維持（国家系/APT 対日に特化）** | 一般国内被害は **Lane A1** へ完全委譲し、こちらは「国家系・高度標的型」に特化 |
| | `pir_apt_leak` + `pir_apt_attribution` | 3 + 7 (1 + 0) | ON → **OFF** | 0 | **1 本に統合 (`pir_apt_intel_disclosure`)** | どちらも年間数〜数十件の希少イベント。毎日 Spotlight は OFF（発生時のみブリーフ） |
| | `pir_state_ransomware` | 54 (2) | ON → **OFF** | 0 | **Lane A1/A4 へ吸収検討** | 医療・電力・自治体の停止は A1 (国内) / A4 (海外 S3) と `pir_critical_infra` で網羅済 |
| **③ Lane A へ完全移管（PIR から退役・無効化候補）** | `pir_jp_company_breach` | 1,168 (70) | ON → **廃止** | 1 | **Lane A1 へ移管 (SQ 1 件は A1/jp_targeted へ付替)** | 全記事の 10% を占める最大肥大源。`Lane A1` の中核責務そのもの |
| | `pir_new_poc_vuln` | 849 (199) | ON → **廃止** | 0 | **Lane A2 (`#vuln`/KEV/ITW) へ移管** | 悪用中・高 CVSS・KEV は Lane A2 が構造的に捕捉。単なる PoC ノイズを PIR から外す |
| | `pir_emergency_alerts` | 5 (1) | ON → **廃止** | 0 | **Lane A2 へ移管** | CISA ED / JPCERT 緊急は Lane A2 で 100% 独立昇格 |
| | `pir_general_agency_alert` | 73 (16) | ON → **廃止** | 0 | **廃止（Lane A2 の下位ノイズ）** | routine advisory は PIR 対象外 |
| | `pir_minor_security_vendor_breach` | 153 (39) | ON → **廃止** | 1 | **廃止（SQ 1 件は `supply_chain` へ付替）** | 旧 medium 枠の受け皿。重要事案は Lane A4 / `supply_chain_broad` が拾う |
| | `pir_minor_supply_chain` | 458 (100) | ON → **廃止** | 1 | **廃止（SQ 1 件は `supply_chain` へ付替）** | 同上（限定的 npm パッケージ等の大量ノイズ源） |
| | `pir_ally_cyber_event` | 675 (93) | ON → **廃止** | 2 | **廃止 or 「台湾・同盟国重要事案」へ大幅縮減** | 現状 675 件/30d の雑多バケツ。SQ 2 件の参照先確認後に縮減/移管 |
| | `pir_geo_china` / `_russia` / `_dprk` / `_iran` | 1,765 (0) | OFF | 0 | **Lane A3 + 10 戦域ビューへ完全移管** | 4 本合計 1,765 件・`hi/cr=0`・SQ=0・Spotlight=OFF。Lane A3 (`QW/QC/QD`)＋戦域タイムラインで初めて実用化される |

---

## 3. 再編による定量効果（試算）

- **PIR 本数**: `24 本 → 10〜12 本`（すべて真の戦略/組織関心テーマ、`target_importance=high` 統一）
- **Lane B マッチ率**: `46.86% (195 件/日)` → **`~8–12% (30–45 件/日)`**（`pir_critical_infra` 厳格化込み）
- **Spotlight 対象**: `20 本 → 7〜8 本`（＋`P1-15c` 差分スキップで `pir_spotlight` GPU を **`7.16h → ~2h/30d` (-70%)**）
- **見落としゼロの担保**: 退役させる 10〜12 本の守備範囲はすべて **Lane A1（国内被害）・A2（KEV/悪用中脆弱性）・A3（海外軍事×地政学 10 戦域）・A4（海外大規模 S3）** へ正式移管するため、**Phase 1 の `P1-14a`（Lane A/B 判定器＋Morning Triage View）稼働後に段階適用**する（順序厳守：`Lane A` 稼働前には絶対に PIR を無効化しない）。

---

## 4. 重要 4 セクター（防衛産業・政府・軍事・重要インフラ）の批判的評価と深掘り設計

「防衛産業・政府関係・軍事関係・重要インフラを重要セクターとして PIR で深掘りすべきか」という問いに対し、30 日実測（11,682 記事）および外部 Opus 監査を踏まえ、**鵜呑みにせずリスクと盲点を検証**した結果を示す。

### 4.1 結論：**4 本並列の単純 PIR 化には反対。専用 PIR 3 本＋「軍事」は Lane A3 へ集約**を推奨

| セクター | 30d 実測 (`hi/cr` / `push` / `Lane A内` / `A外 hi・med`) | 単純 PIR 化の罠 | Lane A に任せる範囲 | 専用 PIR で狙うべき真の盲点 |
|---|---|---|---|---|
| **防衛産業** (`defense` + `national_security` 8 + `space` 3) | 95 件 (`8` / `2` / `73 (77%)` / `A外 hi=4, med=12`) | **77% が Lane A と重複**。A 外 `hi` は 4 件のみで件数ベースでは過小 | 国内防衛実害・KEV・大規模 S3 | **下請け/委託先侵害・技術/知的財産窃取・宇宙/C4ISR・人材標的**（非停止の諜報事案は S3 にならないため影響度根拠で独立枠を設ける。30 日観測で純増がほぼ無ければ政府 PIR 傘下へ統合） |
| **政府関係** (`government`) | 434 件 (`75` / `102` / `217 (50%)` / `A外 hi=15, med=90`) | **434 件の半数超が一般自治体ランサム・政策広報・国内既捕捉**（`push 102 > hi/cr 75` は国内 `medium` の `japan_watch` 配信による） | 国内中央/自治体実害 (`A1`)・大規模 S3 (`A4`) | **中央省庁・外交・安全保障・同盟国政府への国家系諜報、委託先/共通製品経由の侵害**（海外小規模自治体ランサム・一般政策プレスは明示除外し `~40–60 件/30d` へ絞る） |
| **軍事関係** (`pir_geo_*` 4 本 + `integrated_cyber_ops`) | 旧 geo 1,765 件 (`hi/cr=0`), `integrated` 13 件 (`hi/cr=1`), `geo_cue` 棄却見逃し **8.67% (13/150)** | **PIR 化すると非サイバー軍事報道 1,700 件が再流入し `hi/cr=0` を再生産**。一方、単純廃止すると 8.67% の見逃しが残る | **動的な海外軍事・演習・配備・兵器移転・ハイブリッド工作は 100% Lane A3 (`QW/QC/QD`＋10 戦域)** へ委任し `geo_cue` 精度を是正 | 軍事そのものは PIR 化せず、**軍事サイバー/電磁波/宇宙/C4ISR 融合のみ「①防衛・宇宙・軍事サイバー PIR」へ統合** |
| **重要インフラ** (`pir_critical_infra` 現行 + 関連セクター) | 現行 PIR 936 件 (`hi/cr=111`, 適合率 **11.8%**, SQ 8 本依存)。`energy` 168 / `telecom` 66 / `financial` 467 / `healthcare` 493 (`hi/cr=22`) | セクター名一致で広げると **海外小規模病院ランサム (493 件) や一般金融詐欺 (467 件) で 1,000 件超のノイズ化** | 国内 CI 実害 (`A1`)・KEV/悪用中脆弱性 (`A2`) | **OT/ICS/SCADA・事前潜伏 (Volt Typhoon 型)・電力/水道/通信/海底ケーブル/交通の機能停止と相互依存波及**へ厳格化し `~150–220 件/30d` へ圧縮（医療・金融は広域停止/決済基盤のみ対象） |

### 4.2 3 セクター専用 PIR の成立条件と安全設計

1. **推奨 3 本**:
   - `pir_defense_space_supply_chain`（防衛産業・宇宙・軍事サイバー/EW・下請け技術窃取）
   - `pir_gov_national_security_espionage`（中央省庁・外交/安保・同盟国政府への諜報・委託先侵害）
   - `pir_critical_infra`（既存 ID 維持・SQ 8 本保全。OT/ICS・事前潜伏・基幹インフラ停止へ条件厳格化）
2. **必須の 3 項 AND 条件（単なる言及を除外）**:
   `「対象セクターが被害者または直接標的」 AND 「サイバー行為（侵入・諜報・破壊・潜伏・ICS 脆弱性）」 AND 「日本関連性 OR 転用可能な TTP/国家系アクター」`
3. **重複・KPI・見逃し防止**:
   - 判定は Lane A / Lane B 独立、通知は 1 件へ統合し両レーンのタグを併記。効果測定 KPI は **「Lane B 純増 `hi/cr` 件数」**。
   - 条件未達でも「国家系アクター・OT/ICS・主要防衛企業名」を含む記事は即時棄却せず保留し、`P1-07` (`recall_audit` / `pir_lifecycle`) と週次盲検で監視。Lane A3 の日次上限 10 件からの溢れ件数も記録する。
4. **検証ゲート**: Lane A 稼働前に `A 外 med`（防衛 12 件・政府 90 件）を標本確認し、防衛 PIR の純増が極めて小さい場合は政府 PIR 傘下の SIR へ統合する。

---

## 5. 実施手順（安全・可逆）

1. **Phase 1 前半（今）**: 本案の内容（特に統合・廃止する PIR と残す SQ 参照の付替先）をご確認いただく。**DB の `pir` はまだ変更しない**。
2. **Phase 1 `P1-14a/b` 配備後**: Lane A1〜A4 と Morning Triage View が稼働し、A1〜A4 で国内被害・KEV・海外軍事が確実に上がっていることを 48h 確認する。
3. **承認後に `POST /api/v1/pir` へ適用**: DB `app_config_versions` に版保存されるため、万一違和感があれば 1 API 呼出（`POST /api/v1/config-history/pir/revert`）で即座に旧 24 本へ戻せる。
