# 02. 要件定義 & 2 層分離アーキテクチャ

> 前提: [01_step_inventory_and_baseline.md](01_step_inventory_and_baseline.md)（Rev 2: Opus レビュー反映済）。

---

## 1. 要件定義

### 1.1 機能要件（FR）
- **FR-01（切断基本処理と段階的記事ビューの責務分離、M-7）**:
  - **切断・予算の基本処理**は `src/tools/text_budget.py` に一本化する（文境界カット・段落境界カット・差異箇所ウィンドウ・優先段落抽出・出力 `hit_cap` 記録）。
  - **L0 / L1 / L2 の記事整形**は `src/tools/article_views.py` に一本化する。旧関数（`body_head`・`truncate_body` 等）の移行先と削除時期を明記し、新規コードでの無言直接スライスを静的テストで禁止する。
- **FR-02（予算管理・省略・出力切断の完全可視化、M-6・M-12・R-1）**:
  - 記事数足切り・文字数カット・出力 `hit_token_cap` を `generation_inputs.input_json`（再生・教師生成のハッシュ入力を汚さない）とは独立した **専用テーブル `prompt_budget_log`** へ記録する（30 日保持・`data_registry.yaml` 登録）。
  - **Wave 1 では計測記録のみを行い、既存ステップの破棄・再試行挙動は 1 バイトも変更しない（R-1）**。`hit_token_cap` 時の厳格破棄・再試行規約の変更は旗つきで Wave 2（`OUTPUT_CAP_STRICT_RETRY`）へ分離する。
  - M3 所見監視 `Monitor(name="prompt_budget_health", ...)` は異常切り詰め率・`hit_cap` 急増に加え、**「直近 24h の記録 0 件（計測漏れ）」も所見化**する。
- **FR-03（割当 ID と引用 `[N]` の分離＆無害化後 `IndexedSource.shown_text` 正の接地契約、H-8・M-8・R-2・M-14）**:
  - **L0（軽量索引・クラスタ割当用）の識別子 `<ref: N>`** と、**L1/L2（最終生成・事実引用用）の引用番号 `[N]`** を明確に分離する（R-2）。L0 記事が `[N]` 引用母体へ混入することを禁止しつつ、`W2-02`（大型クラスタの残余記事提示）のような割当・俯瞰用途では `<ref: N>` で全件提示できる。
  - 複数記事工程の接地検証は、プロンプト文字列の正規表現逆解析ではなく **無害化後（かつ KB 補足除外後）の `IndexedSource.shown_text` を SSoT** とする（既存逆パーサは SFT 教師オフライン検査用のみ）。
  - 無害化（`sanitize_article_text_for_prompt`）は行頭 `[N]`・`##` に加え、**`<!-- END_CANDIDATES -->`・`---`・`[task:`** も必ずエスケープし、外部記事による終端記号・タスク印の偽装を防ぐ（M-14）。
  - 実本文/実要約の有無（`assert_has_substantive_text`）は **`view_level in ("L1", "L2")` かつタイトル・KB 補足を除いた `shown_text` 本文が 20 字以上** で判定する（要約が空の L1 や L0 要約 1 行を確実に除外、R-2）。`article_id` 前方一致は最小長 16 字かつ一意一致のみ許可し、曖昧なら破棄する。
- **FR-04（`STATIC_FIRST`＋実測確認済 KB 配置規約、H-10）**:
  - 新規および次期 SFT プロンプトは **`[task: <name>]`（役割ロール不変）→ 静的指示・rubric・出力スキーマ → 共有コンテキスト → 可変データ → 任意 KB 事実カード** の順を原則とする。
  - KB カードの最終配置（記事枠内 vs 後置独立ブロック）は、Wave 3 教師作成前に **予備実験 `WF-P02`** で反例耐性・幻覚・品質を直接比較して確定する。本番注入（`src/kb/fact_card.py::attach_fact_card`）と教師生成（`src/kb/sft_parity.py`）は **同一の配置関数** を呼び（バイト一致テスト固定）、**本番側の既定配置は Wave 3 切替まで現行固定**とする（H-10）。万一 `"inline"` を採用する場合、`IndexedSource.shown_text` からは KB 補足文を必ず除外する（H-10）。
- **FR-05（タスク固有フローの適正化）**:
  - `discrepancy_check`（Wave 2）: 先頭 1,800 字を維持＋差異箇所ウィンドウを追加、入り切らない差異は `diff_lines` から除外記録し、`shown_excerpt` を照合母体にする（H-4）。
  - `synthesis_detect`（Wave 2）: 過去統合実績で再現率較正したクラスタ別 `active_titles` 絞り込み＋`Step.DETECT_CLAIM_WRITE` の 2×2 評価（目的＝重複開設抑止・注意散漫解消。クラスタ大時は間引かず L0 併用または分割処理、H-2）。
  - `pir_spotlight`（Wave 2）: **`event_items` による同一事象の事前集約 → 決定論的多様性選抜（GPU 0）＋有界 L1（総予算 16,000 字・1 件上限 1,200 字）** を基本案とする（H-6/H-7）。LLM 選抜は `s28` 学習後の Wave 3 で比較する。
  - `event_news`（Wave 2）: 9 記事超事象のカバレッジ選抜に **事象中心類似度下限・まとめ記事除外・識別子加点上限・前回採用メンバー優先** を組み込む（M-4）。
  - `digest_deep_dive`（Wave 2）: 先に出力 `hit_cap`（20%）の原因を解消したうえでプール拡張・L1 予算見直しを実施（M-12）。
  - `synthesis_analysis` / 単一記事長文（Wave 2）: `implication` 文境界統一（旗つき）、`extract_priority_body` への定型除去・見出し関連性フィルタ追加（M-5）。
- **FR-06（Wave 0 の厳格分離 0a / 0b、H-3・H-5）**:
  - **Wave 0a（100% バイト不変）**: ループ順反転・ローテーション付 PIR グループ化・`max_tokens` 明示・未使用クエリ削除・退役 shim 削除のみ。
  - **Wave 0b（出力変更を伴う非 SFT `dialog` 修正）**: `assistant_chat`・`pir_compile`・`selector_proposal`・`precise_search` は旗つきで 2027-01-01 以降に有効化。`title_translation` 後置は根拠薄弱かつ途中失敗リスクがあるため Wave 0 から除外（H-3）。`editorial_stance` 削除は Wave 3 限定（H-5）。

### 1.2 非機能要件（NFR）
- **NFR-01（SFT パリティ厳守・無断配置変更の禁止）**: `RESIDENT_SLOTS`（`s27det28c` / `n21b_sft`）学習済みステップへのプロンプト順序変更・rubric 変更・`[task: ...]` ロール移動は **次期 SFT 再学習なしに本番適用しない**。
- **NFR-02（ML 特徴量分布＆7 プローブ閾値の連動保護、H-9）**: Wave 3 で S 枠（`s28`）を更新する際は、① 全 **7** logprob プローブ閾値の再較正（`org_identity`, `thin_body`, `claim_support`, `subject_harm`, `assign_evidence`, `pir_focus_claim`, `geo_rescue`）、② `s28` での特徴量再生成（約 75 GPU 時間を見込む）と全 9 ML モデル（[01 §5](01_step_inventory_and_baseline.md)）の再学習、③ `s28` 要約からの `n22` 教師生成、の厳格な直列順を守る。
- **NFR-03（現実的な GPU 目標とキャッシュ前提確認、H-1・R-5・M-1）**:
  - **Prefill 目標**: Wave 3 の `STATIC_FIRST` 化対象ステップ**合計の prefill 時間 `-40〜70%`**（対象 prefill 953〜1,115 分/月の 40〜70% 減＝約 **380〜780 分/月**、総 GPU 14,860 分/月に対して **`-2.6〜5.3%`**）。※ `pir_daily_focus` のような固定部の小さい個別 step ではなく対象合計で判定する。30% 級の総 GPU 削減は decode・呼出回数削減（`event_news` 再生成抑止・翻訳最適化等）として別テーマで扱う。
  - **キャッシュ前提確認 (`WF-P01`)**: Wave 3 着手前に Ollama MLX が複数 step 交互呼出で KV キャッシュを保持するか（単一系列 vs 複数スロット）を実測し、単一系列なら step 単位バッチ順変更を併せて設計する。
- **NFR-04（再現性・原子ロールバック版・旗管理、H-11）**: 全変更にロールアウト旗を設け、Wave 3 切替時は「モデル・テンプレート・ML モデル・プローブ閾値・KB 設定」を **1 つの版としてまとめて切替・即時復旧できる構造** とし、7 日監視完了前に旧モデル（`ollama rm`）や旧テンプレートを削除しない。
- **NFR-05（プロンプトインジェクション緩和と `local:` 隔離、M-14）**:
  - 外部記事テキストはデータ専用として明示的な区切り記号＋末尾の短い再指示を置き、バッチ工程では自律的な無制限ツールループを持たないことで攻撃面を抑える（既存の対話 `assistant_chat` は読取専用 3 call 上限を維持）。
  - 攻撃文混入記事に対する耐性テスト、および「KB カードにしかない CVE/組織が記事接地テストで必ず失敗する」テストを単体テスト固定する。`local:` 隔離（`test_kb_local_isolation.py`）を維持する。

---

## 2. 2 層分離アーキテクチャ

```mermaid
flowchart TD
    subgraph Shared["横断共通層 (Common Prompt, Budget & Citation Foundation)"]
        TB["text_budget.py<br>切断基本処理・予算配分・prompt_budget_log・hit_cap 規約"]
        AV["article_views.py<br>L0 索引 / L1 有界完全要約 / L2 段落本文 整形"]
        CC["citation_contract.py<br>IndexedSource.shown_text 正・行頭無害化・終端記号"]
        PL["fact_card.py + sft_parity.py + check_prompt_parity.py<br>STATIC_FIRST 規約・本番/教師同一 KB 配置・パリティ関門"]
    end

    subgraph Tasks["タスク固有オーケストレーション層 (Task-Specific Flows)"]
        T1["単一記事系 (10 steps)<br>1 発実行・Wave 3 で STATIC_FIRST + KB"]
        T2["プローブ/ペア系 (9 steps)<br>Wave 0a ループ/バッチ最適化・Wave 3 閾値再較正"]
        T3["pir_spotlight (異種事象俯瞰)<br>Wave 2: 事象集約 + 決定論的多様性選抜 + 有界 L1 (16k)<br>Wave 3: 3 段階間 KV キャッシュ解放 + (検証の上) LLM 選抜比較"]
        T4["event_news / discrepancy_check (同一事象統合)<br>Wave 2: 類似度下限/前回優先カバレッジ選抜 + 1800字維持+差異窓"]
        T5["synthesis_detect (クラスタ検出)<br>Wave 2: 較正済クラスタ別 active_titles + DETECT_CLAIM_WRITE 2x2"]
        T6["digest_deep_dive (全件採点)<br>Wave 2: 出力 hit_cap 解消後プール拡張・後段 L1 予算増"]
        T7["対話系 (5 steps, 非 SFT)<br>Wave 0b: valid JSON クリップ + 静的先頭化 + 基準つき分割 rerank"]
    end

    Shared --> Tasks
```

---

## 3. KV Prefix Cache & `[task: ...]` 設計規約（`STATIC_FIRST`）

### 3.1 標準プロンプト骨格（新規および Wave 3 SFT 対象）
```text
[task: <step_marker>]              ← ① タスク切替印（先頭固定・既存の user/system ロール不変）
<persona + 静的指示・採点基準・出力スキーマ・few-shot 例>  ← ② 100% 静的前半
---
<共有コンテキスト: PIR 定義 / 期間 / 候補記事一覧など>     ← ③ バッチ・段階内共通部
<!-- END_CANDIDATES -->            ← 明示的終端記号（H-8: 後置要素の取り込み防止）
---
<可変対象データ: 個別記事 L0/L1/L2・ステージ指示・設問>    ← ④ 毎呼出で変わる部
---
[参考: 確認済み基本情報（...）]    ← ⑤ 任意 KB 事実カード（最終配置は WF-P02 実測で確定）
```

### 3.2 絶対不変条件
1. **`TaskPrefixClient` ロール不変**: `system` が空のタスクに `system` を新設しない（`[task: ...]` の `user`→`system` 移動を防止）。
2. **`IndexedSource.shown_text` 正の接地検証（H-8）**: 本番アンカー・識別子検証は `IndexedSource.shown_text` のみを参照し、プロンプト文字列の正規表現逆解析への依存を解消する。後置 KB カードや `stage` 行が記事テキストとして誤認識されないことを単体テストで固定する。
3. **時間的漏えい防止（M-10）**: 過去記事の評価・SFT 教師生成では、記事公開日時点より後に発生した組織統合・買収・事案情報を KB カードへ混入させないよう、静的永続属性（国・業種・NISC 重要インフラ・親会社等の基礎属性）に限定し、スナップショット固定日と評価期間の関係を事前登録書へ明記する。
