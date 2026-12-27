# kuebiko のパイプライン全体の構造の再設計: 「誰の値か」を持つ記録・同一性の判定を 1 か所に・根拠に結び付いた生成 (2026-12-12)

> 状態 (2026-12-28 棚卸し): partly: per-org v5 approved (section 12), one-path merge live, v8 merged, VICTIM_RECORD step; remainder not

- 状態: **設計案 (利用者の承認前)**。コード・設定・DB・教師データには触れていない。Opus 0 回・GPU 0 回の読み取りだけで作った。
- 発端: 利用者 12-12「精度を上げるのは細かいチューニングではなく、全体構造を踏まえた構造の設計が必要なのではないか」。
- 位置づけ: [per_org_record.md](per_org_record.md) (記録)、[../eventnews_grouping_redesign.md](../eventnews_grouping_redesign.md) (1 経路の判定)、
  [../eventnews_n21_v8_schema.md](../eventnews_n21_v8_schema.md) (v8 の行の形)、[../synthesis_pattern_redesign.md](../synthesis_pattern_redesign.md) (slot render)、
  [../dictionary_replacement_design.md](../dictionary_replacement_design.md) (意味の関門) の 5 つを、**層・型・SSoT の 3 本の柱**で 1 つにまとめる。
  新しく作る部品はわずかで、主な仕事は**接続の付け替えと撤去**。
- 印: 【確】= コードか記録で確かめた / 【文】= 文書の記述 (古い可能性あり) / 【推】= 推定。
  オーケストレータが 12-12 に確かめた点: 旗の総数 264 (final 199・shadow 33・off 25・judging 7)、`feat/eventnews-v8-subject` の枝の存在、
  `FactItem` が出典番号を 1 つしか持たないこと (`src/eventnews/models.py:244`)、`EVENTNEWS_SUBJECT_SCHEMA` が main の src に無いこと。

---

## 0. 要旨

1. 精度の天井は部品の質ではなく**層の間の受け渡しの形**で決まっている。今の受け渡しは次の 3 つで、どれも「どの記事の・誰の・どの事象の値か」の鍵を持たない。
   - 記事 → 判定: 役割の無い名前の集合と、1 本の値の軸
   - 記事の組 → 同一: 15 か所以上で別々の規則
   - 事象 → 文: 本文を渡して自由文で書かせる
2. 提案は 6 層: L0 取り込み / L1 **記事の記録** (型付き・出典付き) / L2 **同一性の判定の 1 か所** (事象・組織) / L3 状態 (事象・台帳・PIR) /
   L4 **根拠表 → 生成** (骨格・数・媒体数・確度語はコード、LLM は欄の文だけ) / L5 配信・画面。
3. 1 つの事実を決める場所は 1 か所にする (§2.3 の SSoT 表)。下流の規則は L1・L2 の値を**読むだけ**で、名前や語を自分で照合しない。
4. 移行は層の順に進めず、**利得が測れる接続の順**に進める。最初の 2 週間は、L2 の統一 (モデルを替えずにできる) と、
   **正解の記録を使った上限の再現** (記録が下流をどれだけ直すかを、s27 を待たずに測る) に当てる。L1 の本番化は s27 の切替に、L4 は n21 の切替に載せる。
5. 変えないもの: L0 (収集の構造は 05-29 に見直し済み)、深刻度の軸の意味、意味の関門の登録簿、状況総括のパターン版の slot render、FACT_ANCHOR の数値照合、配信の規則セット (DB)。

---

## 1. 現状の構造の診断

### 1.1 根本原因と台帳の値の対応

| 根本原因 | 現れる層・部品 | 台帳の値 (目標) | 根拠の種類 |
|---|---|---|---|
| R1 抽出の欄に「誰の値か」が無い | L5 alert の jp_urgent・S3 (`jp_urgent_alert.jp_urgent_basis`・`importance_v2._incident_severity`) | alert の見逃し 64.5% (≤5%)。誤報の型 E1 | 【確】`victim_orgs` は文字列の配列 (per_org §2.1)。軸は記事に 1 本の値 (§2.2)。見逃しへの寄与は【推】(見逃しの重みの 71% は B4 層で、rubric の食い違いが半分近く【文】) |
| 〃 | L2 統合 (委託先 ↔ 顧客) | 統合の適合 0.806〜0.886 (95%)。both_join の誤り 9 組中 4 組が委託先 ↔ 顧客 | 【確】event_level_eval_1205 §8・§10 |
| 〃 | L2 重複抑止の victim_org 層 | 別の事象を抑止 49% (2%)。`DEDUP_VICTIM_PRIMARY` の監査で 48 件中 9〜10 件 | 【文】per_org C8、11-27 の測定 (厳格化の前)。12-12 に測り直し中 (dedup_suppression_1212) |
| 〃 | L3 台帳の拡張の行 | 別事案 75% (E4)、向き 79% (85%) | 【文】seed_filter_combo_1204。向きとの関係は【推】 |
| 〃 | L4 要約・SIR 別の要点の主体の取り違え | 要約の中核の誤り 10.9% (2%)・要点の重い誤り 3/3 が主体 | 【確】台帳 §3.5 |
| R2 同一性の判定が散らばる | 群化の回収・統合の適合・重複抑止・台帳の割当 | 回収 50.7% (本番) / 72.0% (1 経路)、統合 0.769 → 0.886 | 【確】下の 1.2 |
| R3 生成が根拠に結び付いていない | L4 事象ニュース | 事実の誤りを含む案 24/30 = 80% (50%)。2〜3 件 50%・4〜8 件 90%・9 件以上 100% | 【確】`FactItem` は `source_index` を 1 つだけ持つ。相違の反対側の出典が無い。`EVENTNEWS_SUBJECT_SCHEMA` は main の src に無い (枝のみ) |
| 〃 | L4 SIR 別の要点・翻訳 | 要点の誤り 20% (2%)・写し 71%・翻訳の重い問題 16.7% (5%) | 【確】台帳 §2・§3.5 |
| R4 測定が Opus に依存し、標本が小さく、同じ標本で調整する | 全層 | 正解はすべて Opus (被害組織の記録 E・H だけ別モデルで確かめた)。人手の確認は 16 件だけ | 【確】台帳 §1・§5 |
| R5 手で作った辞書・規則が形骸化する | L2 の関門の山・L4 の後処理 | 旗 264 本: final 199・shadow 33・off 25・judging 7。期日超過の shadow が多数 | 【確】runtime_flags.yaml を集計 |

R3 の補足 (【推】、確かめ方は §7 の W5): 事象ニュースの誤りは構成記事の数とともに増える。現行の群化の純度も 5 記事以上で厳 4/10 と低い。
大きな事象の誤りの一部は**生成の誤りではなく、上流の束ね (L2) が下流へ伝わったもの**の可能性がある。同じ 30 案の群の純度を測れば分けられる。

### 1.2 「同じか」を決める場所 (コードで確かめた一覧)

| 場所 | 判定 | 問いの版 | 状態 |
|---|---|---|---|
| `eventnews/hourly.py` → `runner.process_candidates` (毎時の参加) | pair ML + quorum | 旧 (問いなし) | 本番 |
| `ui/services/one_path_live.py` + `eventnews/one_path_plan.py` (統合) | `identity_decide.decide` (問い v3 + RF)。その後に統合の関門 (ハブ・焦点・時間差・期間) | **v3** | 12-12 から本番 (段 1 = 統合のみ) |
| `pipeline/dedup_pair_probe.py` (配信直前の重複) | `pair_probe.definition_question` | **v2** | shadow (期日 12-01 超過) |
| `cti/dedup_v2`・`dedup_strict`・`identity_dedup`・`entity_dedup`・`content_dedup` | 名前・CVE・本文の一致の規則 | — | 本番 (旗が複数) |
| `cti/alert_dedup_gate`・`alert_demotion` | victim_org が新しい語か | — | 本番 |
| `assessment/assignment`・`assign_strong_anchor`・`assign_probe`・`detect_merge_gate`・`dup_rescue`・`seed_cluster_filter`・`seed_probe`・`single_org_open` | 強い錨 = victim_org の共有 + ML | — | 本番と shadow が混在 |
| `eventnews/org_identity`・`org_alias_dict` (別名) | s26r の組織名の問い | — | 本番 |
| `eventnews/identity/focus.py` (焦点の照合) | 名前の集合の衝突 | — | 統合の関門として本番 |
| `pipeline/dedup_judge.py` (取り込み時の重複) | 題だけの 3 択 | — | 本番 |

この一覧から言えること【確】:
- **同じ「同一の事象か」に、v2 の問い・v3 の問い・問いなしの ML・名前の規則の 4 種類が並んでいる。**
- 毎時の参加と統合は、定義の文書 (§3.1「1 つの関数に通す」) に反して、まだ別の経路を通っている。

---

## 2. 提案する構造

### 2.1 全体の図

```
 L0 取り込み (変えない)
   feeds / watchers / scrapers → articles (本文・題・媒体・日時)
        │
        ▼
 L1 記事の記録 ArticleRecord  ……… 記事ごとに 1 回だけ作る。下流は読むだけ
   ├ scope        : single / multi / none           (article_scope の問い)
   ├ victims[]    : name・role(subject/supplier/customer/other)・impact・
   │                confirmation・count_expr(逐語)・count_scope・country・sector・size
   ├ axes         : 事象の 12 軸 (変えない。ML の特徴量)
   ├ summary/iocs : 要約 (変えない。主体は victims の subject を入力に渡す)
   └ provenance   : model・prompt_version・input_sha・検査の結果 (不完全なら旧欄に戻す)
        │                         ┌──────────────────────────────┐
        ▼                         │ 決定論の確かめ (逐語・数の解析)│
 L2 同一性の判定 (1 か所)          └──────────────────────────────┘
   identity.same_event(a, b) → {same, lineage, contains, different} + P
     候補 = 名前の共有(subject の行) ∪ cos の 2 段の窓 / 判定 = 問い v3 + RF
   identity.same_org(x, y)  → org_identity (判定の記録から学ぶ)
   記録 = identity_decisions (1 表。毎時・統合・重複・alert 重複・台帳が引く)
        │
        ▼
 L3 状態
   event_items (群 = L2 の承認の閉包) / relations (lineage・contains) /
   situations (台帳: 割当の錨 = subject の行) / PIR・SIR の照合
        │
        ▼
 L4 生成 = 根拠表 → 骨格 (コード) → 欄の文 (LLM) → 照合 (コード)
   EvidenceTable: 行 = (記事 id・媒体・日付・日付の役割・主体・逐語の anchor)
   コードが決める: 節の並び・媒体の数・数値・日付・確度語・相違の両側の出典
   LLM が書く   : 各行の言い換え・BLUF・パターンの 1〜2 文
   照合         : 行の主体・anchor・出典の番号が表に在るか。無ければ行を落とす
        │
        ▼
 L5 配信・画面
   routing_v2 の規則は「主題の見方」(subject の行) を読む / 重複は L2 の記録を引く /
   地図・STIX は role で描き分ける
```

### 2.2 各層の入出力の型

| 層 | 入力 | 出力 (型) | 実体 (既存 / 新規) |
|---|---|---|---|
| L1 | 記事の本文・題・媒体・日時 | `ArticleRecord` = scope + `VictimRecord` + axes + summary。`provenance` 付き | `semantic_gate_decisions` (scope)・新しい表 `article_victims` (per_org §4.3)・`article_severity_axes`・`articles`。**新規の型は VictimRecord だけ** (`src/cti/victim_record.py` は main にあり、消費者は 0【確】) |
| L2 | ArticleRecord の組 (subject の行・scope・要約・本文の埋込) | `IdentityDecision` = (左・右・ラベル・P・問いの版・モデル) | `identity_decide.decide` を全経路の関数にする。記録の表を 1 つにする (今の `event_pair_shadow`・`dedup_pair_probe` の shadow・統合の判断記録を寄せる) |
| L3 | IdentityDecision・ArticleRecord | 事象 (根・メンバー・関係)・台帳の行 (錨 = subject の行) | 既存の表のまま。**作り方だけ L2 の記録に依存させる** |
| L4 | 事象のメンバーの ArticleRecord + 本文 | `EvidenceTable` → `Draft` (v8 の行: subject・date・date_role・source_a/b) → 描画 | eventnews-v8 (枝 `feat/eventnews-v8-subject`)、synthesis の `slot_render`・`pattern_render` |
| L5 | 「主題の見方」・L2 の記録・Draft | 配信・画面 | routing_v2 (DB の規則は変えず、property の中身が変わる) |

### 2.3 SSoT: 1 つの事実を決める場所

| 事実 | 決める場所 (1 か所) | 今それを別々に決めているもの (読むだけにする / 撤去する) |
|---|---|---|
| 記事の主題の組織とその被害 | L1 `victims[subject]` | `victim_orgs` の先頭の推定 (`DEDUP_VICTIM_PRIMARY`)・`SUBJECT_HARM_GATE`・`VICTIM_COUNT_SCOPED` の語の手掛かり |
| 被害の件数 | L1 `count_expr` (逐語) → 決定論の数の解析 | `importance_v2.stated_victim_count` の正規表現 (記録が無い記事の受け皿として残す) |
| 被害国・業種 | L1 の subject の行 | `victim_country_gate`・`victim_country_fill` (受け皿)・要約の `victim_country` |
| 記事の範囲 (単独か、まとめか) | L1 scope (問い 1 つ、`lookup_article_scope`) | roundup の規則・`EVENT_KIND_DIGEST_OVERRIDE` |
| 2 記事が同じ事象か | L2 `same_event` | 毎時の ML・quorum、v2 の問い、dedup の名前規則、alert の新しい語の判定、台帳の強い錨 |
| 2 つの名前が同じ組織か | L2 `same_org` | 別名の辞書・`EVENTNEWS_ORG_NORM` の規則 (受け皿) |
| 事象の媒体の数・独立した出典の数 | L3 (メンバーから計算) | 生成文の「1 媒体のみ」(LLM に書かせない) |
| 文の確度語 | L4 のコード (estimate の確度・媒体の数から) | LLM の自由な言い回し・`DRAFT_FIXES` の消し込み |

### 2.4 LLM とコードの責務の線

| 仕事 | LLM | コード |
|---|---|---|
| 記事から値を読む (誰が・何が・どの程度) | ○ (L1 の抽出。本文の逐語を指させる) | 逐語の確かめ、数への変換、ISO・業種の正規化 |
| 2 つの物が同じか | ○ (logprob の 1 問 + RF) | 候補の作成、閉包、cannot-link、記録 |
| 数・日付・媒体数・出典の番号 | **×** (書かせない) | ○ |
| 節の並び・確度語 | **×** | ○ (slot render) |
| 欄の言い換え・BLUF・パターンの要旨 | ○ | 照合 (主体・anchor・出典が根拠表に在るか) |

### 2.5 誤りが下流へ伝わる経路と、その止め方

| 上流の誤り | 下流への影響 | 止め方 |
|---|---|---|
| L1 の role の付け間違い (subject を supplier にする等) | alert が出ない・群が割れる | 記録の検査が通らないときや自信が低いときは旧欄へ戻す (記事ごと)。shadow で旧欄との食い違いを日次で数える |
| L1 の scope の誤り (単独の公表を multi とする) | 回収が 17pt 落ちる (1205 §7【確】) | scope は「結合の相手から外す」ことにだけ使い、較正が線を満たすまでは roundup の規則のまま (今の `ONEPATH_SCOPE=roundup`) |
| L2 の誤統合 | L4 で別件の事実が混ざる・台帳の根拠が汚れる | 適合を優先する τ、cannot-link、統合の後の生成は「承認の P の最小」が低い事象で媒体の数の節を出さない【推】 |
| L4 の自由文の誤り | 読み手に直接届く | 行ごとの照合で落とす。落とした割合を版ごとに記録する (照合が落とした行の数が、学習の効きの代理の指標になる) |

---

## 3. 既存の部品との対応

### 3.1 層ごとに残すもの・統合するもの・不要になるもの

| 層 | 残す | 統合する (1 か所へ) | 不要になる (条件を満たした後に撤去) |
|---|---|---|---|
| L0 | 収集・取り込み・`dedup_judge` (題による取り込み時の重複) | — | — |
| L1 | 要約・軸・IoC・`article_scope` の問い・`victim_country_fill`/`gate` (記録の無い記事の受け皿) | `Step.VICTIM_RECORD` (s27 の印) を記事の記録の主にする | `SUBJECT_HARM_GATE` (つなぎ。C1 を切り替えたら退役)・`VICTIM_COUNT_SCOPED` の語の表・`DEDUP_VICTIM_PRIMARY` の「先頭」の推定 |
| L2 | `identity_decide`・`pair_probe_v3`・`judge_v3`・`cos_window`・cannot-link・`org_identity` | 毎時の参加 (`runner.process_candidates`)・`dedup_pair_probe` (v2 → v3)・`alert_dedup_gate`・台帳の強い錨 | `PAIR_JUDGE_V2`・`judge_v2` の経路、統合の関門のうち v3 + subject の錨で代替できるもの (焦点・ハブ救済の阻止・閉包の再確認・頻出名の近さ)。**撤去の前に関門ごとに当て直しで差 0 を確かめる** |
| L3 | event_items・relations・台帳・PIR の照合 | 台帳の割当の錨 (`assign_strong_anchor`) を subject の行に | `LEDGER_SEED_CLUSTER_FILTER`・`LEDGER_SEED_PROBE` (subject の錨で代わるなら) |
| L4 | `FACT_ANCHOR`・`slot_render`・`pattern_render`・`identifier_gate`・`unit_swap` | eventnews-v8 (主体・両側の出典・日付の役割)、媒体の数をコードが付ける | `EVENTNEWS_DRAFT_FIXES` の「1 媒体のみ」の消し込み (媒体の数をコードが持てば不要)・`EVENTNEWS_ZH_TERMS` (judging) |
| L5 | routing_v2 の規則セット・Discord の配信 | 重複の抑止を L2 の記録で | `ALERT_DEDUP_EVENT` (off)・`DEDUP_VICTIM_ORG_V2`・`DEDUP_CVE_SET`・`DEDUP_ROOT_DELIVERED` (shadow、期日超過) |

### 3.2 撤去できる旗の候補 (registry の状態は 12-12 時点【確】)

| 旗 | 状態 | 撤去の条件 |
|---|---|---|
| `PAIR_JUDGE_V2` | shadow (12-04 超過) | L2 が v3 に統一されたとき (即時に退役の判断ができる) |
| `DEDUP_PAIR_PROBE` | shadow (12-01 超過) | 1212 の事前登録の判定の後、v3 へ付け替えるか撤去する |
| `DEDUP_VICTIM_PRIMARY`・`DEDUP_VICTIM_ORG_V2`・`DEDUP_CVE_SET`・`DEDUP_ROOT_DELIVERED`・`DEDUP_PUSH_ROOT_ONLY` | shadow (超過あり) | 重複の抑止を L2 の記録に寄せたとき、まとめて退役する |
| `EVENTNEWS_MERGE_CLOSURE_RECHECK`・`EVENTNEWS_MERGE_HUB_RESCUE_BLOCK`・`EVENTNEWS_ORG_IDENTITY` | shadow (12-04 超過) | 1 経路の統合の下で当て直して差 0 なら撤去 |
| `EVENTNEWS_MERGE_HUB_GATE`・`EVENTNEWS_MERGE_REAL_KIND`・`ALERT_DEDUP_EVENT`・`SLOT_CHAIN_GROUPING` | off | 使われていない。コードごと撤去の候補 |
| `EVENTNEWS_MERGE_FOCUS_GATE`・`EVENTNEWS_MERGE_FREQUENT*` | final | 毎時も 1 経路になり、subject の錨が入った後に当て直して決める |
| `SUBJECT_HARM_GATE` | off | 記録の C1 の切替で退役 (per_org §6.2) |
| `VICTIM_COUNT_SCOPED` | final | 記録の C5 の切替の後 |
| `EVENTNEWS_DRAFT_FIXES` (の 1 媒体の節) | final | v8 + 媒体の数をコードで付けた後 |
| `LEDGER_SEED_CLUSTER_FILTER`・`LEDGER_SEED_PROBE` | shadow (12-12) | 台帳の錨を subject に限る当て直しで別事案の行 ≤ 50% |

目安: 群化・重複・台帳まわりの旗 約 25 本 → 10 本以下【推】。

---

## 4. 測り方

### 4.1 層ごとの正解集と指標

| 層 | 指標 | 正解集 (既存 / 新規) | 作り方 |
|---|---|---|---|
| L1 | 主題の一致・主題の行の確認の一致・存在しない名の行の率 | **既存** E 150 (評価)・H 100 (関門)。T 377 は教師なので評価に使わない | Opus 3 回 + 別モデルの独立の確かめ (E・H で実施済み)。人手で E・H から各 30 件 |
| L1 | scope の「外す」の適合 | 既存 test 160 (12-07〜09) | 再較正は新しい標本の dev 側だけで行う |
| L2 | 群の純度 (厳・緩)・統合の適合・回収 (指標 4)・重複の抑止の誤り | 既存: event_level_1205 の A 60・C 80 組・錨 150 / 組 422、dedup_1212 の 117 組。**新規**: 毎時の参加の組 150 | Opus 2 回 + 割れたら 3 回目。新規は事象の根で既存と重ならないように取る |
| L3 | 台帳の拡張の別事案の率・割当の向き | 既存 seed_filter_combo_1204 の 240 行。向きは波 2 の未実施分を新規で | 同上 |
| L5 | alert の回収・P_strict・jp_urgent の誤報 | 既存 D1 180 件・Q1 98 件 (**採点専用**、調整に使わない) | — |
| L4 | 誤りを含む案の率と型・照合が落とした行の数 | 既存 1212 の 30 案 (凍結済み)。**新規**: 層別の 45 案 (各層 15) を切替のたびに同じ手順で | Opus 2 回、2 回とも報告で数える (1212 と同じ物差し) |

### 4.2 Opus の判定の偏りの抑え方

1. **教師を作る Opus と評価する Opus の循環を切る**: 評価の標本は教師と事象の根で重ならないようにする (`check_eval_disjoint`)。評価の指示の文面は教師の指示と別の版で持つ (同じ文面で作った教師と正解は、同じ癖を共有する)。
2. **別モデルの独立の確かめ**: 利用者が割り当てた別モデル (被害組織の記録の E・H で使ったもの) を、各正解集の 30 件に当てる。一致が 0.85 を下回る正解集は、指標を報告するだけにし、合否に使わない。
3. **人手**: 各正解集から 20〜30 件を伏せて利用者が読む (accuracy_targets §3)。食い違いが 3 割を超えたら正解の作り方を見直す。人手は「Opus と別モデルが割れた行」を優先し、少ない件数で偏りを見つける。
4. **決定論の指標を主にできる所は主にする**: 媒体の数・出典の番号・逐語の在否・数の一致は Opus 不要。L4 では「照合が落とした行の率」を毎版の自動の指標にし、Opus の盲検は節目だけにする。
5. **同じ標本で調整しない**: 全標本を dev / test に事象の根で分けて凍結し (sha256)、しきい値・文面は dev だけで選ぶ。D1・Q1・1212 の 30 案のように判定を見た後の標本は「採点専用」と事前登録に書く。

### 4.3 再現で下流の効きを測る順序

上流から 1 層ずつ替え、下流の指標を同じ凍結の標本で測る。

| 手順 | 替えるもの | 測る下流 |
|---|---|---|
| R-a | L1 を**正解の記録 (Opus)** に差し替える | L2・L3・L5 の指標 (上限の見積り) |
| R-b | L1 を**モデルの記録** (s27) に差し替える | 同じ指標。R-a との差がモデルの誤りの効き |
| R-c | L2 を 1 経路に差し替える | L3・L4 (純度の別による誤りの率) |
| R-d | L4 を v8 + 根拠表に差し替える | 誤りの率 |

R-a が効かない消費者は、その時点で切替の対象から外す (作っても利得が無い)。

### 4.4 shadow と適用の関門

- 旗は `0 → shadow → 1` の 3 状態 (既存の規則どおり)。shadow の判定期日は 14 日とし、**期日の日に判定できる材料 (凍結の標本・事前登録) が無い shadow は始めない**。今の期日超過の多さ (R5) の再発を防ぐため。
- 適用の線: 事前登録の線、または利用者方針の「本番より良く、どの指標も悪化しない」(1205 §8 の前例)。どちらで採ったかを台帳の別の列に記す。

---

## 5. 移行の順序と中止の線

### 5.1 段の一覧 (判定は「出荷した利得」で行う)

| 段 | 中身 | モデル | 利得を示す指標と線 | 中止の線 | 期間 | Opus |
|---|---|---|---|---|---|---|
| **P0** 上限の再現 (§7 の W1〜W3) | 正解の記録で C1・C8・C10・C11 を再現 (R-a) | 不要 | 消費者ごとに事前登録: alert の誤報の減少と失う alert ≤ 1 / 重複の誤った抑止 9〜10 → ≤ 3 / 拡張の別事案の行 75% → ≤ 50% / 統合の lineage の誤りの阻止 | 上限でも線に届かない消費者は記録への切替から外す | 1〜2 週 | 再現する記事に記録が無い分だけ。約 300〜450 回 |
| **P1** L2 の統一 (段 2 = 毎時も 1 経路) | 毎時の参加を `identity_decide` に通す。配信直前の重複を v3 の記録で判定する | s26r のまま | 純度 緩 ≥ 本番・回収 (指標 4) ≥ 72%・重複の誤った抑止の率の低下 (1212 の線) | 新規の毎時の組 150 で純度が本番を下回れば戻す | 2〜3 週 | 新規 150 組 × 2 + 割れ ≈ 330 回 |
| **P2** L1 の記録の本番化 | s27 に `victim_record` (T 377) を入れ、b2 shadow → b3 で消費者を群ごとに切り替える | **S 枠の切替 (s27)** | E の主題の一致 ≥ 0.90 (per_org §8.2)。P0 で効いた消費者だけ R-b で上限の 7 割以上 | s27 の他の課題で回帰 (s26_eval の線) があれば s27 ごと見送り、記録は次の S へ | s27 の日程に従う (4〜6 週【推】) | 評価 E は既存。回帰の評価で約 200 回 |
| **P3** L2 に subject の錨 | 結合の錨・台帳の強い錨を subject の行に限る | s27 | 統合の適合 ≥ 0.92 (lineage 型の誤りの阻止)・回収が下がらない | 回収が 3pt 以上落ちれば錨は弱い手掛かりのまま | 1〜2 週 | 新規の統合の組 80 × 2 ≈ 170 回 |
| **P4** L4 の根拠表 + v8 | 枝の v8 を main に取り込み直し、媒体の数・相違の両側の出典・日付の役割をコードで持つ。n21 の教師を v8 の形に | **N 枠の切替 (n21)** | 誤りを含む案 80% → ≤ 50% (段 1)。照合が落とした行の率が下がる | n21 の他の課題 (翻訳・Spotlight・深掘り) で回帰があれば見送る。誤りの率が 65% を下回らなければ、時系列の先抜きに進まず原因を測り直す | n21 の日程に従う | 45 案 × 2 = 90 回 × 2 回 (切替の前後) |
| **P5** 撤去 | §3.2 の旗とコードを、当て直しで差 0 を確かめて消す | — | 旗の数・コードの行数 | 差が出た旗は残し、理由を記す | 随時 | 0 |

### 5.2 教師とモデルの 2 枠の制約

- **S 枠 (s26r → s27)**: 記録 (`victim_record`、377 行) を入れる。scope の問いは未学習のまま較正で使う (教師を足さない)。**対の行は小さな試験にとどめる** (grouping_redesign §0 の決定を維持)。
  「定例の発表の別の日」型の 4 組は対の判定 (v3) の RF の学び直しの難しい負例に入れる (モデルの学習には入れない)。
- **N 枠 (n20rd → n21)**: 事象ニュースの v8 (`data/mlx/n21_teacher/eventnews/v8/fixed/`、一意 756 行、主体つき)。**足りないもの**: 両側の出典・日付の役割の欄、9 件以上の事象 (0 行【文】)。SIR 別の要点の短い答え (259 行) は既に作成済み【文】。
- **1 回の切替に入れる差分を増やしすぎない**: 戻すときは組で戻す (旗と model_tiers の版)。L1 の記録は s27、L4 の v8 は n21 に分け、同じ週に切り替えない。
- **教師の作り直しの量**: 記録は新しい課題なので、既存の教師 (要約 1,003 行・軸 316 行) に触れない (per_org §4.4 の案 C)。v8 は相違と日付の欄の付け直しで、584 行の discrepancies が対象【文】。

### 5.3 費用の見積り (Opus)

| 段 | 回数 |
|---|---|
| P0 | 300〜450 |
| P1 | 約 330 |
| P2 | 約 200 |
| P3 | 約 170 |
| P4 | 教師の付け直し 約 600 + 評価 180 |
| 別モデル・人手の確かめ | 各正解集の 30 件 |
| **計** | **約 1,800〜2,000 回** |

12-10 の上限 $1,000 との関係は、1 回の実費 (本文の長さ次第) を bridge の記録 10 回分で測ってから利用者と決める (per_org §8 と同じ手順)。

---

## 6. やらないこと・リスク

### 6.1 やらないこと (YAGNI の点検)

| 誘惑 | やらない理由 |
|---|---|
| 要約・軸・記録を 1 つの大きな抽出のプロンプトにまとめる | 教師 1,300 行以上の付け直しと軸の ML の作り直しが要る (per_org §4.4 の案 A・B)。別の課題で足りる |
| 記事ごとの「全事実の原子表」(時系列の先抜き) を L1 に置く | 効く型は時期・段階の 12/44 だけで設計が大きい。P4 の v8 の日付の役割を測ってから決める |
| 候補を作る学習器 (W\*・M0) | 線に届かず不採用 (12-10【確】)。候補は名前 ∪ cos の窓のまま |
| 知識グラフ・STIX の作り直し | 表示は role の描き分けだけ (C12)。利用者の確認の後 |
| 毎回の生成に全行の LLM の裏付け判定 | 台帳の文で AUC 0.61 (11-17【文】)。逐語の照合 + 盲検の節目で足りる |
| 新しい辞書・語の手掛かりの追加 | 方針 (dictionary_replacement §2 (f))。残る誤りは辞書で取れない型 |
| 群化の関門をさらに足す (8 案目) | 11-28 の 7 案はどれも線に届かなかった。統合の誤りは記録 (誰の被害か) と教師の負例で扱う |

**変えないと明記するもの**: L0 の収集・取り込み、深刻度の軸の意味と 12 欄、意味の関門の登録簿 (`semantic_gates/`)、状況総括のパターン版の slot render、FACT_ANCHOR、
配信の規則セット (DB)、モデルの 2 枠の運用、cannot-link。

### 6.2 リスクと戻し方

| リスク | 対策 | 戻し方 |
|---|---|---|
| 移行の間の二重運用 (旧欄と記録、旧経路と 1 経路) で、どちらが効いたか分からなくなる | 消費者の群ごとに旗を分け、記事ごとに「記録あり」の印を記録と画面に出す | 群ごとの旗を 0 |
| 記録の role の誤りで、誤りの向きが変わるだけになる | P0 の上限の再現と、b2 の shadow の食い違いの日次の集計 | `VICTIM_RECORD_*` を 0 |
| s27・n21 の切替で他の課題が回帰する | 切替の評価 (s26_eval の型) を必須にし、組で戻す | model_tiers の版の revert + RESIDENT_SLOTS + 旗 |
| 毎時を 1 経路にすると問いの量が増え、毎時の段が遅れる | 1 組 約 0.47 秒・1,500 組/日 ≈ 12 分/日【文】。予算を超えた組は次の回へ回す (統合で実装済み) | `EVENTNEWS_ONE_PATH` を統合のみに戻す |
| 利用者に見える変化 (地図・盤の数、事象の割れ方、alert の数) | 画面に出る変化 (C6・C7・C12) は利用者の確認の後。alert は否のとき japan_watch に下げるだけ | 旗 |
| 正解の偏りで「良くなった」と誤る | §4.2 の 5 点。合否は test 側と採点専用の標本だけで判定する | — |
| 撤去の後に必要だったと分かる | 撤去は当て直しで差 0 の確認の後、同じコミットで。git に残る | revert |

---

## 7. 最初の 2 週間の作業 (依存関係つき)

| # | 作業 | ファイル・関数 | 測定 | 依存 | Opus |
|---|---|---|---|---|---|
| W0 | 期日超過の shadow の棚卸し | `config/runtime_flags.yaml` | §3.2 の各旗に、判定の材料があるか・撤去の候補か・判定期日を記す | なし | 0 |
| W1 | 上限の再現の事前登録 | `docs/replay_prereg/per_org_record_oracle.md` (新規) | C1・C8・C10・C11 の線と標本 (D1・dedup 監査 48・seed 240 行・統合の誤り 142 組) を固定。採点専用であることを明記 | なし | 0 |
| W2 | 再現の標本に記録を付ける | 記事 id を E・T・H の正解と照合し、無い記事だけ第 4 版の指示 (`src/cti/victim_record_instruction.txt`) で Opus 3 回 | 記録の付いた記事の数 | W1 | 300〜450 |
| W3 | 消費者の純関数の再現 | `jp_urgent_alert.jp_urgent_basis` に「主題の見方」を渡す版、`dedup_strict` の victim 層を subject の行どうしにする版、`assign_strong_anchor` を subject の名に限る版、`grouping.build_join_entities` を subject の行に限る版 (いずれも scratchpad の再現で、本番のコードは替えない) | W1 の線 | W2 | 0 |
| W4 | 配信直前の重複の判定を v3 に | `pipeline/dedup_pair_probe.py` を `pair_probe_v3.probe_pair_v3` + `judge_v3` で当て直す再現 | dedup_1212 の 117 組で v2 と v3 の外す側・抑止の側の適合 | 1212 の正解 (進行中) | 0 (正解は 1212 で付けたもの) |
| W5 | 事象ニュースの誤りの上流の切り分け | 1212 の 30 案の事象の純度を event_level の道具で判定し、誤りを含む案 × 純・不純で分ける | 不純な事象の誤りの率と、純な事象の誤りの率 | なし | 約 60 |
| W6 | 毎時の 1 経路の事前登録と shadow の当て直し | `eventnews/hourly.py` → `runner.process_candidates` の判定を `identity_decide.decide` に差し替える再現 (`ui/services/one_path_shadow.py` の記録を使う) | 新規の毎時の組 150 の標本を凍結 (正解付けは 3 週目) | W0 | 0 (凍結まで) |
| W7 | v8 の枝を main に取り込み直す計画 | `feat/eventnews-v8-subject` と main の `draft_fixes.py`・`fact_anchor.py` の差分の一覧。`models.FactItem` に `source_b` を足す型の案 | 1212 の 30 案の草稿に v8 の関門 (主体・両側の出典) を当てたとき、落ちる行が誤りの行か (Opus の理由と照合、決定論) | なし | 0 |
| W8 | 正解の独立の確かめの手順を共通化 | `data/eval/` の各 label 道具に別モデルの確かめと人手の 30 件の抜き取りを付ける手順書 | 1205 の A 60・C の 30 件で別モデルとの一致 | なし | 0 (別モデルの割当は利用者判断) |

依存の流れ: W0・W1・W5・W7・W8 は並行。W2 → W3 → (P2・P3 の対象の決定)。W4 → `DEDUP_PAIR_PROBE` の判断。W6 → P1。

2 週間の終わりに出すもの:
1. 記録の消費者ごとの上限の利得 (W3)
2. 事象ニュースの誤りのうち群の不純によるものの割合 (W5)
3. 重複の判定を v3 にしたときの差 (W4)
4. 撤去の候補の旗の一覧の確定 (W0)

この 4 つで P1〜P4 の順序と範囲を決め直す。**作った部品の数では判定しない。**

---

## 付記 (オーケストレータ、12-12)

- 12-12 午後に D1 の 180 件への記録付けを開始した (W2 の一部、約 540 回、[per_org_record_gold.md](../replay_prereg/per_org_record_gold.md) §9)。
  W4 の正解 (dedup_1212 の 117 組) も判定中。
- 本書は設計案であり、P0〜P5 のどれも利用者の承認前。承認後に W0〜W8 から着手する。
