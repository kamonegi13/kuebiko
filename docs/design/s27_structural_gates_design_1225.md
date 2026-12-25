# `s27` 再学習なし・構造ゲート具体設計（`article_scope` 共有＋`detect` 前段分離）（2026-12-25）

> [!IMPORTANT]
> 本書は [kuebiko_holistic_pipeline_redesign_1225.md](file:///path/to/kuebiko/docs/design/kuebiko_holistic_pipeline_redesign_1225.md) の **S 枠・下流ゲート側の補完設計**（実装・旗変更・デプロイ・`RULE_VERSION` 更新はすべて承認後）。
> `s27det28c` の再学習は行わない（`$0`）。

---

## 1. 全体設計への位置付け

全体設計（`1 ステップ 1 責務`・`分布非依存`・`2 枠責務分離`）のうち、既に **N 枠** は `eventnews` スリム化＋`discrepancy_check` 独立化＋`title_translate` 一元化へ進んでいる。本書は残る **S 枠下流のタイトルのみ決定論ルール 3 箇所** と **`detect_claim.skip_reason`（6/176）** を、**新しい重複概念や重複 LLM 呼出を増やさず** 既存の共有基盤へ統合する。

### 中核原則: 既存の `article_scope` を横断シグナルとして一本化する

`semantic_gate_decisions` の **`article_scope`**（[src/semantic_gates/article_scope.py](file:///path/to/kuebiko/src/semantic_gates/article_scope.py)）は既に本番で `shadow` 蓄積済み（2026-12-25 時点: **`10,251` 件** = `単一 7,737` / `なし 1,204` / `複数 889` / `一括 421`）であり、`s27det28c` 上でも **`AUC P(複数) = 0.9762`**（`prec 0.924`, FP `17→6`）が出ている。

さらに [src/eventnews/article_scope.py](file:///path/to/kuebiko/src/eventnews/article_scope.py#L82-L120) には **`SemanticGateScopeProvider` / `ChainedScopeProvider` / `KindScopeProvider`** の薄い受け口が既に用意されている。

```mermaid
flowchart LR
  SG["semantic_gate_decisions<br/>article_scope (単一/一括/複数/なし)<br/>既存 10,251 件蓄積済"] --> P["SemanticGateScopeProvider<br/>(LLM 呼出 0・バッチ SELECT)"]
  K["event_kind / digest_form<br/>(fallback)"] --> P
  P --> A["A. jp_ci_board / ci_posture<br/>(統計・調査・解説の除外)"]
  P --> C["C. vuln_notability<br/>(主題 CVE 判定: single/bulletin/multi/none)"]
  P --> D["D-2 第1段. detect_decompose<br/>(全員 none の塊を非主張候補に)"]
  D -->|"未記録時 / 漏れ実測時のみ"| D2["D-2 第2段. detect_claimability<br/>(専用 logprob、fail_open・条件付き)"]
  SUM["既存 summary + severity_axes"] --> A
  SUM --> B["B. importance_v2.is_recovery_only<br/>(タイトル + 要約 + 軸で新規被害を保護)"]
  SUM --> C
  MRG["D-1. score_merge_pairs<br/>+ ASSIGN_EVIDENCE_JUDGE / pair_probe_v3"] --> D0["detect_decompose<br/>(重複 4/6 の前段合流)"]
```

*(補足: `semantic_gate_decisions` の主キーは `(gate, subject_id, input_sha, model, probe_format, question_version)` であるため、`s26r` と `s27det28c` の記録は混ざらない。)*

---

## 2. コンポーネント別の具体仕様

### A. 敵対性・調査・詐称ゲート（[ci_posture.py](file:///path/to/kuebiko/src/cti/ci_posture.py#L72-L112) / [jp_ci_board.py](file:///path/to/kuebiko/src/ui/services/jp_ci_board.py#L108-L256)）

`jp_ci_board.py` は既に `summary` と `category` を SQL 取得している（追加 LLM 呼出 `0`）。`ci_posture.py` は既存引数の後方互換を保った任意引数で拡張する。

| 関数 | 現行（題名正規表現のみ） | 改善後（材料統合） | 記録なし/失敗時 |
|---|---|---|---|
| `is_survey_or_statistics(title, *, scope=None, event_kind="", summary="")` | `_SURVEY_PATTERN(title)` | `scope == ArticleScope.NONE` または `event_kind == "stats"` を優先（`title` に「侵害/流出/攻撃」等の実事案明示があるときだけ上書き確認ログを出す）。`scope` 未取得時は現行正規表現へフォールバック | 現行挙動（`fail_open`） |
| `is_nonthreat_mishap(title, *, summary="", actor="", category="")` | `_NONTHREAT_PATTERN(title)` かつ敵対語なし | 敵対語検査を **`title + summary`** に拡張し、かつ `actor in ("state", "criminal")` または `category in ("ransomware", "malware")` が付いていれば**敵対扱い（脅威側）を維持** | 現行挙動 |
| `is_brand_impersonation(title, *, summary="", impact="", victim_harm=None)` | `_IMPERSONATION_PATTERN(title)` かつ侵害語なし | 侵害実示唆（`_INTRUSION_EVIDENCE_PATTERN`）の検査を **`title + summary`** に拡張し、`impact in ("data_leak", "outage", "system_compromise")` または `victim_harm is True` なら**事象として維持** | 現行挙動 |

- **制御旗**: 新旗 `CI_POSTURE_SIGNAL_V2`（既定 `0`、値 `0|shadow|1`）。`shadow` では現行判定と差分（新しく拾った/外した件数と `article_id` のみ、本文なし）を構造化ログに記録する。
- **SQL 最小変更**: `jp_ci_board.py` の `_fetch_rows`（`L108-L117`）に必要時のみ `LEFT JOIN article_kinds` / `severity_axes`（または既存 batch 関数）を追加し、`SemanticGateScopeProvider(repo).scopes(aids)` を 1 回だけ呼ぶ。

---

### B. 復旧のみ続報ゲート（[importance_v2.py](file:///path/to/kuebiko/src/cti/importance_v2.py#L235-L295)）

`importance_v2_inline.py:221` と `repo_importance_v2.py:126` は **両経路とも既に `summary` を `build_inputs()` へ渡している**（追加 DB クエリ・追加 LLM 呼出ともに `0`）。

- **構造変更**:
  1. `ImportanceInputs`（`L175` 付近）に `summary: str = ""` を追加し、`build_inputs()`（`L235`）から透過する。
  2. `is_recovery_only(title: str, *, summary: str = "", axes: Mapping[str, str] | None = None) -> bool`:
     - 既存の `_RECOVERY_WORDS.search(title)` は維持（見出しが復旧・再開を伝えているか）。
     - `_NOT_RECOVERY_ONLY_WORDS` の検査対象を **`f"{title}\n{summary}"`** へ広げ、要約で「新たに流出判明」「拡大」「停止継続」「追加被害」を明かす続報を `recovery_only` で落とさないようにする。
     - `axes` に実害の明示（例: `axes.get("impact") in ("data_leak", "destructive")` かつ `confirmation == "confirmed"` で新規被害の記載が要約にある場合）の挙動を評価セットで比較してから採用を決める。
  3. **注意**: ここは `RULE_VERSION`（現 `"2026-10-24.12"`）に直結する。**旗 `IMPORTANCE_RECOVERY_SUMMARY_V2`（既定 `0`）を先に置き、評価合格後に `1` 化＋`RULE_VERSION` 更新**する（勝手な再計算を走らせない）。

---

### C. CVE 主題判定（[vuln_notability.py](file:///path/to/kuebiko/src/cti/vuln_notability.py#L101-L108) / [vuln_notability_query.py](file:///path/to/kuebiko/src/ui/services/vuln_notability_query.py#L80-L108)）

- **現行の弱点**: `is_roundup_article`（題名正規表現）と `cve in title` / `n_cves == 1` のみを見るため、見出しが製品名ベースで要約に 1 つの主要 CVE を詳しく扱う記事や、題名が普通の日報・製品解説に混ざった言及を誤判定しやすい。
- **改善後**: `vuln_notability_query.py` に `a.summary` 取得＋`SemanticGateScopeProvider(repo).scopes(aids)`（バッチ 1 回）を追加し、`is_subject(..., scope=None, summary="")` を以下の意味表で判定する。

| `article_scope` | 扱い |
|---|---|
| `multi`（独立複数事案のまとめ・日報） | `False`（まとめ記事とみなす。従来の `is_roundup` を置換/補強） |
| `none`（特定の事案なし: 解説・統計・製品紹介） | 原則 `False`（過去 CVE の事例引用・規制解説での言及を除外。`cve in title` でも解説記事なら主題化しないかは層化評価で確認） |
| `bulletin`（単一発行元の一括勧告: ベンダー複数 CVE 等） | `cve in title` または `n_cves == 1` を維持（一括勧告の悪用注目 CVE まで一括で捨てないため、`multi` と区別する） |
| `single`（特定 1 事案） | `cve in title` または `n_cves == 1`、または **要約内で該当 CVE が主語・主題として登場し他 CVE の列挙ではない**（実装はまず `scope` 併用＋`summary` 内単独出現の保守的規則で評価） |
| `unknown`（未記録・失敗） | 現行の `is_roundup` + `cve in title` / `n_cves == 1`（`fail_open`） |

- **制御旗**: `VULN_SUBJECT_SCOPE_V2`（既定 `0`、値 `0|shadow|1`）。

---

### D. `detect_claim.skip_reason` の 2 段前段分離（[detect_decompose.py](file:///path/to/kuebiko/src/assessment/detect_decompose.py#L250-L295) / [detect_cluster_claim.j2](file:///path/to/kuebiko/prompts/synthesis/detect_cluster_claim.j2#L25-L27)）

[det28c/train.jsonl](file:///path/to/kuebiko/data/mlx/dataset_s27_rb8_det28c/train.jsonl) の `detect_claim` `176` 行中、`skip_reason` 非空は `6` 行（`3.4%`）で、内訳は **重複 4 行**・**単記事の非主張 2 行**（row `904`: ベンダー新機能発表（宣伝）、row `3887`: 公的規制要件の解説記事）である。

#### D-1. 重複 4/6 の前段分離（新概念を作らない）
- **現状の穴**: `score_merge_pairs()`（`detect_decompose.py:549-588`）は `ASSIGN_EMBED_GATE` の判定器を使うが、docstring のとおり **probe 特徴量（`ASSIGN_EVIDENCE_JUDGE`）を呼んでいない** ため、強い語一致が弱い続報や表記揺れが `merge_for` をすり抜け、書き手 LLM の `skip_reason` まで到達している。
- **処置**:
  1. まず過去 4 行相当のクラスターについて、`score_merge_pairs` が逃した理由（`active_titles` 候補外 / 埋込閾値未満 / `merge_conflict_gate` ブロック / probe 不使用）を **ログ診断** で特定する。
  2. `merge_for` で判定しきれなかった境界帯の `(cluster, top_active_situation)` に対してだけ、既存の **`ASSIGN_EVIDENCE_JUDGE`**（`assign_probe_question`、`~0.2s`/組）を上限付きで当てる案を比較する（`pair_probe_v3` と二重化しない。`DETECT_MERGE_PROBE_FALLBACK` 既定 `0|shadow|1`）。
  3. **非対称リスク**: 誤合流は「本来開くべき新規情勢を消す」ため、`merge_conflict_gate` は維持し、閾値は誤合流側を厳しく抑えた高適合値にする。

#### D-2. 非主張 2/6 の前段分離（まず `article_scope` 再利用、足りなければ専用 `logprob`）
`det28c` の非主張 2 行はいずれも **1 記事クラスター** で、かつ [src/semantic_gates/article_scope.py](file:///path/to/kuebiko/src/semantic_gates/article_scope.py#L65) の `なし` 定義そのもの（`解説・論説・統計や傾向の報告・製品やサービスの紹介・手順の説明`）に該当する。

- **第 1 段（LLM 追加呼出 `0`・先行実装対象）**:
  - `detect_decompose.py` の `_write_one` 手前（`one_off_reason` と同じ位置、`L271-L285`）で、`SemanticGateScopeProvider(inp.repo).scopes(ids)` を参照する。
  - **規則**: クラスター内の **全記事** が `ArticleScope.NONE`（かつ `DETECT_NONCLAIM_GATE=1`）の場合のみ `action="skip", reason="non_claim:article_scope_none"` にする（1 本でも `single` / `bulletin` / `unknown` が混ざる塊は落とさない = `fail_open`）。
  - *注意*: 本番 DB で `article_scope` 記録が未到達の新着記事（毎時 `semantic_gates_job` 実行前）は `unknown` になるため、**`detect` 実行時点の被覆率** を Phase 1 で実測する。
  - *注意 2*: 上記 2 行（row `904`, `3887`）自体は現在 DB の `semantic_gate_decisions` には未登録（取得時期外）のため、Phase 1 の層化標本上で `s27det28c` の `article_scope` 判定を直接採点する。
- **第 2 段（条件付き実装: 第 1 段で漏れ or 未被覆率が無視できない場合のみ）**:
  - 新ファイル `src/semantic_gates/detect_claimability.py` + `Step.DETECT_CLAIMABILITY_JUDGE`（`local_only=True`, `on_unavailable="fail_open"`, `mode_env="DETECT_CLAIMABILITY_GATE"` 既定 `0`）。
  - **入力**: 塊内の各記事の `title + summary`（見出しのみ判定を禁止。`writer_articles_v2` と同じ要約を使う）。
  - **問い（`decision_probe.probe_choice`、`raw` モード `{"answer": "`）**: 「この塊の記事は、誰が・何をした・何が起きたかという具体的な事象や主張を含みますか（単なる製品・サービスの宣伝発表、一般解説、リンク集、手順書ではなく）？」 → `はい` / `いいえ`。
  - **利点**: `detect_claim` 課題接頭辞と `skip_reason=""`（96.6%）の自己回帰事前確率から完全に分離される（`~0.2s`/塊、残存クラスター数件のみなので遅延無視可）。
  - **安全網**: `positive="いいえ"`（落とす側）の閾値を `probe_thresholds.json` に `(s27det28c, gemma4)` キーで持ち、較正完了までは `shadow` のみ（`1` 昇格禁止）。
- **プロンプト整理（Phase 3 / `s28` 向き）**:
  - D-1・D-2 が `1` で本番安定した後、[detect_cluster_claim.j2](file:///path/to/kuebiko/prompts/synthesis/detect_cluster_claim.j2#L25-L27) の `skip_reason` の役割を縮小・撤去し、`title_ja` 撤去と合わせて `s28` で「claim 1 文を書く」単機能へ寄せる。

---

## 3. 分布非依存の較正・層化評価設計

現在のトラフィック比率（宣伝率・復旧率・まとめ率・非主張率）には合わせず、**各能力を層ごとに均等以上の標本で「あるべき姿」に照らして独立採点**する。

| 対象 | 最低限の層化標本（目安） | 主指標・合否の考え方 |
|---|---|---|
| A. `ci_posture` | `真の統計/解説 25` / `侵害含む調査記事 25` / `純事務事故 25` / `敵対併用事故 25` / `純ブランド詐称 25` / `侵入実害あり詐称 25` | 偽除外（実脅威を落とす率）と偽混入（非事象を脅威計上する率）を層別に報告 |
| B. `importance_v2.is_recovery_only` | `純復旧・再開続報 30` / `題名は復旧だが要約に新規被害・継続障害 30` | 後者の**誤 `recovery_only` 化（見逃し）を最小化**しつつ、前者の除外率を維持 |
| C. `vuln_notability.is_subject` | `single + 要約に主題 CVE 25` / `bulletin 複数 CVE 25` / `multi 日報・まとめ 25` / `none 解説での過去 CVE 引用 25` | `multi`/`none` からの誤昇格と、`single`/`bulletin` の主題 CVE 取りこぼしを別々に計測 |
| D-2. `article_scope(none)` / `detect_claimability` | `実事象（低重要度含）40` / `製品発表・宣伝 20` / `規制・制度解説 20` / `リンク集・手順書 20`（`s27det28c` 上で採点） | **誤スキップ（実事象の喪失）を最優先で抑制**（目標 `<= 2%`）。第 1 段 `article_scope` の取りこぼし件数で第 2 段の要否を決定 |
| D-1. `detect` 重複前段 | `追跡中情勢と同一の続報 30` / `似た主語・別事案 30` | 誤合流（別事案を潰す率）を厳しく抑えた上での重複回収率 |

> **モデル別較正の徹底**: `geo_rescue_judge` では `s26r → s27det28c` で確率目盛りが `0.50 → 0.10` 付近に大きくシフトした。したがって `detect_claimability`（第 2 段採用時）も `article_scope(none)` の閾値も、必ず **`s27det28c × gemma4` 上の標本で `P(...)` を実測して決める**（素の `0.5` を本番に置かない）。

---

## 4. 実装順序・承認境界・ロールバック

| Phase | 内容 | 費用 | 本番影響 / 承認 |
|---|---|---|---|
| **Phase 0（準備）** | 旗 4 本を `config/runtime_flags.yaml` 登録（すべて既定 `0`）: `CI_POSTURE_SIGNAL_V2`, `IMPORTANCE_RECOVERY_SUMMARY_V2`, `VULN_SUBJECT_SCOPE_V2`, `DETECT_NONCLAIM_GATE`。A/B/C/D-2(第1段) を後方互換・`fail_open` で実装＋単体テスト。D-1 は過去 4 行相当の `score_merge_pairs` ログ診断を実施 | **`$0`** | **本番挙動変化なし**（旗 `0`）。デプロイは承認後 |
| **Phase 1（較正・`shadow`）** | `ARTICLE_SCOPE_GATE`（`decide_by: '2026-12-12'` 超過）の `s27det28c` 棚卸し。§3 の層化標本を抽出し、**Opus（独立基準）でラベル付け**＋ローカル GPU で `s27det28c` 確率を採点。`detect` 実行時点の `article_scope` 被覆率と取りこぼしを測定し、第 2 段（`detect_claimability.py`）の要否を確定 | ローカル GPU + Opus 少数（承認後） | `shadow` 記録のみ・出力不変 |
| **Phase 2（段階昇格）** | 層化評価で合格した項目から順に旗を `1` へ（`IMPORTANCE_RECOVERY_SUMMARY_V2` は `RULE_VERSION` 更新を伴う）。`probe_thresholds.json` は承認後に `--write` | **`$0`** | **個別の旗変更・デプロイ承認必須**。異常時は旗 `0` で即時ロールバック |
| **Phase 3（`s28` 整理）** | `TITLE_TRANSLATE_VIA_N=all`・D-1/D-2 の本番安定後、`s28` で `title_ja` と `detect_cluster_claim.j2` の `skip_reason` をスキーマから分離 | 将来計画 | 別計画 |

---

## 5. 今回確認できた既知の事実・留保
- **`_is_thin_body`**（[briefing.py](file:///path/to/kuebiko/src/pipeline/briefing.py#L631-L642)）は既に本文 `<600` 字を参照し、2 段目に `THIN_BODY_JUDGE`（`AUC 0.9955`）を持つため対象外。
- **`article_scope` 本番蓄積済み**: `10,251` 件（`単一 7,737` / `なし 1,204` / `複数 889` / `一括 421`）は現行本番モデル（`s26r`）側で蓄積されたものを含む。`s27det28c` 切替時は `(model, probe_format)` 別記録になるため、切替直後は `unknown`（=`fail_open`）が多くなる期間が生じる。**切替前の `s27det28c` バックフィル要否** も Phase 1 で見積もる。
