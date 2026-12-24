# `s27det28c` vs `s26r` 本番忠実 A/B 評価レポート（機械指標 ＋ `@gemma4` 較正 ＋ Opus 盲検 214 対）

- **日時**: 2026-12-25 02:52 JST（取り込み・生成評価・Opus 審査: `task-2188`、`@gemma4` 較正再実行: `task-2217`）
- **対象**: `kuebiko-sft:s26r` vs `kuebiko-sft:s27det28c`（`057cdf7cd9c8`、`27 GB`、`int8`）
- **条件**: 本番経路（`OllamaClient` + `TaskPrefixClient` + `format=<schema>` + `think=False`）。`article_summary` は `s26r=v8r4` vs `s27=v8r8 rev3`、`pir_daily_focus` は `v6.2` vs `v6.3`。
- **評価データ**: `data/eval/s27_eval_1224/`（`fresh_1220_24` 70 対 + `valid_heldout` 144 対 = **214 対**、全 17 課題）
- **Opus 盲検審査**: [judge_ab_opus.py](file:///path/to/kuebiko/scripts/judge_ab_opus.py)（ホスト bridge `http://127.0.0.1:8010`、`claude-opus-5-6` / `high`、A/B ランダム入替、`ok: 214`, `refused: 0`、位置偏りなし: A 68 / B 72）
- **総合判断**: **再学習判断は `dedup_judge` の実害確認の結果を受けて更新済み（末尾 §7 参照）**。全体では `s27det28c` **87 勝** / `s26r` 53 勝 / 引分 74（重大差 `major`: **`38 : 8`**）。**§7 の訂正のとおり、速度差は GPU 競合由来・中国語題名 2 件は本番 `TITLE_ZH_RETRY=1` 対象・`@gemma4` `gate` 全滅は比較設計由来**だったが、**`dedup_judge` の `unclear` 0/4 崩壊は本番 Recall 直撃リスク（月 1,069 回呼出・救済 834 件/月）と判明**した。

---

## 1. 学習回収・取り込み確認

- **RunPod 学習**: `status=done`, `updates=1550`, `seconds=14728.3`（4h05m28s）、`adapter_model.safetensors` `3.68GB`（`530 tensors`, `finite=ALL`）、`valid_loss`: `0.4844 → 0.4075`。`runpod_ctl.py pods` は空（`task-2186`、継続課金なし）。
- **MPS 統合損失確認**（`valid.jsonl`, 5 例）: 元 `4.738` / アダプタあり `0.315` / 統合後 `0.316`（下がり幅 `4.423 → 4.421`、**99.95% 保持**）。
- **Ollama 取り込み**: `kuebiko-sft:s27det28c`（`057cdf7cd9c8`, `27 GB`, `int8`）。`kuebiko` は一時停止後に自動再開し healthy 維持。
- **S3**: `runs/s27det28c/`・`backup/s27det28c/` は未削除（削除は別承認）。

---

## 2. 全 17 課題の結果一覧

| 課題（区分 / 件数） | 機械指標 (`s26r` → `s27det28c`) | 平均秒 ※競合混入 (`s26r` → `s27`) | Opus 盲検 (`s27` : `s26r` : tie) | `major` 差 (`s27` : `s26r`) |
|---|---|---:|---:|---:|
| **`pir_daily_focus`** (`fresh` / 20) | `hit_cap` **3/20 → 0/20** / 平均文字 `1114 → 364` | 13.24 → **3.40** | **18 : 1 : 1** | **14 : 0** |
| **`victim_record`** (`heldout` / 12) | `json_ok` 12→12 | 8.83 → **3.68** | **10 : 1 : 1** | **7 : 0** |
| **`article_summary`** (`fresh` / 30) | `schema_ok` 30→**29**（エラー 1）/ `rep_cut` 0→**1**<br>`over_40s` 0→**2** / 中国語題名訳 4/6 → **4/6** | 12.22 → **21.85**<br>（中央値 10.84 → 18.05） | **21 : 9 : 0** | **8 : 3** |
| **`article_scope`** (`heldout` / 8) | `json_ok` 8→8 | 1.11 → **0.34** | **3 : 0 : 5** | **1 : 0** |
| **`claim_support`** (`heldout` / 12) | `json_ok` 12→12 | 0.62 → **0.37** | **1 : 0 : 11** | **1 : 0** |
| **`triage`** (`fresh` / 20) | `schema_ok` 20→20 | 4.03 → **2.05** | 10 : 8 : 2 | 0 : 0 |
| **`ach`** (`heldout` / 9) | `json_ok` 9→9 | 30.20 → **16.07** | 5 : 4 : 0 | 2 : 1 |
| **`ioc_verify`** (`heldout` / 10) | `json_ok` 10→10 | 8.51 → **4.55** | 3 : 2 : 5 | 0 : 0 |
| **`pair`** (`heldout` / 6) | `json_ok` 6→6 | 3.74 → **2.19** | 3 : 2 : 1 | 0 : 0 |
| **`pir`** (`heldout` / 12) | `json_ok` 12→12 | 1.11 → **0.67** | 2 : 1 : 9 | 0 : 0 |
| **`axes`** (`heldout` / 12) ※ | `json_ok` 12→12 | 3.84 → **2.28** | 1 : 1 : 10 | 1 : 0 |
| **`kind`** (`heldout` / 12) | `json_ok` 12→12 | 0.42 → **0.26** | 0 : 0 : 12 | 0 : 0 |
| **`org_identity`** (`heldout` / 12) | `json_ok` 12→12 | 0.37 → **0.21** | 0 : 0 : 12 | 0 : 0 |
| **`detect_claim`** (`heldout` / 10) | `json_ok` 10→10 | 5.14 → **3.41** | 3 : **5** : 2 | 0 : 1 |
| **`ach_aux`** (`heldout` / 9) | `json_ok` 9→9 | 13.00 → **6.28** | 3 : **6** : 0 | 2 : 1 |
| **`judgment`** (`heldout` / 12) | `json_ok` 12→12 | 7.07 → **3.90** | 3 : **7** : 2 | 1 : 0 |
| **`dedup_judge`** (`heldout` / 8) | `json_ok` 8→8 | 1.54 → **0.80** | 1 : **6** : 1 | 1 : **2** |
| **合計**（214 対） | `refused: 0` | 大半 **~2 倍高速** | **87 : 53 : 74** | **38 : 8** |

※ `axes` は `recent_action` を除いた `s27` 形式プロンプトを使用しているため、`s26r` 側は参考値。  
※ **速度欄の訂正（§7-1）**: 初回実行時、`eval_s27_ab.py` が毎時 `:00–:19` の定期処理と競合し、`s26r` 残り 16 課題と `s27` `article_summary` `#0–13` が半速（`14–43 tok/s`）になった。非競合の速度比較は §7-1 および `06:45 JST` 以降の再計測で確認する。

---

## 3. Opus 判定理由・実出力を読んで確認した実質的所見

### 大きく改善した課題
1. **`pir_daily_focus`（18 : 1 : 1、`major` 14 : 0）**: `s26r` の `hit_cap` 3 件（`5090`, `5085`, `4913`）がすべて解消し、丸写し・文末途切れから「1 記事 1 文・留保付き」の短い回答に改善。平均 **13.2s → 3.4s**。敗戦は 1 件（`5091` 軽微差: ゼロデイ件数の一般化）。
2. **`victim_record`（10 : 1 : 1、`major` 7 : 0）**: `s26r` に頻発していた組織名キー誤り・`role` 誤り・`count_scope` 矛盾・件数の日本語換算が大幅解消（敗戦は `115` のみ: 偽脅迫と判明した学校を `disruption` 扱い）。
3. **`article_summary`（21 : 9 : 0、`major` 8 : 3）**: `s26r` が `medium` に過小評価していた **10 万件超漏えい 4 件（`rocket-boys` 53850/53931/53948, `security-next` 194602）をすべて正しく `high` 判定**し、`ithome` 181558 での `s26r` の CVE 誤記捏造も回避。
4. **`article_scope`（3 : 0 : 5）**: `s26r` の「1 語だけで答える」規約違反が解消。

### 注意・後退を確認した課題
1. **`dedup_judge`（1 : 6 : 1、`major` 1 : 2）— 明確な判定バイアス変化**:
   - 生の判定内訳が `s26r`: **`unclear` 5 / `different` 2 / `duplicate` 1** → `s27det28c`: **`duplicate` 6 / `different` 2 / `unclear` 0** に変化。
   - `unclear → duplicate` に倒れた 5 件のうち、**正当なのは 1 件**（`138`: CorvusSKK の日英対訳）。残り **4 件は過積極**（`52` 重大: B 題に無い「CISA の警告」を両題共通と誤帰属、`55` 重大: Teams vishing 手口のみで同一キャンペーンと断定、`53` 軽微: CVE・緊急パッチ第 2 版の差分を軽視、`56` 軽微: 協議再開と意向表明を同一視）。`54` も有罪情報の片側帰属誤り。
   - 影響: **続報・別件を誤って重複スキップするリスク**がある。切替前に原因（教師の `unclear` 比率）確認、または評価上の受け入れ判断が必要。
2. **`article_summary` の運用リスク 3 点**:
   - **速度低下**: 平均 `12.22s → 21.85s`（`rep_cut` の `idx=3` 70.4s を除いても `20.18s`）、中央値 `10.84s → 18.05s`、`>=40s` が `0 → 2 件`（`45.2s`, `70.4s`）。`daily-briefing` の実行枠確認が必要。
   - **エラー・反復・重大誤り**: `thecyberexpress.com/?p=116258` で `LLMStructuredOutputError`（空出力）、`ithome` `181560` で `analyst_note` 反復崩壊（`rep_cut_chars=4074`）、`rocket-boys` `53932` で本文長大直写し＋誤記（`認証情報にとっとどかず`）、`53961` で報告主体の逆転。
   - **中国語記事 `title_ja` 未翻訳（4/6 → 4/6、未解消）**: `ithome` `181562`・`181510` の 2 件は **`s26r` と `s27det28c` の両方が**プロンプトの「必ず日本語に訳す」指示に反して繁体字のまま出力（`summary` 本文は正常な日本語訳）。なおコミット `291cd77d` は **日本語訳済み題名を中国語へ巻き戻すバグの防止**であり、LLM が直接中国語を返した場合の救済は別対応が必要。
3. **`judgment`（3 : 7 : 2、`major` 1 : 0）**: 主な分類軸は一致するケースが多く、敗戦 7 件はいずれも軽微差（`event_date_basis` の `occurred`/`detected`、障害時の `technical` null 規則、`unknown` 時 `rationale` null 規則、`article_type` の `advisory`/`research`）。`major` 1 件は `s27` 勝ち（`37`: `s26r` が必須キー `editorial_stance` を誤記）。
4. **`ach_aux`（3 : 6 : 0、`major` 2 : 1）**: `s27` は `lead_flip` 反映（`3`）と ASIO 帰属維持（`2`）の `major` 2 勝がある一方、同一抜粋重複・100 字上限超過・対立仮説への一律 `0/4` 採点が散見（`136` 重大: 同一抜粋に矛盾する極性）。
5. **`detect_claim`（3 : 5 : 2、`major` 0 : 1）**: `76` で検知日 4/22 を発生日と取り違え（重大）、他は簡潔さ・主語欠落・丸写し等の軽微差。
6. **`ach`（5 : 4 : 0、`major` 2 : 1）**: 速度約 2 倍。`80`（`s26r` が `leading` と `claim` を矛盾させた重大誤り）や `143`（証拠空）を改善した一方、`s27` にも `79`（非難対象取り違え）・`81`（implication 反復）など弱点が残る。

---

## 4. `@gemma4` Logprob Probe 較正結果（`--write` なし）

`task-2188` 内では `.env` の `OLLAMA_BASE_URL=http://host.docker.internal:11434` のため接続失敗していたので、`OLLAMA_BASE_URL=http://127.0.0.1:11434 DECISION_PROBE_GEMMA4_FORMAT=1` で再実行済み（`task-2217`、出力: [kuebiko-sft_s27det28c@gemma4.report.json](file:///path/to/kuebiko/data/eval/probe_calib/kuebiko-sft_s27det28c@gemma4.report.json)）。

| Probe 判定 | `s26r@gemma4` AUC / 確信帯 | `s27det28c@gemma4` AUC / 確信帯 | `at_fit_threshold` (`s26r` → `s27`) | `gate` 機械判定と理由 |
|---|---|---|---|---|
| `thin_body_judge` (`n=216`) | `0.9951` / `0.9848` (`n=198`) | **`0.9955`** / `0.9802` (`n=202`) | recall `0.950 → 0.967`, prec `0.934 → 0.935` | `false`（確信帯 -0.46pt。precision は `s26r` の保守定数 `0.075` 基準の `1.000` と OOF `0.905` の比較） |
| `pir_focus_claim_judge` (`n=280`, 旧 `yesno`) | `0.9958` / `0.8976` (`ece 0.141`) | **`0.9947`** / **`0.9712`** (`ece 0.053`) | recall `0.967 → 1.000`, prec `0.903 → 0.903` | `false`（precision を `s26r` 定数 `0.22` [recall `0.273`, prec `1.000`] と比較。**実性能・較正は大幅改善**） |
| `assign_evidence_judge` (`n=661`) | （`@gemma4` 基準 report なし） | **`0.9589`** / `0.9301` (`ece_platt 0.022`) | recall `0.495`, prec `0.885`, `false_fire 0.013` | `false`（`s26r@gemma4` の report 不在） |
| `org_identity_judge` (`n=195`) | `0.9414` (`oof ff=0.0147`) | **`0.9599`** (`oof ff=0.0074`, `rec=0.305`) | recall `0.424 → 0.271`, `false_same 0.0 → 0.0` | `false`（OOF `ff=1/136` が `==0.0` 未満。ただし `s26r@gemma4` の `2/136` より半分に改善） |

- 全 4 判定で `both_choices_rate = 1.0`。機械 `gate` は全滅に見えるが、**AUC は横ばい〜改善、`pir_focus_claim_judge` の確信帯精度は +7.4pt・ECE は 1/2.7、`org_identity_judge` の OOF 誤同一視率は半減**している。
- **未測定の 4 probe と追加作業**:
  - `calibrate_probes.py` 対象外の稼働中 4 判定: `geo_rescue_judge`（`GEO_JUDGE_THRESHOLD_BY_MODEL_GEMMA4`）、`article_scope_judge`、`claim_direction_judge`、`pair_probe`（`SEED_PROBE_THRESHOLDS`）。
  - `PIR_FOCUS_CLAIM_FORM=nli3` を有効化する際は `nli3_a` のしきい値を別途較正する必要がある（上記は旧 `yesno` 形式）。
  - `config/models/probe_thresholds.json` への `--write` は**未実施**（別承認）。

---

## 5. `n21a11` と `s27det28c` の比較サマリ（お戻り後の判断用）

| 枠 / モデル | Opus 盲検（新 : 旧 : 引分） | `major` 差（新 : 旧） | 速度変化 | 最大の懸念 |
|---|---:|---:|---|---|
| **N 枠 `n21a11`**（[詳細](file:///path/to/kuebiko/docs/handoff/n21a11_ab_eval_1224.md)） | **58 : 38 : 3**（99 対） | **29 : 10**（うち `overall` 9:0 含む。打ち切り 3 件除く 29 : 7） | `synthesis` / `spotlight` / `deep_dive` 高速化、`eventnews` 40.5→59.8s | `eventnews` v8 の `max_tokens=6144` 打ち切り 3/30、`verbatim` 48.1%・`dropped_line_rows` 63.0% 未改善、`translate` `major` 1:3 |
| **S 枠 `s27det28c`**（本書） | **87 : 53 : 74**（214 対） | **38 : 8** | 大半 **~2 倍高速**、`article_summary` 12.2→21.9s | `dedup_judge` の `unclear → duplicate` 過傾（1:6:1）、`article_summary` 1 エラー / 1 反復 / 中国語題名 2/6 未翻訳、未較正 probe 4 本 + `nli3_a` |

### 推奨の進め方（`switch_checklist.md` §0 に従い、両枠は別週に切替）
1. **優先 1: `s27det28c` の切替判断材料を揃える（推奨候補）** — 全体 `87:53`・`major 38:8`・大半 2 倍高速と改善幅が大きい。切替前に **(a)** `dedup_judge` の `unclear → duplicate` バイアスの原因確認（教師分布）または受け入れ可否、(b) 中国語 `title_ja` 未翻訳のフォールバック対策（例: `looks_chinese(title_ja)` 時に再翻訳）、(c) 残り probe（`geo_rescue_judge` / `article_scope_judge` / `claim_direction_judge` / `pair_probe` / `nli3_a`）と ML 9 本の扱い、(d) `release_checklist_n21_s27_1224.md` §4（`severity_axes.py` 同窓変更・DB rubric・旗・`probe_thresholds.json --write`）を承認のうえ進める。
2. **優先 2: `n21a11`（別週）** — `synthesis`（17-1）・`deep_dive`（10-5）は圧倒的改善なので、`EVENT_NEWS_MAX_TOKENS=8192` 引き上げで打ち切り 3 件を再確認しつつ、`eventnews` の `verbatim` / `dropped_lines` 原因精査後に「改善待ち（案 A）」か「`8192` 前提で切替＋48h 監視（案 B）」を選択する。
3. **別途・運用アラート**: `grok-briefing` は認証失効で 6 件取得失敗が継続中。お戻り後に端末で `scripts/grok_extract_cookies.py` を実行して再ログイン反映が必要。

---

## 6. 未実施（すべて別承認待ち）
- `probe_thresholds.json --write`、`severity_axes.py` の `recent_action` 除去、`.env` 旗変更、DB rubric 更新、ML 9 本再学習/swap、`POST /api/v1/model-tiers` 切替、本番デプロイ、`runs/s27det28c`・`backup/s27det28c` の S3 削除、`git push`。

---

## 7. Phase 0 根源調査・訂正（2026-12-25 06:28 JST、`$0` 確認）

### 7.1 【訂正】速度差は GPU 競合由来（モデル差ではない）
`task-2188` ログの `eval_tok_s` と UTC 時刻の対応:
- `16:52–16:59Z`（`s26r` `article_summary` 全 30 件）: `62.0–80.2 tok/s`（非競合）
- `17:00–17:18Z`（`s26r` 残り 16 課題）: `14.3–43.5 tok/s`（**毎時 `:00` 処理と競合、半速**）
- `17:18–17:24Z`（`s27` `article_summary` `#0–13`）: `26.4–34.4 tok/s`（**同競合の末尾**）
- `17:25–17:38Z`（`s27` `#14–29`＋残り 16 課題）: `52.6–85.2 tok/s`（非競合）

非競合区間（`#14–29`、出力平均 `1488` vs `1485` 字）は `s26r` `12.41s`（エラー除く `11.56s`）vs `s27` `16.24s`（エラー除く `14.91s`）。`over_40s` 2 件（`45.2s` / `70.4s`）は競合帯（`#1`, `#3`）で発生。真の高速化は出力短縮課題（`pir_daily_focus` 0.33×、`article_scope` 0.45×、`victim_record` 0.77×）のみ。再発防止として `scripts/eval_s27_ab.py` と `scripts/eval_n21_ab.py` に静穏窓待ち（`:00–:19` および朝夕ブリーフ `06:25–06:45` / `19:25–19:45 JST`）を追加済み。

### 7.2 `dedup_judge` の根源と本番 Recall への実害（重要）
- **正解突合**（`dataset_s27_rb8_det28c/valid.jsonl` 8 件: `unclear` 4 / `duplicate` 2 / `different` 2）: **`s26r` 7/8 vs `s27det28c` 4/8**（`unclear` 4 件すべてを `duplicate` へ誤判定）。
- **根源（クラス比率激変）**: `s26r`（`dataset_s26_rb5_sirword`）は `unclear` **45 (48.9%)** / `duplicate` 39 (42.4%) / `different` 8 (8.7%)。`s27det28c` は `duplicate` **74 (48.1%)** / `different` 49 (31.8%) / `unclear` **31 (20.1%)**（`duplicate` が `unclear` の 2.4 倍、課題全体でも 154/6,202 = 2.5%）。`s27_dedup_relabel.md` の定義改訂自体は 95 行中 4 行変更（`unclear 19→21`）にとどまり、最終比率の偏りが主因。
- **本番実害（コード・PG 30 日実績）**:
  - [dedup_judge.py](file:///path/to/kuebiko/src/pipeline/dedup_judge.py) と [filters.py](file:///path/to/kuebiko/src/pipeline/filters.py#L824-L836) において **`cluster_judge` は `cluster` 帯スキップの単独ゲート**（`duplicate` なら即 skip・既読化、`different`/`unclear`/失敗のみ救済）。
  - 直近 30 日: `dedup_cluster_judge` 呼出 **1,069 回**、実際の `cluster` skip **235 件（22.0%）**（＝残り **~834 件/月** を救済）。
  - **含意**: `unclear` 0/4 崩壊のまま `s27det28c` を本番へ入れると、続報・別件が誤ってサイレント skip・既読化される実害が大きい。**`s27` は「`dedup_judge` 修正（`s27b` 再学習、約 4h・約 `$22`）」を優先検討すべき（または短期の安全停止策を別承認）**。

### 7.3 中国語題名 `title_ja`（`4/6 → 4/6`）
- `s27` 教師の `summary` 884 行は日本語（かな有）603 / 英その他 243 / 中国語（かな無 CJK）38（iThome 32、未翻訳 0）。中国語が 4.3% と少数派のため「漢字見出し＝コピー」の傾向が勝る。
- **本番では `TITLE_ZH_RETRY=1` が既に稼働中**で、未翻訳 2 件（`181562`, `181510`）はいずれも `looks_chinese() == True`。`eval_s27_ab.py` に `--check-zh-retry`（本番と同じ `ensure_japanese_title` 経路）を追加済み。

### 7.4 `n21a11` の構造原因（`eventnews` + `translate`）
- **`max_tokens=6144` 打ち切り 3/30**: v8 プロンプト長が v7 比 +27%（平均 `15,382 → 19,481` 字）、教師 `event_news` 出力長は `p90=9,622 / p95=11,654 / max=17,046` 字（`>12k` 87 行）。打ち切り 3 件はいずれも入力長上位 7 件（21k–26k 字）。加えて `ev-2d6ba919a399bedc:v1` で `unknowns` 反復ループを確認。
- **`dropped_lines` 71 行の硬違反内訳（73 件）**: **`anchor_length` 30（41%）**＋`anchor_not_found` 17（23%）＋日付系 16（22%）。`anchor_length` 30 件の実長は `[15, 16, 16, 18, 121..130 (19件), 135..176 (7件)]` と **77% が上限 120 / 下限 20 からの僅差（1〜10 字）**。教師側でも 8,987 個中 **929 個（10.3%）が 110–120 字に張り付いている**。
- **`verbatim` 48.1%**: 教師ユニーク 200 行実測で `drop_rows=0%`・`hard_issues=0` だが、**既に `needs_verbatim_rewrite = 12.0%`（24/200、目標 `<10%` 超）**、日付 soft 違反も各 ~10%（`date_not_in_text=21`, `date_role_conflict=21`）。
- **`article_translate` `major 1:3`**: `n20rd` は `n20r` に翻訳 DPO（`dpos3`）を重ねたモデル（[import_n20rd.sh](file:///path/to/kuebiko/data/cloud-runs/import_n20rd.sh)）だが、`n21a11` は SFT のみ・`translate` 露出 1 回（Sonnet 教師）。`dpos3` は元ワークツリー参照パスに現在不在。
- `eval_n21_ab.py` の `lost_token_rows` バグ（`restore_chunk` 忘れ）を修正し、`verify_token_integrity` と `--eventnews-max-tokens` / `--only-event-ids` を追加済み。

### 7.5 30 日間の本番呼出量（probe 較正優先度）
`org_identity_judge` **53,364**（較正済）、`geo_rescue_judge` **14,605**（未較正・`train_geo_rescue_model.py` で対応）、`pir_focus_claim_judge` **11,827**（旧 `yesno` 較正済、`nli3_a` 未較正）、`article_summary` **10,552**、`article_scope_judge` **10,189**（未較正）、`assign_evidence_judge` **2,672**（基準 `@gemma4` 不在）、`thin_body_judge` **1,102**（較正済）、`dedup_cluster_judge` **1,069**、`claim_direction_judge` **230**（未較正）。

### 7.6 前のモデルとの ΔW 補間について
`s26r`/`s27det28c`（`r=32`）・`n20r`/`n21a11`（`r=64`）は同一ベースでローカルにアダプタが残っているが、入力定義・スキーマ（`axes`・`v8r4/v8r8`・`judgment`・`focus_v62/v63`・`eventnews v7/v8`）が非互換のため、ΔW 補間は推奨しない（別週切替による `s27 + n20rd` の混在運用評価が本筋）。

---

## 8. 追加実測結果（2026-12-25 07:28 JST）

### 8.1 `dedup_judge` 実記事 80 ペア・独立正解（「あるべき姿」）評価（`task-2396` + `task-2406`）
`s26r` を基準にせず、PG の直近 30 日 `cluster` 帯から無作為抽出した 80 ペア（両記事本文あり 50＋実 `cluster` skip 30）に、ホスト bridge の Opus で独立正解付け（`ok: 80` / 拒否 `0`）し、両モデルを採点した。

- **独立正解の実態**:
  - 本文あり 50 ペア: `followup`（独自情報・新段階あり）**34 (68%)** / `reprint`（転載）**15 (30%)** / `distinct` **1 (2%)**。題名上 `unclear` の 34 件中 **27 件（79.4%）が `followup`**。
  - 全 80 ペア `title_should`: `unclear` **40 (50.0%)** / `duplicate` **36 (45.0%)** / `different` **4 (5.0%)**。
  - 実 skip 30 ペア: `content_hint = likely_same` **30/30**（題名上 `duplicate` 24 / `unclear` 6）。

| 指標（独立正解基準） | 理想 | `s26r` | `s27det28c` |
|---|---:|---:|---:|
| `title_should` 一致（80） | 100% | **57/80 (71.2%)** | **47/80 (58.8%)** |
| 予測分布（`dup`/`diff`/`unclear`） | 36 / 4 / 40 | 32 / 1 / 47 | **58 / 14 / 8** |
| **`followup` 誤スキップ（34）** | 4（題名上 dup のみ） | **6/34 (17.6%)** | **18/34 (52.9%)** |
| `distinct` 誤スキップ（1） | 0 | 0/1 | 0/1 |
| `reprint` スキップ（15） | 8 | 3/15 (20.0%) | **10/15 (66.7%)** |
| `gold=duplicate` 正答（36） | 36 | 24/36 | **36/36 (100%)** |
| `gold=different` 誤スキップ（4） | 0 | 0/4 | **1/4**（イラン関与否定） |
| **`gold=unclear` 誤スキップ（40）** | **0** | **8/40 (20.0%)** | **21/40 (52.5%)** |

- **具体例**: `s27det28c` は「イランが関与否定」vs「死亡第一報」（`surv:23`）・「CVE-2026-130196/136562 2 件＋対処詳細」vs「130196 修正版」（`surv:26`）・「1Password」（`surv:15`）・「Linux Dirty Wrap」（`surv:17`）をすべて `duplicate` で落とした。なお `s26r` 自体も `followup` を 6/34（17.6%）落としている。
- **⚠ 注意**: [filters.py](file:///path/to/kuebiko/src/pipeline/filters.py#L824-L836) の構造上、**`DEDUP_CLUSTER_JUDGE=0` にすると救済ゲートが無効化され `cluster` 帯が全件 skip される**（逆効果）。短期回避するなら「常に `None`（取込）を返す」等の変更が別途必要。本命は `s27b` でのクラス比率修正（`unclear ~50%`・`duplicate ~40%`・`different ~10%`）と、中長期的には題名のみ判定からの脱却。

### 8.2 非競合 `article_summary` 30 件 ＋ `TITLE_ZH_RETRY=1` 動作確認（`task-2354`）
- `s26r`: 平均 **`12.47s`** / エラー `0` / `rep_cut` `0` / `over_40s` `0` / `zh_translated` `4/6` / **`zh_retry_applied` `0/2`**
- `s27det28c`: 平均 **`14.13s`**（+1.66s）/ エラー **`1`**（`idx=21` `thecyberexpress.com/?p=116258`、再現性あり `35.09s`）/ `rep_cut` `0` / `over_40s` `0` / `zh_translated` `4/6` / **`zh_retry_applied` `0/2`**
- **新発見**: 本番と同じ `ensure_japanese_title`（`Step.ARTICLE_SUMMARY`）経路でも、**両モデルとも `181562`・`181510` を `title_zh_retry_rejected` で落とす**。構造対策として `Step.ARTICLE_TRANSLATE`（N 枠翻訳）への経路変更が有力。

### 8.3 `n21a11` `eventnews` 5 件 @ `max_tokens=8192` ＋ `dpos3` 確認（`task-2341`, `task-2354`）
- `schema_ok = 5/5`（エラー 0、`hit_cap = 0`）だが、`FACTS_MAX=60`（教師にも `max_facts=47`, `facts>20` が `110/710 = 15.5%`）のため大クラスタで **`facts=32〜53` 件**に膨張（`ev-75457877` は `drop=35` [`anchor_not_found=24`, `subject_far_from_anchor=10`]、`ev-2d6ba919:v1` は `UNKNOWNS_MAX=20` まで反復ループ）。
- **`discrepancies` は 32/32 出力すべて `0` 件**（教師でも `47/710 = 6.6%` のみ）。
- RunPod S3 上に `runs/dpos3/` と `backup/dpos3/` の残存を確認（`n20r` 初期値由来のため `n21` への流用は要別評価、基本は `n21b` 上で翻訳 DPO）。

---

## 9. 改善版 `_CTX_PROMPT`・`summary idx=21 @ 4096` 検証（`task-2522`, 2026-12-25 08:20 JST）

### 9.1 `s27det28c` `article_summary idx=21` @ `DEFAULT_MAX_TOKENS=4096`
- **合格**: `hit_token_cap=False`、所要 `24.44s`（うちモデルロード `4.01s`・純推論 `18.65s` / `78.4 tok/s`）、`output_tokens=1,463`、`chars=3,490`、`title_ja='欧州の物流企業が標的、多段階のスパイウェアとフィッシングキャンペーン'`。
- これにより §8.2 の `idx=21` 失敗は `eval_s27_ab.py` の旧ハードコード `max_tokens=2048` 由来と確定（`986a90fd` で修正済）。非競合 `article_summary` はエラー `0`・`rep_cut 0`・`>40s 0`。

### 9.2 改善版 `_CTX_PROMPT`（N 枠: `n20rd` / `n21a11`, ZH 6 + EN 12）
- 速度: `0.23〜0.56s`/件（モデル切替 0.0s）、中国語 6 件は両モデルとも **`zh=False` 6/6（未翻訳 0）**。
- 主要修正を維持: `ZH 4`（`FamilyMart`）・`EN 4`（`中国大使館`）・`EN 6`（`Newsletter`）・`EN 7`（`その後禁止される` [`n20rd`] / `禁止される` [`n21a11`]）。
- **残る弱点（`n21b` の `title_translate` SFT+DPO で解消予定）**:
  - `ZH 3`: 要約の直訳語に引かれ両モデルとも `米国司法部`（`米司法省` が自然）。
  - `ZH 4`: 両モデルとも `(全家便利商店)` 括弧書きが残る。
  - `n21a11` の `ZH 1`（`…設けるべきだ`）・`EN 10`（`…能力が非常に高い`）は散文調（`n20rd` は `EN 10` で `…生成に長ける` と比較的簡潔）。
- **Track A 判定**: `s27det28c` 切替時は現行 `n20rd`＋`TITLE_TRANSLATE_VIA_N=all`（`986a90fd`）で S 枠の中国語未翻訳・英語誤訳リスクを大きく解消可能。体言止め・`ctx` 引きずられ耐性は Track B（`n21b`）で根治する。
