# kuebiko 全体統合 マスター計画・作業手順書（唯一の現役 SSoT ロードマップ）

> **位置づけ**: 本書は、`north_star_master`・`post_north_star_hardening`・`public_surface_and_flag_convergence_0101` の全トラックを **1 本に統合した唯一の現役ロードマップ** である（2027-01-01 Neon + Opus 多角監査反映版）。
> **上位設計**: [00_overview.md](00_overview.md)（不変原則・契約） / [03_detail_phase2_3_4_models_and_convergence.md](03_detail_phase2_3_4_models_and_convergence.md)（Phase 2〜4 設計詳細） / [open_decisions.md](../../open_decisions.md)（利用者判断待ち）
> **機械 SSoT（本書へ複製しない）**: 個別フラグの状態・`decide_by`・判定基準は `config/runtime_flags.yaml`（一覧コマンド: `uv run python scripts/flag_decision_report.py`）、モデル期限は `src/tools/model_registry.py`・`src/tools/artifact_models.py`、二値トグル許可リストは `tests/unit/gates/allow/final_binary_toggles.txt` が唯一の正である。
> **完了の定義 (DoD)**: 「① コード反映・CI 緑、② 本番稼働確認、③ 旧経路/旧設定の 10 項目撤去、④ 判定結果の記録」の 4 点が揃うまで `完了` としない。残件がある場合は **`条件付き完了`** とし、必ず後続タスク ID を明記する。
> **絶対禁止**: `config/cti/actor_aliases.yaml` には触れない・`git add` しない。`kuebiko` を `docker stop` しない（AGENTS.md §7・§14）。

---

## 0. 完了済トラック実績サマリ（2026-12-31 〜 2027-01-01、`HEAD = 48058c54` 本番稼働中）

| トラック | 状態 | 主コミット範囲 | 残件・移管先（漏れゼロ） |
|---|---|---|---|
| **North Star Phase 0**（基準値・無リスク衛生） | **条件付き完了** | `15469c8c`..`e3e0393e` | `P0-13a` の `EVENTNEWS_CONFLICT_ROWS` 処理のみ未了 → **`P4-05`** 初回ロットへ移管 |
| **North Star Phase 1**（安全契約・L0/L1/L2・レーン・需要駆動） | **条件付き完了** | `5edb9949`..`8fcb554a` | ① `P1-10` の `vuln_notability` P1 (`kev_rederive_shadow`) → **`P4-01b`**<br>② `P1-11` の旧 `geo_rescue_model.json` 退役 → **`G-0228`**<br>③ `P1-12b` の `local_kb` 救済 0/11 & `check_record` 5.0% → **`P4-02c`**<br>④ `P1-02` の `org_identity_cache`/`event_pair_cache` 結線は YAGNI 廃止確定 → **`P4-00a`** で先行撤去 |
| **North Star Phase 2**（ML 疎結合・SFT 公平判定） | **完了** | `f9782bff`..`4e6a0915` | `P2-GATE` **案 1（`$0`・現行 SFT 維持・骨格収束優先）** 利用者承認済 (2026-12-31) |
| **North Star Phase 3**（モデル更新 & Canary） | **完了 / 凍結** | `a6dfc4f7`, `b9912a14` | `P3-01`/`P3-02` 完了。`P3-03`〜`P3-07` は `P2-GATE` 案 1 により **`N/A`（凍結）** |
| **North Star Phase 4 先行完了分** | **完了** | `b9912a14`, `c902da29` | `P4-02a`（C1–C7 `article_victims` shadow）、`P4-07`（週次 15 分導線＋戦域 ±14 日パネル）完了済 |
| **Post–North Star Hardening** (`H7`〜`C` + `R1..R5`) | **条件付き完了** | `39e307bd`..`a12bf704` | `kuebiko_ro` 本番稼働・公的 4 機関追加（TDnet は HTTP 403 のため不採用確定）・EPSS・Watchlist 全完了。残件は **CSP 強制化 (Step B3 Phase 2)** のみ → **`P4-09`** へ移管 |
| **Public Surface & Phase 2a 収束** (`PR-1`/`PR-2`/第 1〜2 波) | **完了** | `778874a2`..`d113d518` | 公開面マスク根治・`PUBLIC_VICTIM_GATE_SINCE`・`/news/map` 削除・7 旗 10 項目撤去・`event_date` 年欠落根治・`LEDGER_IDENTIFIER_CHECK` 一次接地・弱規則 `dormant` 分離・ライブ DB 2 件修復 全完了。M14 (`active` 99 件) は **`P4-01a`** へ移管 |

> **旧 `SUBJECT_HARM_GATE` 撤去後の防御確認（Opus 監査 Must #6 回答）**: 旧 `SUBJECT_HARM_GATE` は一貫して `state: shadow`（本番未強制）であり、実被害 2/2 誤降格のため撤去した。稼働中の防御（`triage` ルーブリック＋`law_enforcement_gate`＋`denied_body_grounding`）に後退はない。移行期の主題被害降格空白は `gate_register.py` で正直に宣言し、後継の `ALERT_DEMOTION_V2`（`G-0108`/`G-0131-C`）昇格で埋める（詳細: [03_detail §3.4](03_detail_phase2_3_4_models_and_convergence.md)）。

---

## 1. 時系列ゲート表（Time-Driven Gates — 全期日統合）

> **運用鉄則（ラチェット整合）**: 採用と判定した旗を `state: final` の二値トグルへ移すと `test_flag_governance.py` の増加禁止ラチェットに抵触する。**採用（ロジック常時統合）・不採用（旧コード削除）のいずれも、同じ PR で 10 項目手順により旗と分岐を完全撤去する**。
> **期日整合保証**: `tests/unit/gates/test_plan_ssot.py` が `config/runtime_flags.yaml` の全非 `final` 旗 `decide_by` 日付と本表の漏れを CI で自動検査する。

| ゲート ID | 期日 | 対象（SSoT は `config/runtime_flags.yaml` / `model_registry.py` / `artifact_models.py`） | 実行・判定要領 / 完了条件 |
|---|---|---|---|
| **G-0105** | `2027-01-05` | `HOST_WAIT` | `shadow_events` (`host_wait`) で取り逃し (`decision=skip ∧ outcome=success`) を確認し、常時統合または 10 項目削除 |
| **G-0108** | `2027-01-08`<br>*(早期確認のみ)* | `ALERT_DEMOTION_V2`・`LEDGER_IDENTIFIER_CHECK`（両旗とも `decide_by` は `2027-01-31` 維持） | 標本充足時のみ早期確定可（不足時は延長宣言せず `2027-01-31` まで継続）。`LEDGER_IDENTIFIER_CHECK` は **第 2 波 `d113d518`（2027-01-01）以降の一次テキスト接地標本のみ**を計数し変更前標本を除外する |
| **G-0111** | `2027-01-11` | `HEALTH_FINDINGS` | 合成障害注入で `#ops` 通知動作を確認した上で、旧 heartbeat 文字列＋`HEALTH_FINDINGS` 旗を同時 10 項目削除 |
| **G-0115** | `2027-01-15` | `EVENTNEWS_MERGE_CLOSURE_RECHECK`・`JOB_RECOVERY_TIMEOUT_RETRY`・`PIPELINE_TIMEOUT_SLEEP_AWARE` | `closure` 単独標本（最大 30 組・Opus ブラインド＋人手確認）およびスリープ復帰 30 日記録で各々常時化または削除（`EVENTNEWS_MERGE_CLOSURE_RECHECK` は `P4-04` 前提） |
| **G-0117** | `2027-01-17` | `DENIED_DETERMINISTIC_FILL` | 厳密 `victim_orgs=[]` 取得時入力標本で `n >= 30` かつ誤り `<= 4%` を満たせば常時統合、未達なら削除 |
| **G-0118** | `2027-01-18` | `EVENTNEWS_UNKNOWNS_STATED`・`SUMMARY_TRIM_BOUNDARY`・`SUMMARY_TTP_AXIS_FILTER`・`TITLE_SYSTEM` | 各旗の判定基準（`runtime_flags.yaml`）に基づき常時統合または 10 項目削除（※4 旗とも `msg.iocs` 非参照のため `P4-10a` と非干渉、`summarizer.j2` は変更しない） |
| **G-P410b** | `2027-02-05`<br>*(W3 配備後 `n>=100` 充足時)* | **`P4-10b` O5 ④ IOC 誤抽出率ゲート**（新フラグ 0・`P4-10a-W3` 配備後の新規自然流入封印標本） | `P4-10a-W3` 配備後の新規自然流入 IOC 記事（1 記事上限付、`n >= 100` 目安）を独立 Opus 盲検し、**IOC 誤抽出 `<= 3%`**・STIX 一致（`facts_from_db == article_entities`）・DROP 側再現率（誤殺 0）を確定。不合格時は `02-28` 前にルブリック/関門を 1 回再調整・再測定。完了後 `P4-03`（TLP/有効期限 100%）と合わせて `P4-08` で O5 ④ 全達成 |
| **G-0131-A** | `2027-01-31`<br>*(ロット A: 検査系)* | `LEDGER`/`RECAP`/`SUMMARY`/`SYNTHESIS` の `*_IDENTIFIER_CHECK`、`FOCUS_NUMBER_CHECK`、`SPOTLIGHT_NUMBER_CHECK`、`FOCUS_REPETITION_CHECK`、`ASSISTANT_ANSWER_CHECK` | `scripts/read_content_gate_hits.py` で M13 基準を前倒し順次裁定（`01-31` 集中を回避）。`LEDGER_IDENTIFIER_CHECK` は `G-0108` で早期確定済ならスキップ |
| **G-0131-B** | `2027-01-31`<br>*(ロット B: イベント系)* | `EVENTNEWS_COUNT_SUPERSEDE`・`EVENTNEWS_COVERAGE_REWRITE`・`EVENTNEWS_ORG_IDENTITY`・`EVENTNEWS_STALE_REGEN`・`EVENTNEWS_VETO_JUDGED_NAMES`・`FOLLOWUP_EVENT` | **`P4-04` の先行前提**。同一性・再生成系の挙動を先に確定・分岐撤去してから `P4-04` 単一エンジン統合へ入る |
| **G-0131-C** | `2027-01-31`<br>*(ロット C: 判定系・実験 off)* | `ALERT_DEMOTION_V2`・`LEDGER_ESCALATION_EVIDENCE`・`CLAIM_SUPPORT_PROBE` + 実験/一時 `off` 4 旗 (`ACH_COUNT_INVARIANT` / `AXES_LOW_JP_BREACH` / `EVENTNEWS_CONFLICT_ROWS` / `RELEASE_MANIFEST_FORCE_V1`) | 判定系 3 旗の最終打切り裁定（`ALERT_DEMOTION_V2` は `G-0108` 確定済ならスキップ）。実験 `off` 4 旗は `P4-05` 初回ロットで前倒し処分可（`RELEASE_MANIFEST_FORCE_V1` は V1 経路不要確認後） |
| **G-0228** | `2027-02-28` | ① 4 旗 (`BODY_TRANSLATE_LANE_ONLY` / `KB_PROMPT_FACT_CARD_STEPS` / `SPOTLIGHT_DIFF_SKIP` / `SYNTHESIS_GRAPH_SAME_ACTOR`)<br>② **`config/models/geo_rescue_model.json`** (`artifact_models.py` `ALLOWED` 失効 → 超過で本番 `models` モニター警報)<br>③ **`kuebiko-sft:s26r`** (`model_registry.py::_S26R_FALLBACK_DEADLINE` 失効 → 割当禁止境界) | ① 4 旗を常時化または削除（`SYNTHESIS_GRAPH_SAME_ACTOR` は `P4-04` 後に判定可）。<br>② `geo_rescue_model.json` は本番 `geo_rescue_model_gemma4.json` へ移行済の旧 Gemma 3 モデルのため、`DECISION_PROBE_GEMMA4_FORMAT` 焼却と同時に 10 項目退役（`2027-02-28` 厳守）。<br>③ `s26r` は `s27det28c` の 1 世代前戻し先のため、期限前に **`P4-10a-W3` のルブリック v2 凍結後の条件で**「1 世代前戻し先ルールの恒久化」か「`gemma4:26b` 非常時戻し先へ統一＋`ollama rm`」を利用者承認で確定する |

---

## 2. Phase 4 骨格収束 DAG（唯一の現役アーキテクチャ計画）

### 2.1 依存グラフ（即時着手可 vs 壁時計待ち）

```mermaid
flowchart TD
  P400a["P4-00a (済): 26b登録削除 + 未使用cache 2表撤去"]
  P401a["P4-01a (済): M14 弱規則延命 active 65件 dormant化"]
  P401b["P4-01b (済): vuln_notability P1 40件裁定 + S3昇格"]
  P402c["P4-02c (済): local_kb救済2/2検証 + check_record是正"]
  P410aW1["P4-10a-W1 (即時・配備1): IOC構文SSoT + STIX型直結 + curation_ver + 決定論浄化"]
  P410aW2["P4-10a-W2 (配備2): IOC単一関門 + 本文実在 + _HOSTING_CUE近傍化"]
  P410aW3["P4-10a-W3 (配備3): ルブリックv2 + 3モデル再生検証"]
  P410b["P4-10b / G-P410b (壁時計 n>=100): O5④ IOC誤抽出<=3%盲検"]
  P402b["P4-02b (壁時計 01-15早期/01-31打切): C1-C7 実稼働shadow昇格"]
  P403["P4-03: C8-C12 article_victims + STIX role/TLP切替"]
  G0131B["G-0131-B: イベント系6旗裁定"]
  P404["P4-04: L2単一エンジン統合 + pair_model退役"]
  P405["P4-05 (段階実行): final二値 + 不要パラメータ削減 <=58旗"]
  P406a_cmp["P4-06a-prep (済・FAIL): local_kb組織補強待ち"]
  P406a["P4-06a: geo_orgs補強後フォールバック撤去 (cities/admin1維持)"]
  P406b["P4-06b: DDL撤去→安定確認→復元試験→DROP <=80表"]
  P409["P4-09 (壁時計 01-08..14): CSP強制化 (旧B3 Phase 2)"]
  G0228["G-0228 (02-28): 4旗 + geo_rescue_model退役 + s26r戻し先確定"]
  P408["P4-08 (02-28以降): O4盲検 + 全KPI最終達成 + open_decisions全クローズ"]

  P410aW1 --> P410aW2
  P410aW2 --> P410aW3
  P410aW2 --> P403
  P410aW3 --> P410b
  P410aW3 --> G0228
  P410b --> P408
  P402b --> P403
  P402c --> P403
  P403 --> P404
  P403 --> P408
  P401a --> P404
  G0131B --> P404
  P406a_cmp --> P406a
  P402b --> P406a
  P406a --> P406b
  P401b --> P406b
  P400a --> P406b
  P404 --> P408
  P405 --> P408
  P406b --> P408
  P409 --> P408
  G0228 --> P408
```

### 2.2 Phase 4 現役タスク一覧（1 行 1 タスク）

| ID | 区分 | 1 タスク内容（1 commit / 1 承認操作） | 依存 | 種別 | 検証コマンド / 厳格完了条件 |
|---|---|---|---|---|---|
| **P4-00a** | **完了 (2027-01-01)** | 未使用 `kuebiko-sft:26b` 登録削除＋未使用 `org_identity_cache` / `event_pair_cache` コード/DDL/登録撤去 (`ed44a467`) → 本番配備 (`4387f45d`) → 0 行確認の上 PG 2 表 `DROP TABLE` 完了（本番 PG `85 → 83 表`） | — | 完了 | `grep` 残存 0、`test_model_end_state.py`・`test_ro_role_sync.py` 緑、本番 PG `83 表`・`/api/v1/health-status` 正常 |
| **P4-01a** | **完了 (2027-01-01)** | M14（弱規則のみで 30 日超延命していた `active` `event` 情勢 **65 件**）を完全バックアップ（`data/backups/p4_01a_m14_dormant_20270101_102243.json`）の上、トランザクション内で一括 `dormant` 化完了（残存 M14 件数 = `0`）。第 2 波 `d113d518` 稼働済のため再活性化しない | — | 完了 | `UPDATE 65`・残存 `0`・`open_decisions.md` クローズ済 |
| **P4-01b** | **完了 (2027-01-01)** | `vuln_notability` P1（`kev_rederive_shadow` S3 昇格ユニーク 130 件）無作為 40 件の **Neon × Opus 独立二重裁定完全一致 `38/40 (95.0%, κ=1.00)` PASS**（`vuln_notability_1213.md §8.5`）を受け、`kev_rederive_job.py` へ傍論除外ガード (`should_promote_kev_s3`) 付きの `article_importance_v2` S3 反映を実装（通知 push なし、`open_decisions.md` クローズ済） | — | 完了 | `test_kev_rederive_job.py` 全緑・通知増 0 件・`open_decisions.md` クローズ済 |
| **P4-02c** | **完了** | ① `P1-12b` 未救済 11 件を本番 PG `local_kb` で再検証した結果、国欠損の固有名組織 2 件（`Ryanair` / `Redwire`）は **2/2 (100%) 救済成功**（0/11 はホスト SQLite 測定不整合＋業種のみ欠損中小 7 社＋非固有名 2 件が原因）。<br>② `check_record` の `count_expr` が見出しを検索対象外としていた不具合を修正し回帰テスト追加 | — | 完了 | `test_victim_record.py` 全緑、残余 `name_missing` 2 型は安全側維持 |
| **P4-10a-W1** | **即時・配備 1**<br>*(新フラグ 0 / 新表 0)* | **IOC 構文 SSoT 修正＋STIX 型直結＋`articles.ioc_curation_ver` 列＋決定論履歴浄化**（Opus 監査 M1〜M5 反映、詳細: [03_detail §3.3b](03_detail_phase2_3_4_models_and_convergence.md)）：<br>① `looks_like_filename()` 多ドット対応＋実在 IANA＋特殊 TLD（`.onion`/`.i2p`/`.bit`/`.bazar`/`xn--`）検証 SSoT（DNS `_` 保持、`_DOMAIN_RE` 末尾誤切断修正＋30 日 `identifier_match` 出力確認）<br>② `articles.ioc_curation_ver` 列（既存表 1 列・新表 0）追加＋`facts_from_db()` 分岐（審査済 `>=1` は 0 件でも空出力・TTP/CVE 維持）＋`stix_from_briefing.py` 型直結（`_reclassify` 文字列再抽出廃止＋`incidents[*].iocs` 保護）<br>③ `[要承認]` 非実在 TLD・多ドットファイル名の決定論確定汚染行のみバックアップ退避の上で浄化（`P4-03` 前完了） | — | `[要承認]` | `test_ioc_extractor.py`・`test_stix_facts.py`・`test_identifier_match.py` 全緑、30 日 `identifier_match` 無劣化、決定論汚染 0 |
| **P4-10a-W2** | **配備 2**<br>*(W1 安定後)* | **IOC 単一キュレーション関門確立＋本文実在チェック＋`_HOSTING_CUE` 近傍精密化**（Opus 監査 M6〜M8 反映）：<br>① `curate_article_iocs()` 単一関門：`extract_iocs(body)`（URL 許可集合は `body` のみ）＋`link_text` 非 URL＋`summary.iocs` defang 本文実在チェック必須化＋`is_source_reference` 前倒し → `verify_iocs_with_llm` 1 回審査 → `persisted_entities()` 済 `victim_orgs`（複数可、`article_victims` 移行互換）で `is_victim_own_host`、CVE 分離、契約 #8 縮退明記<br>② `_HOSTING_CUE` を対象ドメイン近傍文脈＋否定文除外へ精密化（`dearfoams`/`westkiss`/`khaleejtimes`/`sabis` 保護と `pittohio`/`towaelex`/`entouch` 除外を固定テスト）<br>③ 入口 DROP 監査ログ（値・型・段階・理由・ルブリック版）を `P4-08` 完了まで保持、`persistence.py` は審査済型受理へ一本化 | `P4-10a-W1` | `[要承認]` | 復活 28 件の FN 検証（誤殺 0）、Phase 0/ライブ回帰テスト全緑、`P4-03` 解除 |
| **P4-10a-W3** | **配備 3**<br>*(W2 安定後)* | **検証ルブリック v2 明文化＋3 モデル再生検証＋DB 適用**（Opus 監査 M9 反映）：<br>① `ioc_llm_verifier_rubric` v2（被害組織正規ドメイン DROP［改ざん/水飲み場/スキマー除く］・共有エンドポイント単独 DROP［攻撃者テナント `*.workers.dev` 等は維持］・CVE 羅列規則）を整備<br>② 実機 `s27det28c` / `s26r` / `gemma4:26b` の 3 モデルで調整標本（Phase 0 50＋ライブ 9）をオフライン再生し、誤抽出 0〜1 件・誤殺 0 件を確認<br>③ `[要承認]` 本番 DB へルブリック v2 適用（悪化時は ① DB `revert` → ② 必要に応じ W2 `git revert`） | `P4-10a-W2` | `[要承認]` | 3 モデル再生合格・Canary 48h 異常なし・`G-0228` 評価条件凍結 |
| **P4-10b** | **壁時計待ち**<br>*(`G-P410b`)* | **O5 ④ IOC 誤抽出 `<= 3%` 本番盲検合格確定**（Opus 監査 M10 反映）：<br>① `P4-10a-W3` 配備後の **新規自然流入・封印標本（1 記事上限付、`n >= 100` 目安）** で独立 Opus 盲検を実施し、**IOC 誤抽出 `<= 3%`**・STIX 一致・DROP 側再現率を確認（`summarizer.j2` は変更しない）<br>② 盲検後、必要なら LLM DROP 復活履歴の浄化を別途承認実施 | `P4-10a-W3`＋壁時計 | `[要承認]` | O5 ④ IOC 誤抽出 `<= 3%` 合格記録（`P4-03` の TLP/有効期限 100% と合わせ `P4-08` で O5 ④ 完遂） |
| **P4-02b** | **壁時計待ち** | C1–C7（速報・重要度・国・件数・重要インフラ盤）の `article_victims` 実稼働 shadow 判定 → 昇格配備。<br>**起算純度**: `articles.created_at >= '2026-12-31T16:30:00Z'` の自然流入分のみ（12/29–31 バックフィル消化分を除外）。<br>**期間規則**: **14 日時点 (`2027-01-15 01:30 JST`)** で標本条件を満たせば早期確定可、**30 日時点 (`2027-01-31 01:30 JST`)** で打切り判定 | `P4-02a`（済）＋壁時計 | `[要承認]` | ① 自然流入処理率 `>= 95%`<br>② E1 誤報 **`0 件` かつ `n >= 60`**（95% 片側上限 `< 5%`）<br>③ `article_victims.role` 独立正解率 **`>= 90%`**（`n >= 40`）かつ重大実被害誤降格 `0 件`<br>④ 同標本での `check_record` 違反率 **`< 5.0%`**（※`SUBJECT_HARM_GATE` は撤去済） |
| **P4-03** | 構造収束 | C8–C12（`dedup`・`alert_dedup`・台帳強い錨・`eventnews` 結合・地図/STIX `role`＋TLP/有効期限）を `article_victims` へ切替・配備（※`P4-10a-W1/W2` 完了・決定論汚染浄化済を前提） | `P4-02b`, `P4-02c`, `P4-10a-W2` | `[要承認]` | E4 回帰テスト＋STIX 2.1 スキーマ検証（TLP/有効期限 100%）全緑 |
| **P4-04** | 構造収束 | L2 同一性単一エンジン統合：`dedup`/`eventnews/hourly`/`one_path_live` を既存 **`org_identity_pairs` / `pair_probes_v2`** と単一 `identity_decide`（**既存 `pair_judge_v3.json` をそのまま使用・追加学習なし・`$0` 維持**＋3 値関係分類 `same_incident`/`related_campaign`/`unrelated` 先行固定）へ収束し、`config/models/pair_model.json` を退役（必要時 `dedup I-4` / `event_identity_reading_v3` 合流） | `P4-03`, `P4-01a`, `G-0131-B` | `[要承認]` | O3 誤統合 `<= 5%`・過剰分裂 `<= 10%`、`pair_model.json` 0 参照、ML モデル数 `<= 7` へ前進 |
| **P4-05** | **段階実行可**<br>*(観測経路外のみ先行)* | フラグ総数 **`<= 58 本`** 達成（段階 PR）：<br>① `final_binary_toggles.txt` 二値死分岐を安全スイッチ ~5 本へ焼却（**※shadow 計測中の経路に触れない独立ロットから着手**）<br>② **名指し不要パラメータ 20 候補から 14 本以上をコード定数へ焼却**: `DEDUP_PAIR_PROBE_QUESTION`, `DEEPDIVE_ML_PREFILTER`, `DETECT_ML_PREFILTER`, `DETECT_ML_UNION`, `EVENTNEWS_ORG_ALIAS_SOURCE`, `GENERATION_INPUT_RECORD`, `GEO_RESCUE_MODE`, `GEO_RESCUE_PROMPT`, `GEO_RESCUE_LEARNED_TIMEOUT_SECONDS`, `GEO_RESCUE_V2_MIN_REMAINING_SECONDS`, `GEO_RESCUE_V2_TIMEOUT_SECONDS`, `IMPORTANCE_TIER_CONSUMERS`, `PAIR_MODEL_CHECK`, `PIR_FOCUS_PROMPT_V6`, `SFT_EVIDENCE_MODELS`, `SFT_TASK_PREFIX_MODELS`, `STANDING_RESERVE`, `SYNTHESIS_GEO_RESERVE`, `TITLE_TRANSLATE_VIA_N`, `OUTPUT_CAP_STRICT_RETRY`<br>③ 実験/一時 `off` 4 本（`EVENTNEWS_CONFLICT_ROWS`［`P0-13a` 移管］・`ACH_COUNT_INVARIANT`・`AXES_LOW_JP_BREACH`・`RELEASE_MANIFEST_FORCE_V1`［V1 不要確認後］）を撤去 | 独立ロットは即時可；完了は全 `G-*` 消化後 | `[要承認]` | `config/runtime_flags.yaml` 合計 **`<= 58 本`**、`test_flag_governance.py`・`test_runtime_flags_registry.py` 全緑 |
| **P4-06a** | **比較完了（FAIL・切替保留）** | ① *(`P4-06a-prep` 2027-01-01 実施結果)*: `kb_entities` に `city`/`admin1` 行は **0 件**（`geo_cities` 339,235 行 / `geo_admin1` 2,763 行は唯一の地名ガゼティアであり **恒久維持**）。また直近 30 日上位 300 `victim_org` 中、`geo_orgs` 単独で座標を持つ主要組織が **21 社**（`Deloitte`/`Foxconn`/`Sanofi` 等）存在し、そのまま切替えると座標カバー率が **-17% 劣化** する。<br>② *(`P4-02b` 判定後の条件付切替)*: `geo_orgs` の未収録 21+ 社を `local_kb` へ補強し同等性ゲートを再通過した後、`geo_orgs` フォールバックのみ撤去する（`geo_cities`/`geo_admin1` は残置） | `local_kb` 組織補強＋再比較合格＋`P4-02b` 判定後 | `[要承認]` | `geo_orgs` 同等性ゲート合格・`geo_orgs` 参照 0・全テスト緑 |
| **P4-06b** | 破壊操作<br>*(6 段階厳守)* | **厳格順序**: ① `src/`・`scripts/`・`tests/`・生 SQL 全参照 0 確認 → ② DDL・シード処理撤去 → ③ 本番反映・安定確認 → ④ `pg_dump`＋`scripts/restore_rehearsal.sh` 復元試験 → ⑤ DROP 実行（確定対象: 未使用 cache 2 表［`P4-00a`］＋`kev_rederive_shadow` 1 表＋`geo_orgs` 1 表［`P4-06a` 補強後］＋参照 0 確認済空表 `org_alias_dict` 等。※`geo_cities`/`geo_admin1` は地名ガゼティアとして恒久維持）→ ⑥ 旧シャドウ/予測表の参照 0 確認分を追加削除 | `P4-06a`（安定確認後）, `P4-01b`, `P4-00a` | `[要承認]` | 復元試験 0 errors・確定削減後 PG **`<= 80 表`**（旧シャドウ追加整理時 **`72〜75 表`**）・`kuebiko`/`readonly` 正常稼働 |
| **P4-09** | **壁時計待ち** | **CSP 強制化**（旧 Post–North Star Hardening Step B3 Phase 2）：① 意図的違反による違反収集/Console 到達の**陽性確認**を実施 → ② 最終フロントエンド変更後から 7 日間（`2027-01-08〜01-14` 目安）PC/モバイル Safari/Chrome（ローカル・Access 認証・ログアウト・`VisualSelectorPicker`・公開面）で違反 0 件を確認 → ③ `Content-Security-Policy-Report-Only` から `Content-Security-Policy` 強制へ昇格配備（`/api/v1/sources/proxy_page` は独立 sandbox 維持） | 陽性確認＋最終フロント変更後 7 日 | `[要承認]` | 違反 0 件・全画面正常描画・`test_security_middleware.py` 緑 |
| **P4-08** | **最終締切**<br>*(2027-02-28 以降)* | `#1 ledger_semantic_grounding` の O4 盲検最終判定＋本番稼働/ロールバック手順確認＋North Star 全 KPI 最終確認（O1〜O5［O5 ④ は `P4-10b` ∧ `P4-03` で完遂］、フラグ `<= 58`、PG `<= 80`［拡張 `72〜75`、`geo_cities`/`geo_admin1` はガゼティア恒久維持］、ML `5〜7`［`geo_rescue_model.json`/`pair_model.json` 退役後 7 本］、GPU `179〜197h`）＋`open_decisions.md`（`BODY_PURGE_DAYS` 方針含む）全クローズ | `P4-03`, `P4-04`, `P4-05`, `P4-06b`, `P4-09`, `P4-10b`, `G-0228` | `[要承認]` | 全主指標・構造衛生 KPI 達成、`open_decisions.md` 未決 0 件、`/api/v1/health-status` 全緑 |

> **補足衛生（任意・利用者承認制・破壊操作前確認必須）**: `data/cloud-runs`（11GB・稼働中 SFT モデルの学習来歴保全を確認後）および `data/run_history.db.corrupt_1779746466`（54MB・PG 側履歴保全を確認後）の削除は、来歴保全確認のうえ利用者承認後に実施する。

---

## 3. SSoT 役割分担ルール（ドリフト再発防止憲法）

| 文書 / ファイル | 書くもの（唯一の正） | 書かないもの（複製禁止） |
|---|---|---|
| **`04_master_worklist_by_phase.md`（本書）** | 現役タスク ID・依存 DAG・完了条件・状態・目標値・期日ゲート表 | フラグの現在本数・個別フラグの細かな判定文言 |
| **`00_overview.md`** | 不変の設計原則・安全契約・利用者行動導線・開始時基準と目標 | 進捗・現在本数・Step の現況変更 |
| **`03_detail_phase2_3_4_models_and_convergence.md`** | Phase 2〜4 の技術設計・理由・現行防御策台帳 | 期日・現在本数・進捗 |
| **`config/runtime_flags.yaml`** | 全フラグの `state`・`decide_by`・`decision`（機械検証対象） | プロジェクト全体の計画経緯 |
| **`docs/open_decisions.md`** | 利用者の判断待ちと対応タスク ID | 実装作業リスト・詳細な完了報告 |
| **完了・統合済トラック文書**（`01_detail`, `02_detail`, `post_north_star_hardening/00`, `public_surface_and_flag_convergence_0101/00, 04`） | 冒頭のクローズバナー＋本書への移管リンク | 以後の更新・追記 |

**機械化関門（pre-commit / CI 自動強制）**:
1. `tests/unit/gates/test_flag_governance.py`: `final` 二値トグル増加禁止ラチェット＋`shadow`/`judging` の `decide_by` 必須・**期限超過 (`< today`) 禁止**＋恒久運用 4 スイッチ以外の `state: off` へ `decide_by` 必須（抜け道封鎖）。
2. `tests/unit/gates/test_plan_ssot.py`: `config/runtime_flags.yaml` の全非 `final` `decide_by` 日付が本書に載っていることを検証＋クローズ済 5 文書のバナー/移管リンク検証。
3. `tests/unit/gates/test_md_links.py`: 全追跡 `.md` の相対リンク整合・`file://` 禁止。

---

## 4. 履歴アーカイブ：完了済 Phase 0〜3 タスク実績（トレーサビリティ保存）

| Phase | ID | 状態 | コミット / 記録 | 残件移管先 |
|---|---|---|---|---|
| Phase 0 | `P0-01`..`P0-12`, `P0-13b`..`P0-DEPLOY` | 完了 | `15469c8c`, `46a08e3e`, `e3e0393e` | — |
| Phase 0 | `P0-13a` | **条件付き完了** | `e3e0393e` | `EVENTNEWS_CONFLICT_ROWS` → **`P4-05`** |
| Phase 1 | `P1-01`..`P1-09`, `P1-12a`, `P1-13`..`P1-18`, `P1-DEPLOY-A/B/C` | 完了 | `5edb9949`..`8fcb554a` | `P1-02` 未使用 cache 2 表 → **`P4-00a`** 撤去 |
| Phase 1 | `P1-10` | **条件付き完了** | `ccf9fb19`（4 旗確定済） | `vuln_notability` P1 (`kev_rederive_shadow`) → **`P4-01b`** |
| Phase 1 | `P1-11` | **条件付き完了** | `48c33d75`（`qc`/`qd` 修正済） | 旧 `geo_rescue_model.json` 退役 → **`G-0228`** |
| Phase 1 | `P1-12b` | **条件付き完了** | `f5e809cb`（60 記事監査実施・fail-closed 維持分岐） | `local_kb` 0/11 & `check_record` 5.0% → **`P4-02c`** |
| Phase 2 | `P2-01`..`P2-04`, `P2-GATE` | 完了 | `f9782bff`, `6181e36c`, `f13b864c`, `4e6a0915` | 案 1（`$0` 現行 SFT 維持）確定 |
| Phase 3 | `P3-01`, `P3-02` | 完了 | `a6dfc4f7`, `b9912a14` | — |
| Phase 3 | `P3-03`..`P3-07` | **N/A（凍結）** | `P2-GATE` 案 1 承認 (2026-12-31) | 次期モデル更新時のみ再検討 |
| Phase 4 | `P4-02a`, `P4-07` | 完了 | `b9912a14`, `c902da29` | 後続 `P4-02b` は §2.2 にて追跡 |
