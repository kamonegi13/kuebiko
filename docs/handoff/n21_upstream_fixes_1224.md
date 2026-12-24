# n21 上流工程からの根本原因分析・恒久対策 (2026-12-24)

利用者指示「問題点の修正は、場当たり的な対処ではなく、本質的問題を上流工程から考察した上で実施して」を受け、
個別行の手直しを止め、**5 層 (取得/前処理 → プロンプト・基準 SSoT → 決定論関門 → 教師生成/組立て → 監査)** で
`n21` の全 7 課題の欠陥クラスを遡った記録と、実装済みの恒久対策・切替時同期リスト。

元教師データ (`dataset_n21_a10`, `synthesis_v10/outputs.jsonl`, `audit_1224/results.jsonl`) は無変更。
**未デプロイ・旗変更なし・本番 DB 未変更・push なし。**

---

## 1. 課題別の上流根本原因と恒久対策

| 課題 | 上流の根本原因 (証跡) | 実施した恒久対策 (ローカル commit 済) | 残る上流作業 (次段) |
| --- | --- | --- | --- |
| **`spotlight`** (notes 73/96) | ① `SPOTLIGHT_TAIL_V2` がコード既定 `0` / compose `shadow` で、最小件数 (各 2) の再サンプルが沈黙埋めを促していた ([tail_gate.py](file:///path/to/kuebiko/src/spotlight/tail_gate.py)) ② `pir_spotlight_staged_v7.j2` に「単に触れていない項目は書かない」が無かった ③ [generator.py:299](file:///path/to/kuebiko/src/spotlight/generator.py#L299) の `[:300]` 機械切断で文中が切れ (例: `train:10, 759, 908`)、切れた先を推測する余地があった (ただし既存 `spotlight` プロンプト長は中央値 19k / 最大 24.7k 字で拡張は `max_seq=18500` を圧迫) | ・`pir_spotlight_staged_v7.j2` に「触れていない項目は `unknown` に書かない」(`feb3bf4b`) と「文中切断の先を推測して書かない」を追加 | ・`n21` 切替と同時に **`SPOTLIGHT_TAIL_V2=1`** を有効化 (承認必須)<br>・教師側は新契約に沿って `notes` / `outlook` を統一再整理 (`[:300]` 拡張は `max_seq` 余裕確保後の別課題) |
| **`deep_dive_select`** (43/361) | ① [deep_dive_rubric.j2](file:///path/to/kuebiko/prompts/digest/deep_dive_rubric.j2)・`deep_dive_rubric.yaml`・本番 DB (版 5) が古く、教師が使った追加規則が未反映 ([DECISIONS.md](file:///path/to/kuebiko/data/mlx/n21_teacher/DECISIONS.md)) ② `fix1204/run_dds_v2.py` が 112/221 で中断し `a10` に旧版と v2 が混在 ③ `pir 5` (SIR 列挙 APT のみか) と `roi 1` (見出し+リンクのみ SNS) が曖昧だった | ・`deep_dive_rubric.j2` と `config/prompts/deep_dive_rubric.yaml` を **単一の `v2` 基準 (+ `pir 5` / `roi 1` 明記)** に同期 (byte 一致 golden テスト通過) | ・`n21` 切替時に **本番 DB `config_store key=deep_dive_rubric`** を同じ基準へ更新 (承認必須)<br>・`a11` 組立て前に全 361 行を統一 rubric へ揃え、未完了・混在・違反行を再生成/監査 |
| **`deep_dive`** (両方違反 40/91, 割れ 21/91) | [weekly_recap_v3.j2](file:///path/to/kuebiko/prompts/digest/weekly_recap_v3.j2) が「全件収録が最優先」と「共通して示すものを書け」を同時に課し、さらに summary 欠落時に「title から推測」と指示。結果 **両方違反の 28/40 (70%) が異質記事の過大一般化**。[point_grounding.py](file:///path/to/kuebiko/src/digest/point_grounding.py) は `article_ids` の和集合しか検査しない | ・`weekly_recap_v3.j2` を修正: (a) 共通点は複数記事が実際に一致するときだけ (無理に括らない) (b) 全件収録は単独の要点でも可 (c) 「title から推測」→「title に書かれた範囲だけ」 (d) 挙げた全記事がその主張を裏づける | ・新プロンプト基準で過大一般化・根拠不足の行を書き直し＋独立 2 名再検証<br>・(別 PR 検討) `point_grounding.py` の全称主張チェック |
| **`translate` / `actor_sync`** (188/999, 10/124) | ① `system` プロンプトの固有名詞規則が日本語 CTI の実態と矛盾 (`feb3bf4b` で修正) ② [translate_passthrough.py](file:///path/to/kuebiko/src/cti/translate_passthrough.py) にトークン順序・実行ファイル名欠落の検証が無かった (`translate_slot_verify.py` も翻訳本体から未呼出) ③ 他言語文字混入・創作 `**bold**` (15 件中 **10 件は原文に `**` なし**) の検証が無かった ④ 末尾フッター (`Follow us on...`, `関連記事:`, `圖片來源:`) が `content_extractor.py` を通過 | ・[script_leak.py](file:///path/to/kuebiko/src/tools/script_leak.py) 新設 (ハングル・引用括弧外の簡体/繁体定型語・創作 `**`)<br>・`translate_passthrough.py` に `verify_token_integrity` 追加 (欠落/重複/順序入替/実行ファイル欠落)<br>・[body_translator.py](file:///path/to/kuebiko/src/cti/body_translator.py) に創作 `**` 禁止を追記し、上記 2 検査を件数ログのみで接続 (本番非破壊) | ・`a11` 組立てで全 `translate`/`actor_sync` の `system` を新プロンプトへ同期<br>・末尾定型フッターの実フィード調査と保守的な前処理/除去方針の確定<br>・`gate_n21.py` へ `verify_token_integrity`・`script_leak` を統合 |
| **`event_news`** (75/743) | ① [date_gate.py](file:///path/to/kuebiko/src/eventnews/date_gate.py) が明示 `M月D日` のみ検査し相対日付・月のみの日付を素通り ② [subject_gate.py](file:///path/to/kuebiko/src/eventnews/subject_gate.py) が `subject` 欄の照応語 (`同社` 等) を許していた ③ `v8_gate.py` に他言語文字検査が無かった ④ `audit.py` の 1 行補足が `solo` モードや `{In}` カタログ仕様を知らず誤検出を量産 | ・`subject_gate.py` に **`subject_is_anaphor` (硬い検査)** を追加 (`text` 内の照応語は許可)<br>・`date_gate.py` に `soft:date_missing_relative` (「第 2・第 4 水曜日」等の習慣表現を除外)・`soft:date_missing_month` を追加<br>・`v8_gate.py` に `soft:foreign_script_leak` (`row.text` のみ) を追加<br>・`refine_v8.j2` に習慣曜日・複数相対日付の 1 行補足 | ・`gate_n21.py` で上記新検査を通し、確定した欠陥行のみ修正<br>・今後の監査ハーネスは `refine_v8.j2` 等の実仕様をそのまま渡す |
| **`synthesis_v10`** (overall 47 / pattern 67) | ① [overall_gates.py](file:///path/to/kuebiko/src/synthesis/grounded/overall_gates.py) の `named_case_count` が一般名詞を含む `case_names(title, "")` を流用し、語を足しても別名詞で再発する構造欠陥 ② `gen_synthesis_v10_teacher.py` が生成時に `gate_overall` / `gate_patterns` を呼んでいなかった ③ `render_patterns.j2` のパターン見出し語を全件へ広げる癖 | ・[name_relevance.py](file:///path/to/kuebiko/src/assessment/name_relevance.py) に `is_usable_name` を公開し、`named_case_count` を **`extract_terms` + `is_usable_name` + 出現題数 DF フィルタ (`df < 3`)** へ刷新 (語彙モグラ叩きを終了)<br>・`render_patterns.j2` に「見出し種別語を個別事案文に無い限り広げない」を追記 | ・教師検証と `gate_n21.py` に `gate_overall` / `gate_patterns` を組み込む<br>・`5bafd040ced4` (`overall`) と `pattern_render` 実誤り 5 行を修正し **47/47・67/67 通過**を確認 |

---

## 2. 新しい上流関門を `dataset_n21_a10` 全件へ当てた実測 (`task-391`, $0)

`audit_1224` (2 回判定・計 3,484 呼出) が**見落としていた実欠陥**まで決定論で検出できた:

- **`translate` (999 行)**:
  - `order_changed`: **2 行** (`train:2109`, `train:2197` — 既存既知 2 件を 100% 的中)
  - `cjk`: **4 行** (`train:1092` `根据`, `train:1272` `圖片來源`, `train:1393` `圖片來源`, `train:2098` `開源`)
  - `invented_bold`: **10 行** (原文に `**` が無いのに太字を生成)
- **`event_news` (743 行)**:
  - `subject_is_anaphor`: **7 件 / 4 行** (`train:289` facts[3],[5],[15] ← **監査 2 名とも見逃していた新規検出**, `train:428`, `train:610`, `train:1654`)
  - `soft:foreign_script_leak`: **3 件 / 1 行** (`train:1337` facts[0],[1],[4])
  - `soft:date_missing_relative`: **70 件 / 49 行** (`audit_1224` の 24 行より大幅に網羅)
  - `soft:date_missing_month`: **31 件 / 28 行**

検証: `ruff check` OK、`mypy --strict` (7 ファイル) OK、`pytest` 関連 10 ファイル **281 passed**。

---

## 3. `n21` 切替時の必須同期リスト (今は未適用・承認待ち)

以下はすべて **`n21` モデルの切替と同期**して反映する (学習時の契約と本番の契約を食い違わせない):

1. プロンプト 5 本のデプロイ: `pir_spotlight_staged_v7.j2` / `weekly_recap_v3.j2` / `render_patterns.j2` / `refine_v8.j2` / `deep_dive_rubric.j2` (+ `config/prompts/deep_dive_rubric.yaml`)
2. 翻訳システムプロンプト 2 本のデプロイ: `src/cti/body_translator.py` / `src/cti/mitre_sync.py`
3. 旗: **`SPOTLIGHT_TAIL_V2=1`** (最小件数の再サンプルを停止し、沈黙埋め誘発を止める)
4. 本番 DB: `config_store key=deep_dive_rubric` を `config/prompts/deep_dive_rubric.yaml` (v2) と同じ内容へ更新

---

## 4. Phase B ローカル精査の確定結果 (2026-12-24 10:08 JST, $0)

1. **`deep_dive_select` の stale 文書訂正**:
   - `DECISIONS.md` (12-04 時点) に「中断」とあった `fix1204/run_dds_v2.py` は**実際には完了済** (`state_dds_v2.jsonl`: `ok=198, drop=23`)。`dataset_n21_a10` の全 361 行がすでに v2 rubric で統一済 (`(True, True, True, False): 361`)。
   - 両方違反 43 行の精査: `pir 5` の SIR 列挙外 APT は少数 (`train:1098/1198/1270` 等)、`roi 2` で「見出しとリンクだけ」は **3 行のみ** (`train:73 #14, 157 #23, 738 #5` — すべて同一投稿)。残り約 30 行の大半は `pir 1 vs 2` の境界で rubric 上正当な `1` を含むため、原文照合後の実違反 **約 20〜25 行**だけ書き直す。
2. **`deep_dive` (91 行) の `point_grounding` 実測**:
   - 現行 `point_grounding.py` で違反あり (`pg_bad>0`) は **11/91 行**: 両方違反 6 / 割れ 3 / **両方問題なし 2**。残り 34/40 の両方違反は和集合チェックを通り抜ける横断総括の過大一般化。
   - 改訂済み `weekly_recap_v3.j2` の下で **42 行** (両方違反 40 + `pg_bad>0` クリーン 2、必要なら割れ 21 中の実誤りを追加し最大 63 行) を書き直す。
3. **`spotlight`**: `[:300]` 機械切断で文中が切れた候補が `notes` 96 行中に **1,542 箇所** (約 16 件/行)。`max_seq=18500` 圧迫を避けるため `[:300]` は維持し、プロンプトに「切断先を推測しない」を追記済。
4. **`translate` 末尾フッター (53 行)**: 内訳は GBHackers の `Follow us on Google News...` 等 22+3 行、`関連記事:` 11 行、iThome `圖片來源:` 9 行、`Around the Cyber World` 4 行、`全文レポート:` 3 行ほか。
   - [boilerplate_trim.py](file:///path/to/kuebiko/src/tools/boilerplate_trim.py) を新設し、[content_extractor.py](file:///path/to/kuebiko/src/tools/content_extractor.py) の httpx/Playwright 両経路で **末尾の明白な SNS CTA / 空の `圖片來源:` のみ**保守的に除去するよう恒久対応 (散文・`Related:` 見出しは誤削除防止のため除外)。
5. **`event_news`**: `date_gate.py` の `_JA_M` から会計年度 (`2027年3月期` 等の `月期`) を除外。`train:289` の `'同社 (TENTIAL)'` ×3 も含め `subject_is_anaphor` 4 行・ハングル 1 行・単義日付を確定反映する。
6. **統合関門**: 既存 `gate_n21.py` を触らず [gate_n21_v2.py](file:///path/to/kuebiko/data/mlx/n21_teacher/gate_n21_v2.py) を新設 (`14_translate_integrity` / `15_eventnews_upstream` / `15b_eventnews_dates_info` / `16_synthesis_overall` / `17_system_prompt_parity`、`[task: ...]\n` 接頭辞対応済)。

---

## 5. Stage 2 実行計画と費用見積もり (承認待ち、残枠約 **$150.51** / `$160`)

| 課題 | ローカル/決定論 ($0) | Claude 書き直し (見積) | 独立 2 名再検証 (見積) | 小計 |
| --- | --- | --- | --- | --- |
| `synthesis_v10` | 6 行修正 (`gate_overall` 47/47) | 0 | 12 回 | ~$1.3 |
| `actor_sync` | `train:1423` + `system` 同期 | 0 | 2 回 | ~$0.2 |
| `translate` | プレースホルダ 2・CJK 4・創作 `**` 10・CTA/フッター両側除去・未訳語・`system` 同期 | 25〜35 行 | ~90 回 | ~$22 |
| `event_news` | 照応語 `subject` 4・ハングル 1・`1054`・単義日付 | 10〜20 行 | ~70 回 | ~$17 |
| `spotlight` | `notes` 96 行沈黙埋め除去 (正当 caveat/明示 unknown 保持) + `outlook` 5 行 | 10〜15 行 | ~60 回 | ~$15 |
| `deep_dive_select` | `train:73/157/738` (`roi 2→1`) 確定 | 20〜25 行 | ~50 回 | ~$20 |
| `deep_dive` | — | **42〜63 行** | 84〜126 回 | **~$41〜61** |
| **合計** | | **約 107〜158 行** | **約 368〜410 回** | **約 $117〜137** |

※ 実行時は `gate_n21_v2.py` の全硬い項目 PASS を確認し、元ファイルは無変更で `dataset_n21_a11` / `dataset_n21_a11_mix` を新規作成する。
※ Claude 呼び出しは bridge (`http://127.0.0.1:8010`) 経由・タグ管理・上限停止つき。拒否された依頼は再送せず件数を報告する。
