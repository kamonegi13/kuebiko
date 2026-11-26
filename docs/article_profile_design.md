# 記事の性質の SSoT (article profile) の設計 (2026-11-27、設計のみ)

前提: [article_properties_inventory.md](article_properties_inventory.md) (7 系統の出どころ・重なりと食い違い 10 件)、
[eventnews_grouping_plan_v2.md](eventnews_grouping_plan_v2.md) (群化の S1〜S7、S5 の不合格)、
[event_identity_definition.md](event_identity_definition.md) (同じ事象の定義)。

## 0. 要点

1. 記事ごとに 1 回、本文から **行為・記事の形・報道の段階・攻撃の型・製品とベンダー (正規形)・数値** を判定し、
   1 つの表 (`article_profile`) に版つきで持つ。既存の事象の種別・記事の型は、ここから**導く**側に回る。
2. 事象の種別 (`[task: kind]`) と判断の分類 (`[task: judgment]`) は S 枠で学習済みの課題なので、**出力の形は今は変えない**。
   新しい段 (`Step.ARTICLE_PROFILE`、Jev 型の logprob の問い) を shadow で足して品質を測り、合格の欄から消費者を切り替える。
   S 枠の次の学習 (s27) で、判断の分類と統合して呼び出しを 1 本にする (長期)。
3. 照合 (被害組織・製品の正規化と一致) は 1 つの部品 (`eventnews/identity/names.py`) にし、群化・関係・重複判定・焦点が共有する。
4. 消費者は 1 つずつ、既存の正解で測って切り替える。最初は群化 (S1 の正解がある・S5 の不合格の主因に効く)。

## 1. 語彙

### 1.1 行為 (action、1 記事 1 値 = 記事の主題の行為)

| 値 | 定義 | 既存との対応 |
|---|---|---|
| `vendor_fix` | ベンダーが脆弱性の修正・告知・リリースを出す | event_kind advisory の一部 |
| `authority_advisory` | 当局・CERT の勧告、KEV への追加、注意喚起 | event_kind advisory の一部 |
| `exploitation` | 脆弱性の悪用・攻撃の進行の観測 | event_kind exploitation |
| `breach` | 特定組織の被害・侵害・漏えいの公表、犯行の主張 (流出サイトの掲載を含む) | event_kind breach |
| `attribution` | 攻撃の帰属の発表 (当局・研究機関) | (無し) |
| `law_enforcement` | 摘発・起訴・逮捕・押収・無力化 | (無し。alert の法執行関門は語の条件) |
| `derivative` | 事案を受けた別の主体の動き (行政の指導・処分・制裁・否定声明・対策の発表) | event_kind derivative (語彙のみ) |
| `research` | 調査・解析の報告 (新しいマルウェア・手口・作戦の報告を含む) | article_type research |
| `analysis` | 分析・論評・解説 (新しい事実の報告が主でない) | article_type opinion / tutorial |
| `stats` | 集計・統計・露出台数 | event_kind stats |
| `other` | 上のどれでもない (地政学の出来事・政策など) | event_kind other |

### 1.2 記事の形 (form)

`single_incident` (1 つの事案) / `multi_incident` (別々の複数の事案を並べた記事 = 定義の「束」: 日報・週報・まとめ・複数ベンダーの勧告) /
`explainer` (特定の事案を主題にしない解説)。**まとめ記事の判定はこれ 1 つに寄せる** (棚卸しの 4 通りを置き換える)。

### 1.3 報道の段階 (stage、single_incident のときだけ)

`first_report` / `follow_up` (影響範囲・調査結果・追加の事実) / `official_statement` (当事者の発表・当局の警告) / `retrospective` (事後分析)。
定義では第 n 報は同じ事象。関係の表示・続報のバッジに使う。

### 1.4 攻撃の型 (attack_type、複数可)

`ransomware` / `data_theft_extortion` / `supply_chain` / `zero_day` / `phishing` / `ddos` / `wiper_destructive` / `espionage` /
`fraud_theft` (暗号資産の窃取を含む) / `influence_ops` / `ics_ot` / `other`。

### 1.5 製品・ベンダー (products、複数可)

主題の事案に関わる製品だけ。各要素は `{vendor, product}` を**英語・版番号なし・正式名**で出させる (例: `{Citrix, NetScaler ADC}`)。
辞書は持たない (§3)。

### 1.6 数値 (figures、複数可)

`{kind: victims|records|orgs|loss_usd|devices, value: 正規化した数, raw: 原文の表記}`。本文に書かれた値だけ (推定しない)。
深刻さの `stated_*` と事象ニュースの数値の裏付けが使う抽出を、ここに寄せる (棚卸しの #7)。

発生日・被害国・アクター・CVE は**この版では持たない** (既存の経路のまま。群化で効いてから寄せる)。

## 2. 抽出の段 (Jev 型 = 語彙を先に決め、選択肢の確率で答えさせる。11-27 利用者の提案で改訂)

構造化の生成 (JSON) ではなく、**欄ごとの問いを選択肢の logprob で読む** (`tools/decision_probe.probe_choice`、1 回の前向き計算・出力 1 トークン)。
語彙が先に決まっているので形が崩れず、確率がそのまま ML の特徴量になる (深刻さ C と同じ型)。

| 欄 | 問いの形 | 呼び出し |
|---|---|---|
| 行為 | 11 択 (記号 A〜K) の 1 問 → 11 値の確率 | 1 |
| 記事の形 | 3 択 | 1 |
| 報道の段階 | 4 択 | 1 |
| 攻撃の型 | 型ごとに はい/いいえ (複数可) | 12 |
| 製品・ベンダー | ① 候補を取る (CVE → NVD の CPE + 短い生成で名前だけ、出力は数語) ② 候補ごとに「この事案で影響を受けた製品か」を はい/いいえ | 1 + 候補数 |
| 数値 | 本文から正規表現で候補 (既存の 2 経路を 1 つに) → 候補ごとに「主題の事案の被害の件数 (金額) か」 | 候補数 |

- **プロンプトは本文を先、問いを後**に置く。Ollama が同じ前置きの計算を使い回すので、2 問目以降は本文を読み直さない。
- **実測 (11-27、s26r、本文 4,000 字超の 3 記事 × 8 問)**: 1 問 0.13〜0.73 秒 (本文を読む 1 問目も 0.36〜0.53 秒)、
  1 記事 合計 1.7〜3.6 秒。構造化の生成 (要約 1 記事 10 秒超) の数分の 1。1 日 300〜400 記事 × 約 20 問でも 1 日 20 分前後の GPU。
- **リスク**: 未学習のモデルでは問いによって確率が情報を持たない (過去に s23i で割当の問いが AUC 0.54・ほぼ常に「はい」)。
  問いごとに P-gold で AUC を測り、効かない問いは外すか言い直す。しきい値はモデルごと (切替時は付け直し、深刻さ C と同じ)。
- step は `Step.ARTICLE_PROFILE` (新設、fast ティア)。保存は表 `article_profile(article_id, version, model, payload_json, created_at)`
  (欄ごとの確率と決めた値、版つき・上書きできる)。旗 `ARTICLE_PROFILE=0|shadow|1`。
- 取り込みの要約の後に付け、毎時の補完の段で未付与を埋める (1 回 60 件まで)。配信の判断には使わない (配信を遅らせない)。

## 3. 照合の部品 (`eventnews/identity/names.py`、辞書なし)

| 関数 | 内容 |
|---|---|
| `product_key(vendor, product)` | NFKC・小文字・記号除去・版番号と一般語 (server / appliance / gateway など) の除去 → 語の集合 |
| `products_match(a, b)` | 語の集合の包含 (片方が他方を含む) か、同じベンダーで製品の語が 1 つ以上一致 |
| `cpe_check(article)` | CVE があれば NVD の CPE と突き合わせ、食い違えば印 (抽出の誤りの監視) |
| `org_key` / `orgs_match` | 群化の `org_match_key`・焦点の別名・関係の正規化を 1 つにまとめる (棚卸しの #6) |

関数は純粋関数で、群化・関係・重複判定・焦点が同じものを呼ぶ (§5 で順に付け替える)。

## 4. 既存の値との関係

- 事象の種別 (event_kind) は profile から導ける: vendor_fix / authority_advisory → advisory、form=multi_incident → roundup ほか。
  **切り替えるまでは既存の分類も動かし続け**、導いた値と既存の値の一致率を毎日記録する (食い違いの監視)。
- 記事の型 (article_type) の recap は form=multi_incident、opinion / tutorial は action=analysis に対応する。
- 学習済みの ML (pair_model・detect・severity_s3 など) の特徴量の列は変えない。profile の値は新しい列として足し、学び直すときに使う。

## 5. 消費者の切り替えの順 (1 つずつ、正解で測る)

| 順 | 消費者 | 使う欄 | 物差し | 旗 |
|---|---|---|---|---|
| C1 | 群化・統合の判定役 (S5 のやり直し) | action の対・form・products の一致・figures の一致 | S1 の正解 (新しい検証用の標本で最終判定) | `PAIR_MODEL_PROFILE` |
| C2 | 群化・統合の候補 (S4) | products の一致を候補の鍵に足す | S1 の L4・L5 の候補の到達率 | `EVENTNEWS_PROFILE_CANDIDATES` |
| C3 | まとめ記事の判定の一本化 | form | U2 の正解 200 件 (`data/eval/U2`) | `ROUNDUP_FROM_PROFILE` |
| C4 | 配信直前の重複判定 | action の対 (修正 ⇔ 悪用)・form | `DEDUP_RULE_SHADOW` の記録から 40 組を Opus | `DEDUP_PROFILE_RULES` |
| C5 | 台帳の証拠の割当 | products・attack_type | 割当の正解 248 件 | `ASSIGN_PROFILE_FEATURES` |
| C6 | 深刻さの導出 (stated_* を figures へ) | figures | 深刻さの正解 v5 | `IMPORTANCE_FIGURES_FROM_PROFILE` |
| C7 | OT の判定・日本の重要インフラの画面・PIR | products・attack_type | 各画面の件数の前後比較 + 抜き取り | 個別 |

CLAUDE.md の 3 点セット: 消費者を同時に実装 (C1 から) / fill-rate 監査に `article_profile` の欄ごとの付与率を登録 / 語彙はこの文書の §1 を SSoT にする (コードでは `src/cti/article_profile.py` の enum)。

## 6. 正解と合格の線

- **P-gold**: 記事 300 件 (S1 の記事から 200 + 無作為 100、層: 種別 × 言語)。Opus 2 回 (割れたら 3 回目)、§1 の定義を逐語で渡す。
  費用 約 650 回 (Pro の上限で 3〜4 日)。S1 の記事を含めるので C1 の特徴の検証にそのまま使える。
- **欄ごとの合格の線** (s26r の shadow の出力 vs P-gold):
  action の一致 ≥ 85% / form の multi_incident の適合 ≥ 90%・回収 ≥ 80% / products の記事単位の F1 ≥ 0.8 (照合は §3 の関数) /
  figures の適合 ≥ 95% (本文に無い値を作らない)。届かない欄は消費者に渡さず、s27 の教師にする。

## 7. 段階

| 段 | 内容 | 進む条件 |
|---|---|---|
| P0 | 語彙の enum・表・step・旗 (既定 0)・照合の部品とテスト | テスト |
| P1 | P-gold を作る (Opus) と並行して、S1 の記事に shadow で付ける (使い捨てのコンテナ) | — |
| P2 | 欄ごとの合格の判定 | §6 の線 |
| P3 | 本番で shadow (毎時の補完で付ける)・付与率の監査 | 1 週間の付与率 ≥ 95% |
| P4 | C1 → C2 → C3 … の順に切り替え | 各消費者の物差し |
| P5 (長期) | s27 で判断の分類と統合 | s27 の評価 |

## 8. 決めてもらうこと

1. P-gold の Opus 約 650 回 (3〜4 日) を使ってよいか。
2. 本番の GPU を 1 日 20 分前後増やしてよいか (P3 から)。
3. 語彙 (§1) の過不足 (特に行為の 11 値と攻撃の型)。
