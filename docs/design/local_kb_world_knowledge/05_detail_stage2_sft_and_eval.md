# 05. 詳細設計 — Stage 2（最小事実カード・次期 SFT 統合）と事前登録検証計画

> 前提: [04_detail_resolver_and_stage1.md](04_detail_resolver_and_stage1.md)。
> 本書は、Claude Opus レビュー指摘（H2〜H4・H13・H14・M4）を反映した Stage 2 の暫定境界、不変スナップショット固定契約、および統計的に妥当な事前登録検証計画（`KB-V01`〜`KB-V08`）を定める。

---

## 1. Stage 2: 最小事実カード（`KBContextCard`）仕様（`src/kb/fact_card.py`）

### 1.1 設計原則と対象範囲の厳格化（H13・M4）
1. **初期対象の明確化（H13 対策）**:
   - **`Step.ARTICLE_SUMMARY` は Stage 2 第 1 波から外し暫定保留とする**（`victim_org` は `ARTICLE_SUMMARY` の*出力*であり、要約前に 38 万別名で本文全文走査する言及抽出器は別個の偽陽性問題を生むため。必要なら専用の言及抽出器設計＋評価を経て第 2 波で検討する）。
   - **Stage 2 第 1 波の対象**: すでに構造化抽出済みエンティティ（`victim_orgs`・`affected_vendor`・`affected_product`・`tools`）を入力として受け取れる **要約後段の 5 step** に限定する：
     1. `Step.SEVERITY_AXES`（`target=critical_infra` / `victim_size` の精度向上）
     2. `Step.JUDGMENT_CLASSIFIER`（`i_infra` / `intent` の精度向上）
     3. `Step.EVENT_NEWS`（複数記事統合時の同一組織・親子関係把握）
     4. `Step.SYNTHESIS_GROUND_INCREMENTAL` / `ACH`（国内組織事案での日本含意精度向上）
     5. `Step.PIR_LLM_JUDGE`（日本 CI・サプライチェーン該当判定）
2. **完全決定的な順序・上限（M4）**:
   - 最大 **5 エンティティ**、合計 **300 字以内**。
   - 優先順序は **1 つの固定キー** で定義する: `(-int(is_critical_infra), -int(country_iso == 'JP'), kind_rank, cluster_id COLLATE "C")`（曖昧な「出現順または ID」は禁止）。
   - 300 字を超える場合は末尾の行を丸ごと落とす（行途中で切らない）。
3. **高信頼公開事実のみ**:
   - `kind == "entity"` かつ `confidence == "high"` のみ記載（`local_override` は運用画面/内部推論専用とし、次期 SFT 教師データには絶対に含めない）。
   - Tier C（`country_only`）は `- <表記>: 日本の登録法人 (確認済)` の最小表記に限定。
   - 0 件のときは空文字を返し、ヘッダ自体を出力しない。

### 1.2 フォーマット仕様（`render_fact_card`）
```text
[参考: 確認済み基本情報（一般属性。本文の記述と矛盾する場合は本文を優先）]
- 東京電力 (TEPCO): 日本 / 重要インフラ(電力・energy)
- Ivanti Connect Secure: 製品 (提供元: Ivanti / US)
- 子会社名: 日本 / 金融 (親会社: 親会社名 / JP)
```

---

## 2. 次期 SFT 教師・不変スナップショット・対照評価契約（H14）

1. **不変 KB スナップショットのピン留め**:
   - 次期 SFT 教師生成の開始時に `kb_snapshots` の不変版（`snapshot_id` + `combined_sha256` + 凍結アーカイブ `data/kb/snapshots/<snapshot_id>.sqlite.zst`）を固定し、学習マニフェスト（`sft_manifest.json`）へ記録する。
   - 学習時の教師生成と本番推論・評価再生は、同一の `render_fact_card()` 関数と記録された `snapshot_id` で照合可能にし、`scripts/check_prompt_parity.py` の `IS13_STEP_SPECS` へ登録する。
2. **教師データの循環汚染防止（H14）**:
   - **Stage 1 で KB が補完した列（`value_source == 'kb_*'`）を次期 SFT の正解ラベル（gold）に絶対に使わない**（自己強化ループの禁止）。SFT 教師ラベルは原文＋独立裁定（Opus）から作成する。
3. **過依存・幻覚を防ぐ必須教師比率**:
   - **空カード例（カード非出力）**: 最低 **30%**。
   - **本文優先の反例**（現地法人被害・ベンダー自身侵害・カードと本文が食い違う例）: **5〜10%**。
   - **無関係言及の混入例**（記事中で比較言及された有名企業のカードが載るが被害者ではない例）: **5〜10%**。
4. **3 腕対照比較（H14）**:
   - Stage 2 の合否判定（`KB-V07` / `KB-V08`）は、カード学習モデル内の on/off 比較だけでは測らない。必ず **(A) 現行本番モデル (B) 次期 SFT カードなし学習モデル (C) 次期 SFT カードあり学習モデル** の 3 腕を比較し、(C) が (A)(B) 双方を有意に上回ることを採用条件とする。
5. **ロールアウト旗**: `KB_PROMPT_FACT_CARD_STEPS`（csv: 既定 空。現行 S/N モデルではテストで空を強制）。

---

## 3. 事前登録・検証計画（`KB-V01` 〜 `KB-V08` — H2・H3・H4 反映済）

**共通の読みと統計規約（H3 反映）**:
- すべての評価は実行前に `docs/replay_prereg/kb_vXX_*.md` を別コミットで固定する。
- **発火標本数の下限**: 適合率の 95% Wilson 下限が統計的に意味を持つよう、**解決・発火した品目自体を最低 `n_fired >= 100`（希少経路は全件または `>= 50`）** 確保する。
- **人手監査の必須化（LLM 2 者相関の緩和）**: Claude Opus × Antigravity Gemini の二重盲検（`κ >= 0.60`）に加え、**判定が割れた全件 ＋ 一致した品目の 10% 無作為抽出を利用者が目視確認**し、人手と機械裁定の食い違いが 10% 超なら基準を直して再評価する。
- **新規ホールドアウト**: 設計・閾値調整に使った標本（旧 V11 60 件等）を合否判定に使い回さず、新しい期間・別記事のホールドアウト標本で判定する。

| ID | 対象 | 標本（新規ホールドアウト） | 主指標・合格線（事前固定） | 守り（必須） |
|---|---|---|---|---|
| **KB-V01** | `KnowledgeResolver` 単体精度（Tier A/B と **Tier C NTA を分離報告**、H4） | 直近 30 日 `victim_org` から **解決発火した Tier A/B 120 件**（JA 60・EN 60）＋ **Tier C NTA 発火 60 件**（別枠集計）＋ 曖昧/未解決 40 件 ＋ 実際の `victim_city` 値 60 件（H8）。**GPU 0**。 | Tier A/B 解決分の **国適合率 `>= 95%`（Wilson 下限 `>= 89%`）**・**業種適合率 `>= 90%`（Wilson 下限 `>= 82%`）**。Tier C NTA 単独の **JP 適合率 `>= 95%`（Wilson 下限 `>= 86%`）**。都市→国適合率 **`>= 98%`**。カバレッジ（解決率）は目標値でなく実測報告とする。 | `homonym_risk`・一般語・外資カタカナの誤解決 **0 件**（95% 上限 `<= 3%`）。現地法人国の誤上書き **0 件**。 |
| **KB-V02** | 被害国・業種補完（`KB_VICTIM_COUNTRY_FILL` / `KB_VICTIM_SECTOR_FILL`） | 新規期間の `victim_country_iso` 空記事から **補完が発火した 100 件** ＋ 業種空から **補完が発火した 80 件**（未解決混在時の `strict_all` vs `resolved_unanimous` の両ルールを事前比較定義、H2）。**GPU 0**。 | 補完された国の適合率 **`>= 95%`（Wilson 下限 `>= 89%`）**、業種適合率 **`>= 90%`（Wilson 下限 `>= 81%`）**。欠損率削減幅は合否線にせず実測報告（H2）。 | 非インシデント記事への誤付与 **0 件**。海外事案の JP 誤認による `alert`/`japan_watch` 誤発火 **0 件**。`revert_consumer.py` 巻き戻しテスト通過。 |
| **KB-V03** | 日本根拠統一 & **V11 再検証**（`KB_JAPAN_EVIDENCE` + `LEDGER_IMPLICATION_GATE`） | **新規ホールドアウト 80 件**（日本の語なし 60 件［うち国内組織名含む 20 件・海外のみ 40 件］＋ 日本の語あり 20 件。旧 V11 の 60 件は参考値として別枠報告、H3）＋ `v8_gate` 事象 60 件。**GPU 0**。 | 海外のみ 40 件の偽日本含意残存 **0 件** かつ **国内組織名 20 件の正当含意誤削除 `<= 1` 件（95% 以上保持）**。`revision_grounding` の中台漢字偽陽性 **0 件**。 | 日本の語明示 20 件の変更 0 文字。下流画面描画破損 0。 |
| **KB-V04** | 組織別名・親子統合（`KB_ORG_ALIAS_MERGE` — AN-01 / AN-20） | **3 層標本（H3）**: ① `event_merge_vetoes` から `same_entity` / `related_org` が発火した **100 組** ② `AliasMap` 注入により **新たに統合候補となった組 60 組**（偽統合監視用） ③ 既存 `org_identity_pairs` 50,647 組との全件自動突合。**GPU 0**。 | ①過剰拒否解除の適合率 **`>= 92%`（Wilson 下限 `>= 85%`）**。②新規統合候補の適合率 **`>= 95%`（偽統合 `<= 3/60`）**。 | `related_org` が `AliasMap` に 1 件も入らないこと（単体テスト＋ログ検証）。`org_identity` GPU 呼出削減率を併記。 |
| **KB-V05** | ノイズ除去・根拠照合（`KB_VICTIM_DOMAIN_FILTER` / `KB_VENDOR_NOISE_FILTER` / `KB_GROUNDING_ALIASES`） | 各フィルタの **発火候補 60 件ずつ**（新規期間）。**GPU 0**。 | 各フィルタ適合率 **`>= 95%`（Wilson 下限 `>= 86%`）**。 | 悪性 C2/フィッシングドメイン誤削除 **0 件**。被害を受けたベンダー自身の `breach`/`incident` 誤削除 **0 件**。`entity_grounding` 偽救済 **0 件**。 |
| **KB-V06** | 地図 `ORG_HQ`（#9）・`ingest_relevance`（#8）・**STIX ID 安定性（#10: `KB-V06b`）**・**全合格旗同時 ON 統合再生（`KB-V06c`）**（H4・C6） | ① `ORG_HQ` 発火 60 件 ② 取り込み救済 shadow 7 日分（`>= 40` 件） ③ STIX 過去 100 記事の前後差分 ④ 全合格旗 ON での 7 日分下流再生（`KB_JAPAN_EVIDENCE` × `KB_VICTIM_COUNTRY_FILL` 相互作用 ＋ `pair_model`/`detect_model` スコア分布確認）。**GPU 0**。 | ①誤国プロット **0 件** ②取り込み救済適合率 **`>= 85%`** ③STIX validator 100% 通過・`local:` 漏えい 0・意図した日英統合以外の UUID 変化 0 ④統合再生で下流 ML 選抜件数ドリフト `<= ±10%`・`alert` 誤発火 0。 | 地図 API 応答悪化 `+10%` 以内。`mirror_allow.json` 未知キー 0。 |
| **KB-V07** | **Stage 2: S 枠次期 SFT**（`severity_axes` / `judgment` / `pir_llm_judge`） | 同一 200 入力（空カード 30%・反例 10%・無関係混入 10%・一般 50%）。**(A) 現行 (B) 次期カードなし (C) 次期カードあり** の 3 腕比較（H14）。**GPU あり**。 | (C) が (A)(B) 双方を `target=critical_infra` / `i_infra` / PIR F1 で有意に上回り（`p<0.05`）、`LM-01` 関門（出力 p90・上限到達率）を満たす。 | 反例 20 件で本文優先率 **`>= 90%`**。空カード群で (C) が (B) より劣化しない。 |
| **KB-V08** | **Stage 2: N 枠次期 SFT**（`event_news` / `ach`） | 事象ニュース 60 対 ＋ 台帳増分 40 対の 3 腕二重盲検比較。**GPU あり**。 | 組織取り違え・日本含意誤りが (A)(B) 比で有意減少、既定の守り全通過。 | カード由来 hallucination 純増 **0 件**。 |

---

## 4. 配備後監視と巻き戻し手順
- **配備後 1 週間の毎日監視**: `shadow_events` の `kb_*` 件数、`fill_rate_audit` の `kb_victim_org_resolve_rate` / `victim_country_iso` / `victim_sector_canonical`、および `alert` / `japan_watch` の日次件数推移を監視。
- **異常時の手順（C5）**:
  1. 該当する `KB_*` 旗を `0` に戻し `scripts/deploy_app.sh` で即時再配備（**新規適用を即停止**）。
  2. DB 書き換えを伴う消費者（#1 被害国・#2 業種）は、事前に単体テスト済みの `scripts/kb/revert_consumer.py --consumer <name> --since <配備時刻> --apply` で影響行を元値へ復元する。
