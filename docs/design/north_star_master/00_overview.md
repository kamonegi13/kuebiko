# kuebiko「あるべき姿」概要設計 v4（完全統合・Opus 検証確定版）

> **位置づけ**: 本書は、単独運用の日本の CTI 担当者のためのインテリジェンス・システム `kuebiko` の **本質的な「あるべき姿（North Star）」** を、不変の設計原則・安全契約・利用者行動導線・過去課題トレーサビリティとして定義する最上位概要設計書である（開始時 2026-12-31 基準棚卸し: 28 パッケージ・38 ジョブ・18 画面・6 情報源・3 アクセス階層・8 LaunchAgent・36 LLM ステップ・11 ML・111 PG テーブル・192 旗）。
> **作成日**: 2026-12-31（**進捗・現在本数・期日管理の唯一の現役 SSoT は [04_master_worklist_by_phase.md](04_master_worklist_by_phase.md) および `config/runtime_flags.yaml`**）

---

## 0. 利用者指針に対する客観的評価（Neon + Opus + ライブ実測）

| 利用者の指針 | 客観評価 | 実測根拠と設計へ組み込む安全ガードレール |
|---|---|---|
| **1. フィードバック前提にせず自律解決する** | **支持（既存 14 モニター＋5 週次自動監査を拡張）** | 既に `src/ops/monitors/` 14 モニターと 5 本の週次自動監査が稼働中。出力済み記事だけでは見逃しが見えないため、既存モニター群へ **① 脆弱性系外部捕捉率（KEV/JPCERT、収集段と判定段を分離）、② 国内侵害外部照合（公的公表・適時開示・JVN）、③ 棄却・低評価標本（一般層・`geo_cue` 層 各 `n>=150` 独立層別判定）の無作為 Opus 盲検** を統合。UI 1 クリックは完全任意（0 クリックで 100% 動作）。 |
| **2. SFT に固執せず他手法で十分なら採用する** | **ステップ別に同条件で実測判定** | 実証済非 SFT（`dialog` 4 本、`assign_evidence_judge` AUC 0.970、`org_identity_judge`）と実証済 N 枠 SFT 優位（`digest_deep_dive` 6–0 勝）を明確分離。未検証・小標本ステップは **両者同条件（`five_slot+KB`）・事前固定非劣性幅・VRAM 入替遅延込み** でステップ別 `$0` 比較し、優位立証枠のみ SFT 維持/更新する。 |
| **3. 全記事は読めない。PIR/SIR に加え、日本 CTI 必読・海外軍事連関を必要な時に読む** | **強く支持（2 レーン独立昇格＋量上限＋入口 S/N 管理）** | `articles.body_ja` は Web UI 表示専用（下流参照 0 件確認済）でバックログ全文翻訳が **43.8h/月**（見出し翻訳は **0.10h/月**）。また情報源管理では `importance='high'` 率だけで判定すると **`ransomware.live`・`Defense News`・`NK News`・`The Diplomat` 等のレーン A1/A3 中核ソースを誤って低価値判定してしまう**（実測確認済）ため、**全レーン A/B＋地図・`japan_watch`・`geo_rescue` 貢献を含む真の S/N 管理** と、**2 レーン独立昇格＋日次上限/折りたたみ＋残余オンデマンド** で解決する。 |

---

## 1. 機能・出力・UI の「必要性 × 可能性」引き算評価 & 利用者行動導線

「闇雲に全温存」も「価値ある資産の削りすぎ」も避けるため、重複が疑われた出力・中間層・18 画面を **必要性 × 可能性** で客観評価し、単独運用者の行動導線（User Journey）へ統合する。

### 1.1 重複候補の「必要性 × 可能性」評価表

| 対象（実測規模） | 必要性（単独 CTI 運用者視点） | 可能性・トレードオフ | 確定方針（あるべき姿） |
|---|---|---|---|
| **`pir-spotlight`**<br>（現在 24 PIR 中 **20 本有効**・毎日再生成・`7.16h/月`） | **中〜高（条件付き）**: PIR 単位の 7 日窓ストーリーは有用だが、**前回以降に新規該当・重要変化がない PIR まで毎日 20 本機械的に再生成する必要はない**。 | **改善可能性：高・低リスク**。`event_news` と同じく **差分トリガ（新規該当記事がある PIR のみ再生成）＋ 優先 PIR のみ毎日、その他は週次/オンデマンド** へ切替可能。 | **差分・優先再生成へスリム化**（価値維持のまま無駄な毎日再生成を削減） |
| **`weekly-recap`**（`0.34h/月`）vs **`weekly-status-synthesis`**（`0.43h/月`） | **両方とも高（役割非重複）**: `synthesis`＝**マクロ俯瞰**（横断パターン・台帳・アクター・戦域）、`recap`＝**ミクロ精読**（その週に読み逃せない重要個別事案の深掘り解説）。 | GPU 合計 **僅か `0.77h/月`（全体の 0.3%）**。片方を廃止してもコスト削減は誤差で、マクロかミクロの視点を失う。 | **生成は両方維持し、UI 上で「週次 15 分レポート（マクロ総括 ⇄ ミクロ深掘り）」へ閲覧体験を統一** |
| **`event_news` 単独低重要記事** vs **`article_summary`** | **低**: 単独記事かつレーン A/B 非該当に重い `event_news` 散文は不要（L1 要約で十分）。複数報道束ね・相違点抽出のみ必須。 | **高**（GPU・書換浪費の最大削減源の 1 つ）。 | **レーン A/B または複数報道事象のみ `event_news` 生成、単独低重要は L1 要約表示へ一本化** |
| **`summary_embeddings`** (251MB) vs **`article_embeddings`** (211MB) | **両方とも高（多言語の核）**: `article_embeddings` は入口重複排除・検索、`summary_embeddings` は **多言語記事を日本語空間へ揃えて群化・台帳割当・`cos_delta` ML 特徴量に使う技術的要**。 | 1 本へ統合すると多言語群化・`pair_judge_v3`・`detect`・`assignment` の精度が壊れるリスク大、節約はディスク 200MB のみ。 | **統合（廃止）は不採用**。180 日 retention purge 厳守で長期成長を制御 |
| **Web UI 全 18 画面**（`nav.ts`: `tabGroup` 集約後サイドバー 13 項目） | 専門ビュー（脅威マップ・重要インフラ・脆弱性・アクター・事象・脅威状況）は深掘り面および公開面 `/app` (`mirror`) として役割が明確。問題は画面数より **「毎朝 5 分で完結する単一の起点不足」**。 | 既存画面の大幅廃止は公開面・ブックマーク・モバイル導線を壊す。一方、ダッシュボードを「朝夕 5 分トリアージ起点」へ再設計するのは低リスク・高効果。 | **18 ルート互換を維持しつつ、下記 §1.2 の 4 行動導線へ体験を集約** |

### 1.2 単独 CTI 担当者の行動導線（User Journey — 画面の役割再定義）

| 利用シーン | 時間目安 | 唯一の起点 | そこで完結すること → 深掘り先 |
|---|---:|---|---|
| **① 昼の即時対応** | **1 分** | Discord `#alert` / `#japan-watch` | A1 実害（`confirmed` は `#alert`/`#japan-watch`、`claimed_only` は `#japan-watch` のみ未確認明記）・A2 緊急 KEV・A3/A4 即時例外を把握 → 1 タップで記事詳細（先行翻訳済） |
| **② 朝夕の定時把握** | **5 分** | **ダッシュボード (`/app`: Morning Triage View)** ＋ 朝夕 `#brief`/`#watch` | **1 画面で「レーン A1〜A4 必読（理由タグ＋日次上限・折りたたみ）」「レーン B PIR 変化」「海外軍事×CTI 注目」を上から消化** → 気になった案件だけ専門盤（重要インフラ・脆弱性・事象ニュース・脅威マップ）へ 1 クリック |
| **③ 週次の中期俯瞰** | **15 分** | **週次レポート導線**（`脅威状況` 週次総括 ⇄ `週次深掘り`） | マクロ動向（横断パターン・台帳変化・アクター活動・戦域並列相関）とミクロ精読（必読重要事案）を連続閲覧 |
| **④ 随時調査・共有** | 随時 | **分析チャット (`/app/assistant`)** ＋ **ニュース検索 (`/app/news`)** | 自然言語で検索・アクター近傍グラフ・戦域タイムライン照会。未翻訳記事はクリック時オンデマンド翻訳、必要記事は単記事 STIX 2.1（TLP/有効期限付）出力 |

---

## 2. インテリジェンス・サイクル起点と入口管理（PIR & Collection）

### 2.1 Direction：PIR/SIR（現在 24 本）の自律ライフサイクル管理
インテリジェンス・サイクルの起点（PIR/SIR）の品質劣化を防ぐため、既存 `src/ops/monitors/` へ **月次 PIR 健全性監査（LLM 不使用・決定論集計）** を追加する：
- **過広（ノイズ）PIR 検知**: 直近 30 日で全記事の `>15%` に一致し、`high/critical` 率が極端に低い PIR を警告。
- **重複 PIR 検知**: 2 つの PIR の 30 日一致記事集合の Jaccard 係数が `>0.7` の組を統合候補として提示。
- **陳腐化 PIR 検知**: 60 日間 `high/critical` ヒット 0 件の PIR を見直し候補として提示。
- **新規テーマ提案（任意確認）**: レーン A で急増中の未カバーアクター/戦域/技術テーマを月次レビューへ提示（自動追加はせず運用者承認のみ）。

### 2.2 Collection：情報源 6 系統の S/N 管理と国内一次ソース網羅
- **真の低 S/N フィードの自動棚卸し**: 実測突合により、`importance IN ('critical','high') == 0` だけで絞り込むと **`ransomware.live`（1,532 件）・`Defense News`・`NK News`・`The Diplomat`・`FDD`・`Foreign Policy`・`@FalconFeedsio` 等、レーン A1/A3（国内被害地図・海外軍事/地政学）の中核ソースが大量に誤判定される** ことが判明した。よって既存 `subscription_analytics.py` を拡張する月次棚卸しでは、**「月 20 本以上投稿 かつ レーン A1〜A4 到達 0 件 かつ レーン B (PIR) 到達 0 件 かつ 地図/`japan_watch`/`alert`/`brief` 貢献 0 件」** の真のゼロ貢献ノイズフィードのみを候補提示し、利用者承認で間引く。
- **国内一次ソース網羅管理**: JPCERT/CC・IPA・NISC・JVN・主要国内 CSIRT/ベンダー公表・公的適時開示の収集カバレッジ表を維持し、O1 の国内見逃し監査で「収集段の欠落」が判明した場合は該当ソースを追加する運用手順を標準化。

### 2.3 全 6 情報源・全 38 ジョブ・全 18 画面の完全網羅（付録 A・B 連携）
- **全 6 情報源**: S1 直接 RSS (100+) / S2 Sitemap・HTML Watchers（ENISA・IPA・ISW 等）＋`ua-health-check`＋`body-refetch-backlog` / S3 Grok（Tier2 限定、派生物含め Tier0 非出力） / S4 `ransomware.live`（`claimed_only` 最大供給源、`#alert` 不可・公開面 fail-closed） / S5 CISA KEV 毎時＋`kev-rederive`＋NVD CVSS（新規 KEV は関連記事なしでも単独事象化） / S6 MITRE ATT&CK 週次同期＋`local_kb`（NTA/GeoNames/NVD CPE/Wikidata）。
- **全 38 稼働ジョブ**: 直列オーケストレータ 2（`hourly-collect` / **`hourly-upkeep` — 先頭の `body-translate-backlog` を末尾/オフピーク帯へ分離**）＋ 収集・毎時派生 16 ＋ 定時生成 6（`morning-brief`, `evening-brief`, `auto-trigger-synthesis`, `weekly-recap`, `weekly-status-synthesis`, `pir-spotlight`［差分再生成化］）＋ 自律監視・衛生・辞書同期 14（`ua-health-check` 含む）＝ **全 38 本完全一致**。
- **全 18 画面**（`nav.ts` 1+7+4+3+3=18）・**全 28 `src/` パッケージ**（付録 A）・**全 8 LaunchAgent**（付録 B）・**Discord 5ch**（DB `channels` 残存 `'vuln'` は Phase 0 で棚卸し整理）。

---

## 3. 2 レーン独立昇格 × 海外軍事動向・CTI 連関

### 3.1 「レーン A（日本 CTI 必読 4 柱・PIR 独立）OR レーン B（PIR/SIR）」
- **Phase 0-⓪** で A1〜A4/B の判定基準・所有ステップ・戦域語彙を文書固定し、過去 30 日へオフライン付与して日次件数・先行翻訳比率を実測する。
- **レーン A（PIR/SIR 完全独立）**:
  - **A1 国内実害・重要インフラ・波及**: 国内組織への実害・委託先/SaaS 波及（`local_kb` 法人番号＋`victim_record`＋`ransomware.live`）。`confirmed` → `#alert`/`#japan-watch`、**`claimed_only` → `#japan-watch` のみ（「攻撃者主張・未確認」明記、`#alert` 禁止）**。
  - **A2 悪用中・緊急脆弱性**: CISA KEV 新規（単独事象化可）・`kev-rederive`・JPCERT/CC・悪用確認済重大 CVE → `#alert` / `#brief`。
  - **A3 海外軍事・安全保障動向 ＆ サイバー地政学連関（`QW`/`QC`/`QD`）**: `triage_geo_rescue`＋`geo_rescue_judge` を正規入口として維持・`qc`/`qd` 弱点是正。日本への直接影響ある重大軍事事態は即時 Push 例外。
  - **A4 横展開リスクのある海外大規模事案・新規 TTP**: S3 相当・進行中の広域サプライチェーン侵害は即時 Push 例外。
- **レーン B（組織固有 PIR/SIR、現在 24 本有効）**: ブリーフ PIR 焦点・差分 Spotlight・ダッシュボード PIR 欄へ優先浮上。
- **量の制御**: レーン別日次表示上限を置き、超過分は捨てず下位折りたたみ＋総件数明示（ISW 日次報等による溢れを防止）。

### 3.2 海外軍事動向 × CTI 連関（Cyber–Military Nexus）の 4 要件
1. **`QW`/`QC`/`QD` 入口維持＆`qc`/`qd` 是正**（廃止対象から除外済）。
2. **L1 主題国・戦域属性（E3 47% 混入解消・新ステップ 0/新表 0）**: 既存 L1 出力・既存表列へ主題国・戦域（台湾海峡・東シナ海・南シナ海・朝鮮半島・黒海・紅海・湾岸・バルト海等）を実装し Phase 1-④ で過去分も付与。
3. **因果断定なしの並列相関＋平常時基準率併記＋事象時刻錨**: LLM による因果捏造を厳禁（`chronology.py` 鉄則）。**事象発生/初報時刻（`EVENT_TS_EXPR`）** を唯一の錨に同一戦域・注視国・±14 日窓で並列提示し、各戦域の平常時ベースライン件数（90 日週平均等）を必ず併記。
4. **独立層化見逃し監査**: 一般層 `n>=150` と `geo_cue`/`cyber_geo_cue` 層 `n>=150` を各独立に抽出・合否判定。

---

## 4. 最上位目標：5 成果物主指標（Quality KPI）& 構造衛生 KPI

**Phase 0-⓪ で定義・判定規則（点推定 vs 95% 上限・許容件数）を固定し、Phase 0-① で過去 30 日一括遡及（作業開始時に `run_logs` 30 日スナップショットを保全）により現行稼働機能のベースラインを確定してから一切の挙動変更に着手する。なお未実装機能の指標（O5 ①オンデマンド翻訳 P95・O5 ③戦域再現・O4 ②戦域変化反映率）は Phase 0 では `N/A`（合否規則のみ先行固定）とし、基準値は Phase 1 導入時の Canary で確定する。**

| # | 最終成果物 | 主指標（Quality KPI） | 測定法・標本数・基準 |
|---|---|---|---|
| **O1** | **速報アラート**（`#alert`/`#japan-watch`） | ① 脆弱性外部捕捉 `>=95%` / ② 国内侵害捕捉 `>=90%` / ③ 棄却見逃し `<=2%`（一般・`geo_cue` 各層独立） / ④ 誤報 `<=3%`（日本緊急 `0%`） / ⑤ 重複 `<=2%` / ⑥ 遅延 P95: 取得〜投稿 `<=15分`（公開〜取得を別途計測） | ① KEV/JPCERT 収集段・判定段分離 / ② 公的公表・適時開示・JVN 月次突合 / ③ 一般 `n>=150`・`geo_cue` `n>=150` 独立抽出（重み付け全体率） / ④ 直近 `n>=100` 遡及＋週次 15–20 急性監視 / ⑤⑥ 実ログ集計 |
| **O2** | **定時ブリーフ & Morning Triage UI** | ① レーン A+B カバー率 `>=95%` / ② 重大事実誤り `0 件` | ① Phase 0-⓪ 固定定義＋外部照合の独立標本 / ② 週次自動 Opus 盲検（累積 `n>=60`） |
| **O3** | **事象タイムライン**（`event_news`） | ① 誤統合 `<=5%` / 過剰分裂 `<=10%` / ② 根拠整合違反 `<=2%` / ③ 生成効率（盲検非劣性条件付） | ① 誤統合＝複数記事クラスタ `n=60`、過剰分裂＝別クラスタ/単独記事の埋込近傍ペア `n=60` / ② 決定論関門＋盲検 / ③ `REWRITE_MODE` 盲検後削減 |
| **O4** | **台帳・週次俯瞰・軍事×CTI 並列** | ① 根拠外断定・無根拠因果・創作固有名詞 `0%` / ② PIR・戦域変化反映率 `>=95%` | ① `pattern_gates`/`overall_gates`＋週次盲検 / ② 有効 PIR・固定戦域語彙に対する反映率 |
| **O5** | **随時調査・閲覧・STIX** | ① オンデマンド翻訳 P95 `<=25s` / ② 対話 P95 `<=20s`・JSON 破損 `0%` / ③ 別名・履歴・戦域再現 `>=95%` / ④ IOC 誤抽出 `<=3%`・TLP/有効期限 `100%` | ①② API P95 ログ / ③ 固定テスト `n>=30` / ④ 抽出標本 `n>=50`＋STIX 自動検査 |

### 副指標（構造衛生 KPI：開始時基準 → 目標）
- **常設実行時フラグ**: 開始時 `192 本` → **`<= 58 本`** / **PG 表**: 開始時 `111 表` → 現実目標 **`<= 80 表`**（`geo_cities`/`geo_admin1` はガゼティア恒久維持、旧シャドウ表追加整理時 `72〜75 表`） / **ML モデル**: 開始時 `11 本` → **`5〜7 本`**（S 疎結合）
- **月間 GPU**: 開始時 `248.4 h/30d` → **`179〜197 h/30d`（-21〜-28%）**（低 S/N フィード間引き＋差分 Spotlight でさらなる余地あり）＋ `hourly-upkeep` 順序変更によるピーク帯競合解消
- *(※現在値と進捗の SSoT は `config/runtime_flags.yaml`・実 DB および [04_master_worklist_by_phase.md](04_master_worklist_by_phase.md)。本書では開始時基準値と目標値のみ保持する。)*

---

## 5. 譲れない 9 つの安全・運用契約（Phase 1 完了条件）

1. **L1 出典付き主張＋1 事実 1 所有者**: 攻撃者声明（`ransomware.live` 等）・被害組織公表・報道の矛盾は併存保持。被害/確認度/件数＝`victim_record`、技術/拡散＝`severity_axes`、静的属性＝`local_kb`、主題国/戦域＝既存 L1 出力・既存表列。
2. **多言語表記統一 & 事象時刻錨（`EVENT_TS_EXPR`）**: 多言語（日・英・中・露・欧）は `summary_embeddings`（日本語正規化空間）で群化しつつ、`local_kb`（Wikidata 多言語ラベル＋国税庁＋アクター辞書 421 体）で漢字/キリル/ラテン表記を単一 ID へ解決。時系列集計・並列相関は DB 書込時刻でなく **`EVENT_TS_EXPR`（事象発生/初報時刻）** を唯一の錨とする（※例外：新規 KEV の錨は **KEV 登録日**、また遅延計測・retention 保持期限は処理/記録時刻を用いる）。
3. **公開面 fail-closed ＆ 全自由文・Grok 派生物・即時パージ**: Phase 1-② で先に全件 fail-closed（`claimed_only`/未判定＝非掲載）を構造化項目・見出し・要約・`event_news` 本文・地図ラベル・検索索引すべてへ有効化し、Grok 単独根拠の派生物も Tier0 非出力を強制。Phase 1-④ `victim_record` 合格後に `confirmed` のみ解除。緊急パージは静的ファイル・検索索引・CDN キャッシュを包含。
4. **速報独立安全網 & `claimed_only` 分離**: `claimed_only` は `#japan-watch` のみ（`#alert` 不可）。旧 `SUBJECT_HARM_GATE` は実被害 2/2 誤降格により 2027-01-01 に不採用撤去済とし、L1 `article_victims` 駆動の `ALERT_DEMOTION_V2`（shadow → `2027-01-08` 昇格判定）へ一本化する。
5. **L2 同一性 3 分離＋失効キャッシュ＋訂正伝播**: 組織名寄せ否定キャッシュは `(norm_a, norm_b, kb_snapshot_id, judge_ver)` で KB 更新時自動失効。事象同一性は `pair_judge_v3`（`s26r` 不一致解消後）で永続化・共有（CVE は候補のみ・用途別閾値維持）。L1 訂正・事象分割時は影響 `event_item_versions`/`situation_evidence` を `stale` 化（配信済通知は追記訂正のみ）。
6. **再評価トリガ & `event_news` 更新契約**: PIR 変更・深刻度上昇時は過去 7 日再評価、新規 KEV は窓に依らず単独事象化＋過去記事再導出。`event_news` 更新は「新事実追加・撤回・訂正・確認度低下・事象分割」の 5 条件、`REWRITE_MODE` 削減は盲検後のみ。
7. **敵対的入力耐性**: `five_slot` 境界分離・スキーマ強制・本文外固有名詞/URL 関門・read-only ツール固定を維持し、プロンプト注入回帰テストを定期実行。
8. **障害時自律縮退（Graceful Degradation）**:
   - **Ollama 過負荷/遅延**: バックログ（翻訳・`spotlight`・`event_news` 補完）を自動一時停止し、**速報経路全体（`triage`・`triage_geo_rescue`・`summary`・`victim_record`）** を優先確保する。万一関門が判定不能となった場合は **`#alert` には出さず「未確認」と明記して `#japan-watch` へ送り、復旧後に再判定** する。
   - **Claude Bridge 停止/上限**: `dialog` は既存 `FallbackLLMClient` でローカル `gemma4:26b` へ自動縮退。週次 Opus 盲検監査は延期キューへ積み、本体パイプラインは一切停止しない。
   - **Mac 長時間スリープ**: 既存 `job-recovery-watchdog`＋`PIPELINE_TIMEOUT_SLEEP_AWARE` で安全復旧。
   - **公開サイトビルド/配信失敗**: 前回の正常公開版を維持（fail-safe）し `#ops` 通知。
9. **長期データ保持ライフサイクル & 対称切戻し契約**:
   - **永久保持（蒸留資産）**: `event_items`/`versions`, `situations`/`revisions`, `actor_observed_profile`, `kb_entities`, 評価正解資産, `article_kb_provenance`。
   - **期限保持（`data_registry.yaml` 自動 purge＋年次容量監視＋定期 `pg_dump` 復元試験）**: `run_logs` 30d, `dedup_seen_urls` 90d, `summary_embeddings`/`shadow_events`/`semantic_gate_decisions`/`triage_rejections` 180d, `llm_usage` 365d（`articles.body` 無期限保持は容量監視閾値付きで維持）。
   - **全変更の切戻し**: Phase 1（翻訳・`event_news`）および Phase 3（P3A SFT / P3B 非 SFT 双方）に同一の 48–72h Canary ＋ 1 コマンド切戻し契約を適用。

---

## 6. 全 36 ステップ・248.4h GPU・ML・フラグ・DB 整合サマリー

| 区分 | 本数 | 30日 GPU | 該当ステップと処置 |
|---|---:|---:|---|
| **A. 即時廃止 / 整理** | **2** | `0.4h` | `dedup_cluster_judge` (0.39h), `embed` (caller 0) → 即退役 |
| **B. 需要駆動・オンデマンド転換** | **2** | `99.5h` | `article_translate` (43.86h: 全文バックログ 43.76h + 見出し 0.10h → **-33〜39h**), `event_news` (55.61h → 盲検後 **-20〜25h**) |
| **C. 非 SFT（実証 6 / 暫定 7）** | **13** | `36.0h` | 実証 6 (`assistant_chat`, `pir_compile`, `precise_search`, `selector_proposal` [現在 `claudecode:haiku` のため Ollama 0h], `assign_evidence_judge`, `org_identity_judge`) / 開始時暫定 7 (`pair_judge` 18.30h, `geo_rescue_judge`, `thin_body_judge`, `claim_support_judge`, `actor_sync` + *2027-01-01 撤去済 2 本: `pir_focus_claim_judge`, `subject_harm_judge`*) ＋全プローブ 17.73h → 永続化・整理 (**-10〜15h**) |
| **D. N 枠 SFT（実証 1 / 暫定 5）** | **6** | `8.7h` | 実証 1 (`digest_deep_dive` 0.21h, 6–0) / 暫定 5 (`digest_deep_dive_select`, `pir_spotlight` [7.16h・20 本有効→差分再生成化], `synthesis_narrative`, `discrepancy_check`, `pir_daily_focus`) → Phase 2 本標本比較 |
| **E. S 枠＋軍事地政学（Phase 2 対決）** | **10** | `89.5h` | `article_summary` (39.13h), `triage` (22.30h), `triage_geo_rescue` (11.27h・レーン A3 維持), `judgment_classify` (9.52h), `severity_axes` (3.96h), `ioc_llm_verify` (1.88h), `event_kind` (0.79h), `pir_llm_judge` (0.63h), `detect_claim_write` (0.01h), `victim_record` (0h → **+10〜12h 増**) |
| **F. 推論・台帳分析（Phase 2 対決）** | **3** | `14.2h` | `synthesis_analysis` (10.05h), `ledger_ach_aux` (3.65h), `synthesis_detect` (0.46h) |
| **合計** | **36** | **248.4h** | 記載小計 `248.21h`＋丸め等 `0.18h` ＝ 実測 **`248.39h`** → 純減 `51〜69h` ＝ **目標 `179〜197 h/30d`（-21〜-28%）**（低 S/N フィード間引き・差分 Spotlight で追加削減余地） |

- **ML（`11 → 5〜7 本`）**: 旧版 4 本（`geo_rescue_model.json`［gemma4 版完全移行確認後］, `pair_judge_v2.json`［`v3` 診断後］, `pair_model.json`, `assign_model_probe.json`）退役 → 7 本 → Phase 2 疎結合化（75h 内訳＋S 特徴量抜き）で `5〜7 本`。
- **フラグ（`192 → <= 58 本`）**: `final` 二値トグル 81 本から ~76 本焼却（安全スイッチ ~5 本残）＋ パラメータ 63→38〜43 本 ＋ 非 `final` 48 本（11+4+7+19+7）消化後 `<=10` 本 ＝ **`<= 58 本`**。
- **PG テーブル（`111 → 69〜72 表`）**: 登録 81＋未登録 backup 30 ＝ 111 → 孤立 30 削除 − 旧シャドウ/空 10〜12 − `geo_*` 3 ＋ 新設 3〜4 ＝ **`69〜72 表`**。

---

## 7. 段階移行ロードマップ（Phase 0〜4）

1. **Phase 0（定義固定・遡及基準値・無リスク衛生、`$0`）**: ⓪ レーン A1〜A4/B・戦域語彙・KPI 合否規則を固定し過去 30 日オフライン付与（冒頭で `run_logs` 30 日スナップショットを保全）→ ① 過去 30 日一括遡及（一般/地政学棄却 各 `n>=150`［低 S/N 32 フィード層含む］等）で現行稼働分の O1〜O5 ベースライン確定（未実装項目は `N/A`・導入時 Canary 確定）→ ②〜⑤ `job_schedules` batch-toggle 化・DB `channels` `'vuln'` 整理・復元試験済 `pg_dump` 後 backup 30 表削除・保護リスト化後 Ollama/`data/` 回収・期限超過旗/陳腐化 `open_decisions`/旧 mirror LaunchAgent 整理・低 S/N フィード初回棚卸しレポート。
2. **Phase 1（安全契約・L0/L1/L2・レーン A/B 実装、`$0`）**: ① `pair_judge_v3` 診断→失効キャッシュ→`v2`・`assign_model_probe`・`dedup_cluster_judge`・`embed` 退役（ベースライン確定後）→ ② 9 安全契約（全自由文/Grok fail-closed 先行有効化＋即時パージ・`claimed_only` `#alert` 禁止・訂正伝播・3 系統見逃し＆PIR/ソース S/N モニター統合・縮退契約・注入回帰テスト）→ ③ `v2_compiler`＋Compact Slot 4＋`s27_structural_gates` 4 旗＋`geo_rescue` `qc`/`qd` 是正（`geo_rescue_model.json` 非使用確認後退役）→ ④ `victim_record`×`local_kb` 監査（合格後公開面 `confirmed` 解除）＋戦域属性実装＆過去分付与＋レーン判定器＆Morning Triage View 実装 → ⑤（④後・切戻し付）翻訳オンデマンド化＋`hourly-upkeep` 順序変更＋`pir-spotlight` 差分再生成化 → ⑥（④＋盲検後・切戻し付）`event_news` 5 条件差分更新化 → ⑦（④後）チャット 2 ツール（アクター近傍＋戦域並列照会）＆主要 `final` 死分岐 ~35 本焼却。
3. **Phase 2（ML 疎結合化 & ステップ別 SFT 公平対決、`$0`）**: ① 75h 内訳実測＋ML 特徴量抜きアブレーション → ② 同条件・事前固定非劣性幅・VRAM 切替遅延込みでステップ別 `gemma4:26b` vs 現行 SFT 対決。
4. **Phase 3（ステップ別モデル更新・P3A/P3B 双方 48–72h Canary）**: 優位立証枠のみ SFT（N 枠 `n22`＋アクター履歴＋DPO、S 枠は立証時のみ `s28`）、同等以上枠は非 SFT `gemma4:26b` へ切替。
5. **Phase 4（骨格収束 — 現役タスク管理は [04_master_worklist_by_phase.md](04_master_worklist_by_phase.md) が SSoT）**: `article_victims` C1〜C12 段階接続（旧 `SUBJECT_HARM_GATE` は 2027-01-01 に先行撤去済、後継は `ALERT_DEMOTION_V2`）・L2 単一エンジン統合（既存 `org_identity_pairs`/`pair_probes_v2`＋既存 `pair_judge_v3.json`・`pair_model.json` 退役含む）・残余 `final` 死分岐＋不要パラメータ焼却（`<=58` 旗）・`geo_*` 同等性確認後 `local_kb` 吸収・CSP 強制化・週次レポート 15 分導線＆軍事×CTI 並列ビュー完遂。

---

## 付録 A：全 28 `src/` パッケージ 1 対 1 カバレッジ一覧

| パッケージ (ファイル数) | 主責務 | 本設計での位置づけ |
|---|---|---|
| `sources` (4) / `watchers` (8) / `grok` (8) | RSS・Sitemap/HTML・Grok 収集 | S1〜S3 中核維持＋低 S/N フィード棚卸し＋Grok 派生物 Tier0 遮断 |
| `pipeline` (41) | 取込・triage・`geo_rescue`・翻訳・dedup | L1 実行基盤（`dedup_cluster_judge` 退役、`geo_rescue` 維持強化） |
| `kb` (18) / `vocab` (2) | ローカル世界知識（NTA/NVD/GeoNames/Wikidata）・語彙 | L0 単一多言語世界知識基盤（`geo_*` 段階吸収・組織名寄せキャッシュ） |
| `cti` (108) | IOC・アクター・MITRE・Diamond・`victim_record`・`importance_v2`・`ci_posture`・`vuln_notability`・STIX・routing・翻訳 | L1 中核（`victim_record`×`local_kb` 統合、`s27_structural_gates` 4 旗評価、レーン A/B 判定・STIX/IOC 品質計測） |
| `pir` (11) | PIR/SIR 定義・compile・評価・LLM 判定 | レーン B 中核（月次 S/N・重複・陳腐化ライフサイクル管理＋再評価トリガ） |
| `prompts` (15) | プロンプト合成・`v2_compiler`・`release_manifest` | L0 単一プロンプト基盤（48-spec `{{}}` 0 漏れ＋Compact Slot 4） |
| `semantic_gates` (7) / `content_gates` (9) | 意味関門・内容関門 | L1/L3 安全網（旧 `SUBJECT_HARM_GATE` は 2027-01-01 撤去済、期限到来旗を判定整理） |
| `eventnews` (67) | 事象群化・統合・`one_path`・`discrepancy_check`・分割/取消 | L2/O3 中核（`pair_judge_v3` 永続化→L2 統合、5 条件差分更新、訂正伝播） |
| `assessment` (53) | 情勢台帳・ACH・常設 `standing`・割当・新規開設 | L2③/O4 中核（訂正伝播 `stale` 連動、常設対称反証維持） |
| `synthesis` (35) | 状況総括・横断パターン・`pattern_gates`・`chronology` | O4 マクロ中核（`VerifiedGraphEdge` 二値区別＋軍事×CTI 並列相関、因果断定禁止） |
| `spotlight` (12) / `digest` (20) | PIR Spotlight・朝夕ブリーフ・週次深掘り | O2/O4 中核（`pir-spotlight` 差分再生成化、`weekly-recap` ミクロ精読維持） |
| `forecast` (5) | 日次バースト観測（旧週次予測は 12-18 廃止済） | 観測専用維持（`test_burst_boundary.py` 厳守） |
| `graph` (8) | 事象関係・`event_edge_records`・`same_actor`/`incident`/`lineage` | L3/L4 基盤（`same_actor` 履歴検索＋チャット近傍探索、`lineage` 恒久除外） |
| `assistant` (3) / `search` (6) | 分析チャット・ハイブリッド検索 | O5 中核（`actor_graph_neighborhood`＋戦域並列照会追加、Bridge 停止時ローカル縮退） |
| `export` (2) | 公開面許可リスト投影 (M6) | Tier0 安全契約中核（全自由文 fail-closed＋Grok 遮断＋即時パージ） |
| `ops` (29) / `eval` (7) / `replay` (2) | 14 モニター・`findings`・評価・再生 | 自律品質ループ中核（3 系統見逃し＋PIR/ソース S/N＋容量監視を既存モニター群へ統合） |
| `storage` (52) / `scheduler` (8) / `tools` (87) / `ui` (147) | PG/SQLite・APScheduler・LLM/ML 共通・FastAPI+SPA | 共通インフラ（`job_schedules` batch-toggle・孤立 30 表削除・`hourly-upkeep` 順序変更・75h 鎖解体・Morning Triage View） |

---

## 付録 B：全 8 LaunchAgent 対応一覧（ライブ `launchctl` 実測一致）

| LaunchAgent（スクリプト / ラベル） | 役割 | 本設計での位置づけ |
|---|---|---|
| `install_ollama_env_launchagent.sh` (`io.kuebiko.ollama-env`) | ホスト Ollama 設定（`OLLAMA_NUM_PARALLEL=1`） | 維持（Phase 2 で VRAM 常駐構成と整合確認） |
| `install_claude_bridge_launchagent.sh` (`com.cti.claude-code-bridge`) | ホスト Claude Code Bridge (`:8010`) | 維持（停止時はローカル縮退＋週次監査延期キュー化） |
| `install_orbstack_watchdog_launchagent.sh` (`io.kuebiko.orbstack-watchdog`) | OrbStack / コンテナ死活監視 | 維持 |
| `install_public_site_launchagent.sh` (`com.cti.kuebiko-public-site`) | Tier0 `/news` 公開サイト（`deploy_site.sh public` 毎時） | 維持＋緊急パージ経路（静的/索引/CDN）整備 |
| `install_mirror_launchagent.sh` (`com.cti.kuebiko-mirror`) | **Tier0 `/app` アドバンスド公開面（`deploy_site.sh mirror` 3 時間ごと・現役稼働中）** | **維持（絶対停止しない。削除するのは旧 `deploy_mirror_redirect.sh` と死滅 `.env` キーのみ）** |
| `scripts/restore_rehearsal.sh --scheduled` (`io.kuebiko.restore-rehearsal`) | **月次 PG 復元訓練（M5/HO-06・現役稼働中）** | **維持・再利用（`P0-08` の事前復元試験および `storage_growth` モニター連携に活用）** |
| `install_weekly_adjudicate_launchagent.sh` (`com.cti.kuebiko-weekly-adjudicate`) | 週次 Opus 裁定自動実行 | 維持＋3 系統見逃し監視の週次棄却盲検と連携 |
| `install_offsite_backup_launchagent.sh` | 外部バックアップ（現状対象外） | 無効維持 |

---

## 付録 C：過去全課題 100% トレーサビリティ表（6 構造断層・E1〜E5・`open_decisions.md` 全 22 件）

*(※6 構造断層との対応：断層 1 [L1 記事記録]＝下記 E1/E2・#5・#13、断層 2 [L2 同一性]＝E4・#3・#11・#16、断層 3 [GraphRAG]＝GraphRAG 行、断層 4 [下流ゲート/S・N 残件]＝`s27_structural_gates`・#12・E5、断層 5 [運用負債]＝Phase 0/1/4・#2・#4・#6〜#20、断層 6 [共通プロンプト/SFT 基盤]＝#21・#22。)*

| 過去の未解決課題（出典） | 本設計での解決先 / 確定処置 | 完了 Phase |
|---|---|---|
| **E1/E2** 委託先混入・件数取り違え / **#5,#13** `structure_redesign_1212`・`per_org_record` v5 | `victim_record` v5.1 × `local_kb` 監査 → 本番毎時稼働・公開面 fail-closed 接続済＋C1〜C12 段階接続（旧 `SUBJECT_HARM_GATE` は 2027-01-01 先行撤去、後継は `ALERT_DEMOTION_V2`） | Phase 1-④ → Phase 4 |
| **E3** 地政学の言及国 47% 混入 | L1 既存出力・既存表列へ主題国・戦域属性を実装＋過去分付与 | Phase 1-④ |
| **E4** 同一性 4 系統分散 / **#11** `dedup I-4` / **#3** `event_identity_reading_v3` / **#16** `field_embed_candidates` | `pair_judge_v3` 診断→失効キー付キャッシュ永続化（Phase 1）＋ O3 誤統合/分裂 `n=60` 監査で `reading_v3`/`field_embed` 採否確定 → L2 単一統合＋`I-4` 合流（Phase 4） | Phase 0-① → Phase 1-① → Phase 4 |
| **E5** 生成の主体取り違え・創作固有名詞 | L1 所有者一本化＋`v2_compiler`＋`pattern_gates` 維持＋`n22` DPO（Phase 2/3） | Phase 1-③ → Phase 3 |
| **GraphRAG** `same_actor` 統合 & チャット | 過剰抽象を廃し「正規化アクター ID 履歴検索」＋`VerifiedGraphEdge` 二値関門＋チャット `actor_graph_neighborhood`（`lineage` 恒久除外） | Phase 1-⑦ → Phase 3 |
| **`s27_structural_gates` 4 旗** & **#12** `vuln_notability` P1 | 4 旗 `$0` 層化評価＋P1 18 日集計で採用/10 項目削除を一括確定 | Phase 1-③ |
| **#1** `ledger_semantic_grounding` | 現行構造関門・Phase 3 モデル更新後の O4 盲検実測を見て要否再判定（現時点は追加実装しない） | Phase 3 後判定 |
| **#2** 既存台帳データ掃除スクリプト適用 | Phase 0 で dry-run 実施し対象 0 なら即クローズ、非 0 なら `pg_dump` 後承認適用 | Phase 0-⑤ |
| **#4** `accuracy_targets.md` 閾値確定 | 本書 §4 の O1〜O5 主指標＋Phase 0 遡及ベースラインで確定・置換クローズ | Phase 0-① |
| **#6** `feature_consolidation_1218` 残件 | `scripts/`・`docs/` アーカイブ＋Morning Triage View・週次導線統一で完遂クローズ | Phase 0-⑤ / Phase 4 |
| **#7,#8,#9,#10,#14,#17,#18,#19,#20** 陳腐化・上位互換済 9 件（`PIR/SIR/EEI` 追加階層, `pir_brief`, `s27_teacher`, `pir_concept_llm` 案 D, `geo_leadlag`, `O3-ALERT-REPLAY`, `cnru_translate`, `thin_body_s`, `triage_value_probe`） | すべて現行確定済・本設計へ吸収済・期限超過として Phase 0 で元文書へ結果記録の上クローズ | Phase 0-⑤ |
| **#15** `PIR_FOCUS_CLAIM_GATE` 本判定 | 蓄積 396 行の内容確認により Phase 0 で `1` 昇格または 10 項目削除を確定 | Phase 0-⑤ |
| **#21,#22** `local_kb` Stage 2 & `workflow_prompt_optimization` Wave 3 | 本概要設計 v4 へ完全統合（`v2_compiler`・Compact Slot 4 は Phase 1-③、SFT 要否は Phase 2 公平対決で決定） | Phase 1〜3 |
