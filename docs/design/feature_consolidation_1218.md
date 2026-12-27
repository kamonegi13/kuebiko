# 機能の整理統合案 (2026-12-18、計測なし)

> 状態 (2026-12-28 棚卸し): nav grouped, 17 off flags removed (27a0649b), threat-situation page exists; scripts/archive and docs split not done

利用者の問い: 機能が増え、CTI として必要なものが分かりにくくなっていないか。
方針 (利用者 12-18): 利用状況の計測なしで進める。そのため**機能を失わない統合 (画面の束ね・旗の撤去) を中心にし、
消すのは「動かない・消費者がない」と構造で言えるものだけ**にする。本番の旗・割当・デプロイ・push は案の承認後。

## 現状 (実測、12-18)

| 項目 | 数 |
|---|---|
| 左ナビの項目 | 23 (概観 1・インテリジェンス 11・コンテンツ 6・運用 3・設定 2) |
| 画面 (pages/*.tsx) | 23 |
| API ルーター | 48 |
| src の行数 | 約 16 万 (692 ファイル) |
| scripts | 292 |
| 環境変数の旗 | 272 (final 203・shadow 32・judging 7・off 29 ほか) |
| 期日を過ぎた shadow / judging | 34 |

## A. 画面 (23 → 14 項目)

**方針**: 同じ問いに答える入口を 1 つにし、中の切り替えはタブにする。機能は消さない。旧 URL は新しい画面へリダイレクトする。
日々の動線 (ダッシュボード → ブリーフ → 事象ニュース → 脆弱性 → 問い) を最上段に置く。

| 新しい項目 | 束ねる旧項目 | 備考 |
|---|---|---|
| ダッシュボード | (そのまま) | |
| **問い (PIR / SIR)** | PIR (問い)・SIR / Spotlight | UI 上の「PIR」と「SIR」が別画面で、コード名 pir は SIR を指す混乱の解消。Spotlight は SIR の詳細の中 |
| 事象ニュース | (そのまま) | |
| **状況分析** | 現況・国家情勢・将来予測 | すでに `/app/intel/*` の兄弟。タブにする |
| **脅威** | 脅威アクター・アクター辞書・脅威マップ | アクターを軸に 3 つの見方 (一覧・辞書・地図) |
| 重要インフラ脅威 | (そのまま) | 日本の CI 専用、独立の価値 |
| 注目すべき脆弱性 | (そのまま) | 12-13 に作り直したばかり |
| 分析チャット | (そのまま) | 写しには無い |
| **レポート** | ブリーフ・振り返り・週次深掘り | 日次 / 週次 / 振り返りのタブ |
| **ニュース検索** | ニュース検索・ブックマーク・メモ | メモは検索結果の保存の延長 |
| **運用** | ジョブ管理・取込・処理履歴・運用レビュー | 運用者だけが使う。タブにする |
| 設定 | (そのまま) | |
| 情報フロー | (そのまま) | 配信ルール・チャンネル・マッチリスト内蔵済み |
| 購読ソース | コンテンツ → 設定のグループへ移動 | 読む画面でなく設定の画面 |

結果: ナビ 23 → 14。グループは 概観 / インテリジェンス / レポート・検索 / 運用 / 設定 の 5 つのまま。

**注意点 (実装時に必ず確認)**
- 写し (`/app`、Pages) の `mirror: true` 印と `export_mirror.py` の書き出しは項目単位で対応している。束ねた画面が使うデータを書き出し側が欠かさないこと
  (「データの無い画面を写しに残すと読み込み中で固まる」前例あり、nav.ts の注記)。
- `NAV_GROUPS` が画面所属の SSoT (CLAUDE.md §11)。ここだけを変え、コマンドパレットなど他の参照は自動で追随する。
- 旧 URL のリダイレクトを残す (外部のブックマーク・ブリーフの Discord リンクが旧 URL を指す)。
- 標準面 (`/news`) は対象外 (別の書き出し)。

## B. 旗 (272 のうち 69 が非 final)

`config/runtime_flags.yaml` の state が shadow / judging / off のもの。

**B-1. 期日超過の shadow・judging 34 個 → 必ず 3 択に決める**
「採用 (1 にして分岐を削除) / 撤去 (コードごと削除) / 期日の延長 (理由を書く)」。保留のまま残すのを禁止にする。
内訳の目安 (判定の材料は各旗の `decision` 欄):
- 12-04 期日 11 個: 大半が「記録を読んで判定」「0 件なら off」の型 → 記録が 0 件のものは撤去候補。
  ADVERSARY_TIER・ADVERSARY_IOC_GATE は対象の購読が 0 件で発火しえない (180 日で 0) → 購読を足す予定が無ければ撤去。
- 12-05・12-12 期日 約 20 個: 事前登録の判定が残っているもの (DEDUP 系・SYNTHESIS 系・LEDGER_SEED 系・ARTICLE_SCOPE_GATE 等)。判定を実施して決める。Opus が要るものは来週以降。
- 12-19 以降 5 個: s27 の切替・翻訳の評価と同時。今は触らない。

**B-2. off 29 個の仕分け**
- **撤去候補 17 個** (off・再開条件の記載なし・本番 0): ALERT_DEDUP_EVENT・ASSIGN_PROBE_FEATURE・BRIEF_SYNTHESIS_LINE・CYBER_POLICY_RESCUE・
  EVENTNEWS_MERGE_HUB_GATE・EVENTNEWS_MERGE_REAL_KIND・GEO_RESCUE_SHADOW_PER_RUN・LEDGER_DUP_RESCUE・LEDGER_JP_IMPLICATION・PAIR_JUDGE_V2・
  RELEVANCE_JP_CASCADE_LLM・SEVERITY_C_SHADOW・SLOT_CHAIN_GROUPING・SLOT_PIR_COMPACT・SPOTLIGHT_GRAPH_CONTEXT・SYNTHESIS_ANCHOR_RELATIONS・TRIAGE_SHADOW_PER_RUN。
  撤去の前に旗ごとに「呼び手・テスト・モデルの JSON・DB の表」を確認する。**例外の注意**: PAIR_JUDGE_V2 の `_candidates`・`_sides` は 1 経路の判定 (EVENTNEWS_ONE_PATH) が借りている → 先に共通部品へ移す。
- **構造として残す 5 個**: READ_ONLY・READ_ONLY_ALLOW_REMOTE_WRITE (公開面の構造、※2026-12-28 SF-03 で撤去)・HOSTILE_FETCH_PAUSE (停止スイッチ)・BODY_PURGE_DAYS・GROK_BACKFILL (必要時の道具)。
- **s27 の切替と同時に決める 7 個**: ACH_COUNT_INVARIANT・SUMMARY_IDENTIFIER_CHECK・EVENT_KIND_SYSTEM_V2・LLM_REPORT_DATE_TZ・ORG_IDENTITY_CONTEXT_WINDOW・PIR_FOCUS_CLAIM_FORM・AXES_RECOVERABILITY_FIX。今は触らない。

**B-3. 運用の決まり (再発防止)**
- 新しい shadow の旗は、足すときに `decide_by` と「採用の線・撤去の線」を必須にする (すでに registry の欄はある。テストで空欄を落とす)。
- 期日を 1 週間過ぎた旗は日次ハートビートで警告する (すでに期日超過の通知はある → 件数の表示を足す程度)。
- CLAUDE.md §7 の変更ログの表は、final になった行を `docs/changelog_flags.md` に移して本文から外す (現在値は registry が SSoT)。

## C. scripts・data・docs

- scripts 292 本のうち、評価・学習・一回限りの調査 (`replay_*`・`eval_*`・`measure_*`・`retro_*`・`backfill_*` で実行済みのもの) は `scripts/archive/` へ移す。
  参照している docs・テストを確認してから移す (リンク切れを出さない)。
- docs 89 本は、目次 (docs/README) に載せる「現行の仕様」と、`docs/archive/` へ移す「完了した設計・事前登録の記録」に分ける。

## 進め方 (順序と安全)

| 順 | 作業 | リスク | 検証 |
|---|---|---|---|
| 1 | B-2 の撤去候補 17 個を旗ごとに調べ、削除 (コードごと) | 低 (本番値 0 の旗) | 単体テスト全件・registry のテスト |
| 2 | B-1 の期日超過 34 個の台帳を作り、判定できるものを決める | 低 | 各旗の `decision` どおり |
| 3 | A の画面の束ね (旧 URL のリダイレクト付き) | 中 (写しの書き出しに影響) | フロントのテスト・`export_mirror` の書き出し・手元で全画面を開く |
| 4 | C の scripts・docs の移動 | 低 | リンクの検査 |

どれもコミット単位で戻せる。本番への反映 (デプロイ) と旗の値の変更は、各段階の完了時に承認をもらってから行う。

## 実施記録

- **12-18 将来予測を廃止** (利用者指示「あまり機能していない、整理を進めて」)。ナビ 23 → 22。
  画面・API・写しの書き出し・相関の計算を削除、旧 URL は現況へ。日次バースト・週次の指標の記録と検証は残す (CLAUDE.md §7 の 12-18 の行)。
  確認: 単体 (forecast・ui_app・mirror 系・registry) 全通過、フロント 419 テスト・型・ビルド通過。デプロイは未実施 (承認待ち)。
- **12-18 根拠に乏しい予測の表示と記録を廃止** (利用者「予測の精度や根拠に乏しいものは消しましょう」)。
  週次 spike の「予測」(記録・的中判定・ダッシュボード・振り返り・現況のスコアカード・的中率) を削除。
  残る課題: 台帳の「次に見るべき兆候」(`situation_forecasts`、open 2,759 件・的中 27.7%) を、
  問いの詳細・状況の詳細・朝ブリーフの「今日変わったこと」へ混ぜ込む実装 (1 状況 3 件まで、発火したものだけを朝ブリーフへ)。
  それまで `assessment/forecast.py` の寿命管理と状況総括の入力は動き続けるが、画面には出ない。
  確認: 単体 10,863 通過、フロント 419 テスト・型・ビルド通過。デプロイ・コミットは未実施。
- **12-18 兆候の混ぜ込み (実装)**: ①問い (`/app/questions`) のカードに「次に見る兆候」(未発火のみ・同じ文は畳む・3 件まで) を「前回から」の下に常時表示 (全件は従来どおり「根拠と監視指標」の中)。
  ②日次ブリーフのページに「兆候が発火した情勢 (24h)」(`brief-context` の `fired_indicators`、情勢の題つき、無い日は出さない)。
  取得は `SituationStore.fired_indicators_between` (active / dormant の情勢だけ・同じ情勢と文は 1 件)。
  未実装: Discord の朝ブリーフへの 1 行、状況の詳細 (現況の台帳ビュー) への同じ表示、兆候の言い換えの重複を畳む (今は完全一致のみ)。
- **12-18 ナビを 22 → 14 項目に束ね (デプロイ済み 23:22、戻し先 kuebiko:pre-nav-tabs-1218)**: `tabGroup` で隣り合う項目を束ね (問い / 状況分析 / 脅威 / レポート / ニュース検索 / 運用)、
  ページ上部の `TabGroupStrip` で兄弟へ切り替える。**ルートは変えていない** (旧 URL はそのまま動く)。アクター辞書をインテリジェンスへ、購読ソースを設定へ移動。
  コマンドパレットとパンくずは束ねない。実機の目視確認は未 (サイドバーの 14 項目は単体テストで固定)。
- **12-19 B-2 撤去候補 17 個の off 旗を 1 旗 1 コミットで削除**:
  `BRIEF_SYNTHESIS_LINE` / `SYNTHESIS_ANCHOR_RELATIONS` / `SLOT_CHAIN_GROUPING` / `SLOT_PIR_COMPACT` /
  `RELEVANCE_JP_CASCADE_LLM` / `ALERT_DEDUP_EVENT` / `SPOTLIGHT_GRAPH_CONTEXT` / `EVENTNEWS_MERGE_HUB_GATE` /
  `EVENTNEWS_MERGE_REAL_KIND` / `CYBER_POLICY_RESCUE` / `ASSIGN_PROBE_FEATURE` / `LEDGER_DUP_RESCUE` /
  `LEDGER_JP_IMPLICATION` / `GEO_RESCUE_SHADOW_PER_RUN` / `SEVERITY_C_SHADOW` / `TRIAGE_SHADOW_PER_RUN` /
  `PAIR_JUDGE_V2` (`_candidates`・`_sides` は `src/ui/services/pair_candidates.py` へ切り出し)。
  DB 表・読取 API・保持期間ジョブは履歴維持のため残し、停止済みの旗・呼出分岐・registry・compose を撤去。
  `.env` の残骸 4 件 (`ASSIGN_PROBE_FEATURE=0` 等) はリポジトリ外のため未変更。
- **12-19 「脅威状況」画面 (段 1、`/app/threat-situation`) を追加**:
  既存の書き出し済み 5 API だけで 5 節 (①総括・②姿勢ボード・③今週見る兆候・④国別のパネル・⑤全体の動きと点検) を構成し、
  `問いと状況` グループの先頭に `mirror: true` で追加 (サイドバーは 13 項目のまま、旧 4 画面は詳細タブとして残置)。
  イラン専用の SIR は `config/delivery/pir.yaml` に未定義のため、重要インフラ SIR (`pir_critical_infra`) を注記つきで表示。
- **12-19 「脅威状況」画面 (段 2・段 3 完了)**:
  - 段 2: `GET /api/v1/intel-graph/synthesis/by-nation` (`src/ui/services/synthesis_by_nation.py`) を追加。
    判定 (`grounded_estimate.judgments`) を台帳 `anchors` / `STANDING_SEEDS` / 根拠記事の `article_entities` (`involved_country`・辞書ゲート済み `actor`) で、
    関連事案 (`axes_evidence`) を根拠記事の `article_entities` (未確定時のみ国名別名) で `cn` / `kp` / `ru` / `ir` / `cross` へ構造化。
    写し (`scripts/export_mirror.py`) にも登録し、画面から文字列一致フォールバックを削除して「現況の判定」と「現況の関連事案」を表示。
  - 段 3: サイドバーの「問いと状況」5 タブを「脅威状況」1 項目 (`/app/threat-situation`) に統合。
    旧 4 画面 (`/app/questions`・`/app/pir`・`/app/intel/synthesis`・`/app/intel/pmesii`) は詳細ページとしてルート・写し判定を維持し、`← 脅威状況へ戻る` 導線を追加。
- **12-19 「脅威状況」1 画面融合 (Stage A–C 完了)**:
  - **Stage A (部品分割・右ドロワー・国家情勢インライン化)**: `ThreatSituationPage.tsx` を `styles.ts` / `DetailDrawer.tsx` / `NationSituationInline.tsx` / `PostureMatrixSection.tsx` / `NationDetailPanel.tsx` へ分割。問い・Spotlight・現況判定・SIR の詳細はページ遷移せず右ドロワーで開く。国家情勢は 4 KPI + 7/30/90/365 日切替 + 展開式テンポ推移・アクター・分野・動機・最新記事をインライン化。`① 総括` に日次/週次トグルを内蔵し、`scripts/export_mirror.py` へ `synthesis/by-nation?period_type=daily` を追加。
  - **Stage B (上部 3 モード切替・末尾リンク撤去)**: `概観 (読む)` / `根拠・点検` (`BasisView`・`ReviewView` サブ切替) / `SIR 一覧` (`PirListPage` の `onSelectPir` で右ドロワー `PirDetailPage embedded` 表示) の 3 モードへ統合し、`?view=` / `?period=` / `?nation=` / `?pir=` を URL クエリと同期。「他国…」セレクタを追加し、末尾 4 リンクと国パネル内遷移リンクを撤去。
  - **Stage C (旧 URL 転送・戻り帯撤去)**: `/app/questions`・`/app/intel` → `/app/threat-situation`、`/app/intel/synthesis`・`/app/intel/forecast` → `?view=basis`、`/app/intel/pmesii` → `?nation=` 維持で転送、`/app/pir` → `?view=sir`、`/app/pir/:id` → `?view=sir&pir=:id` へ転送 (`/app/config/sir/edit*` は設定配下のまま維持)。`AppShell.tsx` の `← 脅威状況へ戻る` 帯と `nav.ts` の `isThreatSituationDetail` を削除。
- **12-19 「脅威状況」相関強化・デザイン統一・多国混入是正**:
  - **横断 3 問の分離**: 姿勢ボード (`PostureMatrixSection.tsx`) を重点 4 カ国のみに整理し、`金銭目的` / `破壊・妨害` / `諜報・情報窃取` を独立セクションの 3 カード (種別名・確度・結論・根拠件数・変化を明示) に分離 (`model.ts` の `extractCrossCuttingThreats`)。
  - **デザイン統一 & 相関情報の常時表示**: `Shell.tsx` の `ControlBar` + `Seg`、`PMESIITab.tsx` の `FacePanel`、`tableChrome.ts` の `THEAD`、`SectionHeading` を直接再利用し、他画面と異なる太い左色バー・塗りつぶし KPI ボックス・不要な `styles.ts` を撤去。テンポ推移・4 面 (アクター/標的分野/動機/最新記事)・次に見る指標・連鎖/波及を折りたたまずに常時表示。
  - **`synthesis_by_nation.py` 多国混入の是正**: 根拠記事由来の国帰属を `actor` 優先 + 出現割合 `>= 0.4` の主帰属国に絞り、4 カ国均等言及 (ポーランド MyDr 等) を `cross` へ戻した (`tests/unit/test_synthesis_by_nation.py` に回帰テスト追加)。
- **12-19 「脅威」統合ワークスペース (`/app/intel/threats`)**:
  - **MITRE 同期レビューを設定へ移設**: `ActorSyncPanel` を `ConfigPage` の【定義 → アクター辞書】(`ActorDictionaryView.tsx`, `/app/config#actors`) へ移設。閲覧面 (`ActorsPage` 全件表) には `MITRE 未レビュー N 件 → 設定で確認` リンクバッジのみ表示 (`read_only` 時は非表示)。
  - **統合ワークスペース (`ThreatsPage.tsx`)**: 上部 `ControlBar` + `Seg` で **`アクター` (`トリアージ` / `全件表`) | `マップ`** を統合。`ThreatsTab` から `マップで表示` 導線を追加、`MapPage` は `?actor=` / `?days=` 連動 + アクター詳細の右ドロワー (`アクター画面で詳細・タイムラインを開く →` 導線) を追加 (`embedded` 時は `md:h-[calc(100vh-5.75rem)]`)。
  - **ナビ簡素化・旧 URL 転送**: `nav.ts` の `脅威` 3 タブを 1 項目 (`TabGroupStrip` なし、サイドバー 13 項目のまま) へ統合。`/app/map` → `/app/intel/threats?view=map` (`/app/map?days=&actor=` 引継ぎ)、`/app/actors` → `/app/intel/threats?mode=table` (`?actor=` 引継ぎ) へ転送。
- **12-19 実データ計測に基づき「脅威マップ」を独立ページへ戻す**:
  - 過去 30 日の実測で地図の被害 3,488 件のうちアクター帰属ありは 1,006 件 (28.8%)、その 98.5% (991 件) が犯罪・ランサム集団で国家 APT は **7 体 / 15 件 (0.4%)** のみ。一方 `アクター` 側 (349 体) は国家 APT 中心のため、内容融合ではなく **`アクター` (トリアージ + 全件表) と `脅威マップ` (独立ページ `/app/map`)** に分離 (サイドバー 14 項目、相互リンクは維持)。
