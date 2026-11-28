# 出力監査 11-28 (データ側): 公開面の書き出しと直近 7 日の構造化データ

監査日: 2026-11-28 09:40 JST (読み取りのみ。本番・.env・push・GPU には触れていない)。
対象: (1) `data/public_site_dist` (標準 /news) と `data/mirror_dist` (アドバンスド /app) の最新の書き出し、
(2) PostgreSQL の直近 7 日 (articles / article_entities / situations ほか)、(3) fill-rate 監査の全 63 指標の再計算。
被害組織名などの実データは書かない (型と件数のみ)。Opus は使っていない。

注記: 監査の途中 (00:37 UTC) で kuebiko コンテナが再作成された (T4 の `published_at_source` 入りのイメージ)。
それ以前の行の `published_at_source` は NULL で、0% は未デプロイの期間によるもので不具合ではない。

## 優先度つきの問題一覧

### P0-1 標準面 (公開サイト) の書き出しが約 45 時間止まっている
- 症状: `data/public_site_dist/data/meta.json` の generated_at = 11-26 03:40 UTC (12:40 JST)。毎時 :40 の LaunchAgent
  (`com.cti.kuebiko-public-site`) が毎回失敗し、`~/Library/Logs/kuebiko-public-site.log` に同じ Traceback が 44 回
  (`scripts/export_public_site.py:202` の `get_public_news()` が 404)。公開面は 11-26 昼のまま。
- 原因: 一覧には出るが詳細が 404 になる事象が 1 件ある (id 型 `ev-9547…`、構成記事 1 件、版なし、出典 1 件)。
  構成記事の `article_id` に **同じ id の行が 2 行** ある (1 行目: watch に配信・duplicate_of なし / 2 行目: 配信なし・
  `duplicate_of` = 自分自身の article_id)。
  - 一覧は SQL の `exclude_duplicate_only` (行単位で見る) を通る → 載る。
  - 詳細は `get_articles_by_ids()` が dict で最後の行 (= 重複の行) を返し、`_is_duplicate_only` (`src/ui/api/public_news.py:152`、
    `:563`) が「全員重複」と判定して 404。
  - 書き出しは 1 件の 404 で全体が例外終了する (`export_public_site.py:202`、握らない)。11-26 03:49 UTC に Grok の
    投稿が入った直後から失敗が始まっている。
- 再現: `docker exec -i kuebiko python` で `_fetch_all_items()` の 3,596 件に `get_public_news` を当てると 404 は 1 件だけ。
- 修正案: (a) 書き出しで 404 の事象を警告ログ付きで飛ばす (関門の失敗は止めるが、一覧と詳細の不整合は止めない。
  飛ばした id を meta に残す)。(b) 一覧と詳細の判定を 1 つの関数に統一し、同じ article_id が複数行あるときは
  「配信した行 (posted_channel あり) を優先」する (`get_articles_by_ids` の dict 化の前に)。(c) 下の P0-2 を直す。
  (d) 公開面の `generated_at` が 3 時間を超えたらハートビートに警告 (沈黙の検知。いまは 45 時間誰も気付いていない)。

### P0-2 同じ article_id の二重行と「自分自身を重複元にする」行 (Grok)
- 件数: `duplicate_of = article_id` が 88 行 / 41 記事 (11-21: 15、11-26: 22、11-27: 51)。すべて `grok:` の記事、
  すべて同一 run 内。同じ run 内で同じ article_id が 2 行ある組は直近 7 日で 42 組 (全て grok)。
  2 行のうち 1 行は watch に配信され、もう 1 行は `posted`・配信先なし・自己参照の `duplicate_of`。
- 原因 (推定、コードは未確認の部分あり): 11-20〜21 に入れた「同じ run 内の一致にも根の記事 id を残す」
  (`identity_dedup.SeenRoots`、`DEDUP_ROOT_STRICT`) と、Grok の同一投稿が 1 run で 2 回処理されること
  (`GROK_RUN_CLAIM` の予約をすり抜ける経路) の組み合わせで、根が自分自身になる。結果は
  `src/pipeline/orchestrator.py:467-473` の `_record_duplicate_outcome` が自己参照を書く。
- 影響: P0-1 の直接原因。台帳・PIR の根拠の二重計上、事象の構成員の重複。
- 修正案: 根が自分の article_id のときは duplicate 扱いにしない (または行を書かない)。run 内の同一 article_id は
  `persistence._persist_article_outcomes` で 1 行にする。既存 88 行は `UPDATE articles SET duplicate_of=NULL,
  analysis_only='dup_self' …` ではなく、2 行目を削除する方が安全 (退避表つき)。テスト: 同じ article_id を 2 回通して 1 行。

### P0-3 週次 fill-rate 監査が 4 週間沈黙している (9 指標の SQL が PG で失敗)
- 症状: `ops_notices` の「📊 抽出 fill-rate 週次監査」は 10-25 が最後。11-01・11-09・11-15・11-22 の実行は
  job_run_log では `succeeded` だが通知がない (11-09 に自動リカバリが再実行した記録のみ)。
- 原因: 指標の SQL を再計算すると 9 指標が `function to_char(text, unknown) does not exist` で失敗する
  (geo_rescue_shadow / geo_rescue_shadow_input / geo_rescue_learned_shadow / rss_carryover / pair_judge_v2_shadow /
  detect_candidate_records / local_llm_usage / ollama_timing / generation_inputs)。`db_backend.translate_sql`
  (`src/storage/db_backend.py:189-231`) が `substr(col, 1, 10)` を `to_char(col, 'YYYY-MM-DD')` に書き換えるが、
  これらの表の `created_at` は **TEXT** 列 (articles だけが timestamptz)。`collect_weekly_cells`
  (`fill_rate_audit.py:737`) は指標ごとの try がなく、1 つで全体が例外 → `run_weekly_fill_rate_audit` の最外の except に
  吸収されて、通知が出ない (最も監視が必要な時期に監視が死んでいた)。
- 修正案: (1) 該当の SQL を `substr(CAST(g.created_at AS TEXT), 1, 10)` に (識別子だけにマッチする正規表現を避ける)。
  (2) `collect_weekly_cells` を指標単位で try/except にし、失敗した指標名を通知に出す。
  (3) 全 METRICS を PG (または translate_sql 通し) で実行する単体テストを足す。(4) 失敗時にも ops へ 1 通出す。

### P1-1 アドバンスド面の eventnews が 30 日窓のはずが約 15 日で切れている
- `scripts/export_mirror.py:71` の `MAX_EVENTS = 4000`。meta は `window_days: 30` と書くが、書き出された事象 4,000 件の
  last_reported_at は 11-12〜11-27 のみ。DB の 30 日窓の統合除外後は 7,395 件 (15 日で 4,245 件)。
  約 3,400 件 (46%) が欠け、利用者には「欠けている」と分からない (MirrorBanner の「○○時点」は出るが件数の切れは出ない)。
- 修正案: 上限を窓の件数に合わせる (または窓を 15 日に表記)、meta に `truncated: true` と実際の窓の始点を入れて
  バナーに出す。サイズ (現在 98MB) は上限を上げる前に見積もる。

### P1-2 公開面 (アドバンスド) の記事詳細に Discord のメッセージ URL (サーバ・チャンネル id) が出ている
- `data/mirror_dist/data/articles/*.json` の 517 記事に `discord_url` (`https://discord.com/channels/<guild>/<channel>/<msg>`)。
  生成元は `src/ui/api/articles_feed.py:586,672`。匿名の公開面なので、非公開サーバの識別子が出る。
  `_FORBIDDEN_BODY_KEYS` (`export_mirror.py`) に無く、`ops_host_guard` の対象外。本文・メモ・ops ホストの漏れは 0 件 (確認済)。
- 修正案: `discord_url` を書き出しの禁止キーに足し、前端 (`ArticleReadView.tsx:335`) は null のとき非表示 (既にそう)。
  あわせて URL の形 (`discord.com/channels/`) を値で止める関門。

### P1-3 ransomware.live の記事の URL が相対パス (リンク切れ)
- `articles.url` が `/p/…` / `/post/…` の行が 97 件 (feed_title = ransomware.live、06-18〜11-18)。公開サイトの出典 8 件が
  相対 URL (`/post/…`) で、クリックすると公開サイト内の存在しないパスに飛ぶ。最終は 11-18 で、その後の取り込みは
  絶対 URL になっている可能性が高い (未確認)。
- 修正案: 取り込み側で絶対 URL に (`ransomware-live-ingest`)、公開の `_citations` は `http(s)://` で始まらない url を出典から外す
  (出典を示せない項目は公開しない契約 2 に従い、全出典が外れたら 404)。既存 97 行は遡及で絶対化。

### P2 (表示・品質)
1. 公開面の一覧で category が空の事象 32 件 (0.9%): 構成記事が policy / research / other の medium で、公開カテゴリ
   (`public_news._CATEGORY_OF`) に写像がなく、バッジなし・カテゴリのタブにも出ない。写像か「その他」を足す。
2. 公開面の事象本文に生成の不具合が少数: リテラルの `\n` 2 件、`</br>` 1 件、U+FFFD 混入の見出し 1 件
   (ev-c28d…、8 月の claudecode 版で現在は不在の経路)、markdown の `**` は伏字 (`*****`) 由来で問題なし。
   公開の書き出しで簡易な整形 (HTML 断片・リテラル改行の除去) を。
3. 未翻訳の英語見出しの単独報が 4 件 (ツイート由来の URL 付き見出し 1 件を含む)。単独報の見出しは原題のまま出す設計だが、
   URL・絵文字入りの見出しは出さない整形を。
4. `severity_axes` の fill-rate が 75%→49% に見えるが実体は問題なし: 軸は medium 以上だけに付く (medium+ は 100%)。
   指標の分母が全 posted のため low の比率の変動で崩れて見える。分母を importance IN (medium, high) にする。
   editorial_stance は high で 55% (vulnerability の high は 33%) と偏りがあるが、全体は 56〜85% で推移 (崩れではなく偏り)。
5. 台帳: active の最新 claim が 400 字超 13 件・1,000 字超 2 件・最大 3,134 字 (`LEDGER_CLAIM_LENGTH_GATE` は shadow のまま)。
   unassessed の根拠 2,137 行は引用されなかった根拠を含む (11-20 の整理どおり)。
6. 同じ CVE の vuln high が 8 日間に 3 回配信 (11-19 / 11-23 / 11-27、dedup 窓 48h を超える続報。続報として妥当な可能性が高く、
   重複判定の対象外)。同じ題が 2 媒体 (Krebs と DataBreaches.Net) から watch に 2 回。いずれも設計内。
7. 事象の importance が空文字の事象が 30 日窓で 26 件 (アドバンスドの 19 件)。未評価のまま公開面に載る。
8. ATT&CK ID `T0883` (ICS の技術、Enterprise カタログ外) が 1 記事。ほかの 214 ID はカタログ内。
9. アドバンスドの書き出しログに接続拒否 102 回・読み取りタイムアウト 5 回 (コンテナ再作成中の一過性。最終の配信は成功)。

## 確認して問題がなかったもの (7 日)
- IOC: 私的 IP 0、自組織・汎用ドメイン (google/microsoft 等) 0、CVE の IOC 型混入 0、ハッシュ長の不正 0、不正な CVE 形式 0
  (`ioc_ip` の CIDR 表記が 2 行のみ)。ATT&CK ID: 215 種中カタログ外は 1。
- 日付: event_date の未来日 0、形式不正 0、公開時刻より 1 年以上前の日付 5 件 (すべて「事件の発生日」で妥当な範囲)。
  `published_at` の未来 0。basis あり・event_date なしの 131 件はすべて relative (設計どおり)。
- 国: 被害国 ISO の形式不正 0 (JP 266・US 223 …)。involved_country は 1 記事 1〜15 カ国で形式不正 0。
- 重複配信: 正規化 URL の同一配信 0、同じ article_id の複数配信 0 (P0-2 の自己参照行は配信なし)。
- 公開・アドバンスドの禁止項目: 本文 (body / body_ja)・notes・input_json・prompt_text・discord_text の漏れ 0
  (標準面 3,531 詳細・アドバンスド 7,672 記事 + 4,000 事象を走査)。運用ホストの tunnel ファイルが空で完全一致の照合は行えなかった
  (`ops_host_guard` の動作は別途)。`trycloudflare.com` は IOC 記事の本文に正当に出るもの。
- 翻訳: 英語長文 886 件のうち body_ja なし 19 (2%、全て prefetch / full_extract の新しい行)、英字 35% 超の訳 48 件は
  コード片が主。要約が英語のままの posted 0。
- 滞留: 常設の問い 10 件はすべて根拠あり (最少 30 件) で最終改訂も 2.5 日以内。active の無更新 14 日超 29 件は
  domain 別の休眠期限 (30 日) 内で正常。`collected` の 197 件はすべて ransomware.live の low (設計どおり)。
- article_importance_v2 の被覆: 配信 1,341 件で 0 欠け。watch / japan_watch に discord_message_id が無いのは
  まとめ投稿の設計 (alert / vuln は 100% 付与)。
- 標準面: 一覧 3,535 / 詳細 3,531 ファイル (index と詳細の欠けは 0)、見出し・要約の空 0、ラベルは日本語、
  index の要約は 160 字で切るが画面側が `line-clamp-2` で処理。

## fill-rate 監査の読み (直近 4 週、n は posted)
- 安定: event_kind 98-100%、importance_v2 100%、subject_actor 100%、body_ja 99%、full_body 93-94%、victim_sector 84-86%、
  event_date_vuln 72-78%、event_date_cyber 63-68%。
- 緩やかな低下 (崩れの閾値には未達): ent_actor 26→20%、llm_primary_actor 26→18%、ent_malware_family 21→14%、ent_ioc 8→5%、
  compromise_date 6→3%。いずれも low / 地政学の比率上昇によるカテゴリ混成の影響が大きい (カテゴリ別の分母で再評価を)。
- 低い: ent_campaign 0〜1% (消費者があるなら抽出の断線を疑う)、event_edge_coverage 13% (記録は 100%、被覆の定義を要確認)。
- 実行不能: 上記 9 指標 (P0-3)。published_at_source は未デプロイ期間のため 0% (今後 1 週で確認)。
