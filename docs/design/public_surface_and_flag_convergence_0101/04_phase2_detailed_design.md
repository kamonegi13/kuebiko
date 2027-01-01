# Phase 2 収束・構造是正 詳細設計書 v2.1 (5 コミット + 段階デプロイ実装仕様)

> **[クローズ / 統合済 — 2027-01-01]**: 本設計書の 5 コミット＋2 波段階デプロイ（`77082875`..`d113d518`）およびライブ DB 2 件修復はすべて完了済。以降の本番追跡（`ALERT_DEMOTION_V2`・`LEDGER_IDENTIFIER_CHECK`・`HEALTH_FINDINGS`・`DENIED_DETERMINISTIC_FILL`・M14 `active` 99 件）は唯一の統合マスター計画 [04_master_worklist_by_phase.md](../north_star_master/04_master_worklist_by_phase.md) へ移管済。本書は実装記録として凍結する。

- **作成日**: 2027-01-01 (v1 → v2: M1〜M15 反映 / v2 → v2.1: Opus 再監査 R1〜R4・S1〜S7 全件反映済)
- **対象ブランチ**: `main` (直前コミット: `a6e8bbe0` PR-3a `PIR_FOCUS_CLAIM_GATE` 10 項目撤去)
- **根拠文書**:
  - [02_phase2_adjudication_report.md](02_phase2_adjudication_report.md) (Opus ブラインド裁定 36 件)
  - [03_phase2_opus_third_party_audit.md](03_phase2_opus_third_party_audit.md) (Opus 裁定監査)
  - [05_phase2_design_audit_neon_opus.md](05_phase2_design_audit_neon_opus.md) (v1 に対する Neon + Opus 多角監査・M1〜M15)
  - [00_overview.md](../north_star_master/00_overview.md) (North Star 憲法)
  - [03_detail_phase2_3_4_models_and_convergence.md](../north_star_master/03_detail_phase2_3_4_models_and_convergence.md) (Phase 2〜4 収束設計)

---

## 0. 全体構成 (5 コミット・2 波段階デプロイ)

v1 監査 (M11・段階デプロイ指摘) を踏まえ、挙動変更 (`tag_line_v2`) とフラグ撤去を分離し、かつ A9-2 の `shadow` 観測に Commit 4 の証拠集合変化が混入しないよう **5 コミット・2 波デプロイ** に整理する。

| 波 | Commit | 優先度 | 主目的 | North Star 整合 | ライブ DB 修復 |
|---|---|---|---|---|---|
| **第 1 波** | **Commit 1** | P0 | `event_date` 年欠落の抽出時決定論解決 (`summary.py` / `briefing.py`) | 契約 #2 (`EVENT_TS_EXPR`) 保護 | 20 行全件目視正解表に基づく **16 行のみ** 修復 (歴史 4 行厳密保護) |
| **第 1 波** | **Commit 2** | P0 | A9-2 (`LEDGER_IDENTIFIER_CHECK`) 一次テキスト接地 + 細分化状態遷移 + `WEAK_ASSIGNED_BY` 前倒し定義 | 目標 O4 (捏造 ID 0%) | `s-0d1d43d0227c` タイトル修正 + **訂正 revision 追記** |
| **第 1 波** | **Commit 3a** | P1 | A3 (`TRANSLATE_RETAIN_LINES_V2`): `tag_line_v2` 常時統合 + `code_line_v2`/フラグ撤去 (独立 revert 可能) | 翻訳品質維持・フラグ削減 | なし |
| **第 1 波** | **Commit 3b** | P1 | 4 フラグ (A6 / A7 / A9-1 / A9-3) 10 項目撤去 + 境界回帰テスト + North Star 文書同期 | 契約 #4・#8 整合、`gate_register` 実態一致 | なし |
| **第 2 波** | **Commit 4** | P1 | A5 (`LEDGER_REFRESH_GATE`) 10 項目撤去 + 弱規則の `dormant` 割当分離・弱→強昇格・強優先読み出し | 目標 O4 (台帳証拠保護・記事非消失) | なし (`active` 99 件の一斉休眠は本波から除外し別途点検) |

### 今回意図的に据え置く項目 (変更しない)

| フラグ | 現在状態 | 次期判定期日 | 理由 |
|---|---|---|---|
| **B1 (`ALERT_DEMOTION_V2`)** | `shadow` | `2027-01-08` (標本不足時は延長) | L1 `article_victims` 駆動。A6 誤降格 7 件で 7/7 `KEEP_ALERT` を確認済だが、n=7 の片側 95% 上限は約 35% のため本番 shadow で実標本を蓄積してから昇格判定する (M10)。 |
| **A1 (`HEALTH_FINDINGS`)** | `judging` (`code_default='1'`) | `2027-01-11` | `test_flag_governance.py` の `final` 二値トグル増加禁止ラチェットに従い、合成障害注入で `#ops` 通知確認後に旧 heartbeat + フラグを同時撤去。 |
| **B2 (`DENIED_DETERMINISTIC_FILL`)** | `shadow` | `2027-01-17` | 厳密 `victim_orgs=[]` 標本で 19/19 (100%) だが `n=19 < 30`。 |

### 絶対に触らない既存未コミットファイル

- `config/cti/actor_aliases.yaml` (`git status` で既存 dirty。絶対に編集・`git add` しない。デプロイ時は `git diff config/cti/actor_aliases.yaml | shasum -a 256` をログに記録する)

---

## 1. 課題 × 現行本番防御策 台帳 (Opus 監査 Q3-1 / M10 対応)

A6 や A5 は元々 `shadow` だったため、撤去によって稼働中防御が減るわけではない。移行期に残る既存の空白は正直に「移行期・未稼働 (shadow)」と明記する。

| 課題クラス | 撤去施策 | 稼働中の本番防御策 (Active) | 移行期・次段の防御策 (Shadow / Planned) | 空白・残余リスクの正直な評価 |
|---|---|---|---|---|
| **E1: 日本 `#alert` 誤報 (他社被害・言及のみ)** | A6 (`SUBJECT_HARM_GATE`, shadow) | `triage` ルーブリック + `law_enforcement_gate` (常時) + `denied_body_grounding` (否定語接地) | **B1 (`ALERT_DEMOTION_V2`, shadow → `01-08` 判定、標本不足時は延長)** + **B2 (`DENIED_DETERMINISTIC_FILL`, shadow → `01-17`)** | A6 も shadow だったため、主題被害判定の本番空白は移行期に継続する (`gate_register.py` は `Missing(...)` で正直に宣言)。B1 昇格で埋める。 |
| **事象時刻 (`event_date`) の年欠落** | A9-3 (`SUMMARY_EVENT_DATE_CHECK`, 曜日検査) | **Commit 1: `resolve_missing_year_event_date`** + `apply_source_rule_event_date` + `EVENT_TS_EXPR` | なし (抽出時決定論で完結) | A9-3 は曜日不一致検査であり年欠落解決とは別機能 (37.5% で悪化させたため撤去)。年欠落は Commit 1 で根本対処する。 |
| **台帳の捏造識別子 (CVE 1 桁誤り等)** | なし (A9-2 を修理して維持) | `CLAIM_SUPPORT_PROBE` + `excerpt_is_supported` | **Commit 2: A9-2 (`LEDGER_IDENTIFIER_CHECK`, shadow)** → 第 2 波デプロイ後 7 日観測 + `n >= 30` で `1` 昇格判定 | 実 DB 全 158 情勢中 1 件 (0.6%) のみ汚染。一次テキスト限定接地と `title` 検査追加で再発を捕捉する。 |
| **台帳の弱規則 `reopen` 汚染・証拠押し出し** | A5 (`LEDGER_REFRESH_GATE`, shadow) | **Commit 4: `refresh` で `dormant` へ弱割当を書かない** + `unread_evidence` 二重防御 + 強規則優先ソート + `build_estimate_stateful` 側 `_apply_assign_gate` + `StrongAnchorRun` | `active` 99 件の弱規則延命問題は事前点検後に別判断 | 弱規則 `reopen` 25 件の 100% が `refresh` 由来。`dormant` へ弱割当を書かないことで記事消失 (M12) と `unread_evidence` 抜け穴 (M13) を同時根治する。 |
| **EventNews 異事象混入** | A7 (`EVENTNEWS_ISOLATED_MEMBER`, shadow) | `pair_judge_v3` (ML) + `eventnews_merge_undo` + `v8_gate` | **P4-04**: 3 値関係分類 (`same_incident` / `related_campaign` / `unrelated`) | A7 は 91.7% FP で不採用。 |
| **EventNews 暫定値・時点表現** | A9-1 (`EVENTNEWS_CAVEAT_ASOF`, shadow) | `EVENTNEWS_SUPERSEDE` + `v8_gate` | なし (生成後書換えを禁止) | A9-1 は 6/37 で日本語破壊・改善 0。 |
| **本文翻訳の原文エコー誤弾き** | A3 (`code_line_v2` + フラグ) | **Commit 3a: `_is_tag_line` 常時統合** + `retainable_head_kind` + `TRANSLATE_FIDELITY_GATE=ident` | なし (YAGNI: `code_line_v2` は週 14 件・FP 14%) | `tag_line_v2` は 70/70 (100%) で無害有効。 |

---

## 2. Commit 1 詳細設計: 抽出段階の `event_date` 年欠落決定論解決 + 16 行安全修復

### 2.1 関数仕様 (`src/pipeline/summary.py`) — M3・M4・M5・Should-Fix 完全反映

```python
_TRUSTED_PUBLISHED_SOURCES: frozenset[str] = frozenset({"feed", "post"})

def resolve_missing_year_event_date(
    event_date: str | None,
    precision: str,
    *,
    body: str,
    published_at: datetime | None,
    published_source: str,
    published_is_placeholder: bool = False,
) -> tuple[str | None, bool]:
    """本文に年号なしの月日/祝日があり、LLM が年を誤補完した場合に決定論で補正する。

    Returns:
        (resolved_event_date, was_corrected)
    """
```

#### 前提・安全ガード (1 つでも不成立なら `(event_date, False)` を返す)

1. **入力型・精度・由来 (M4)**:
   - `event_date` は `YYYY-MM-DD` 形式かつ `precision == "day"`。
   - `body` が非空。
   - `published_at` が非 `None` かつ **timezone-aware (`published_at.tzinfo is not None`)** — naive `datetime` は無条件拒否。
   - `published_is_placeholder` が `False`。
   - `published_source.strip().lower() in _TRUSTED_PUBLISHED_SOURCES` (`"feed"` または `"post"` のみ。空文字・`None`・`"ingest"` はすべて拒否)。
2. **基準日と候補日の算出 (S1 反映: 年始 `2027-12-28` 等の未来側誤りも対象)**:
   - `ref_date = published_at.astimezone(JST).date()`、`max_date = ref_date + timedelta(days=1)` (純粋関数として決定性を維持)。
   - `parsed = date.fromisoformat(event_date)`。
   - **候補日 `cand`**:
     - `cand_year = max_date.year` で `(cand_year, parsed.month, parsed.day)` を構成 (2/29 の非閏年で `ValueError` が出たら即 `(event_date, False)`)。
     - `cand > max_date` なら `cand_year -= 1` で再構成 (例: `ref_date = 2027-01-01`, `12-28` → `2026-12-28`)。
     - **`cand == parsed` なら補正不要で `(event_date, False)`** (`parsed.year != ref_date.year` 条件は置かない — 2027 年 1 月の記事に LLM が `2027-12-28` を出力した場合も `cand = 2026-12-28 != 2027-12-28` として正しく救済するため)。
     - `abs(cand.year - parsed.year)` が `1` または `2` の範囲内であること。
3. **NFKC 正規化と同一長空白マスク (`clean_body` 統一 — M3・M5)**:
   - 最初に `norm_body = unicodedata.normalize("NFKC", body)` を行う (全角 `２０２５年`・`１２月２８日`・全角スペースを統一)。
   - `clean_body = _mask_non_date_years(norm_body)`: 以下のトークンを**同じ文字数の空白 `" " * len(m.group(0))`** に置換 (オフセット保存により近傍距離計算がズレない):
     - `CVE-\d{4}-\d{4,}` (大小無視)
     - `https?://\S+`
     - `(?:©|\(c\)|copyright)\s*(?:\d{4}\s*[-–]\s*)?\d{4}` (大小無視)
   - **以降の全ガードは `clean_body` のみを参照する** (生本文との二重規則・矛盾を廃止)。
4. **独立した完全日付 (明示他年) 先行検査 (R1 必須修正)**:
   - 月日マッチ収集の**前に**、`clean_body` 全体に対して「同じ `(parsed.month, parsed.day)` に **候補年 (`cand.year`) 以外の明示年** が付いている完全日付表記」を独立スキャンする。**1 件でも検出されたら即 `(event_date, False)` を返し補正しない** (離れた本文の年なし月日に引っ張られて歴史日付を書き換える事故を完全に防ぐ):
     - `Y-M-D` / `Y/M/D`: `(?<!\d)((?:19|20)\d{2})[/-]0?{m}[/-]0?{d}(?!\d)`
     - `Y年M月D日`: `(?<!\d)((?:19|20)\d{2})\s*年\s*0?{m}\s*月\s*0?{d}\s*日(?!\d)`
     - `M/D/Y` / `D/M/Y`: `(?<!\d)0?{m}[/-]0?{d}[/-]((?:19|20)\d{2})(?!\d)` および `(?<!\d)0?{d}[/-]0?{m}[/-]((?:19|20)\d{2})(?!\d)`
     - `Month D[th][,] Y`: `\b{MonthPattern}\.?\s+{d}(?:st|nd|rd|th)?(?:\s*,\s*|\s+)((?:19|20)\d{2})(?!\d)` (カンマあり/なし両対応)
     - `D [of] Month[,] Y`: `(?<!\d){d}(?:st|nd|rd|th)?\s+(?:of\s+)?{MonthPattern}\.?(?:\s*,\s*|\s+)((?:19|20)\d{2})(?!\d)`
     - 祝日名 + 年: `(?:christmas\s+eve|christmas\s+day|new\s+year['’]?s\s+eve)\s*,?\s*((?:19|20)\d{2})(?!\d)` および `((?:19|20)\d{2})\s*年?\s*(?:の)?(?:クリスマスイブ|クリスマス当日|大晦日)`
     - 短縮年・和暦結合: `'(?P<yy>\d{2})\s*年\s*0?{m}\s*月\s*0?{d}\s*日` および `(?:令和|平成|昭和)\s*(?:\d+|[一二三四五六七八九十元]+)\s*年\s*0?{m}\s*月\s*0?{d}\s*日`
5. **年号なし月日・祝日マッチ検出 (厳密左右数字境界 — M5 & 祝日対応)**:
   - `clean_body` から `(parsed.month, parsed.day)` に対応する年号なし出現スパン `matches: list[tuple[int, int]]` を収集:
     - 日本語: `(?<!\d){m}\s*月\s*{d}\s*日(?!\d)`
     - 英語 (月先): `\b{MonthPattern}\.?\s+{d}(?:st|nd|rd|th)?\b(?!\d)`
     - 英語 (日先): `(?<!\d){d}(?:st|nd|rd|th)?\s+(?:of\s+)?{MonthPattern}\b`
     - スラッシュ/ハイフン: `(?<![\d/-])0?{m}[/-]0?{d}(?![\d/-])`
     - 固定祝日表現 (`(12, 24)` = `christmas eve`/`クリスマスイブ`、`(12, 25)` = `christmas day`/`クリスマス当日`、`(12, 31)` = `new year's eve`/`大晦日`)
   - `matches` が 0 件 (本文非接地) → `(event_date, False)`。
6. **近傍ガード (回顧語・他年・曜日 — M3・S2)**:
   - 各マッチスパン `(s, e)` について前後ウィンドウ `win = clean_body[max(0, s - 40) : min(len(clean_body), e + 40)]` を検査:
     - **近傍他年結合**: `win` 内に `cand.year` 以外の年が日付表現 (`(?:19|20)\d{2}\s*[年/-]` / `,\s*(?:19|20)\d{2}(?!\d)` / `'\d{2}\s*年` / 和暦) で出現する場合はそのマッチを除外。
     - **回顧語ガード**: 前後 ±35 文字に `昨年|前年|去年|一昨年|1年前|2年前|last year|a year ago|one year ago|a year earlier|previous year|prior year|last\s+{MonthPattern}` がある場合は、1 月公開 (`ref_date.month == 1`) で「昨年/前年/去年」＋ 12 月 (`cand.year == ref_date.year - 1`) が一意確定する場合を除き除外。
     - **曜日不一致ガード (S2 反映)**: 前後 ±25 文字に明示的な曜日 (`Monday`..`Sunday` / `(月)`..`(日)` / `月曜日`..`日曜日`) があり、その曜日が **`cand.weekday()` と不一致** の場合は、(`parsed.weekday()` と一致するかどうかに関わらず) 安全側に倒し即 `(event_date, False)` で無変更とする。
   - **採否決定**: 上記ガードを通過した年欠落マッチが 1 件以上ある場合のみ `(cand.isoformat(), True)` を返す。
   - **必須テスト (R1)**: 上記 7 種の完全日付表記それぞれと、離れた位置の年なし `December 24` を併記した本文がすべて `(event_date, False)` で保護されること、および `2027-01-01` 公開記事の `2027-12-28` → `2026-12-28` 補正テスト (S1) を `tests/unit/test_event_date_year_resolution.py` へ必ず含める。
   - **ファイル配置**: 関数は `src/pipeline/event_date_year.py` (新規小モジュール) に置き、`src/pipeline/summary.py` から re-export + `_normalize_temporal` 呼び出しとする (`summary.py` の肥大化防止)。

### 2.2 呼び出し配線 (`src/pipeline/briefing.py` & `src/pipeline/summary.py`)

- `src/pipeline/briefing.py:1149-1156`:
  - `Article` dataclass (`src/tools/article_model.py:71-74`) の実属性名は **`article.published_source`** と **`article.published_is_placeholder`** (v1 の `article.published_at_source` 誤記を修正)。
  - `_normalize_temporal` に `body=body_text`, `published_at=article.published`, `published_source=article.published_source`, `published_is_placeholder=article.published_is_placeholder` を渡す。
  - `_normalize_temporal` 内で `raw_date` の ISO 正規化 → `precision` 判定 (`day` のみ) → `resolve_missing_year_event_date` → 既存の未来クランプ (`_ref_date`) の順に実行する。
  - `briefing.py:1150` の `_ref_date` は既存どおり `_ref_dt.astimezone(JST).date() + timedelta(days=1)` へ統一し、補正直後に未来クランプで `None` になる不整合を防ぐ。
- **派生データへの影響確認**: `articles.event_date` は `articles` テーブルにのみ保存され (`pg_schema.py:79`)、`event_items` や `situation_evidence` へコピー保持されていないため、DB 更新後に別テーブルの再計算は不要 (`export_public_site` 次回毎時実行で自然に反映される)。

### 2.3 20 行全件目視正解表 & ライブ DB 修復スクリプト (`scripts/repair_event_date_year_off_by_1.py`) — M1・M2 完全反映

本番 PostgreSQL の `event_date LIKE '2025-12-%' AND created_at >= '2026-12-20T00:00:00Z'` 全 20 行を目視確認した結果、**歴史的正当 4 行・汚染修復対象 16 行** と確定した (v1 の「12/8」分類は `69553`, `69763`, `70051`, `70112` の 4 行を見落としていたため訂正):

| 判定 | DB `id` | `published_at` | `src` | `prec` | 現行 `event_date` | 正解 `event_date` | 根拠 (目視確認済) |
|---|---|---|---|---|---|---|---|
| **保護 (4 行)** | `67671` | `2026-12-22` | `feed` | `month` | `2025-12-01` | 変更なし | *"The indictment, returned in December 2025"* |
| **保護** | `67848` | `2026-12-22` | `ingest` | `day` | `2025-12-17` | 変更なし | *"Dated Dec. 17, 2025, the indictment..."* |
| **保護** | `68756` | `2026-12-25` | `feed` | `day` | `2025-12-16` | 変更なし | *"added in a commit on December 16, 2025"* |
| **保護** | `68913` | `2026-12-26` | `feed` | `day` | `2025-12-18` | 変更なし | *"released on December 18, 2025"* |
| **修復 (16 行)** | `69010` | `2026-12-27` | `feed` | `day` | `2025-12-24` | `2026-12-24` | *"on the evening of December 24"* (2026) |
| **修復** | `69343` | `2026-12-28` | `feed` | `day` | `2025-12-27` | `2026-12-27` | *"On December 27, Google DeepMind unveiled"* |
| **修復** | `69456` | `2026-12-28` | `feed` | `day` | `2025-12-24` | `2026-12-24` | *"began on December 24"* / Christmas Eve 2026 |
| **修復** | `69457` | `2026-12-28` | `feed` | `day` | `2025-12-24` | `2026-12-24` | *"detected on Christmas Eve"* (2026) |
| **修復** | `69553` | `2026-12-29` | `feed` | `day` | `2025-12-24` | `2026-12-24` | *"研究人員於12月24日揭露"* (2026-12-24 公開; 本文中の 2025年12月 は潜伏開始月) |
| **修復** | `69649` | `2026-12-29` | `feed` | `day` | `2025-12-24` | `2026-12-24` | *"on Thursday, 24 December"* (2026-12-24 は木曜!) |
| **修復** | `69763` | `2026-12-25` | `post` | `day` | `2025-12-23` | `2026-12-23` | *"12 月 23 日傍晚"* (2026; `2025 年 7 月` は別段落の過去事例) |
| **修復** | `70000` | `2026-12-29` | `feed` | `day` | `2025-12-07` | `2026-12-07` | *"import worker on December 7"* (2026) |
| **修復** | `70016` | `2026-12-29` | `feed` | `day` | `2025-12-24` | `2026-12-24` | *"on Christmas Eve"* / *"since December 24"* (2026) |
| **修復** | `70048` | `2026-12-29` | `feed` | `day` | `2025-12-24` | `2026-12-24` | *"On Christmas Eve and Christmas Day"* (2026) |
| **修復** | `70051` | `2026-12-29` | `feed` | `day` | `2025-12-24` | `2026-12-24` | *"deal signed on Dec. 24th"* (2026; `May 2025` は別段落) |
| **修復** | `70094` | `2026-12-29` | `ingest` | `day` | `2025-12-24` | `2026-12-24` | *"Christmas Eve Breach"* (2026; `ingest` 由来のためランタイム非対象だが目視確定) |
| **修復** | `70112` | `2026-12-29` | `feed` | `day` | `2025-12-24` | `2026-12-24` | `70051` と同一事案 *"deal signed on Dec. 24th"* (2026) |
| **修復** | `70250` | `2026-12-29` | `feed` | `day` | `2025-12-29` | `2026-12-29` | *"By Tuesday, December 29"* (2026-12-29 は火曜!) |
| **修復** | `70502` | `2026-12-30` | `feed` | `day` | `2025-12-27` | `2026-12-27` | *"on Sunday, December 27"* (2026-12-27 は日曜!) |
| **修復** | `70714` | `2026-12-31` | `feed` | `day` | `2025-12-30` | `2026-12-30` | *"received the demand on December 30"* (2026) |

#### スクリプト仕様 (`scripts/repair_event_date_year_off_by_1.py`)

- **3 モード**: `--dry-run` (既定) / `--apply` / `--restore <csv_path>` (M1)。
- **許可リスト + 追加発生行の分離 (M2・S1・S2)**:
  - 上記 16 行の `(id, expected_old, expected_new)` を明示的な固定許可リストとして持つ (`--apply` は許可リストと DB 実値が**全件完全一致**したときのみ適用。1 件でも不一致なら即 abort)。
  - `--dry-run` では (1) 全 20 行に対する `resolve_missing_year_event_date` の判定結果を表示 (S2: 期待値との突合・`69553` の挙動確認) し、(2) デプロイまでに新規発生した `ABS(published_at::date - event_date::date) >= 300 AND created_at >= '2026-12-01T00:00:00Z'` (S1: 2027 年 1 月記事に付いた `2026-01-01` も捕捉) に対して関数を試行し、許可リスト外の追加汚染があれば一覧表示する (自動更新せず人間が確認)。
- **単一トランザクション内検証 & `--restore <csv>` (M1・M2)**:
  - バックアップ CSV (`data/backups/repair_event_date_20270101_<ts>.csv`) に `(id, article_id, old_event_date, new_event_date)` を書き出してからトランザクション開始。
  - 更新 SQL: `UPDATE articles SET event_date = %s WHERE id = %s AND event_date = %s` (`rowcount == 1` を全行アサート)。
  - **COMMIT 前に同一トランザクション内で**「許可リスト 16 行が `2026-12-%` であること」「保護 4 行 (`67671, 67848, 68756, 68913`) が元の `2025-12-%` のままであること」を検証し、不一致なら `ROLLBACK`。
  - `--restore <csv>`: CSV の各行に対し `UPDATE articles SET event_date = %s WHERE id = %s AND event_date = %s` (`old`, `id`, `new`) を単一トランザクションで実行 (`rowcount == 1` 検証)。

---

## 3. Commit 2 詳細設計: A9-2 (`LEDGER_IDENTIFIER_CHECK`) 一次テキスト接地 + 状態遷移表 + 1 件修復

### 3.1 `WEAK_ASSIGNED_BY` / `STRONG_ASSIGNED_BY` の前倒し定義 (`src/assessment/situation_store_marks.py`) — M9・Commit 4 共通 SSoT

```python
#: 強規則の許可リスト SSoT (NULL や未知値は安全側に「弱扱い」にする)。
STRONG_ASSIGNED_BY: frozenset[str] = frozenset(
    {"seed", "anchor", "standing", "standing_declarative", "llm", "dup_rescue"}
)
#: 規則単独の弱割当種別。
WEAK_ASSIGNED_BY: frozenset[str] = frozenset({"token", "nation"})
```

### 3.2 一次テキスト専用バッチ取得口 (`src/storage/repo_articles.py`) — M8・Should-Fix 反映

```python
#: ペイウォール冒頭切れ等を「本文あり」と誤判定しない最小文字数。
RAW_GROUNDING_MIN_BODY_CHARS = 100

@dataclass(frozen=True)
class RawGroundingText:
    """識別子検証用の一次テキスト (LLM 派生列 summary / body_ja を一切含まない)。"""

    article_id: str
    raw_titles: tuple[str, ...]   # 同一 article_id 全行から収集した一次見出し
    raw_bodies: tuple[str, ...]   # 同一 article_id 全行から収集した生 body

    @property
    def has_body(self) -> bool:
        return any(len(b.strip()) >= RAW_GROUNDING_MIN_BODY_CHARS for b in self.raw_bodies)

    def combined(self) -> str:
        return "\n".join((*self.raw_titles, *self.raw_bodies))
```

- **M8 + R2 (`original_title` 欠損時の厳格ルール — かな限定判定)**:
  - 同一 `article_id` の全行から `original_title`, `title`, `body` を 1 クエリで取得 (複数行統合 — Should-Fix)。
  - `original_title` が非空ならそれを `raw_titles` へ追加。
  - `original_title` が空の場合、**漢字 (`一-龥`) は判定に使わず、`body` 自身にひらがな・カタカナ (`[ぁ-んァ-ヶ]`) が 10 文字以上含まれる一次日本語記事のときのみ** `title` を fallback として採用する (中国語記事や漢字 1 語混入の英語記事で LLM 翻訳済み `title` へ自己接地することを完全に遮断 — R2 必須テスト: 中国語本文・漢字 1 語英語本文・日本語かな本文の 3 ケースを固定)。
  - `summary` と `body_ja` は SELECT 句にすら含めない。

### 3.3 細分化された判定モデル (`src/content_gates/generation_checks.py`) — M6・M7・M9 反映

```python
LedgerIdStatus = Literal[
    "supported",             # 今回引用または強規則履歴の一次テキストで全 ID 裏付け済
    "supported_via_weak",    # 弱規則履歴のみで裏付け (要観測: 無関係記事の CVE 偶然一致を監視)
    "unsupported",           # 全証拠の一次テキストが揃った上で未支持 ID あり
    "unsupported_cited",     # 今回引用証拠 (j.evidence) の本文は揃い未支持だが、履歴側に本文欠損あり
    "unverifiable",          # 今回引用証拠 (j.evidence) 自体に本文欠損があり判定不能
]

@dataclass(frozen=True)
class LedgerIdentifierResult:
    status: LedgerIdStatus
    unresolved_ids: tuple[str, ...]    # unverifiable でも必ず記録 (M6: 見逃し隠蔽を禁止)
    hits: tuple[CheckHit, ...]         # unsupported / unsupported_cited のとき CheckHit 生成
    missing_cited_ids: tuple[str, ...]
    missing_history_ids: tuple[str, ...]
    near_miss_pairs: tuple[tuple[str, str], ...]  # 支持済み/本文内 ID と 1 文字違いの高疑義ペア (例: 0748 vs 0708)
```

#### 評価アルゴリズム (`evaluate_ledger_identifiers`)

1. **DB アクセス前の高速短絡 (Should-Fix)**:
   - 検査対象テキスト (`claim` および必要に応じて `title`) から `STRICT_KINDS` ID を抽出する純粋関数 `extract_strict_identifiers(text)` を先に呼び、**0 件なら DB クエリ自体を発行せず** `status="supported"` を即返す。
2. **段階的照合 (M6・M9)**:
   - 参照集合を 3 層に分けて 1 回のバッチクエリ `repo.get_article_raw_grounding_texts(all_ids)` で取得:
     - **層 1 (`cited_ids`)**: `j.evidence` の `article_id` 一式
     - **層 2 (`strong_hist_ids`)**: `store.counted_evidence_ids_by_strength(sid)` の強規則 (`STRONG_ASSIGNED_BY`) 行
     - **層 3 (`weak_hist_ids`)**: 同 弱規則行
   - 判定順:
     1. `層 1 + 層 2` の一次テキストで全 ID 支持 → `status="supported"`。
     2. `層 1 + 層 2 + 層 3` で全 ID 支持 → `status="supported_via_weak"` (未支持 ID は 0、別途弱経由ログ記録)。
     3. 依然として未支持 ID (`unresolved_ids`) が残る場合:
        - `missing_cited_ids = [aid for aid in cited_ids if not has_body(aid)]`
        - `missing_history_ids = [aid for aid in strong_hist_ids if not has_body(aid)]`
        - 本文中に存在する全 `STRICT_KINDS` ID と `unresolved_ids` のレーベンシュタイン距離 1 (例: `CVE-2019-0748` vs `CVE-2019-0708`) を `near_miss_pairs` として検出 (M6)。
        - `missing_cited_ids` 非空 → **`status="unverifiable"`** (`unresolved_ids`・`near_miss_pairs` は必ず保持・ログ出力)。
        - `missing_cited_ids` 空かつ `missing_history_ids` 非空 → **`status="unsupported_cited"`** (`hits` 記録・shadow 観測。`mode=1` 自動巻き戻しはせず観測、ただし `near_miss_pairs` が非空なら高疑義ログ出力)。
        - 両方空 (全本文揃い) → **`status="unsupported"`** (`hits` 記録)。

### 3.4 `src/assessment/stateful.py` の配線と完全状態遷移表 (M7)

- **検査タイミング**:
  - `updated` ブランチ: **`guard_claim` 実行後 (`L1958` 直後)**、かつ `title_follows_claim` で `title` 更新する直前に、**`j.claim` と (更新予定の) `title` の双方** を検査する。
  - `opened` ブランチ: `store.open_situation(title=j.claim, ...)` の**直前 (`L1880`)** に `j.claim` (= 新規 `title`) を検査する。

#### 完全状態遷移表 (`LEDGER_IDENTIFIER_CHECK` = `shadow` vs `1` — M7・R4 全組合せ網羅)

`prev.claim` の判定には **`new` と同一の 3 層証拠集合 (`cited_ids` + `strong_hist_ids` + `weak_hist_ids`)** を使用する。

| 経路 | `new` の判定 (`claim` / `title`) | `prev.claim` の判定 (同一 3 層) | `mode="shadow"` (現行既定) | `mode="1"` (昇格後) |
|---|---|---|---|---|
| `updated` | `supported` / `supported_via_weak` | — | 通常保存 (`supported_via_weak` は info ログ) | 同左 |
| `updated` | `unverifiable` / `unsupported_cited` | — | 通常保存 + `unresolved_ids` / `near_miss_pairs` ログ記録 | 巻き戻さず通常保存 + ログ記録 (誤巻き戻し防止) |
| `updated` | `unsupported` | `supported` | 通常保存 + `record_hits(applied=False)` | **改訂単位で安全縮退**: `claim=prev.claim`, `delta="no_change"`, `confidence=prev.confidence`, `leading_hypothesis=prev.leading_hypothesis`, `title` 非更新 + `record_hits(applied=True)` |
| `updated` | `unsupported` | `supported_via_weak` / `unsupported_cited` / `unsupported` / `unverifiable` | 通常保存 + `record_hits(applied=False)` + `prev_not_cleanly_supported` ログ | 汚染循環・弱根拠への巻き戻しを防ぐため `prev.claim` へ戻さず、**改訂を保留 (`skip` し `ledger_identifier_revision_held` 警告ログ)** (R4) |
| `opened` | `supported` / `supported_via_weak` | (なし) | 通常開設 (`supported_via_weak` は info ログ) | 同左 (R4) |
| `opened` | `unverifiable` / `unsupported_cited` | (なし) | 通常開設 + `unresolved_ids` / `near_miss_pairs` ログ | 通常開設 + ログ (誤棄却防止 — R4) |
| `opened` | `unsupported` | (なし) | 通常開設 + `record_hits(applied=False)` | **新規開設を保留** (`opened` せず `bundle_outcomes[cid] = ("rejected", "", "unsupported_identifier")` に記録) |

#### 昇格基準 (`shadow` → `1`, M6・S3 & 段階デプロイ反映)

- **観測起算日**: 第 2 波 (Commit 4) デプロイ完了後から 7 日間。
- **昇格条件 (AND)**: (1) 判定可能イベント数 `n >= 30`、(2) `unverifiable` 率 `< 10%` かつ `unsupported_cited` 率 `< 5%`、(3) `unsupported` の実件数と FP 内訳を目視確認 (0 件の場合は既知合成捏造テスト + 過去全 158 情勢ドライ実行での捕捉率 100%・FP 0% を根拠とする)、(4) 同一情勢で `ledger_identifier_revision_held` が 2 回連続した場合に `src/ops/findings.py` Monitor 経由で `#ops` 通知する監視を昇格前に実装する (台帳凍結防止 — S3)。

### 3.5 ライブ DB 修復スクリプト (`scripts/repair_ledger_fabricated_id.py`) — M7・S4 反映

- **事前必須アサーション (実 DB で既に確認済)**:
  - `s-0d1d43d0227c` の一次テキスト (`get_article_raw_grounding_texts`) に `CVE-2019-0708` が存在し、`CVE-2019-0748` が存在しないことを検証。
  - 適用時点で `s-0d1d43d0227c` の最新 revision が **`rev=9`** であることを必須アサーションとする (S4: 並行更新の競合防止)。
- **修復方式 (履歴の上書き禁止 + 偽 ID の再流入防止)**:
  - `situations.title` の `CVE-2019-0748` → `CVE-2019-0708` へ更新。
  - `situation_revisions` の既存 `rev=9` は**上書きせず**、最新 `rev=9` を複製して `claim` のみ `CVE-2019-0708` へ訂正した **`rev=10` (`delta_type="claim_revised"`, `delta_note="一次テキスト照合による識別子訂正 (CVE-2019-0708)"` — 偽 ID 文字列は次回プロンプト再流入防止のため `delta_note` に書かずバックアップ JSON のみに記録, S4)** を単一トランザクションで追記する。
  - バックアップ JSON (`data/backups/repair_ledger_id_20270101_<ts>.json`) + `--restore <json>` を実装 (`--restore` 時は `MAX(rev) == 10` を必須確認し、`rev >= 11` が存在する場合は後続改訂の破壊を防ぐため即中止, S4)。
- **ファイル配置**: 新規メソッド `counted_evidence_ids_by_strength` は `src/assessment/situation_store_marks.py` (116 行) へ追加し、`situation_store.py` (1,093 行) の肥大化を抑える。

---

## 4. Commit 3a 詳細設計: A3 (`TRANSLATE_RETAIN_LINES_V2`) 単独分離コミット (M11)

挙動変更 (`tag_line_v2` 常時有効化) を 4 フラグ撤去から完全分離し、翻訳回帰があれば本コミット単独で `git revert` できるようにする。

- **変更内容**:
  1. `src/cti/translate_retain_rules.py` の `_is_tag_line` (L131–151: `:` 禁止・先頭小文字・30 文字以上・4 要素以上・要素最大 6 語/平均 3 語以下・文末記号なし・stopword 禁止・小文字開始 80% 以上) と必要定数のみを `src/cti/translate_passthrough.py` の公開純粋関数 `is_tag_line(line: str) -> bool` として移設。
  2. `src/cti/body_translator.py:254-274` (`find_echo_match`) および `src/cti/translate_passthrough.py` で `is_tag_line(para)` を常時 `continue` / passthrough 対象にする (`retain_lines_v2_mode()`・`classify_lines()`・`translate_retain_lines_v2` ログ削除)。
  3. **削除**: `src/cti/translate_retain_rules.py` (`code_line_v2` 一式)、`config/runtime_flags.yaml` の `TRANSLATE_RETAIN_LINES_V2` 行、`docker-compose.yml` / `src/tools/env_registry.py` (`scripts/gen_compose_env.py` 再生成)、`tests/unit/test_runtime_flags_registry.py:271`。
  4. **テスト (`tests/unit/test_translate_passthrough.py` 拡張・旧 `test_translate_retain_rules.py` 削除)**:
     - 肯定テスト: 記事末尾の小文字カンマ区切りタグ行 (`malware, ransomware, phishing, threat intel`) が保持されること。
     - **否定テスト (S6 反映 — 検証対象条件のみに違反させる)**:
       - 30 文字超・4 要素以上だが `:` あり (`tags: malware, ransomware, phishing, threat intel`) → `False`
       - 30 文字超・4 要素以上・小文字開始だが文末ピリオドあり (`malware, ransomware, phishing, threat intel.`) → `False`
       - 30 文字超・4 要素以上だが stopword (`is`) あり (`malware is active, ransomware, phishing, threat intel`) → `False`
       - 日本語混在行 (`malware, ransomware, phishing, サイバー攻撃`) → `False`

---

## 5. Commit 3b 詳細設計: 4 フラグ (A6 / A7 / A9-1 / A9-3) 10 項目撤去 + 回帰テスト + 文書同期

### 5.1 先行追加する匿名化合成回帰テスト (M10 反映)

1. **`tests/unit/test_alert_demotion_regression.py` (A6 撤去前の安全固定)**:
   - 実被害 2 件 (`victim_orgs=[Victim(country="JP", role="victim", confidence="confirmed")]`) → `KEEP_ALERT`。
   - **抽出失敗・境界 5 ケース (Opus M10 必須)**:
     - `victim_orgs=[]` (抽出空) → `KEEP_ALERT` (誤降格しない)
     - `country=None` → `KEEP_ALERT`
     - 被害組織名が匿名 (`"国内製造業者"`) → `KEEP_ALERT`
     - 国内企業の海外子会社 (`country="US"`, 日本親会社言及、`is_japan=True` かつ `confirmation="confirmed"`) → `KEEP_ALERT` (降格しない) を期待値として明記 (S6)
     - `confidence="suspected"` (`confirmed` 未満) → `claimed_only` 以外で誤降格しない
   - `denied_body_grounding.clamp_denied_summary` の否定語接地テスト。
2. **`tests/unit/test_eventnews_member_grouping_regression.py` (A7 撤去前)**: 同一事象の初報・技術解説・公的注意喚起 3 記事が `runner` で除外されず保持されること。
3. **`tests/unit/test_eventnews_supersede_regression.py` (A9-1 撤去前)**: 暫定値更新は `EVENTNEWS_SUPERSEDE` で検知され、ドラフト文字列への後付け書換えが起きないこと。
4. *(A9-3 の注記)*: Commit 1 の `test_event_date_year_resolution.py` は年欠落解決のテストであり、A9-3 (曜日検査) の上位互換ではない。A9-3 は 37.5% 悪化のため純粋撤去とする。

### 5.2 4 フラグ 10 項目完全撤去一覧

- **A6 (`SUBJECT_HARM_GATE` + `Step.SUBJECT_HARM_JUDGE`)**:
  - 削除ファイル: `src/semantic_gates/subject_harm.py`, `src/pipeline/subject_harm_routing.py`, `tests/unit/test_subject_harm_gate.py`
  - 変更ファイル: `src/semantic_gates/registry.py` (`GATES = (CLAIM_SUPPORT,)`), `src/pipeline/briefing.py` (L556-565), `src/tools/model_tiers.py`, `src/tools/model_registry.py`, `src/tools/probe_format.py`, `src/prompts/verbatim_registry.py`, `src/scheduler/overload_guard.py`, `src/ops/shadow_event_sink.py`, `src/cti/claimed_only_guard.py` (コメント), `src/cti/victim_shadow.py` (コメント), `scripts/profile_75h_regen_breakdown.py`
  - **`src/tools/gate_register.py` (M10 反映)**:
    - `Step.ARTICLE_SUMMARY["wrong_subject"] = Missing("A6撤去済。L1 article_victims 駆動の ALERT_DEMOTION_V2 (shadow) へ移行中 (2027-01-08 昇格判定)")` (`tests/unit/test_gate_register.py` で `Missing` 型を正式受理確認済!)
    - `Step.ARTICLE_SUMMARY["wrong_number"] = "src.pipeline.summary:resolve_missing_year_event_date"` (範囲注記 S5: 本関数が防ぐのは `event_date` の年誤補完であり、数値誤り全般ではないことを `gate_register.py` のコメントに明記)
  - テスト更新: `test_model_registry_parity.py` (`retired_steps` += `"subject_harm_judge"`), `test_verbatim_migration.py` (`46->45`, `18->17`), `test_envelope_builder_golden.py`, `test_v2_compiler.py`, `tests/fixtures/importance_consumers.yaml`, `test_overload_guard.py`, `test_denied_body_grounding.py`, `test_artifact_models.py`, `test_probe_format_switch.py`, `test_s27_input_parity.py`, `test_runtime_flags_registry.py` (`GATES[0]` が `CLAIM_SUPPORT` になるため `SUBJECT_HARM_GATE` エントリ削除)
- **A7 (`EVENTNEWS_ISOLATED_MEMBER`)**:
  - 削除ファイル: `src/eventnews/mixed_signal.py` (全呼び出し元が `runner.py` とテストのみと確認済), `tests/unit/test_eventnews_isolated_member.py`
  - 変更ファイル: `src/eventnews/runner.py` (L31, L432-445), `src/ops/shadow_event_sink.py` (L94), `config/inducements.yaml` (`IN-18` を `flag: null`, `status: closed` に更新)
- **A9-1 (`EVENTNEWS_CAVEAT_ASOF`)**:
  - 変更ファイル: `src/content_gates/event_supersede.py` (`SPEC_EVENTNEWS_CAVEAT`, `apply_caveat_asof`, `caveat_asof_hits` 削除), `src/content_gates/register.py`, `src/eventnews/content_checks.py`, `src/eventnews/runner.py` (L549), `tests/unit/test_content_gate_supersede.py`, `tests/unit/test_eventnews_runner_content_checks.py`
- **A9-3 (`SUMMARY_EVENT_DATE_CHECK`)**:
  - 変更ファイル: `src/content_gates/article_fields.py` (`SPEC_EVENT_WEEKDAY`, `event_weekday_hits` 削除), `src/content_gates/register.py`, `src/pipeline/briefing.py` (L13, L17, L1188-1204), `tests/unit/test_content_gate_article_fields.py`
- **共通設定 & 文書同期**:
  - `config/runtime_flags.yaml` から 4 行削除 → `scripts/gen_compose_env.py` で `docker-compose.yml`・`src/tools/env_registry.py` 再生成。
  - `docs/design/north_star_master/00_overview.md` (§5 契約 #4・#8)、`03_detail_phase2_3_4_models_and_convergence.md` (§3.1「重大実被害の誤降格 0 件」+ `article_victims.role` 独立正解率検査、§3.2 3 値関係分類、課題×現行本番防御策台帳)、`docs/changelog_flags.md`、`docs/open_decisions.md` を同期。

---

## 6. Commit 4 詳細設計 (第 2 波): A5 (`LEDGER_REFRESH_GATE`) 10 項目撤去 + 弱規則構造分離 (M12〜M15 反映)

### 6.1 M12・M13 を同時解決する核心構造変更

実 DB 検証により、12/25 以降の弱規則 `reopen` 25 件は **25/25 (100%) が `refresh_ledger_assignments` 由来**と判明した。また、`dormant` へ弱割当を書き込んで `reopen` だけ止めると (a) `already` に入って新規開設候補から永久脱落 (M12)、(b) `unread_evidence` 経由で定時 ACH が結局 `active` 化 (M13) という二重欠陥が生じる。

#### 解法 (4 点セット — R3 完全反映)

1. **`refresh_ledger_assignments` (`src/assessment/stateful.py:923-993`) — `dormant` への非強規則割当を行わない**:
   - `sit, by = matched` の直後、**`if sit.row.status == "dormant" and by not in STRONG_ASSIGNED_BY: continue`** とする (`STRONG_ASSIGNED_BY` 許可リストで統一 — R3)。
   - 効果: `dormant` 情勢の弱規則による誤 `reopen` が **0 件** になり、該当記事は `already` に入らず次回の定時 `build_estimate_stateful` で埋込確認付き `_apply_assign_gate` または新規開設 `detect-new` へ回される。
   - **M14 (`active` 99 件の一斉休眠回避)**: 実 DB で `active` 情勢 567 件中 99 件 (17.5%) が弱規則のみで 30 日超延命されていることが判明したため、**Commit 4 では `active` 情勢への `touch_situation(last_evidence_at=now_iso)` は現行どおり維持する**。99 件の一括休眠可否は、Commit 4 デプロイ後に 99 件リストを点検・スナップショット取得してから別タスクで判断する。
2. **`SituationStore.assigned_article_ids()` (`src/assessment/situation_store.py:859`) — 既存/休眠遷移済みの `dormant × 非強規則 × 未読` 行を `already` から除外 (R3 必須修正)**:
   - Commit 4 以前に書かれた `dormant × 弱規則 × 未読` 行や、`active` 中に弱規則割当された後に未読のまま休眠した行が、新しい `unread_evidence` フィルタと `already` の間で出口を失う問題 (R3) を根治する:
     ```sql
     SELECT DISTINCT e.article_id
       FROM situation_evidence e
       LEFT JOIN situations s ON s.situation_id = e.situation_id
      WHERE NOT (
        s.status = 'dormant'
        AND e.read_at IS NULL
        AND (e.assigned_by IS NULL OR e.assigned_by NOT IN ({_STRONG_SQL_LIST}))
      )
     ```
   - これにより、既存行・休眠遷移行も定時 `build_estimate_stateful` の `pool` 走査 (`L1287`) へ戻され、`_apply_assign_gate` (埋込確認) を通過すれば直接 `new_by_sid` (ACH 入力) に乗り、繰越 (`deferred`) 時は `L1417` の `touch_situation(status="active")` で即 `active` 化するため次回の `unread_evidence` からも隠れない。またゲート不通過なら `unassigned` → `detect-new` へ到達し、**記事消失 0%** を保証する。
   - さらに、`already` から除外された記事が強規則 (`anchor` 等) で再一致した際は、下の `record_assignment` (M15) により既存行が弱 → 強へ自動昇格する。
3. **`build_estimate_stateful` 側 (`L1312` `_apply_assign_gate` 通過後の `deferred` 経路 `L1407` / `claim_dup` `L1693`) — M13 矛盾解消**:
   - `deferred` (`L1407`) は既に `_apply_assign_gate` (埋込確認) を通過済みのため、現行どおり `touch_situation(status="active")` を許可して整合させる。
   - `claim_dup` (`L1693`) は結論文同士の類似確認であり個々の記事の強規則ではないため、無理に `"dup_rescue"` へ一括変換せず、現行どおり `"token"` (または既存値維持) とする。
   - レガシー `ledger.py:392` も `refresh` と同じ `if sit.row.status == "dormant" and by not in STRONG_ASSIGNED_BY: continue` に揃える。
4. **`SituationStore` (`src/assessment/situation_store.py`) — 弱→強昇格 (M15) + 強規則許可リスト優先ソート (SSoT)**:
   - **SQL 優先順位式 SSoT (`src/assessment/situation_store_marks.py`)**:
     ```python
     _STRONG_SQL_LIST = ", ".join(f"'{k}'" for k in sorted(STRONG_ASSIGNED_BY))

     def strong_first_order_sql(alias: str = "") -> str:
         col = f"{alias}.assigned_by" if alias else "assigned_by"
         return f"CASE WHEN {col} IN ({_STRONG_SQL_LIST}) THEN 0 ELSE 1 END ASC"
     ```
     → 未知値や `NULL` も安全側に `1` (下位) になる (許可リスト方式)。
   - **`record_assignment` (`L524-560`, M15)**:
     - 既存行が存在する場合、`existing_assigned_by` を取得し、`existing_assigned_by not in STRONG_ASSIGNED_BY and assigned_by in STRONG_ASSIGNED_BY` のときのみ `UPDATE situation_evidence SET assigned_by = ? WHERE situation_id = ? AND article_id = ?` で**弱 → 強へ昇格**させる (強 → 弱への降格は禁止、新規挿入ではないので返り値は `False` のまま)。
   - **`evidence_items` (`L733-756`) / `evidence_article_ids` (`L323-331`)**:
     - `ORDER BY {strong_first_order_sql()}, assessed_at DESC LIMIT ?` (および `added_at DESC`) へ統一。
   - **`unread_evidence` (`L333-362`, M13 二重防御 + 窓関数制限)**:
     - `WHERE` に `AND (s.status != 'dormant' OR e.assigned_by IN ({_STRONG_SQL_LIST}))` を追加。
     - `ROW_NUMBER() OVER (PARTITION BY e.situation_id ORDER BY {strong_first_order_sql('e')}, e.added_at DESC) AS rn` で `rn <= ?` (`per_situation_limit`) に制限 (SQLite 3.25+ / PG 16 両対応は既存 `repo_importance_v2.py` で実証済)。
   - **必須テスト (R3・M14・M15)**: (1) Commit 4 以前から存在する `dormant × token × unread` 行、(2) `active` で弱割当後に休眠遷移した行、(3) `_apply_assign_gate` 通過行 (即時 ACH および `deferred`) の 3 パターンすべてが ACH 入力または `detect-new` に必ず到達すること、(4) `record_assignment` の弱→強昇格、(5) `standing` の `_sweep_lifecycle` 除外を `tests/unit/test_ledger_weak_rule_separation.py` で固定する。

### 6.2 A5 (`LEDGER_REFRESH_GATE`) 10 項目完全撤去

- `src/assessment/stateful.py`: `_REFRESH_GATE_ENV`, `_refresh_gate_mode()`, `refresh_ledger_assignments` 内の `_apply_assign_gate` 分岐と `ledger_refresh_gate_would_drop` ログ削除 (`build_estimate_stateful` L1312 の `_apply_assign_gate` は **維持**)。
- `src/ops/shadow_event_sink.py` (L81)、`config/runtime_flags.yaml` (L861)、`docker-compose.yml` / `src/tools/env_registry.py` (`scripts/gen_compose_env.py` 再生成)、`docs/changelog_flags.md`、`docs/open_decisions.md`。
- `tests/unit/test_stateful_ledger.py` (L890-960) を撤去し、`tests/unit/test_ledger_weak_rule_separation.py` (M12〜M15 全網羅) を追加。

---

## 7. 検証・段階デプロイ・逆順ロールバック計画

### 7.1 全コミット共通の必須検証 (SQLite unit + PostgreSQL 結合)

```bash
uv run ruff format --check src tests scripts
uv run ruff check src tests scripts
uv run mypy src/ tests/
uv run pytest tests/unit/gates/
uv run pytest tests/unit/
KUEBIKO_PG_TESTS=1 uv run pytest -m pg tests/unit/
```

### 7.2 撤去シンボル完全残存ゼロ検査 (コミット別 — S7 反映)

```bash
# Commit 3a 完了時
grep -rn "TRANSLATE_RETAIN_LINES_V2\|translate_retain_rules\|code_line_v2" \
  src tests scripts config frontend/src docker-compose.yml

# Commit 3b 完了時 (許容残存: test_model_registry_parity.py の retired_steps 内 "subject_harm_judge" のみ)
grep -rn "SUBJECT_HARM_GATE\|SUBJECT_HARM_JUDGE\|subject_harm_judge\|apply_subject_harm_gate\|EVENTNEWS_ISOLATED_MEMBER\|isolated_members\|mixed_signal\|EVENTNEWS_CAVEAT_ASOF\|caveat_asof\|SPEC_EVENTNEWS_CAVEAT\|SUMMARY_EVENT_DATE_CHECK\|event_weekday_hits\|SPEC_EVENT_WEEKDAY" \
  src tests scripts config frontend/src docker-compose.yml

# Commit 4 完了時
grep -rn "LEDGER_REFRESH_GATE\|_refresh_gate_mode" \
  src tests scripts config frontend/src docker-compose.yml
```

### 7.3 段階デプロイ手順 (安全時間帯 `:16-:29` / `:35-:57` JST・実行中ジョブ 0 件確認後)

- **第 1 波 (Commit 1 + 2 + 3a + 3b + ローカル待機中 `a6e8bbe0`)**:
  1. `git push origin main` → GitHub Actions CI 緑確認。
  2. `git diff config/cti/actor_aliases.yaml | shasum -a 256` を記録の上、`./scripts/deploy_app.sh --allow-dirty`。
  3. ライブ DB 修復 2 本を **必ず `--dry-run` 目視確認 → `--apply`** の順で実行:
     - `uv run python scripts/repair_event_date_year_off_by_1.py` (16 行修復・4 行保護・追加汚染有無を確認) → `--apply`
     - `uv run python scripts/repair_ledger_fabricated_id.py` (`s-0d1d43d0227c` 一次テキスト `0708` 存在 / `0748` 不在を確認) → `--apply`
  4. 稼働確認 (`:8001` / `:8002` `/api/v1/health`, `/api/v1/flags` で **5 フラグ + A2** 消滅を確認)。
- **第 2 波 (Commit 4 — 第 1 波の 1 周期安定確認後)**:
  1. `git push origin main` → CI 緑確認 → `./scripts/deploy_app.sh --allow-dirty`。
  2. `/api/v1/flags` で **計 6 フラグ + A2** の全撤去を確認。
  3. 第 2 波デプロイ完了時点を A9-2 (`LEDGER_IDENTIFIER_CHECK=shadow`) の 7 日観測起算日とする。

### 7.4 ロールバック手順 (M1・M11 反映)

- **コード**: 依存関係 (Commit 3b `gate_register` → Commit 1 関数、Commit 4 → Commit 2 `STRONG_ASSIGNED_BY`) があるため、複数コミットを戻す際は **必ず新しい順 (Commit 4 → 3b → 3a → 2 → 1) に `git revert`** する。`Commit 3a` (`tag_line_v2`) は単独 revert 可能。
- **ライブ DB 修復**:
  - Commit 1: `uv run python scripts/repair_event_date_year_off_by_1.py --restore data/backups/repair_event_date_20270101_<ts>.csv`
  - Commit 2: `uv run python scripts/repair_ledger_fabricated_id.py --restore data/backups/repair_ledger_id_20270101_<ts>.json`
- **A9-2**: `shadow` 維持のため副作用なし。必要時は `.env` に `LEDGER_IDENTIFIER_CHECK=0` で即時停止。
