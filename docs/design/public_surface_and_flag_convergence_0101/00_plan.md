# 公開面整理・過剰マスク根治・待機フラグ前倒し判定 統合計画 v3（Opus 監査＋根本性・データ適合性再検証済・2027-01-01）

> **[クローズ / 統合済 — 2027-01-01]**: Track 1（`PR-1` `778874a2` / `PUBLIC_VICTIM_GATE_SINCE` `dfd68f99` / `PR-2` `033fa0e7`）および Phase 2a 第 1 波・第 2 波（`a6e8bbe0`..`d113d518`）は本番反映完了。全残件（期日旗・CSP 強制化・`P4-02b` 実稼働併走・M14）は唯一の統合マスター計画 [04_master_worklist_by_phase.md](../north_star_master/04_master_worklist_by_phase.md) へ移管済。以後の更新は行わない。
> **監査履歴**:
> - v1 → v2: ホスト bridge 経由で **Opus 監査** を実施（全記録: [01_opus_audit.md](01_opus_audit.md)）し、F1〜F8 および論点 #1〜#5 を反映。
> - v2 → v3: 「本当に根本対策か」「過去データは測る目的に適合しているか」を再点検し、① **v2 のブラックリスト方式（場当たり）を廃止し信頼度 SSoT＋上流ガードへ根本化**、② **`A8`（`逆` 16 件不足）を即実施から降格**、③ **`A3` の旧世代 330 件混入排除（12/25 以降限定）**、④ **`B2` の取得時入力限定** を確定した。

---

## 0. 背景と全体構成

2027-01-01 時点で North Star 基盤および Post–North Star Hardening 全 11 ステップ + 根本対策 R1〜R5 は本番反映済み（`sha=a12bf704`）。本計画は以下の 3 トラックで構成する。

- **Track 1（標準公開面 `/news` 整理・過剰マスク根治・読み物品質改善）**:
  - **PR-1（安全修正単独 PR — Track 1B + F1・F3〜F8）**: 過剰マスク根治と同時に、Opus 監査で判明した **英字名マスク抜け（F1）・SQL/マスク/Python 三層不整合（F3/F8）・未処理記事保護欠落（F4）・fail-open 残存（F5）・切替時刻未検証（F6）・逐次置換破壊（F7）** を 1 PR で解決し、独立ロールバック可能にする。
  - **即時切替（B3）**: PR-1 配備＋`bump_public_purge_epoch`＋静的面/写し再書き出しの直後に `PUBLIC_VICTIM_GATE_SINCE` を設定（未処理記事の露出窓を最小化）。
  - **PR-2（UI 整理 PR — Track 1A + Track 1C）**: 標準公開画面の地図 (`/news/map` + `?country=`) の 10 項目完全削除、およびホーム面 (`Portal`) の純関数による重複抑止（カテゴリ 4 分類と境界は維持）。
- **Track 2（過去データ活用による待機フラグ・判定の前倒し）**:
  - 全 pending 項目を「**即実施（6 件）**」「**標本・合格線を強化して前倒し（4 件）**」「**前倒しせず実稼働観察を待つ（B1・B4・A4 + 区分 C 6 旗）**」に厳密仕分けし、段階配備（1 配備 1 系統・昇格→観察→削除）で進める。
- **Track 3（検証ゲート・受入条件・ロールバック手順）**:
  - 全 PR の検証条件・公開前全件差分目視・緊急ロールバック手順を明文化する。

---

## 1. Track 1：標準公開面 (`/news`) 安全根治・地図削除・読み物品質改善

### 1B（PR-1・最優先・単独 PR）：公開安全フィルタ & マスク根治（M1〜M4 + Opus F1・F3〜F8）

> **原則（Opus 指摘明記）**: 自由文マスクは **補助防御**（別名・カタカナ表記・法人格の揺れは SQL 文字列一致だけでは拾えない）であり、**SQL 層での非公開遮断が主防御** である。

#### 実データ監査 + Opus 監査で確定した全修正要件（10 項目）

1. **F1 [CRITICAL] 英字名の日本語文中・記号末尾マスク抜け修正（`src/export/public_safety_filter.py`）**:
   - 現行 `_name_pattern()` の `\b` は Python Unicode 正規表現でかな漢字を `\w` 扱いするため、`Acmeが被害` や `Acme Inc. ` に一致しない。
   - **修正**: 先頭・末尾が ASCII 英数字の側だけ `(?<![A-Za-z0-9])` / `(?![A-Za-z0-9])` を付与し、記号端・日本語隣接の双方で正確に一致させる。
2. **F3 + F8 [HIGH/MEDIUM]「実名公開可の被害行」単一 SSoT 定義と三層統一**:
   - SQL 層（`public_safety_query.py` 第 4 条件＆切替ゲート）、マスク名抽出層（`unconfirmed_names_*`）、Python 層（`public_safety_filter.py`）で「実名公開可」の定義を **1 箇所** へ統一する（0 被害行の事案の矛盾 F8 も同時解消）。
   - **M4 判定（ブラックリスト廃止 → 信頼度 SSoT＋上流ガードによる根本設計）**:
     - v2 の `feed_title` 文字列ブラックリスト（`Dark Web Informer` / `@%`）は新規リーク追跡フィード追加のたびに抜ける場当たり対応のため **不採用** とする。
     - 実 DB で `classify_source_tier()` を照合した結果、`@Ransom_DB` は `tier=social` である一方、`Dark Web Informer` が `source_reliability` SSoT 側で `news` に誤分類されていた。
     - **根本対策（2 層構造・default-deny ホワイトリスト原則）**:
       1. **信頼度 SSoT 整理**: `config/cti/source_reliability.yaml` でリークサイト追跡系ソースを明示的に低信頼（`social` / `unverified_tracker`）へ分類し、API 層にフィード名ハードコードを持たない。
       2. **「実名公開可 (`public_confirmed`)」単一 SSoT 条件**:
          - `LOWER(confirmation) = 'confirmed'`、**または**
          - `LOWER(confirmation) = 'possible'` **AND** `access_confirmed = 1` **AND** `LOWER(role) = 'subject'` **AND** `article_severity_axes.confirmation != 'claimed_only'` **AND** **正の信頼根拠あり**（① 記事ソースが一次情報・公式発表 `official` / `cert` / 信頼済報道ティア、または ② 同一事象が独立 2 媒体以上 `independent_sources >= 2` で裏取り済、かつ `social` / `unverified_tracker` / `ransomware.live` 単独でない）。
       3. **上流 `victim_record` 保存時ガード**: `save_article_victims()` 層で ① 国名単独（`countries.yaml` 完全一致）および `_UNNAMED` の誤登録を保存時に弾く（＋既存ゴミ行 `'日本'` 等をクレンジング）、② リークサイト主張文脈での `access_confirmed=1` 誤付与を抑止する。
3. **M1 + F4 [HIGH] ページ横断汚染の根治と未処理記事の保護両立（N+1 禁止）**:
   - `public_safety_query.py` に一括取得・メモリ集約ヘルパを追加（**事象ごとのループ SQL 発行は禁止**）。
   - ページ全体の合算マスク（`public_news.py:502` 等）を廃止し、各記事・各事象へ適用するマスク名は **「自記事＋同一事象の全構成記事（非公開・遮断記事を含む）」** の未確認名集合とする（F4: 未処理記事の偶然の保護を失わない）。
   - 対象: `public_news.py`・`eventnews.py`・`articles_feed.py`・`morning_triage.py`・`geo.py`・`filter_articles_payload_public_safe()`。
4. **M2 同一事象内 `confirmed` 優先控除（公開可構成記事限定）**:
   - 同一事象内の **公開可構成記事** に `public_confirmed` として現れる組織名（NFKC・大小文字正規化一致）は、他記事の `possible` によるマスク対象から控除する（非公開記事の `confirmed` は控除根拠に使わない）。
5. **M3 国名・無名一般語の完全一致除外（上流＋マスク＋SQL 共通）**:
   - `config/cti/countries.yaml` の国名（日英・別名）および `victim_record.py` の `_UNNAMED` への **完全一致のみ**（部分一致は禁止 — 実名入り語句を逃がさない）をマスク候補および SQL 被害判定から除外し、上流保存時にも国名単独の誤登録を弾く。
6. **F5 [HIGH] fail-open の完全除去（`public_safety_query.py`）**:
   - `not hasattr(repo, "_connect")` 時の無条件許可・空マスク返却を廃止し、明示例外（fail-closed）へ変更（既存テスト用スタブ側を実 SQLite `RunHistoryRepository` または最小互換スタブへ修正）。
   - `filter_articles_payload_public_safe()` で `articles` が `list` でない場合も無加工返却せず `TypeError` / fail-closed にする。
7. **F6 [HIGH] `PUBLIC_VICTIM_GATE_SINCE` 形式検証・正規化**:
   - 起動時および読取時に ISO8601 UTC 形式を厳格検証（不正値なら設定エラーとしてログ警告＋安全側倒し）、かつ PG `timestamptz` / SQLite ISO 文字列の比較形式（`T` vs 空白）を統一して同日素通りを防止する。
8. **F7 [MEDIUM] 単一パス最長一致置換（confirmed 保護語付き）**:
   - 逐次置換を廃止し、`confirmed` 名＋`MASK_PLACEHOLDER` 自体を保護語に含めた **1 パス最長一致正規表現** で置換する（短い未確認名による confirmed 名やプレースホルダ破壊を防止）。
9. **受入条件（配備前必須）**:
   - 本番 DB の全公開事象に対し修正前後の見出し・要約を差分比較し、**新たに露出する文字列を全件目視監査** する（リーク主張・未確認社名が 0 件であること）。
   - 回帰テストに `Acmeが被害`、`Acme Inc. `、空の `confirmation`、軸欠損、非公開記事の未確認名継承、国名完全一致 vs 実名部分一致、`@Ransom_DB` 遮断を追加。

---

### B3（PR-1 配備直後）：`PUBLIC_VICTIM_GATE_SINCE` 本稼働切替

- **Opus 指摘 #5 反映**: PR-1 配備 → `bump_public_purge_epoch` → 静的面・写し再書き出しの **直後** に `PUBLIC_VICTIM_GATE_SINCE` を `.env` へ設定する（Phase 2 まで遅らせない）。
- **理由**: ゲートは未処理記事を隠す（安全側）ため、処理率 88.2%（直近 24h: 97/110）でも安全上の問題はなく、むしろ切替を遅らせるほど未処理新着記事の無防備窓が長くなる。設定後は「記事作成→検査完了までの遅延」を監視する。

---

### 1A + 1C（PR-2・UI 整理 PR）：標準公開画面の地図完全削除 & ホーム重複抑止

#### 1A. 標準公開画面の地図 (`/news/map` + `?country=`) 完全削除（10 項目完了定義）
事前確認済み: `/app` や他画面から `/news/map`・`/news/latest?country=` へのリンクは **0 件**。

1. **生成側・API**: `src/ui/api/public_news.py` から `GET /api/v1/public/news/map`（`get_public_map`, `_map_cache`, `_MAP_TTL_SECONDS`, `_COUNTRIES_YAML`, `_yaml_display_map`）および `list_public_news` の `country` パラメータを削除（※ `category=japan` は国内タブ専用として独立維持。「一本化」とはしない）。
2. **静的書き出し**: `scripts/export_public_site.py` から `get_public_map`, `map.json` 生成、地図起点の国別ページ生成を削除。
3. **配信先残骸 & キャッシュ & サイトマップ**: 公開サイト出力ディレクトリ・Cloudflare Pages 配信対象から旧 `map.json` と国別 JSON 群が完全消去されること、サイトマップ・リンクウォーカーから `/news/map` が消えることを確認。
4. **旧 URL のリダイレクト（Opus 指摘 #1）**:
   - FastAPI は未知のクエリ `?country=JP` を黙って無視し全件返してしまうため、フロント側で `/news/map` および `/news/latest?country=...` アクセス時は **`/news` へクライアント転送** する。
5. **フロント UI & API クライアント**:
   - 削除: `frontend/src/public/PublicMap.tsx`, `frontend/src/public/PublicMapSection.tsx`
   - 更新: `PublicNewsSite.tsx`（`kind: "map"`, 地図タブ, `<PublicMapSection>` 削除・旧 URL 転送）、`publicNews.ts`, `publicNewsStatic.ts`（`fetchPublicMap`, `PublicMapNode`, `PublicMapResponse` 削除）。
6. **テスト**: `PublicNewsSite.test.tsx`, `tests/unit/` の地図テスト削除＋旧 `/news/map` リダイレクト回帰テスト追加。
7. **文書**: `README.md`・`docs/` の現行仕様記述を更新。
8. **残骸確認（拡張 grep）**: `grep -rn "PublicMap\|fetchPublicMap\|get_public_map\|public/news/map\|/news/map\|map\.json\|_map_cache\|kind: \"map\"" src tests scripts frontend/src config docs AGENTS.md` で履歴文書以外 0 件を確認。

#### 1C. `/news` カテゴリの読み物品質改善（Opus 指摘 #3 反映）
- **4 カテゴリ (`japan`, `vuln`, `incident_breach`, `threat`) と分類境界は今回変更しない**（州知事非常事態宣言等はサイバー攻撃対応なら正当な `incident_breach` であり、まず誤分類率を実測してから判断する）。
- **ホーム面 (`Portal`) の重複抑止（純関数化）**:
  - `Portal` の表示項目割り当て（注目 3 → 新着 6 → 国内 4 → 脆弱性 4 → 侵害・被害 4 → 脅威動向 4）を **描画中のミューテーションなし（純関数）** で重複排除して算出する。
  - **書き出し件数の確保（Opus 指摘）**: 最下段 `threat` は最大 13 件（注目 3 + 新着 6 + 国内 4）が上位枠と重複し得るため、`export_public_site.py` の各カテゴリ書き出し件数が **17 件以上**（現行確認の上、不足なら 20 件へ引上げ）であることを保証する。不足時は重複を戻さず少ないまま表示する。

---

## 2. Track 2：過去データ活用による待機フラグ・判定の段階的前倒し

Opus 監査（論点 #4）の統計的線引きに基づき、**全項目を 3 区分へ厳密再分類** した。

> **裁定プロトコル（全項目共通・Opus 指摘）**:
> - Opus 2 回裁定は独立検証ではないため採用しない。
> - **shadow の判定結果を伏せたブラインド形式** で Opus に裁定させ、**不一致全件＋無作為標本の一部を人間（利用者／運用確認）が確認** する。
> - **配備原則**: 旗の昇格と削除を一括適用しない。同系統の旗は **1 配備 1 つ** とし、`昇格 → 観察 → 旧コード 10 項目削除` の順を守る（特に **A4 と A7 は同時切替禁止**）。

### 区分 1：既存データが現行世代・目的に完全適合し即判定可（4 件 + B3）

| ID | 対象 | 既存データ実測（世代確認済） | 判定・実施要領 |
|---|---|---|---|
| **B3** | `PUBLIC_VICTIM_GATE_SINCE` | 24h 97/110 (88.2%) | PR-1 配備直後に `.env` 設定（検査遅延を監視） |
| **A2** | `PIR_FOCUS_CLAIM_GATE` | `daily_focus_claim_gate_shadow` 411 件 | 不採用確定済・SFT 凍結中 → `open_decisions.md` クローズ＆10 項目削除 |
| **A9** | M13 content gates 3 種（`event_caveat_asof` 37, `ledger_identifier` 35, `summary_event_weekday` 23） | **全 95 件が 12/28〜1/1（現行世代）** | 全 95 件をブラインド裁定し、合格分を順次 `1` 昇格 |
| **A7** | `EVENTNEWS_ISOLATED_MEMBER` | **全 31 件が 12/28〜1/1（現行世代）** | 全 31 件をブラインド裁定し、V23 基準で採否決定（※A4 と同時切替しない） |
| **A1** | `HEALTH_FINDINGS` | 12/28 切替済（4 日経過） | ① 旗の `final` 固定は即実施可。<br>② 旧 heartbeat 削除卒業は **疑似障害注入で `#ops` 通知動作を確認した後** に別 PR で実施 |

### 区分 2：母集団フィルタ・標本サイズ・合格線を厳格化すれば前倒し可（4 件）

| ID | 対象 | 既存データ適合性チェック | 厳格化した標本・合格線 |
|---|---|---|---|
| **A3** | `TRANSLATE_RETAIN_LINES_V2` | 771 件中 330 件は 12/25 以前の旧世代混在 → **`ts >= 2026-12-25` の 441 件のみに限定** | **100 件**（同一記事偏り排除・層別抽出）で誤り **4 件以下** |
| **A5** | `LEDGER_REFRESH_GATE` | **全 233 件が 12/28〜12/31（現行世代一致）** | **全 233 件（または 60 件以上）で誤除外 0 件** |
| **A6** | `SUBJECT_HARM_GATE` | **全 37 件が 12/25〜12/31（現行世代一致）**（`P4-02b` までのつなぎ要否も確認） | **全 37 件で誤除外 0 件** なら暫定採用（上限約 8% 明記） |
| **B2** | `DENIED_DETERMINISTIC_FILL` | `replay_denied_fill.py` が使う `article_entities.victim_org` は後日バックフィル影響の恐れ → **12/28 以降の遮断記事または取得時入力（`title`/`body`）のみに限定** | **74 件以上で誤り 0 件** |

### 区分 3：過去データが不適合・不足のため実稼働の壁時計観察を待つもの（前倒し不可 4 件 + 区分 C 6 旗）

| ID | 対象 | 待期日・条件 | 前倒ししない理由（データ適合性） |
|---|---|---|---|
| **A8** | `CLAIM_SUPPORT_PROBE` | **1/15〜1/31**（`逆` 40 件到達待ち） | **実測で `不明=134 / 支持=85 / 逆=16` と判明**。`逆` が基準 40 件の半分未満しか無く適合率の信頼区間が広すぎるうえ、見落とし率も測れていないため前倒し不適合へ格下げ |
| **B1** | `ALERT_DEMOTION_V2` | **1/8 以降**（7 日実稼働後） | 過去記事は軸の後日付与・更新による情報リークがあり得て、誤降格＝警報見逃しに直結。過去 replay は **欠陥洗い出し専用**、昇格判定は 1/8 以降 |
| **A4** | `EVENTNEWS_MERGE_CLOSURE_RECHECK` | **1/15** | 年末 1 週間の偏りと 30 組の統計的下限不足（24/30 でも下限 63%）、統合連鎖は shadow に出ない |
| **B4** | `P4-02b`（C1〜C7 `article_victims` 実証） | 最低 **14 日〜30 日** の実稼働併走 | **本番 `article_victims` へのバックフィル書込は厳禁（F2）**。隔離 DB でのオフライン replay は欠陥確認として推奨するが、実稼働の遅延・失敗・事象動的変化の代替にはしない |
| **C1** | CSP 強制化 (`Report-Only` → 強制) | 1/8〜1/14（実ブラウザ確認） | PC/スマホ・Safari/Chrome の実操作が必要 |
| **C2** | `HOST_WAIT` | **1/5** | 外部サイトのレート制限・一時エラー応答に依存 |
| **C3** | `JOB_RECOVERY_TIMEOUT_RETRY` / `PIPELINE_TIMEOUT_SLEEP_AWARE`（2 旗） | **1/15** | Mac スリープ復帰・時計ジャンプ事象（12/14〜12/31 で 19 件済、30 日到達待ち） |
| **C4** | `BODY_TRANSLATE_LANE_ONLY` | **2/28** | オンデマンド翻訳の実利用 P95・失敗率が必要 |
| **C5** | `ASSISTANT_ANSWER_CHECK` | 1/31（`chat_answer` 0 件） | チャット実利用の蓄積が必要 |

---

## 3. Track 3：実行順序・検証ゲート・ロールバック手順

### 3A. 実施フェーズ（順序厳守）

```mermaid
flowchart TD
  S1["Step 1 (PR-1): Track 1B 公開安全根治 (F1, F3-F8, M1-M4) + 全公開事象の前後差分目視"]
  S2["Step 2: PR-1 配備 -> bump_public_purge_epoch -> 静的面/写し再書き出し"]
  S3["Step 3 (B3): .env へ PUBLIC_VICTIM_GATE_SINCE 設定 -> 検査遅延監視"]
  S4["Step 4 (PR-2): Track 1A /news/map 10項目削除 + Track 1C Portal 純関数重複抑止"]
  S5["Step 5 (Phase 2a): 即実施 (A2削除 / A1固定 / A7・A9裁定) を系統別・段階適用"]
  S6["Step 6 (Phase 2b): 厳格標本で前倒し判定 (A3 100件 / A5 60+件 / A6 37件 / B2 74+件) + B1 欠陥探しreplay"]
  S7["Step 7 (1/8-1/31): B1・CSP・A4・C群・B4(隔離replay + 実稼働併走) の期日判定"]
  S1 --> S2 --> S3 --> S4 --> S5 --> S6 --> S7
```

### 3B. 共通検証ゲート（全 PR 必須）
- Python: `uv run ruff format --check src tests` / `uv run ruff check src tests` / `uv run mypy src/ tests/` / `uv run pytest tests/unit/gates/` / `KUEBIKO_PG_TESTS=0 uv run pytest tests/unit -n auto --dist loadscope -q`
- Frontend: `cd frontend && npx tsc --noEmit && npx vitest run && npm run test:dead`
- サイズ上限ラチェット（`test_size_ratchet.py`）および `test_public_safe_contract.py`（F1/F3〜F8 の全ケースを追加）を全通過。

### 3C. ロールバック手順
- **PR-1（Track 1B 安全修正）で誤露出・異常が出た場合**:
  1. 直前イメージ `kuebiko:pre-...` へ戻すか PR-1 コミットのみを `git revert` して `./scripts/deploy_app.sh` で即時切戻し（1A/1C と別 PR のため安全層だけ独立で戻せる）。
  2. `docker exec kuebiko python -c "from src.export.public_safety_query import bump_public_purge_epoch; bump_public_purge_epoch()"` で全キャッシュ即破棄し、公開サイト・写しを再書き出し。
  3. 特定記事の緊急遮断は `scripts/purge_public_entity.sh` を使用。
- **B3（`PUBLIC_VICTIM_GATE_SINCE`）で公開記事が過剰遮断された場合**:
  - `.env` の `PUBLIC_VICTIM_GATE_SINCE` を空にして `kuebiko` / `readonly` 再作成で即時切戻し可能（DB 破壊なし）。
- **PR-2（Track 1A/1C）**: 静的 UI・`/map` 削除のみのため PR-2 単独の `git revert` + 再書き出しで復元可能。
- **Phase 2（旗昇格・削除）**: 昇格は `.env` / `runtime_flags.yaml` で即時 `shadow`/`0` へ戻し可能。10 項目削除は昇格後の観察完了後に別 PR で行う。
