# `s27det28c` 切替可否 統合レポート（Track A・`$0` 計測完了）（2026-12-25）

> 状態: 記録 (現行の仕様ではない) — 2026-12-28 棚卸し (applied same day (bdc87b8c))

> [!IMPORTANT]
> 本書は **判断材料のみ**。本番 `config/models/*.json`・`probe_thresholds.json`・`.env` 旗・DB rubric・`severity_axes.py`・`POST /api/v1/model-tiers`・デプロイ・push はすべて**未実施（別承認待ち）**。

---

## 1. 総合評価（`s27det28c` vs `s26r`、および「あるべき姿」）

**結論: `DEDUP_CLUSTER_SKIP=0`（`986a90fd`）＋ `TITLE_TRANSLATE_VIA_N=all`（`986a90fd`）＋ `201cd96a`（引用符バグ修正）を同時適用する前提で、`s27det28c` は切替可能な水準。**

- **大きく改善した領域**:
  - 生成盲検 214 対: **`87 : 53 : 74`**, `major`: **`38 : 8`**（特に `pir_daily_focus 18:1:1`・`victim_record 10:1:1`・`article_summary 21:9:0`）
  - `article_summary @ 4096`: **エラー `0`・`rep_cut 0`・`>40s 0`**（10 万件超漏えい 4 件をすべて正しく `high` 判定）
  - プローブ: `thin_body`（`AUC 0.9955`）、`pir_focus_claim`（`ECE 0.141→0.053`）、`org_identity`（`AUC 0.9414→0.9599`、OOF 誤同一視半減）、`article_scope`（`AUC P(複数) 0.9728→0.9762`、FP `17→6`）、`nli3_a s5`（`0.9857→0.9974`）、`claim_direction`（`s26r`/語表が見逃した矛盾を検知）
  - ML: **`severity_s3` PASS**（`AUC 0.9123→0.9195`, `prec +2.2pt`, `rec +4.4pt`）、**`detect` 対照超え**（`s26r 0.9177→0.9246`, `+0.0069`, `p_worse=0.0025`）
- **構造対処済みの重大リスク**:
  - `dedup_judge`（`followup` 誤スキップ `17.6%→52.9%`）→ `DEDUP_CLUSTER_SKIP=0` で題名のみ判定を外し解消
  - 中国語見出し未翻訳（両モデルとも `4/6`）→ `TITLE_TRANSLATE_VIA_N=all` で N 枠へ移管（`n20rd` で `6/6` 翻訳済）
- **正直に残る弱点・トレードオフ**:
  1. **`geo_rescue` LR（実質的後退点）**: `wAUC 0.9533 → 0.9339`（`rec 0.9072 → 0.8532`, `fp 15.83% → 16.51%`）。原因は `qw` 改善（`0.8919→0.8996`）に対し **`qc`（`0.7199→0.6341`）・`qd`（`0.8100→0.7566`）** が低下したため（logit 変換でも `wAUC 0.9346`, `rec 0.8667`）。
  2. **`pair_judge_v3`（884 組フル再採点完了）**: 代償 `2*FP + FN` が **`103 → 106`**（+3 点）。`recall` が `0.8024 → 0.8702`（`FN 67→44`）へ改善した一方、`precision` が `0.9379 → 0.9049`（`FP 18→31`）。
  3. **生成タスクの軽微〜中程度の後退**: `judgment` `3:7:2`（`major 1:0`・軽微差中心）、`ach_aux` `3:6:0`（`major 2:1`）、`detect_claim` `3:5:2`（`major 0:1`・日付種別誤り 1 件）。
  4. **`nli3_a` ドメイン外（`ledger`）**: `0.7321 → 0.6315`（本命 `s5` は `0.9857 → 0.9974` のため用途限定で可）。

---

## 2. ML Staging 再学習・評価 全結果（`$0`・本番不変）

すべて `config/models/*.json.staging` にのみ出力（未コミット・未適用）。

| ファイル | `s26r`（現行 / 対照） | `s27det28c` staging | 判定 / メモ |
|---|---:|---:|---|
| `severity_s3_model.json.staging` | `AUC 0.9123` / `prec 0.672` / `rec 0.806` | **`AUC 0.9195` / `prec 0.694` / `rec 0.850`** | **`pass`**（全指標改善） |
| `detect_model.json.staging` | `control 0.9177` / `current 0.9243` | **`0.9246`**（`+0.0069`, `p_worse=0.0025`） | `unmeasured`（`new_only_opens` 人手審判のみ未実施） |
| `pair_model.json.staging` | `prec 0.97826` | **`prec 0.97814`**（差 `-0.00012`） | 機械 `fail`（**事実上完全同等**） |
| `relation_model.json.staging` | `rec 0.1538`（`10/65`） | `rec 0.1385`（`9/65`, `prec 0.818`） | 機械 `fail`（**1 件差**、過去 DB 未付与 37,876、窓 365d） |
| `deep_dive_model.json.staging` | 相関 `0.522` | 相関 `0.516`（差 `-0.006`） | **※ `s27` と無関係**（`--kinds`/`--axes` 未使用、時期差）→ 現行維持可 |
| `geo_rescue_model_gemma4.json.staging` | `wAUC 0.9533` / `rec 0.9072` / `fp 15.83%` / `thr 0.350` | `wAUC 0.9339` / `rec 0.8532` / `fp 16.51%` / `thr 0.425` | **実質後退（`qc`/`qd` 低下）**。切替時は要許容判断 ※1 |
| `pair_judge_v3.json.staging` | `prec 0.9379` / `rec 0.8024` / `FP=18, FN=67` / **`cost=103`** | `prec 0.9049` / `rec 0.8702` / `FP=31, FN=44` / **`cost=106`** | 884/884 `fail=0`、**`cost +3`**（`rec +6.8pt`, `prec -3.3pt`）※2 |

- ※1 [train_geo_rescue_model.py](../../scripts/train_geo_rescue_model.py#L197) は `probe_model` を `"kuebiko-sft:s26r"` 固定で書き出す。切替採用時は metadata 修正が必要。
- ※2 [train_pair_judge_v3.py](../../scripts/train_pair_judge_v3.py#L121) は `kinds_model` を `"kuebiko-sft:s26r"` 固定で書き出す（`probe_model` は `"kuebiko-sft:s27det28c"`）。

---

## 3. 全プローブ較正サマリ（`@gemma4`、`--write` 未実施）

| Probe | 30日呼出量 | `s26r@g4` → `s27det28c@g4` | 備考 |
|---|---:|---|---|
| `org_identity_judge` | 53,364 | `AUC 0.9414 → 0.9599`（OOF 誤同一視半減） | 要 `--write` |
| `geo_rescue_judge` | 14,605 | `qw 0.8919→0.8996`, `qc 0.7199→0.6341`, `qd 0.8100→0.7566` | 上記 LR 参照 |
| `pir_focus_claim_judge` | 11,827 | `yesno ECE 0.141→0.053`（`+7.4pt`）、`nli3_a s5 0.9857→0.9974` | `ledger` 外は `0.6315` |
| `article_scope_judge` | 10,189 | `AUC P(複数) 0.9728→0.9762`（FP `17→6`） | Phase 0 横断再利用の基盤（`9e9ad26a`） |
| `assign_evidence_judge` | 2,672 | `AUC 0.9589`（`ece_platt 0.022`） | `s26r@g4` 基準 report なし |
| `thin_body_judge` | 1,102 | `AUC 0.9951→0.9955` | 良好 |
| `claim_direction_judge` | 230 | 矛盾検出の拡張を確認 | 未較正（現行語表との比較済） |

---

## 4. 選択肢（ご判断待ち）

### 案 A（推奨）: `s27det28c` を `n20rd` 維持のまま先行切替（別承認）
- **同時適用項目**:
  1. ローカル `main` デプロイ（`986a90fd`・`201cd96a`・`9e9ad26a`、新構造ゲート 4 旗は `0` のまま）
  2. `.env` 旗変更: `DEDUP_CLUSTER_SKIP=0`・`TITLE_TRANSLATE_VIA_N=all`
  3. `probe_thresholds.json --write`（`s27det28c@gemma4`）
  4. `severity_axes.py` の `recent_action` 除去・DB rubric 更新（`release_checklist_n21_s27_1224.md` §4）
  5. ML swap（`severity_s3` / `detect` / `pair` / `relation` / `geo_rescue_model_gemma4` / `pair_judge_v3` ※1・※2 のメタ修正後。`deep_dive` は現行維持可）
  6. `POST /api/v1/model-tiers` で `fast` / `reasoning` を `kuebiko-sft:s27det28c` へ切替（`narrative=n20rd` 維持、`s26r` にロールバック期限付き例外を付与）
- **受け入れるトレードオフ**: `geo_rescue` LR 回収 `-5.4pt`（`fp +0.7pt`）、`pair_judge_v3` `cost +3`（`FP +13, FN -23`）、`judgment`/`ach_aux`/`detect_claim` 軽微〜中程度差。
- **監視**: 48h（`alert` / `geo_rescue` / `article_summary` / `title_translate` / `eventnews` 混在整合）。

### 案 B: 切替保留（`s26r` 維持）
- `geo_rescue`（`qc`/`qd`）低下または `pair_judge_v3` の `FP +13` を避けたい場合は、`s26r` を維持して `n21b` 完了を待つか、`geo_rescue` を `s28` 改善対象へ送る。

---

## 5. 関連バックグラウンド（2026-12-25 12:34 JST 時点）
- Track B `n21b_sft`（`yrk30a4afqhdpj`, `NVIDIA H200`, `$5.29/h`）は順調稼働中（`task-3213` 監視中）。
- 未追跡の staging ファイル 7 本（`config/models/*.json.staging*`）は未コミット保持（案 A 承認後に正式反映、案 B なら削除）。
