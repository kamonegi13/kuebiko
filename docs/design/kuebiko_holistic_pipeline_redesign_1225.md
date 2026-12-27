# kuebiko パイプライン全体構造設計・分布非依存の学習/評価方針（2026-12-25）

> 状態 (2026-12-28 棚卸し): implemented: 86696cd8 (entry dedup, title translate), 83bb5df4 (v9-slim + discrepancy step), 803b4351 (n21b_sft). No DPO-named N model registered

> [!IMPORTANT]
> 本書は **全体設計と見積もりのみ**（[n21b_upstream_plan_1225.md](../handoff/n21b_upstream_plan_1225.md) の「分布ズレを埋める」案を破棄・上位互換化した版）。
> Claude 大量実行・RunPod 学習・本番デプロイ・旗変更・モデル割当変更はすべて**承認後**に実施する。教師元ファイルは上書きせず、すべて新しい名前で作る。

---

## 1. 全体像: 繰り返し出ていた単一の根本病理

今回 `s27` / `n21` / `dedup` / `title_ja` / `eventnews` で見つかった問題の大半は、別々のバグではなく **同じ 1 つのアンチパターン**だった。

> **根本病理**: 必要な材料が揃っていない、または 1 回の生成に異質な判断を詰め込みすぎた結果、モデルが「統計的な逃げ（事前確率・丸写し・空 `[]`・原文コピー）」に倒れざるを得ない構造になっている。

| 箇所 | 旧構造（何が無理だったか） | 実際に起きた崩壊 | 構造解（1 ステップ 1 責務） |
|---|---|---|---|
| **入口 `dedup_cluster_judge`** | 本文が無いのに題名だけで `duplicate` を確定 | `unclear` を `duplicate` に倒し `followup` を `s27` 52.9%（`s26r` 17.6%）喪失 | **実装済（`986a90fd`）**: 入口は URL＋`hard>=0.92` のみ。`cluster` 帯（`intra_batch` 含）は下流の本文・要約後ゲートへ一本化 |
| **見出し `title_ja`** | 要約・重要度・IoC・MITRE・被害組織と「翻訳」を S 枠 1 回に同居 | 中国語 4.3% に負けてコピー残存（`s26r`/`s27` とも 2/6 未翻訳・再試行も拒否） | **実装済（`986a90fd`）**: 非日本語見出し翻訳を N 枠（`ARTICLE_TRANSLATE`）＋参考要約 1 文目へ一本化（本文・MITRE と同枠） |
| **`eventnews` v8 本体** | 最大 10 記事 / 26k 字から 60 件の `facts`＋`anchor`＋`date_role`＋`caveats`＋`unknowns`＋**`discrepancies`（93% 空）**を 1 回生成 | `6144` 溢れ 3/30・`facts=32〜53` 膨張・`unknowns` 20 反復・`discrepancies` **0/32**・丸写し `48.1%` | **本設計（§2）**: ① スリム本体（`FACTS_MAX=25`, `UNKNOWNS_MAX=10`, `ANCHOR=12..160`, `MAX_TOKENS=8192`）から `discrepancies` を分離、② `2+` 記事専用の `discrepancy_check` を新設、③ 冗長入力の上限整理 |
| **翻訳 (`ARTICLE_TRANSLATE`)** | SFT のみ（露出 1・Sonnet 87.7%）、DPO 未使用 | `n20rd`（`dpos3` 統合済）に対し `major 1:3`（役職・水力発電所・段落融合） | **本設計（§4）**: 既存 DPO **75 対**＋新規 on-policy 誤訳対を厚く作成し、`n21b` SFT 上に DPO を載せる（見出し翻訳も同枠で最適化） |

---

## 2. 全体アーキテクチャ（2 枠責務分離＋1 ステップ 1 責務）

```mermaid
flowchart LR
  subgraph IN["入口 (本文取得前)"]
    U["URL一致 / hard(cos>=0.92)"] --> T["triage (S枠)"]
  end
  subgraph S["S枠: 抽出・分類・構造化 (s27det28c)"]
    T --> B["本文取得"]
    B --> SUM["article_summary (4096)<br/>+ judgment / axes / victim / ioc / kind"]
    SUM --> DD["下流・本文あり重複抑止<br/>content/cve/victim_org + pair_probe<br/>(重複は分析用に DB 保持)"]
  end
  subgraph N["N枠: 翻訳・総合・執筆 (n21b + DPO)"]
    SUM -->|"非日本語原題 + 要約1文目"| TR["title_translate / body_translate / actor_sync<br/>(全翻訳を N枠に一元化)"]
    DD -->|"代表記事を上限選択"| EN["eventnews スリム本体<br/>(headline/bluf/kp/facts≤25/caveats/unk≤10)"]
    DD -->|"2+ 記事のときだけ起動"| DC["discrepancy_check 専用段<br/>(決定論の数値/日付/CVE差候補 + 短い比較1回)"]
    EN --> SYN["synthesis / spotlight / deep_dive"]
    DC --> SYN
  end
```

### `eventnews` と `discrepancy_check` の境界設計（既存部品を最大限再利用）
- **再利用する既存モジュール**: `select_members`（`generator.py`）、`dedup_draft`（`list_dedup.py`）、`discrepancy_gate.py`、`quantities.py`、`identifier_gate.py`、`subject_gate.py`、`date_gate.py`、`v8_gate.py`、`runner.py` の書き直し経路。
- **段 1: `eventnews` スリム本体**
  - スキーマ変更: `FACTS_MAX=25`（現 60）、`UNKNOWNS_MAX=10`（現 20）、`ANCHOR_MIN_CHARS=12` / `ANCHOR_MAX_CHARS=160`（現 20/120）、`EVENT_NEWS_MAX_TOKENS=8192`（現 6144）。
  - **`discrepancies` 欄を単発生成の必須出力から外す**（後方互換として保存形 `EventNewsDraft.discrepancies` は維持し、段 2 の結果を差し込む）。
  - 入力整理: `select_members` の冗長転載抑制を確認し、同一事案内の完全転載で枠を消費しないようにする。
  - 運用上の安全網: `runner.py` で `unknowns` の完全一致・正規化一致を重複排除（`UNKNOWNS_MAX=10` との二重防御）。
- **段 2: `discrepancy_check`（`members >= 2` の事象のみ起動）**
  - **単記事事象では絶対に呼ばない**（`[]` 事前確率の汚染と無駄な推論を構造的に遮断）。
  - **入力**: 各記事 `[N]` の構造化要旨（媒体・公開日・被害組織・件数・CVE/影響版・S 枠 `summary`）＋ **決定論で抽出した差異候補**（`quantities` の数値不一致、`date` 不一致、CVE 集合差、被害組織差）＋ 必要箇所の原文抜粋。
  - **出力**: `DiscrepancyV8` のリスト（`conflict` / `absence` + 両側 `source_a`/`anchor_a`/`source_b`/`anchor_b`）、既存の `discrepancy_gate.py` で両側逐語を検証。
  - **モデル**: **N 枠 `n21b` の新タスク `[task: discrepancy_check]`** として SFT + DPO（2 枠方針を維持）。
- **将来の `s28` への波及（今回は触らない）**:
  - `TITLE_TRANSLATE_VIA_N=all` が本番安定したら、`s28` で `article_summary` の出力スキーマから `title_ja` を外し、S 枠を純粋な抽出・分析へ集中させる。

---

## 3. 分布非依存の学習・評価原則（最重要）

ニュースの比率（中国語比率・`3+` 記事比率・重複率・相違あり率・重大事案率）は時とともに必ず変化する。したがって **「今月のトラフィック比率に合わせる」ことは学習でも評価でも行わない**。

### 評価マトリクス（層化・能力単位で独立採点）
全体の勝率や現行モデル比ではなく、**現象 × モード別**に「あるべき姿」で採点する:

| 対象 | 必須の層化軸（件数は各層ごとに最低確保） | 合否で見る能力 |
|---|---|---|
| 重複排除（下流移行後） | `distinct` / `followup`（新CVE・反論・復旧段階・詳細追加）/ `reprint` / 言語横断 | `distinct`/`followup` の**誤抑止率**、`reprint` の抑止率（**件数比率で重み付けしない**） |
| `eventnews` スリム | `1記事` / `2記事` / `3+記事` × 言語（JA/EN/ZH/混在） | 事実忠実性・留保保持・`verbatim` 率・硬違反脱落率・打ち切り/反復 `0` |
| `discrepancy_check` | `conflict あり`（数値差・日付差・CVE差・主張対立）/ `absence` / `相違なし（複数ソース一致）` | **`conflict` 再現率**と **`相違なし` 誤検知率**（両方を別々に計測） |
| `translate`（本文） | `digit/scale` / `negation` / `role/title` / `infra_type` / `omission` / `long_clause` / `⟦K1⟧` 混在 | **誤り型ごとの重大誤訳率**（`sputnikglobe.com` 等単一媒体の偏りを排除） |
| `title_translate` | `JA（スキップ確認）` / `EN` / `ZH` / `略語・固有名詞` / `要約誤訳あり`（引きずり耐性） | 体言止め見出し品質・誤訳/未翻訳 `0`・要約の直訳語への引きずられ `0` |
| `article_summary` | `JA` / `EN` / `ZH` × `10万件超漏えい` / `IoC大量` / `調査中・留保あり` | `high` 基準忠実度・`4096` 内完走・主体/帰属精度 |

### 学習データ編成原則（トラフィック比率コピーではなくメカニズム網羅）
- **`discrepancy_check` SFT**: **`conflict あり` 約 50% / `相違なし` 約 50%**（`absence` も独立層として確保）— 現実の発生率 `6.6%` に合わせない。
- **`title_translate` SFT**: `ZH` / `EN` / `他言語` × `略語` × `要約に直訳語が混ざる負例` を均等に構成（`ZH` を 4% に薄めない）。
- **`event_news` SFT**: 破損教師の掃除（`verbatim` 91 行、`date` soft 違反）＋ **`1`/`2`/`3+` 記事をバランス良く網羅**（長さ・複数出典の頑健性のため。比率を現実に合わせるのが目的ではない）。

---

## 4. `n21b` 学習 ＋ 拡充 DPO 計画（Opus 枠活用）

利用者から「DPO の追加は良い・Opus 枠は余裕あり・多く作ってよい」と方針を受領済み。**ただし実行前に下表の件数・見積もりを承認いただく。**

### A. SFT データセット（`dataset_n21b_*`、元ファイル不変）
1. **`event_news` スリム版（既存 710 ユニーク行を変換・清掃）**:
   - `verbatim` **91 行**を Opus で書き直し（目標 `<5%`）
   - `date` soft 違反（`date_not_in_text=131`, `date_role_conflict=86` 等）を決定論＋Opus で点検修正
   - **`discrepancies` 欄を本体 JSON から分離**し、`FACTS_MAX=25` / `UNKNOWNS_MAX=10` 超過行（`>25` が 70 行）を重要度順に厳選圧縮（Opus）
   - 長さ・多出典の頑健性確保として `3+` 記事クラスタ（評価窓外）を **+80〜100 行**追加
2. **新タスク `[task: discrepancy_check]`（`2+` 記事専用）**:
   - 既存 `conflict` 47 行 + 新規抽出 `conflict` / `absence` **+130〜180 行** ＋ `相違なし` **~200 行**（計 **~380〜430 行**、**50/50 バランス**、すべて `discrepancy_gate` 検証済み）
3. **`title_translate`（見出し翻訳・体言止め＋`ctx` 引きずられ耐性）**:
   - `ZH` 60 / `EN` 60 / `略語・難語・他言語` 40 / **`ctx` に不自然な直訳語を含む耐性例** 40（計 **~200 行**、Opus 生成＋機械検査）
4. **`translate`（本文）**:
   - 既存 961 行の露出を **`1 → 2`**（＋既存ギャップ `lakh/crore/dozen` 規則確認）
5. **`synthesis` / `spotlight` / `deep_dive` / `deep_dive_select` / `actor_sync`**: `n21a11d_mix` の合格済み行をそのまま継承。

### B. 拡充 DPO パック（`n21b` SFT 完了後に多課題・高純度で実施）
> **リーク厳禁**: `fresh_1220_24`（現行評価 99 対）および新規の層化評価セットに使う窓はすべて除外し、**別の未評価窓＋on-policy 生成標本**から DPO 対を作る。

| 対象タスク | 対の件数（目標） | 重点的に罰する誤り型（`rejected` vs `chosen`） |
|---|---:|---|
| **`translate`（本文）** | 既存 **75 対** ＋ 新規 **150〜200 対** = **~225〜275 対** | 役職・機関誤訳、重要インフラ種別欠落（水力等）、段落融合、否定反転、桁/単位、欠落、補い、省略記号 `...` 消失、帰属脱落、`⟦K1⟧` 破損 |
| **`title_translate`（見出し）** | 新規 **80〜100 対** | 中国語コピー残存、散文調（`〜だ`/`〜ている`）、`ctx` 不自然訳語コピー、対象逆転（日本↔中国大使館）、時系列逆転、社名欠落 |
| **`event_news`（スリム本体）** | 新規 **120〜160 対** | 丸写し（`verbatim`）、`anchor_not_found`、留保脱落（`hedge_dropped`）、`subject` 誤り、`date_role` 混同、`unknowns` 反復、`facts` 冗長膨張 |
| **`discrepancy_check`** | 新規 **80〜100 対** | 相違見逃し（空 `[]` 逃げ）、同一事実の偽 `conflict`、片側のみ出典、帰属誤り |
| **合計** | **~505〜635 対** | 各対は別 Opus 文脈で「重い誤り残存 0」検証＋各ゲート 0 違反を通したものだけ採用 |

*(既存 75 対のうち `09504812` 3 対・`e37bfb7b` 1 対は投入前に目視確認する。)*

---

## 5. 見積もり（承認前・概算）

| 工程 | 実行先 | 回数 / 時間 | 費用目安 |
|---|---|---:|---:|
| ① SFT 清掃・新タスク作成（`verbatim` 91 / `date` / `>25 facts` 圧縮 / `3+` 100 / `discrepancy_check` 400 / `title_translate` 200） | ホスト bridge (Opus) | ~900〜1,100 回 | サブスク枠 |
| ② DPO 対作成（新規 ~430〜560 対：生成はローカル `n21b` SFT on-policy、修正＋独立検証は Opus） | ローカル GPU ＋ bridge | ローカル ~2〜3h<br>Opus ~900〜1,150 回 | サブスク枠 |
| ③ `n21b` SFT 学習（`rank 64`、~6,700〜7,000 行） | RunPod H200 | ~10〜11 時間 | **約 `$53〜58`**（`@ $5.29/h`） |
| ④ `n21b` 統合 DPO 学習（~500〜635 対・2〜3 epoch、既存 `dpos3` 方式） | RunPod H200 | ~1.5〜2.5 時間 | **約 `$8〜13`** |
| ⑤ 分布非依存・層化評価（新 `n21b` vs 旧 `n20rd`、独立「あるべき姿」採点） | ローカル GPU ＋ bridge | ~2h ＋ Opus ~200 回 | サブスク枠 |

**RunPod 実費合計目安: 約 `$61〜71`**（学習データ関門通過後に改めて最終承認を得る）。

---

## 6. 並行して進めるロードマップ

1. **Track A（`s27det28c`・再学習 `$0`・先に別週切替）**:
   - `986a90fd` 実装済み（`DEDUP_CLUSTER_SKIP`, `TITLE_TRANSLATE_VIA_N`, `eval_s27_ab.py 4096`）。
   - `08:20 JST` 以降: `task-2522`（新 `_CTX_PROMPT`＋`idx=21 @ 4096`）→ 残 4 probe（`geo` / `scope` / `direction` / `pair`）＋`nli3_a` 較正 → `ML 9 本` 再学習 → デプロイ・旗切替承認。
2. **Track B（`n21b`・本設計・別週切替）**:
   - **承認いただきたい 3 点**:
     1. §2 の全体構造（`eventnews` スリム化＋`discrepancy_check` 独立ステップ化＋`FACTS_MAX=25` / `UNKNOWNS_MAX=10` / `ANCHOR=12..160` / `MAX_TOKENS=8192`）でコード設計・実装へ進んでよいか
     2. §4 の Opus 教師清掃・新タスク・拡充 DPO 対作成（ホスト bridge 計 ~1,800〜2,250 回、サブスク枠・拒否時再送なし）を開始してよいか
     3. RunPod 予算目安（約 `$61〜71`）は関門通過後に再確認する前提でよいか
