# Phase 2 詳細設計書 多角監査レポート (Neon コード/DB 実証 + Opus 第三者監査)

- **監査日**: 2027-01-01
- **対象文書**: [04_phase2_detailed_design.md](04_phase2_detailed_design.md)
- **監査手法**:
  - **Opus (第三者シニアアーキテクト監査)**: ホスト bridge (`scripts/ask_claude.py`, `claude-opus-5-6`) により設計書全文を 6 観点で独立監査。
  - **Neon (実コード・実 PostgreSQL 検証)**: 設計書の仮定と Opus の `【要確認】` 指摘すべてを、本番 PostgreSQL 16 実データおよびソースコード行レベルで突合検証。
- **総合判定**: **条件付き差し戻し (設計書を改訂してから実装へ進む)**。方向性 (抽出時決定論・一次テキスト接地・5+1 フラグ撤去・弱規則分離) は妥当だが、**そのまま実装すると実障害や空振りを起こす設計欠陥が 15 件 (Must-Fix)** 確認された。

---

## 1. 実コード・実 DB で確定した致命的・重要欠陥 (Must-Fix 15 件の統合評価)

### Commit 1 (`event_date` 年欠落決定論解決 + ライブ DB 修復)

| ID | 発見元 | 内容 | 実 DB / コード検証結果 | 改訂方針 |
|---|---|---|---|---|
| **M1** | Opus | §6.3 復元 SQL `WHERE id = id` が恒真で**全行更新**になる記述ミス | 文書バグ確定 | `UPDATE articles SET event_date = %s WHERE id = %s AND event_date = %s` とし、スクリプトに `--restore <csv>` を正式実装する。 |
| **M2** | Opus + Neon | 「12 行修復・8 行保護」が関数の仕様と一致しない | **実 DB 検証で実証**: `no_2025` 12 行のうち **3 行 (`69457`, `70048`, `70094`)** は本文表記が `"Christmas Eve"` であり数値月日 (`12月24日`/`Dec 24`) に一致せず、さらに `70094` は `published_at_source='ingest'`。現設計のままでは **9 行しかヒットせず** `--expected-count 12` で異常終了する。 | (1) 関数仕様に祝日表現 (`Christmas Eve` 等) や月日境界を整理した上で、**ライブ修復は 20 行を目視正解付けした明示 ID 許可リスト + 単一トランザクション内検証 (不一致なら rollback)** に分離する。(2) ランタイム関数は安全側 (`feed`/`post` のみ) を維持し、`ingest` 行は自動補正対象外とする。 |
| **M3** | Opus | 年号ガードの対象テキスト矛盾 & 正常記事の誤ブロック | 確定 (`2026年12月29日配信 12月28日に...` や `Server 2019`、`2000件` で「任意の 4 桁年」ガードが誤停止) | 検査対象を **同一長空白マスク後の `clean_body`** に統一。停止条件は「`parsed.year` の出現」または「該当月日に結び付く**候補年以外の年** (`年`/`/`/`-`/英語年表現)」に限定する。 |
| **M4** | Opus | `published_at_source=None` 許可の穴と naive `datetime` | 確定 (DB の `NULL` は由来不明) | DB 由来・本番配線では `published_at_source in ("feed", "post")` のみ許可 (`None` / `NULL` 拒否)。naive `datetime` (`tzinfo is None`) も拒否する。 |
| **M5** | Opus | 全角数字・数字境界・和暦表記漏れ | 確定 (`２０２５年`、`2月28日` が `12月28日` に部分一致、`December 2` が `December 28` に一致、`'25年`、`令和七年`) | 全ガード前に `unicodedata.normalize("NFKC", body)`。日本語・英語・スラッシュ全パターンに厳密な左右数字境界 `(?<!\d)...(?!\d)` を付与し、短縮年 `'25` / 漢数字和暦もガードへ追加。 |

### Commit 2 (A9-2 `LEDGER_IDENTIFIER_CHECK` 一次テキスト接地 + 汚染 1 件修復)

| ID | 発見元 | 内容 | 実 DB / コード検証結果 | 改訂方針 |
|---|---|---|---|---|
| **M6** | Opus + Neon | `unverifiable` の飽和リスクと `hits=()` による見逃し隠蔽 | **実 DB 検証**: active/dormant の counted evidence 3,859 行中、本文欠損は **17 行 (0.44%) / 11 情勢 (1.08%)** と低く、全面飽和は起きない。しかし Opus 指摘どおり `hits=()` で未支持 ID を捨てると見逃し観測ができず、昇格基準も緩すぎる。 | (1) `unverifiable` でも必ず `unresolved_ids` を返却・ログ出力する。(2) 欠損判定を **`j.evidence` (今回引用) と履歴 (`counted_evidence_ids`) で分離**し、引用証拠の本文が揃っていて履歴だけ欠ける場合は `unsupported_cited` (観測対象) として記録。(3) 昇格条件に判定可能件数 `n >= 30`、`unverifiable` 率上限、合成捏造検出テストを追加。 |
| **M7** | Opus + Neon | 唯一の実例 `s-0d1d43d0227c` の再発を現仕様では防げない | **実 DB 検証で実証**: `s-0d1d43d0227c` は `situations.title` だけでなく **`situation_revisions` の `rev=5〜9` すべての `claim` に `CVE-2019-0748`** が残存。さらに `opened` で `mode=1` が素通しだと初回汚染を防げず、「新旧とも未支持」時の分岐も未定義。 | (1) `claim` に加え `situations.title` (更新・開設時) も検査対象にする。(2) 状態遷移表 (新/旧 × `supported`/`unsupported`/`unverifiable`) を完全定義し、新旧とも未支持なら `mode=1` で改訂保留または ID 汚染フラグを付与。(3) ライブ修復は `situations.title` 修正 + **最新 revision の上書きではなく訂正 revision (`rev=10`) を追記**し、適用前に一次テキストに `CVE-2019-0708` があり `0748` が無いことを必須アサーションにする。 |
| **M8** | Opus + Neon | `original_title` 空時の無条件 `title` fallback が不変条件違反 | **実 DB 検証**: 証拠記事 8,017 件中、`original_title` 空は **317 件** (日本語 `title` 307 件、英語 `title` 10 件 — しかも英語 10 件はすべて `body_len < 100`)。海外記事の LLM 訳 `title` へ自己接地する穴が実在する。 | `original_title` が空のときは、`title` に日本語を含む一次記事 (`feed` が日本語ソース、または `original_title` 非設定の国内記事) のみ fallback し、英語ソースの翻訳済み `title` には fallback しない (安全側に空文字)。 |
| **M9** | Opus | §3.4 の検討文矛盾 & 履歴への弱規則混入 | 確定 (`counted_evidence_ids` は `token`/`nation` 由来でも ACH 引用済み行を含む) | 検討過程の矛盾記述を削除。参照順を (1) `j.evidence` (今回引用) → (2) 強規則履歴 → (3) 弱規則履歴 に分け、弱規則のみで支持された場合は別ログ記録 (`supported_via_weak_only`)。`WEAK_ASSIGNED_BY` は Commit 2 へ前倒し定義する。 |

### Commit 3 (5 フラグ 10 項目撤去 + `tag_line_v2` 常時焼き込み + 文書同期)

| ID | 発見元 | 内容 | 実 DB / コード検証結果 | 改訂方針 |
|---|---|---|---|---|
| **M10** | Opus + Neon | `gate_register.py` に shadow の B1 を誤登録 & B1 回帰テスト不足 | **実コード検証**: `src/cti/alert_demotion.py` の関数名は `maybe_demote_alert` であり、しかも `ALERT_DEMOTION_V2=shadow` のため本番抑止は未稼働 (`law_enforcement_gate` のみ常時稼働)。また回帰テストが抽出失敗ケース (`victim_orgs=[]` 等) を未網羅。 | (1) `gate_register.py` の `Step.ARTICLE_SUMMARY.wrong_subject` は稼働中防御 (`src.cti.claimed_only_guard:enforce_claimed_only_routing` または `NotApplicable` / shadow 注記付き `maybe_demote_alert`) と実態を一致させ、文書上も「A6 も shadow だったため移行期は既存空白が継続、B1 昇格時に埋める」と正直に記載。(2) 回帰テストに `victim_orgs=[]` / `country=None` / 匿名被害 / 海外子会社 / `confidence != confirmed` で `KEEP_ALERT` になる 5 ケースを追加。(3) B1 の `01-08` 昇格判定条件に「標本不足時は延長」を明記。 |
| **M11** | Opus | 独立 revert 不可・Commit 3 に挙動変更 (`tag_line_v2`) と撤去が混在 | 確定 (Commit 3 が Commit 1 関数を参照し、`tag_line_v2` と 5 フラグ撤去が 1 コミットに混在) | **5 コミット構成に分割**: `tag_line_v2` 常時焼き込み + `code_line_v2`/フラグ撤去 (A3) を独立コミットにし、ロールバック手順に「逆順 revert (新 → 旧)」を明記する。 |

### Commit 4 (A5 `LEDGER_REFRESH_GATE` 10 項目撤去 + 弱規則の `reopen` / `rehydrate` 分離)

| ID | 発見元 | 内容 | 実 DB / コード検証結果 | 改訂方針 |
|---|---|---|---|---|
| **M12** | Opus (`【要確認】`) + Neon | dormant への弱割当記事が `already` に吸い込まれ「再開も新規開設もされず消える」 | **実コード検証で確定**: `stateful.py:1277` `already = store.assigned_article_ids()` は `situation_evidence` 全行を返すため、dormant 情勢へ弱割当 (`token`/`nation`) された記事は `unassigned` に入らず**新規情勢開設の候補から永久脱落**する。 | 弱規則 (`token`/`nation`) が `dormant` 情勢に一致した場合、**`refresh_ledger_assignments` では `dormant` 情勢に対して弱規則割当を書かない** (`active` 情勢のみに限定する)! これにより、(1) `dormant` の誤 `reopen` がゼロになり、(2) 記事は `already` に入らず定時 `build_estimate_stateful` の `_apply_assign_gate` (埋込確認) または新規開設 `detect-new` で正しく評価される! **M12・M13 を一挙に同時解決する最も綺麗な構造解。** |
| **M13** | Opus (`【要確認】`) + Neon | ACH 本経路 (`unread_evidence` → `L2008`) の抜け穴と `deferred` の矛盾 | **実 DB + コード検証で完全実証**: (1) 12/25 以降の弱規則 `reopen` 25 件は **25/25 (100%) が `refresh_ledger_assignments` の `新着証拠の割当により dormant から再活性化`** だった (ACH 側 0 件)。(2) 一方 `stateful.py:1335` の `unread_evidence` が `dormant` を読むため、dormant へ弱割当を残すと次回の定時 ACH (`L2008`) で結局 `active` 化してしまう抜け穴が実在した。(3) `deferred` (`L1407`) は `_apply_assign_gate` (埋込確認) を通過済みであり、埋込確認済みの割当を弱扱いするのは矛盾。 | M12 の解 (`refresh` では `dormant` への弱規則割当を書かない) に加え、`unread_evidence` でも `dormant` は強規則未読のみ返す二重防御を入れる。また `build_estimate_stateful` で `_apply_assign_gate` (埋込確認) を通過した `deferred` 割当は確認済みとして扱い、`touch_situation` を許可する。 |
| **M14** | Opus (`【要確認】`) + Neon | `last_evidence_at` 非更新による active 情勢の大量休眠リスク | **実 DB 検証で重大事実が判明**: 現行 `active` の `event` 情勢 567 件のうち、最後の強規則証拠が 30 日超前かつ弱規則のみで延命されてきた情勢が **99 件 (17.5%)** 存在する (`standing` 10 件は `_sweep_lifecycle` L406 で除外済み・強規則も 0 件超過で完全安全)。このまま `active` の `last_evidence_at` 更新を止めると、**デプロイ直後の次期 sweep で最大 99 件が一斉休眠する**。 | **段階導入にする**: Commit 4 では (1) `dormant` への弱割当禁止 (誤 `reopen` 根治) と (2) `evidence_items` / `unread_evidence` / `evidence_article_ids` の強規則優先ソート (200 件窓押し出し根治) を先に実装し、**`active` 情勢の `last_evidence_at` 延命停止は 99 件の中身 (真に継続中の情勢 vs 弱規則ノイズ延命のゾンビ情勢) を事前点検・スナップショット取得してから別判定**にする! |
| **M15** | Opus (`【要確認】`) + Neon | 弱規則 → 強規則への昇格が `record_assignment` で捨てられる | **実コード検証で確定**: `situation_store.py:539-544` の `record_assignment` は既存行があれば即 `return False` で何もしないため、先に `token` で入った記事が後で `anchor` / `seed` に一致しても永久に `token` のまま残る。 | `record_assignment` で既存行が `WEAK_ASSIGNED_BY` かつ新規 `assigned_by` が強規則のときは `UPDATE situation_evidence SET assigned_by = ?` で昇格させる (強 → 弱への降格は絶対にしない)。 |

---

## 2. 追加で実コード・実 DB 確認した Should-Fix 項目

- **本番 `.env` と DB `app_config_versions` (`model_tiers`)**:
  - `.env` に撤去対象 6 フラグの設定なし (`0 件`)。
  - `app_config_versions` (`model_tiers` 最新 5 版 v58〜v62) に `subject_harm_judge` の記載なし (`has_shj = f`) → 撤去による設定読込破損なし。
- **`src/cti/translate_retain_rules.py` の `_is_tag_line`**:
  - 実コード (L131–151) を確認済み。既に「`:` を含む行は `False`、先頭小文字、30 文字以上、4 要素以上、要素あたり最大 6 語・平均 3 語以下、文末記号なし、stopword (`is/are/and/that/...`) 禁止、小文字開始率 80% 以上」の厳格条件を備えているため、Opus 懸念の「`Tags:` の後に本文が続く段落」「普通の短い英文」は既に弾かれる設計。否定テストを追加して仕様を固定する。
- **`src/eventnews/mixed_signal.py`**:
  - 呼び出し元は `src/eventnews/runner.py` と `tests/unit/test_eventnews_isolated_member.py` のみ → A7 撤去でファイルごと完全削除可能。
- **Commit 2 クエリ順・複数行統合・部分本文**:
  - `claim` / `title` に `STRICT_KINDS` ID が 0 件なら DB クエリ自体をスキップする (短絡をクエリ前へ移動)。
  - 同一 `article_id` の複数行は全行の一次テキストを結合して照合。
  - 本文最小長 (`len(raw_body.strip()) < 100` 等) を `has_body` 判定に考慮し、ペイウォール冒頭切れでの誤 `unsupported` を防ぐ。
- **Commit 4 SSoT・許可リスト・`dup_rescue`・段階デプロイ**:
  - SQL 優先順位式は `STRONG_ASSIGNED_BY` 許可リスト (`seed`, `anchor`, `standing`, `standing_declarative`, `llm`, `dup_rescue`) から定数生成し、未知値や `NULL` を安全側 (下位) に置く。
  - `claim_dup` マージは `dup_rescue` 一括上書きではなく既存 `assigned_by` の整合を見直す (M13 の埋込確認済み扱いと統合)。
  - **段階デプロイ**: Commit 1〜3 (+ A3 分離) を先に出して安定確認し、その後 Commit 4 を出すことで A9-2 の `shadow` 観測ノイズ混入を防ぐ。PostgreSQL 結合テスト (`KUEBIKO_PG_TESTS=1`) も必須検証に追加する。

---

## 3. 推奨する改訂後の実装構成 (5 コミット + 段階デプロイ)

Opus 監査 M1〜M15 および Neon 実証結果をすべて反映すると、以下の **5 コミット** が最も安全でクリーンな構成となる:

1. **Commit 1**: `event_date` 年欠落決定論解決 (M1〜M5 完全反映: NFKC・数字境界・`clean_body` 統一・`feed/post`+tz-aware 必須・祝日/回顧語整理・`--restore <csv>`・20 行目視正解リスト付き修復スクリプト)
2. **Commit 2**: A9-2 `LEDGER_IDENTIFIER_CHECK` 一次テキスト接地化 + 3 値+細分化判定 (M6〜M9 完全反映: `WEAK_ASSIGNED_BY` 前倒し定義・`title` も対象・`unresolved_ids` 常時記録・引用/履歴欠損分離・`original_title` 言語条件付き fallback・`s-0d1d43d0227c` は訂正 revision 追記)
3. **Commit 3a**: A3 (`TRANSLATE_RETAIN_LINES_V2`) `tag_line_v2` 常時統合 + `code_line_v2`/フラグ撤去 (M11 独立 revert 可能化 + 否定テスト追加)
4. **Commit 3b**: 4 フラグ (A6 / A7 / A9-1 / A9-3) 10 項目撤去 + 拡張回帰テスト (M10 反映: `victim_orgs=[]` 等 5 境界ケース + `gate_register` の実態整合) + North Star 文書同期
5. **Commit 4 (段階デプロイ第 2 波)**: A5 (`LEDGER_REFRESH_GATE`) 10 項目撤去 + 弱規則構造分離 (M12〜M15 完全反映: **`refresh` で `dormant` へ弱規則割当を書かない**、`unread_evidence` 二重防御、`record_assignment` の弱→強昇格、`STRONG_ASSIGNED_BY` 許可リスト優先ソート、`active` 99 件の一斉休眠は事前点検後に別判断)

---

## 4. v2 再監査 (Opus 審査) と v2.1 への最終反映 (R1〜R4・S1〜S7)

v2 設計書に対して Opus による再審査を実施した結果、**M1〜M4・M6・M9〜M11・M14・M15 はすべて OK (Commit 3a・3b は Must-Fix 0 件)** となり、残った局所 Must-Fix 4 件 (R1〜R4) および Should-Fix 7 件 (S1〜S7) を実コード検証の上で **v2.1 (`04_phase2_detailed_design.md`) へ全件反映**した:

| ID | 対象 | 指摘の核心 | v2.1 での確定修正 |
|---|---|---|---|
| **R1** | Commit 1 (M5) | `2025-12-24` 等の完全日付が `matches` 外となり、離れた年なし月日で誤書換えされる穴 | 月日マッチ前に `clean_body` 全体へ 7 種の完全日付 (他年結合) 独立スキャンを先行配置 + 必須テスト 7 種追加。 |
| **R2** | Commit 2 (M8) | `[ぁ-んァ-ヶ一-龥]` が中国語記事や漢字 1 語混入の英語記事に一致する穴 | 漢字を外し **`[ぁ-んァ-ヶ]` (かな) 10 文字以上** に厳格化 + 中国語/英語/日本語 3 ケースの必須テスト追加。 |
| **R3** | Commit 4 (M12/13) | 既存・休眠遷移済みの `dormant × 非強規則 × 未読` 行が `already` と新 `unread_evidence` の間で消失する穴 | `SituationStore.assigned_article_ids()` (`situation_store.py:859`) から `dormant ∧ read_at IS NULL ∧ assigned_by NOT IN (STRONG_ASSIGNED_BY)` を除外し、`_apply_assign_gate` / `detect-new` への到達性と `record_assignment` 昇格を担保。`refresh` 側も `by not in STRONG_ASSIGNED_BY` へ統一。 |
| **R4** | Commit 2 (M7) | 状態遷移表の未定義 4 組合せ + `prev.claim` の参照集合未定義 | 全組合せを遷移表へ追記し、`prev.claim` も `new` と同一の 3 層証拠集合で評価すると明記。 |
| **S1〜S7** | 全般 | 年始 `2027-12-28` 救済 (`parsed.year != ref_date.year` 削除)・dry-run 差 300 日条件・`rev=9` 前提と偽 ID 非混入 `delta_note`・`#ops` 凍結監視・否定テスト実効性・コミット別 grep | 全 7 件を v2.1 へ反映済。 |

### 最終承認状態

- **Opus 再審査結論**: 全体の再審査は不要。R1〜R4 の設計反映 + 各必須テストの緑確認をもって **第 1 波 (Commit 1・2・3a・3b) および第 2 波 (Commit 4) の実装着手可**。
