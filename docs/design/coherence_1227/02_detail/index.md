# 全項目の一覧

> [全体の整合の立て直し](../README.md) の詳細設計の索引。223 項目（取り下げた項目も、理由を残すために載せている）。進める順は [03_procedure.md](../03_procedure.md)。
> 「重大度・規模」の規模は S（半日以内）/ M（1〜2 日）/ L（それ以上）の目安。「利用者の判断」が「要」の項目は [04_decisions.md](../04_decisions.md) に選択肢と推奨がある。
> 束が終わったら、該当する行の末尾に済みの印とコミットを書き足す（03_procedure.md §4）。

| 項目 | 題 | 重大度・規模 | 依存 | 利用者の判断 | 文書 |
|---|---|---|---|---|---|
| HO-01 | DB の控えが DB と同じディスクにしかない | HIGH・M | M5 | 要 | [host](host.md) (スクリプト・age 導入済: 84f33071, 317749c7; 鍵保管と offsite.conf は利用者待ち) |
| HO-02 | ディスクが 2027 年 1 月下旬から 3 月中旬に尽きる | HIGH・M | M4 | 要 | [host](host.md) (変更3・片付け1-3済: f2a11954, 2026-12-27; 片付け8,10-13済 2026-12-28; 4-7,9は USB 後) |
| HO-03 | 本番が止まったまま気付かない | HIGH・M | M4、JB-01/02 | 要 | [host](host.md) (済: 02bc9412, 3524205e, 2d12ac7b, 64589033; `prod_pause.sh` 実地確認済 2026-12-28) |
| HO-04 | ホストの外から死活を見ていない | MEDIUM・S | M4 | 要 | [host](host.md) (実装済: 17a3158c; 外部監視登録 W-1-3-09 は利用者待ち) |
| HO-05 | claude-bridge が .env を読めないまま「稼働」と出る | HIGH・M | M4 (deploy_app)、M1 |  | [host](host.md) (恒久修正・配備済: 5e752f2a, 4b6023d3, `/data/oauth_token` 0600・`token_set=true` 2026-12-28) |
| HO-06 | 控えを誰も確かめていない | MEDIUM・S | M5 |  | [host](host.md) (済: 1940ff31, a140d1e8, 3ab6932a; 復元訓練 100 tables 合格・rehearsal agent 導入済 2026-12-28) |
| HO-07 | restore_db.sh が危ない | MEDIUM・S | HO-06 |  | [host](host.md) (済: 57422d20) |
| HO-08 | 古い名前の dump が残り、控えの時刻がずれる | LOW・S | M5 | 要 | [host](host.md) (済: 1940ff31, backup sidecar 18:00Z 反映済 2026-12-28) |
| HO-09 | Ollama の設定が再起動で消える | MEDIUM・M | M4 | 要 | [host](host.md) (済: f8495add, 5bf18466; `io.kuebiko.ollama-env` 導入・`OLLAMA_CONTEXT_LENGTH=65536` で 79.29→56.06 GB (-23.23 GB) 採用 2026-12-28) |
| HO-10 | 公開側の readonly が data/ 全部を書き込み可能で持つ | MEDIUM・M | M4 (deploy_app) | 要 | [host](host.md) (済: 334c2dad, e1ec69bc; 配備・ro 確認・`.env.bak_pre_*` 5 個削除 2026-12-28) |
| HO-11 | tunnel が書き込み可能な instance と同じ network にいる | MEDIUM・S | HO-10、HO-18 (network を分けても host 経由の到達は残る) |  | [host](host.md) (済: 4fc9a2eb, d607c625; `edge`/`core` 分離・`uid=1001(cf)`・`tunnel→kuebiko` exit 6・公開 200 確認 2026-12-28) |
| HO-12 | 配信の失敗が見えない | MEDIUM・S | M3、M4 (JB-21 はここを参照) |  | [host](host.md) (済: aaae8c5e, 面別印 2 個確認 2026-12-28) |
| HO-13 | ホストのログが回らない | LOW・S | M4 |  | [host](host.md) (済: 365a9a66, f8495add 2026-12-28) |
| HO-14 | デプロイの時間帯が守られていない | LOW・S | M4 |  | [host](host.md) (済: e5d49e9f, 64589033; 初回配備済 2026-12-28 ed2caf11) |
| HO-15 | コンテナのログがデプロイで消える | LOW・S | HO-14 |  | [host](host.md) (済: e5d49e9f; `data/logs/deploy/*.log.gz` 保存確認済 2026-12-28) |
| HO-16 | watchdog の plist が導入スクリプトと違う。colima の残骸 | LOW・S | M4 | 要 | [host](host.md) (済: 8b5b0504, 再導入・colima plist 削除・--verify 0 確認 2026-12-28) |
| HO-17 | 小さな残り物 | LOW・S | M4 | 要 | [host](host.md) (済: `data/data` 削除・61a593be 2026-12-28) |
| HO-18 | どのコンテナからも、ホストの 127.0.0.1 のサービスに届く | MEDIUM・S | HO-11 | 要 | [host](host.md) (済: 3ae129a0, 配備済 2026-12-27) |
| HO-19 | 本番の DB のパスワードが公開リポの既定値のまま | MEDIUM・S | M5 (控えを先に取る) | 要 | [host](host.md) (済: fccd34ae; 48 桁ランダム値へ切替・全コンテナ再作成・旧値拒否確認済 2026-12-28) |
| HO-20 | bridge が呼び出しのたびに本文入りの記録を残す | MEDIUM・S | なし | 要 | [host](host.md) (済: 68c891ad, 反映済 2026-12-27) |
| JB-01 | 開発ツールが本番コンテナを止めたままにした (収集の空白) | HIGH・S | JB-02 (M4)、M2 |  | [jobs](jobs.md) (済: bab51934, 7221762d, 064c08c3, 64589033; 配備済 2026-12-28) |
| JB-02 | アプリが止まると見張りも止まる | HIGH・M | M4 (host 台帳 HO-03/04 が持ち主)、JB-01 | 要 | [jobs](jobs.md) (済: 02bc9412, 064c08c3; 配備済 2026-12-28) |
| JB-03 | 遅れて作ったブリーフが生成した日の名前になる | MEDIUM・M | M2 |  | [jobs](jobs.md) (済: b87e7139, b092870b, dry-run 確認済 2026-12-28) |
| JB-04 | 見送り・内部の失敗・段の失敗が「成功」になる | HIGH・M | M2 |  | [jobs](jobs.md) (済: 0da91f46..0c74992f; 配備済 2026-12-28) |
| JB-05 | goldset の週次評価が 30 分の打ち切りで終わらない | MEDIUM・M | M2、M3 |  | [jobs](jobs.md) (済: 490bf616, 533a3711, 配備済 2026-12-28) |
| JB-06 | URL の正規化が断片を落とし、GCP の速報が全部「既読」になる | HIGH・S | なし (所見は M3) |  | [jobs](jobs.md) (済: 98822689, DB feeds v97, 配備済 2026-12-27) |
| JB-07 | Qualys の記事の URL がカテゴリの頁になる | MEDIUM・S | なし |  | [jobs](jobs.md) (完了: 57d9e13e, 非 `/category/` 9 行増加確認 2026-12-28) |
| JB-08 | 30 日成果ゼロの 21 ソースが「OK」に見える | MEDIUM・M | M3、JB-06、JB-07 | 要 | [jobs](jobs.md) |
| JB-09 | 古い URL・名前の健全性の行が消えない | LOW・S | なし |  | [jobs](jobs.md) (済: d2226c03; 配備済 2026-12-28) |
| JB-10 | 遮断された媒体で、被害国の補完・SIR・alert が黙って消える | HIGH・M | なし (所見は M3) | 要 | [jobs](jobs.md) (shadow・表示・短記事保持済: db746687, 98e350d9, a11ee318; 有効化は 4-1, 期日 2027-01-17) |
| JB-11 | 2 つのチャンネルが 1 つの媒体に依存する | HIGH (構造)・S (所見) + 利用者の作業 | M3、JB-10 | 要 | [jobs](jobs.md) |
| JB-12 | 続く警告が段上げされず、誰も持たない | HIGH・L | M2、M3 | 要 | [jobs](jobs.md) (済: 46d40e26..47b70f6c, ed2caf11; `HEALTH_FINDINGS=1` 配備済 2026-12-28, 3 日後掃除 W-1-5-29) |
| JB-13 | 週次の分類見直しに入力が無い | MEDIUM・M | なし | 要 | [jobs](jobs.md) (済: 2485785a, 配備済・grep 0 件 2026-12-28) |
| JB-14 | 地政学の影の段が誰も判定しない | LOW・S | data 台帳 DA-02 (producer・表・指標の削除)、models LM-08 | 要 | [jobs](jobs.md) (済: 6896ee4e; 配備・`job_last_run` 3 行削除済 2026-12-28) |
| JB-15 | 旗の値のずれと期日超過 | MEDIUM・- | flags 台帳 FL-05/06/08 が持ち主、M3 | 要 | [jobs](jobs.md) (済: 6d09fb3e, 69ad43d4, e34675ee; 配備済 2026-12-28) |
| JB-16 | 子 pipeline の失敗通知が記録に残らず、未送信は再送されない | MEDIUM・S | なし |  | [jobs](jobs.md) (済: 9cd6d839, cde20ce8, 855c3696; 配備済 2026-12-28) |
| JB-17 | 翻訳の打ち切りがたまり、再試行も件数も見えない | LOW・S | M3 |  | [jobs](jobs.md) (済: 6b5dee27, aa0792f1, 旧 288 行退避削除 2026-12-28) |
| JB-18 | `.env` が置き換わりコンテナが webhook を失って 10 件が配信されなかった | MEDIUM・S (2 巡目の調査 は LOW。原因を追って上げた) | M3、M4 (deploy の事前確認) | 要 | [jobs](jobs.md) (済: 37f768b8, 90c64853, ca5c20df, 341b821b; 配備済 2026-12-28, `webhooks_missing=[]`) |
| JB-19 | 重い帯の抑止で仕事が遅れる (欠落は見つからない) | LOW・- | M2 |  | [jobs](jobs.md) (済: b09a3cbf, 0c74992f; 配備済 2026-12-28) |
| JB-20 | 復旧の見張りは interval とチェーンを見ない | MEDIUM・S | M2、M3 |  | [jobs](jobs.md) (済: 9b26bef4; 配備済 2026-12-28) |
| JB-21 | 停止中の公開の書き出し・配信の失敗が host のログだけにある | LOW・- | host 台帳 HO-12 が持ち主 |  | [jobs](jobs.md) (HO-12 で済: aaae8c5e, 2026-12-28) |
| JB-22 | ransomware.live の取得失敗が「成功・0 件」になる | MEDIUM・S | M2 |  | [jobs](jobs.md) (済: 04aaefc2; 配備済 2026-12-28) |
| JB-23 | 消した仕組みの fill-rate の行が残り、週次監査が「沈黙」と出す | LOW・S | なし |  | [jobs](jobs.md) (済: 5bb9ff29, 配備済 2026-12-27) |
| FL-01 | `LEDGER_SEED_PROBE` が何も切り替えず、E2 が止められない | HIGH・S (修正) と M (測定) | なし。M1 より先に単独で入れる | 要 | [flags](flags.md) (完了: 8e9f45ed; s27 235 件 Opus 2 回裁定 `kept_other_wilson_upper=0.1966<=0.25`・`same_event_loss=0.0%` 合格、`LEDGER_SEED_E2` final 確定 2026-12-28) |
| FL-02 | 文書の戻し方 `PIR_DRIVEN_TRIAGE=0` が効かない | HIGH・S (文書) と M (掃除) | テストは M1 と M11 |  | [flags](flags.md) (済: 45e3b482, 8394e5d1) |
| FL-03 | 52 の旗が container に渡らない | HIGH・M | M1 | 要 | [flags](flags.md) (済: d1cc2c2c, c6a800fa; 配備・確認済 2026-12-28) |
| FL-04 | 走査器が 4 種類の読み方を見落とす | MEDIUM・M | M1 |  | [flags](flags.md) (済: b5e22629..43c98a4d; `flag_scan.py` 削除・AST 禁止テスト導入済) |
| FL-05 | 日次の drift 警告の大半が誤り | MEDIUM・S | なし。M1 より先に単独で入れる |  | [flags](flags.md) (済: 6d09fb3e, e34675ee; 配備済 2026-12-28) |
| FL-06 | `EVENTNEWS_STALE_REGEN=1` に判定の記録がない | MEDIUM・S | なし | 要 | [flags](flags.md) (手順0配備済: de4eabba, 2026-12-28; 3 日待ち → 2026-12-31 裁定) |
| FL-07 | `EVENTNEWS_ENTITY_GATE` は subject schema の下で効かない | LOW・S | なし (テストは M1 と一緒に) |  | [flags](flags.md) (済: 679e561a, e34675ee) |
| FL-08 | 期日超過の shadow と judging | MEDIUM・L | FL-01、FL-05、FL-06 | 要 | [flags](flags.md) (削除・延長・確定・配備済: bdffecb7..efd52867, 2026-12-28; 残は個別測定・日待ち) |
| FL-09 | 本番の値が `.env` にだけある | MEDIUM・S (M1 の 6 に含む) | FL-08 の後 | 要 | [flags](flags.md) (済: aa8dc260, e34675ee; `.env` 冗長 30 行削除・drift=0 確認 2026-12-28) |
| FL-10 | shadow の記録が残らない | MEDIUM・S | M1、FL-08 |  | [flags](flags.md) (済: 69944f47) |
| FL-11 | 撤去した shadow の残り (旗の側) | LOW・S | 表と metric は DA-04/05 |  | [flags](flags.md) (済: 12acdd47; data/mlx/sevc_v5_* は凍結扱い) |
| FL-12 | DB を失うと撤去済みの設定が入る | MEDIUM・M | なし (復元の練習は M5) | 要 | [flags](flags.md) (済: 09dfe83b, 11feae6d, 12d5d218; `data/config_initialized.json` 確認済 2026-12-28) |
| FL-13 | コードの既定が出荷の挙動と違う | LOW・M (M1 の 6 に含む) | M1、FL-08 |  | [flags](flags.md) (済: aa8dc260, c6a800fa) |
| FL-14 | 読まれるが何も変えない旗が 2 つある | LOW・S | M1 の 6 より前 | 要 | [flags](flags.md) (済: 6861ea3b) |
| FL-15 | readonly で実行される翻訳が本番と違う旗で動く | MEDIUM・S | なし (M1 の 6 で恒久に直る) |  | [flags](flags.md) (済: 110dbdb1, c6a800fa, e34675ee; `readonly` `ident` 確認済 2026-12-28) |
| DA-01 | `axes_evidence` が常に `{}` で、2 画面が空のまま | HIGH・M | なし | 要 | [data](data.md) (済: 6073c785, b8c27723; 配備済 2026-12-28) |
| DA-02 | 地政学の救済の shadow が積まれるだけで判定されない | MEDIUM・S | JB-14 (毎時の段の撤去)。再 triage の skip は LM-08。 |  | [data](data.md) (済: 6896ee4e, a5d2968a; 配備済 2026-12-28) |
| DA-03 | severity_c shadow の指標 (修正済み) | LOW・S | なし |  | [data](data.md) |
| DA-04 | `rss_carryover` の指標が偽の崩落を出す | MEDIUM・S | なし |  | [data](data.md) (済: 60c93056; 配備済 2026-12-28) |
| DA-05 | 止まった書き手の指標・API・表が残る | LOW・M | DA-02、DA-04、FL-11 (旗と登録の側) | 要 | [data](data.md) (済: 60c93056..a5d2968a, 4d06b88a; 9 表 dump・DROP・台帳削除済 2026-12-28) |
| DA-06 | 事象ニュースの日付・根拠の欄が保存で落ちる | MEDIUM・M | M6 (書き出しの許可一覧) | 要 | [data](data.md) (済: 2f4966ae, ab50c0bc, 3309d167; 配備済 2026-12-28) |
| DA-07 | entity を書いた時刻で窓を切る | MEDIUM・M | M9 |  | [data](data.md) (済: 8a1b11fe; 配備済 2026-12-28) |
| DA-08 | low だけの事象の重要度が空になる | HIGH・S | なし (AN-11 はこの節を参照) |  | [data](data.md) (済: 97bac3c6, 移行済 2026-12-27) |
| DA-09 | 書くだけで読まれないデータ | MEDIUM・M | M10 | 要 | [data](data.md) (済: 9094f3c3, f5e8c842, 645575bd; focus_log DROP は配備 1 週間後) |
| DA-10 | 事象の根を 1 段しかたどらない | MEDIUM・S | M9 |  | [data](data.md) (済: af158d51; 配備済 2026-12-28) |
| DA-11 | 分割の後も分割前の本文が出る | MEDIUM・M | なし |  | [data](data.md) (済: a010dc65, 16 事象移行済 2026-12-27) |
| DA-12 | `generation_inputs` の版名が違う (データの直し) | MEDIUM・S | LM-05 (コードの修正) |  | [data](data.md) (済: 8e2993a8; 移行済 1,621 行 2026-12-28) |
| DA-13 | 保持期間の欠けと文書との食い違い | MEDIUM・S | M10 | 要 | [data](data.md) (済: 76112c84, c51d655a; 旧 dump 15 個削除済 2026-12-28) |
| DA-14 | 不在の行が食い違いとして書き出される | MEDIUM・S | なし | 要 | [data](data.md) (済: c64be5d9; 配備済 2026-12-28) |
| DA-15 | `article_id` が一意でない | LOW・S | M9 |  | [data](data.md) (済: 166f1975..08b75410; 配備済 2026-12-28) |
| DA-16 | 使われない列 | LOW・M | M9 (束の後が楽) | 要 | [data](data.md) (済: bc6aa967, 28b8ada1, e791cd01; 3 列 DROP 済 2026-12-28) |
| DA-17 | メンバーの無い事象 3 件 | LOW・S | なし (DA-08 の前) |  | [data](data.md) (済: 2026-12-27) |
| DA-18 | 決定の記録と実体の食い違い 1 件 | LOW・S | DA-24 (同じ原因) | 要 | [data](data.md) (済: 8a872e34; 配備後 `data.merge_not_applied` 0 件確認 2026-12-28) |
| DA-19 | Web の朝夕ブリーフに速報の節と別チャンネルの行が無い | HIGH・M | M6 (書き出しの許可一覧) | 要 | [data](data.md) (済: 8fa32c67, d0eaaaf6; 配備済 2026-12-28) |
| DA-20 | 状況総括の留保が brief に来ない | LOW・S | DA-19 (同じ画面) | 要 | [data](data.md) (済: 5c10cd4e; 配備済 2026-12-28) |
| DA-21 | 記事の処理で落ちる構造の値 | LOW・S | なし | 要 | [data](data.md) (済: 2026-12-28 利用者確認・不保存のまま維持) |
| DA-22 | 同じ記事の複数行を文字列の MAX で畳む | LOW・S | M9 |  | [data](data.md) (済: 9f9c4fa8; 配備済 2026-12-28) |
| DA-23 | 配信しなかった重複が投稿件数に入る | LOW・S | M9 | 要 | [data](data.md) (済: d2bdd5f5; 配備済 2026-12-28) |
| DA-24 | 手で分けた巨大な事象が統合の段で再び結ばれた | HIGH・S | なし (grouping を持つ台帳と同じ話。統合の条件の見直しはそちら) | 要 | [data](data.md) (完了: 7356b5a3, 8a872e34; 配備 24h 後 SQL `0 rows` 再統合なし確認 2026-12-28) |
| SF-01 | 匿名の写しの記事詳細に個人メモの欄 `note` が入る | HIGH・S | なし (M6 より先) |  | [surfaces](surfaces.md) (済: 5025b351; 古い配信全削除・現行 1 件確認済 2026-12-28) |
| SF-02 | 匿名の写しに Discord の投稿先 id が入る | HIGH・S | SF-01 と同じコミット | 要 | [surfaces](surfaces.md) (済: 5025b351; 古い配信全削除・現行 1 件確認済 2026-12-28) |
| SF-03 | 遠隔編集が半分だけある (画面は閲覧専用、サーバは書き込み可) | HIGH・M | M6 (write_policy) | 要 | [surfaces](surfaces.md) (済: 2dc006d0, a81af604, b999c4c6; 配備・.env 削除済 2026-12-28) |
| SF-04 | 画面の無い `/api/v1/schedule/*` の write が残り、遠隔から設定ファイルを書ける | HIGH・M | なし (SF-03 より先) |  | [surfaces](surfaces.md) (済: 1d74687b, 0b367dff; 配備済 2026-12-28) |
| SF-05 | 「この情勢を見る」リンクが行き先を失う | HIGH・S | SF-08 と同じ部品 |  | [surfaces](surfaces.md) (済: 43d0b195; 配信済 2026-12-28) |
| SF-06 | 写しの点検タブが「0 件」、週次振り返りが空白 | HIGH・S | M7 | 要 | [surfaces](surfaces.md) (済: e35196c8; 配信済 2026-12-28) |
| SF-07 | 写しのニュースで逆引き・絞り込みが「0 件」 | HIGH・M | M7 |  | [surfaces](surfaces.md) (済: 670d163f; 配信済 2026-12-28) |
| SF-08 | 旧画面を指す内部リンク (404 や別画面に着く) | HIGH (`/app/synthesis` は 404)・他 LOW・M | SF-05 と同じ部品 |  | [surfaces](surfaces.md) (済: 7dc2b10d, bcf37899; 配信済 2026-12-28) |
| SF-09 | 到達できないコードが残る | MEDIUM・M | SF-08 の後 |  | [surfaces](surfaces.md) (済: 8e04843e, d532425e; 配備・knip 0 件済 2026-12-28) |
| SF-10 | 写しに編集ボタンと動かないリンクが出る | MEDIUM・M | M7 |  | [surfaces](surfaces.md) (済: 7f4e801f, 8520dbc9; 配信済 2026-12-28) |
| SF-11 | 運用の値が匿名公開に出る | MEDIUM・S | M6 | 要 | [surfaces](surfaces.md) (済: ca547e0d, 1a1fd2b8; 配信済・古い配信全削除済 2026-12-28) |
| SF-12 | 関門が「禁止を列挙する」方式 (SF-01/02/11 の根) | HIGH・L | M6 |  | [surfaces](surfaces.md) (済: ca547e0d, eb478ba8, 1a1fd2b8, 42d040ae, aaeed8ba; 配信済 2026-12-28) |
| SF-13 | 写しの脅威状況で日本を狙うランサムの欄が出ない | MEDIUM・S | なし |  | [surfaces](surfaces.md) (済: d90833c2, 配信済 2026-12-27) |
| SF-14 | 写しのアクター画面に運用画面へのリンク | LOW・S | M7 |  | [surfaces](surfaces.md) (済: 8520dbc9; 配信済 2026-12-28) |
| SF-15 | 写しのアクター表が書き出していない承認待ちを呼ぶ | LOW・S | M7 |  | [surfaces](surfaces.md) (済: 8520dbc9; 配信済 2026-12-28) |
| SF-16 | SIR の「集計期間」の設定が何も効かない | MEDIUM・S | なし |  | [surfaces](surfaces.md) (済: 9e22dbde) |
| SF-17 | 利用者に見える語で SIR が「PIR」と出る | MEDIUM・M | M9(e) (本節が語の定義元) |  | [surfaces](surfaces.md) (済: fc41614f, f307daeb) |
| SF-18 | 事象ニュースの既定で隠れる事象があることが分からない | MEDIUM・S | なし | 要 | [surfaces](surfaces.md) (済: 5b16c4a4) |
| SF-19 | SIR の詳細 (閲覧) で承認と有効化ができる | LOW・S | なし |  | [surfaces](surfaces.md) (変更なし確認済) |
| SF-20 | 使われていない API が残る | LOW・S | flags FL-11、data DA-02/04/05 | 要 | [surfaces](surfaces.md) (済: ca04451f) |
| SF-21 | 廃止した月次の状況総括が書き出しと画面に残る | LOW・S | SF-13 (一覧の JSON) |  | [surfaces](surfaces.md) (済: a489e807; 配信済 2026-12-28) |
| SF-22 | websocket が閲覧専用の middleware を通らない | LOW・S | なし |  | [surfaces](surfaces.md) (済: 20880aaf) |
| SF-23 | 文書が存在しない denylist を指す | LOW・S | SF-03 の文書の修正と同じコミット可 |  | [surfaces](surfaces.md) (済: a81af604; 配備済 2026-12-28) |
| SF-24 | 配信に添える STIX に tool と被害組織が無い | LOW・S | なし |  | [surfaces](surfaces.md) (済: 6de87dd3) |
| SF-25 | Discord の見出しの候補が、存在しない `title_ja` を読む | LOW・S | なし |  | [surfaces](surfaces.md) (済: 4dffc469) |
| SF-26 | アクターの要約にモデルの生トークン `<0xE5>…` が残る | LOW・S | なし (M13 があればその関門を使う) |  | [surfaces](surfaces.md) (済: 95c4efdd) |
| SF-27 | ジョブ計画は版が残るのに、履歴の画面から戻せない | MEDIUM・S | なし |  | [surfaces](surfaces.md) (済: b7469131; 配備済 2026-12-28) |
| SF-28 | 接続先の URL を変えると、保存済みの API キーが新しい先へ送られる | MEDIUM・S | なし (SF-03 で遠隔の口は閉じる) |  | [surfaces](surfaces.md) (済: cd38dce9; 配備済 2026-12-28) |
| SF-29 | channel の絞り込みが黙って無効になる | HIGH・S | なし |  | [surfaces](surfaces.md) (済: 7edafe75, 配備済 2026-12-27) |
| SF-30 | 写しの検索とベンダー絞り込みが運用版と違う結果を出す | MEDIUM・M | M6 | 要 | [surfaces](surfaces.md) (済: 09cdbef1, faaa882e; 配信済 2026-12-28) |
| SF-31 | STIX の同じ id の中身が書き出しごとに違う | LOW・M | SF-24 | 要 | [surfaces](surfaces.md) (済: be14e5e0, c1321ed3) |
| SF-32 | 写しの脅威アクターと地図の絞り込みが失敗し、アクターは黙って 0 件になる | HIGH・M | M7 の `QueryState`、SF-13 | 要 | [surfaces](surfaces.md) (済: 2a2eefc3/4660a858/e6acef88, 配信済 2026-12-27) |
| SF-33 | 狭い画面 (390px) で一部の画面がはみ出す | LOW・S | なし |  | [surfaces](surfaces.md) (済: cd5b8054) |
| SF-34 | 写しの絞り込み済みの記事一覧が、期間外と分析専用の行を公開し、開けない | MEDIUM・S | なし |  | [surfaces](surfaces.md) (済: 18e85864, 配信済 2026-12-27) |
| LM-01 | S 枠の切替後、記事の要約が長く・遅く・上限に当たりやすい | HIGH・S (測定)、M (対策) | M8 | 要 | [models](models.md) (済: 386 件集計で `len_mitre_evidence` 支配特定 → V18 100 対全守り合格 [`parse_fail` 3→2, `hit_cap` 3→2, TTP 216→222] → `mitre_evidence` `maxItems` 30→12 適用・`s_switch_retrain.md` §4 関門追記済 2026-12-29) |
| LM-01b | 再試行の決まり (c0060e5c は不足) | MEDIUM・S | M8 |  | [models](models.md) (済: 15158ec3; 配備済 2026-12-28) |
| LM-02 | 取得拒否の記事の要約が 800 token で切れ、関門を通らない | MEDIUM・S | M8 |  | [models](models.md) (済: 15158ec3; 配備済 2026-12-28) |
| LM-03 | 他の feed の SIR タグ率の低下は構成の違いで説明できる | LOW・S | なし |  | [models](models.md) (済: 14725cc4) |
| LM-04 | pir_daily_focus が短くなった (意図どおり) | LOW・- | なし |  | [models](models.md) |
| LM-05 | 事象ニュースの prompt_version の記録が常に v6 | MEDIUM・S | なし (M8 より先に出せる) |  | [models](models.md) (済: 28336bb5, 配備済 2026-12-27) |
| LM-06 | synthesis_render の来歴が「送っていない prompt」。編集できる rubric が効かない | MEDIUM・M | M8 | 要 | [models](models.md) (済: b60aedcc, 9c92563d; 配備済 2026-12-28) |
| LM-07 | 本番が通らない版の分岐の残り | LOW・M | LM-05、LM-06 |  | [models](models.md) (済: 6054367c, d53e5ab4, ae6b3586; 配備済 2026-12-28) |
| LM-08 | 平たい地政学の再判定がほとんど何も救わない | MEDIUM・S | data DA-02 (影の記録の削除)、jobs JB-14 (段の削除) | 要 | [models](models.md) (済: c347e6f0; 配備済 2026-12-28, 2 日後観測) |
| LM-09 | 判定モデルのファイルが、いま特徴を出すモデルと違うモデル向け | MEDIUM・M | M10、host の `scripts/prod_pause.sh` | 要 | [models](models.md) (済: 02607b35..ef08ad24; 配備済 2026-12-28, pair_judge_v3 は recall 不合格のため現行維持+期限 2027-01-31) |
| LM-10 | 本番の prompt と教師の入力の一致を見る仕組みが無い | LOW・S | なし | 要 | [models](models.md) (済: 検査 `ae8210a8`、V13 B4 600 呼出・30 件二重盲検不合格 [一致 -6.5pt / A 15 vs B4 8] により版 3 維持・許可リスト記録 2026-12-29) |
| LM-11 | S 枠が学習していない step を受け持つ | LOW・S | なし |  | [models](models.md) (済: a5879f33) |
| LM-12 | 例外の期限が効かない・文書とディスクが古い・上書きが印を通らない | LOW・S | M8 (spotlight の行は M8 の後が楽) | 要 | [models](models.md) (手順1-4済: 4d39e8ff, e39c2cfd, 590724b5; 手順5 Ollama 掃除は利用者待ち) |
| LM-13 | 来歴を残す 1 か所が無い | MEDIUM・M | なし |  | [models](models.md) (済: 87dc4f9b, 9bcbd554, 2142cf73, d8e73552; 配備済 2026-12-28) |
| AN-01 | 投稿直前の重複判定と群化が食い違う | HIGH・M | M9, M1 | 要 | [analysis](analysis.md) (完了 `2bb3a1e0`: 過去 30 日 41 件から 30 件二重盲検で別事象 29/30=96.7%・κ=1.00 合格、`DEDUP_VICTIM_CONFLICT=1` 有効化 2026-12-28) |
| AN-02 | pair probe が解除した組を群化が同じアイテムにする | LOW・対応なし | なし |  | [analysis](analysis.md) |
| AN-03 | 群化が共有の CVE や委託先で別の被害者を束ねる | LOW・対応なし (測定は完了) | なし |  | [analysis](analysis.md) |
| AN-04 | 同じ出来事が 2 回通知される | MEDIUM・M | AN-01 |  | [analysis](analysis.md) (影配備済: dc712073; 14 日観察待ち) |
| AN-05 | 重要度の語彙が面ごとに違う | HIGH・L | M9, M1 | 要 | [analysis](analysis.md) (済: 5b215085..8c456777; 移行・全 6 利用側有効化 2026-12-28) |
| AN-06 | 配信時の重要度が保存されない | MEDIUM・M | なし |  | [analysis](analysis.md) (済: e49ccd24, 93f40651; 移行 21,353 件 2026-12-28) |
| AN-07 | 重要インフラ (critical_infra) が常設の問いの証拠から漏れる | HIGH・M | AN-16 | 要 | [analysis](analysis.md) (済: 8f53f02c, c6b0e19a; v7 保存・29 件収穫 2026-12-28) |
| AN-08 | 問いの SIR 欄が定義でなく証拠のタグから来る | MEDIUM・S | なし | 要 | [analysis](analysis.md) (済: d8559e36; 配備済 2026-12-28) |
| AN-09 | 台帳・事象・総括が同じ記事を別々に数える | MEDIUM・S/M/L (3 作業) | M9 |  | [analysis](analysis.md) (済: AN-09a `664b4cf2`・AN-09b 週次比較 117→126 事象/欠落 0 確認により `SYNTHESIS_POOL_PER_EVENT=3` 確定 2026-12-29) |
| AN-10 | 面ごとに時刻の錨と重複の扱いが違う | MEDIUM・M | M9(c) (data) |  | [analysis](analysis.md) (済: 97c0910d; 配備済 2026-12-28) |
| AN-11 | 重要度が空の事象 | LOW・S | DA-08 (data が仕様を持つ) |  | [analysis](analysis.md) (DA-08 で済: 97bac3c6, 2026-12-27) |
| AN-12 | 材料不足の SIR の Spotlight が古いまま最新に見える | MEDIUM・S | なし |  | [analysis](analysis.md) (済: 0650def2; 配備済 2026-12-28) |
| AN-13 | 生成物ごとの関門がそろっていない | MEDIUM・M (登録簿) + 各 S | content M13 の土台 (新しい検査器の枠は content が持つ)。事象ニュース・要約・Spotlight・台帳の content の検査器は M13 の移行の順 4 でこの登録簿に書き込む |  | [analysis](analysis.md) |
| AN-14 | 旗が登録簿と違う・効かない | MEDIUM・S | FL-05/06/07 (flags が持つ) |  | [analysis](analysis.md) |
| AN-15 | PIR と SIR の呼び方が混ざる | LOW・S | SF-17 (surfaces が持つ) |  | [analysis](analysis.md) |
| AN-16 | 注視国の集合が複数の場所にある | LOW・S | なし |  | [analysis](analysis.md) (済: 0be0d21a; 配備済 2026-12-28) |
| AN-17 | ML の群化と LLM の影の判定の不一致 | LOW・対応なし (測定は完了) | なし |  | [analysis](analysis.md) |
| AN-18 | 送れなかった運用通知が再送されない | LOW・S | JB-16 (jobs が持つ) |  | [analysis](analysis.md) |
| AN-19 | entity_type `malware_type` の読み手 | LOW・対応なし |  |  | [analysis](analysis.md) |
| AN-20 | 事象の統合の拒否 (被害組織の食い違い) が半分近く誤る | MEDIUM・S | なし | 要 | [analysis](analysis.md) (影配備済: d4635190; 有効化は 4-12) |
| AN-21 | 台帳の自動割当が関門を通らずに証拠になる | HIGH・S | なし | 要 | [analysis](analysis.md) (影配備済: 6abd05e0; 過去弱い割当 3,927 件刻印済 2026-12-28; 3 日観察待ち) |
| CT-01 | 国内企業の被害が「海外」に数えられ、傾向の文が誤る | HIGH・M | JB-10 (拒否記事の補完。`briefing.py` :1062-1065 を持つ) | 要 | [content](content.md) (済: (a)5650f3ee, (b)実装・14 日補完 34 件 JP・訂正 3 日次総括 2 行再生成済 2026-12-28) |
| CT-02 | 「媒体の食い違い」に、食い違いでない行が出る | HIGH・S | なし (STIX とグラフは DA-14) | 要 | [content](content.md) (済: 77595720, 配備済 2026-12-27) |
| CT-03 | 事象ニュースが、古くなった事実を今の状態として書く | HIGH・M | M13 |  | [content](content.md) |
| CT-04 | 向きや主体が逆の文が、すべての関門を通る | HIGH・M | なし (`src/semantic_gates/` を使う) | 要 | [content](content.md) |
| CT-05 | 記事に誤った被害者と主体が付く | HIGH・M | AN-01 (`victim_org` を重複判定に使う側) |  | [content](content.md) |
| CT-06 | 版の番号が途中で切れる | HIGH・S | なし |  | [content](content.md) ((a)済: f9a59d26, 配備済 2026-12-27) |
| CT-07 | 別々の出来事が 1 つの話になる | HIGH・S | M13、DA-01 系の群化は analysis が持つ |  | [content](content.md) |
| CT-08 | 記事自身の意見が、書かれた組織の発言になる | MEDIUM・実装なし | なし | 要 | [content](content.md) |
| CT-09 | 日付の役割の誤りと、根拠のない注記 | MEDIUM・S | M13、M8、CT-13 | 要 | [content](content.md) |
| CT-10 | 常設の問いの答えが、書き直しの後で自分と矛盾する | MEDIUM・S | なし |  | [content](content.md) (コード配備済: eed34d2a; 7 日後確認 2027-01-03+) |
| CT-11 | Spotlight が情報の出所を誤る | LOW・実装なし | IN-08 |  | [content](content.md) |
| CT-12 | 同じ語をくり返す見出しと、モデルの独り言が配信された | MEDIUM・S | M13 |  | [content](content.md) |
| CT-13 | 日が先に来る英語の日付を、根拠なしと判定する | MEDIUM・S | なし (CT-09 の前提) |  | [content](content.md) (済: 9e15282b, 配備済 2026-12-27) |
| CT-14 | Spotlight の但し書きが、題を識別子の途中で切る | MEDIUM・S | なし |  | [content](content.md) (済: 6fe14b07, 配備済 2026-12-27) |
| CT-15 | 同じ語を延々とくり返す訳文が保存され、表示される | MEDIUM・S | なし |  | [content](content.md) (済: a726cc11, 移行済 2026-12-27) |
| CT-16 | 事象ニュースの出典番号が、別の記事を指す | HIGH・S | なし (DA-11 と同じ関数を触る。同じ配備にする)。IN-16 と IN-18 の前提 | 要 | [content](content.md) (済: 4f7d26d3/8a478a4b/843cefa7, V21 第1段 100% 合格・4,836 版移行済 2026-12-27) |
| IN-01 | 食い違いが無いのに、食い違いの欄を埋めさせている | HIGH・S | CT-02 (表示)。型: I1・I2・I8 | 要 | [inducement](inducement.md) (完了: 00d8bed6; 24h 後 `discrepancy_check` 0 件・新版 95/95 `discrepancies` 空確認 2026-12-28) |
| IN-02 | 不明点を必ず書かせている | HIGH・S | M14 の再生。型: I1・I8 | 要 | [inducement](inducement.md) (完了 `89b50534`: V01 腕 C は暴走 3/16 のため gate へ降格・60 件監査 0/23 FP 合格・`EVENTNEWS_UNKNOWNS_STATED=gate` 配備済 2026-12-28) |
| IN-03 | 記事の新旧を伝えていない | HIGH・M | CT-03、再生。型: I3・I8 |  | [inducement](inducement.md) (V03 合格 2026-12-28: 誤日付 0/35 [κ=0.86] → `CT-03` 候補化・`IN-03` 不要) |
| IN-04 | 「同一事象」と言い切って渡している | HIGH・M | AN-01・AN-03 (群化)、再生。型: I2 |  | [inducement](inducement.md) (済: V04 32 件二重盲検不合格 [混在一致 A=4→B=7/22, κ=0.650] により旗未作成、群化・次期教師 5/30 へ 2026-12-29) |
| IN-05 | 識別子 1 つのために全文を書き直させている | HIGH・S | CT-06 (a) (版の番号)。型: I9・I7・I8 | 要 | [inducement](inducement.md) (コード配備済: eaea67f6, df228035; 切替は V05 後) |
| IN-06 | 日本の視点の注記を求めている | MEDIUM・S | CT-09。型: I6・I8 | 要 | [inducement](inducement.md) (済: a034402a, 32156d19, 配備済 2026-12-27) |
| IN-07 | 受け渡しで、留保と日付の役割を捨てている | HIGH・M | M10 (列の登録)、DA-06、再生 (渡すとき)。型: I5 |  | [inducement](inducement.md) ((a)済: `rows_json` 36/36=100% 埋まり `7cc8efbb,63596c45`; (b)V06 二重盲検不合格 A=8 vs B=14/C=13 過度強化悪化、旗未作成・次期教師送り 2026-12-28) |
| IN-08 | Spotlight が出典の種別と要約の後半を失う | MEDIUM・S | IS-05、再生 (b)。型: I5・I4 | 要 | [inducement](inducement.md) ((a)済: 22 件 official 保存 v3 2026-12-28・(b) V07 40 件二重盲検不合格: `unsupported_fill` 一致 A=25→B=27/40 で低下せず 300 字維持、選好 B=22 vs A=10 は次期教師へ 2026-12-29) |
| IN-09 | SIR に当たらない記事でも、要点を書かせている | MEDIUM・S | V08。型: I1・I8 |  | [inducement](inducement.md) (V08 不合格 2026-12-28 [κ=0.80]: 該当誤除外 16.7-23.1% > 5% → 旗未作成・次期世界知識/feed_title 課題) |
| IN-10 | 台帳が前回の結論文に引きずられる | MEDIUM・S | IS-03 (同じ再生に入れる)、CT-10。型: I3・I1 |  | [inducement](inducement.md) (済・V09 中止 2026-12-28: s27det28c 期 56 更新中、新着変化ありで維持は 3 件 < 5 件のため §5.0 に従い実験中止・旗未作成) |
| IN-11 | 事象の本文を先頭だけで切る | MEDIUM・S | IS-03 の 1 つ目のコミット (`src/tools/excerpt.py`) が先、再生。型: I4 |  | [inducement](inducement.md) (V02 不合格 2026-12-28 [κ_subj=0.903]: B/C とも欠落半減未達・主体誤り +2〜+4 悪化 → 先頭切り維持) |
| IN-12 | 正規化が事実を変える | HIGH・S | CT-06 (a) (試験は CT-06 のコミットに入れる)。CT-01・CT-05 は各項目。型: I7 |  | [inducement](inducement.md) (試験済: f9a59d26) |
| IN-13 | 台帳の教師が、支持の証拠を「中立」と付けている | MEDIUM・S | CT-07 (a)。S 枠の次の教師。型: I8 |  | [inducement](inducement.md) |
| IN-14 | 書き直さずに、草稿から悪い行だけを外す | HIGH・S | IN-05 (識別子の一覧)。型: I9 | 要 | [inducement](inducement.md) (コード配備済: 70444467; 切替は V19 後) |
| IN-15 | 見出しと要点が、自分の事実の行と矛盾しないかを問う (影) | MEDIUM・S | V20。`src/semantic_gates/`。型: 読み違い |  | [inducement](inducement.md) (済: V20 2,520 呼出で P1 24.5%/P2 18.4%/P3 10.2%・監査 7 件全腕 0/7 で未達、旗未作成・次期教師 27 へ 2026-12-29) |
| IN-16 | 行に、出典の記事の日付を出す | MEDIUM・S | **CT-16 (出典の番号の直し)。先に直さないと誤った日付が出る**。型: I3 |  | [inducement](inducement.md) (完了 `5878c6ee`: V21 第 2 段 119/120 一致・120/120 日付一致合格、`citeDate.ts` + Public/Detail 実装・20/20 確認済 2026-12-28) |
| IN-17 | 行ごとに、誰の発言かを書かせる | MEDIUM・M | V22。型: 読み違い (発言者・役割) |  | [inducement](inducement.md) (済: V22 不合格 — 24 対で B パース失敗 3 vs A 0 [守り③違反]、有効 21 対二重盲検 κ=0.767 でも一致 A=6→B=5 行で半減せず。旗とコード削除・次期教師 26 へ 2026-12-29) |
| IN-18 | ほかのどの記事とも同じ出来事でない記事を、入力から外す | MEDIUM・S | CT-16、AN-01・AN-03 (群化の持ち主)、V23。型: I2 | 要 | [inducement](inducement.md) (影配備済: 4fa51a13, `EVENTNEWS_ISOLATED_MEMBER=shadow` 2026-12-28) |
| IS-01 | 脆弱性の公表に攻撃手法を付けさせている | HIGH・M | M8、replay の仕組み　型: I1、I6 | 要 | [inducement_steps](inducement_steps.md) (V12 軸除去完全合格 0/40 [κ=1.00] → `SUMMARY_TTP_AXIS_FILTER=shadow` 実装 `a6637021`、P6 不要) |
| IS-02 | 上限で切れた翻訳を完訳として保存する | HIGH・S | なし　型: I4、I9 |  | [inducement_steps](inducement_steps.md) (済: 手順1・3・4 `c671c5eb` 配備済; V17 40組検証で英語 0/30・中国語 1/10 上限到達かつ分割でも 0/1 未解消のため手順 2 分割は不採用・保存拒否のみ維持 2026-12-29) |
| IS-03 | 台帳の証拠評価が本文の先頭しか読まない | HIGH・M | replay　型: I4 | 要 | [inducement_steps](inducement_steps.md) (手順 1 `select_excerpt` 済: `3d7e1eb5` 2026-12-28; V02 再生実行中) |
| IS-04 | triage・判断分類・PIR 判定の先頭切り | MEDIUM・S | IS-03　型: I4 |  | [inducement_steps](inducement_steps.md) |
| IS-05 | 要約と題を字数で切って次の step へ渡す | MEDIUM・S | replay　型: I4、I5 |  | [inducement_steps](inducement_steps.md) (完了 `b76effc4`: V15 決定論合格分 `llm_digest,deep_dive_select,pair,detect_cluster_claim` + synthesis 題 200 字化、V15t 不合格の `event_kind` 除外 2026-12-28) |
| IS-06 | 途中で切れた構造化出力を黙って使う | MEDIUM・S | M8　型: I9 |  | [inducement_steps](inducement_steps.md) (済: 339906d8, 配備済 2026-12-28; 7 日後確認) |
| IS-07 | 見出し翻訳の入力が教師と違う | MEDIUM・S | replay　型: I8 |  | [inducement_steps](inducement_steps.md) (V16 合格 2026-12-28: 悪化-改善 -2/+1/0 ≤ +2 → `TITLE_SYSTEM=1` 実装 `a6637021`) |
| IS-08 | 呼び手の無い「IOC を補わせる」prompt | LOW・S | なし (LM-07 と同じ束) |  | [inducement_steps](inducement_steps.md) (済: 55231071; 配備済 2026-12-28) |
| IS-09 | 弱い根拠でも intent を書かせている | MEDIUM・S | 現状維持 (見張りだけ。IS-12)。次の教師で直す　型: I1、I6 | 要 | [inducement_steps](inducement_steps.md) (済: 現状維持・P1 文言不採用・見張り `91c0a349` 配備済・次の教師送り 2026-12-28) |
| IS-10 | 台帳の更新で欄を必ず埋めさせる | LOW・S | AN-21 (標本)　型: I1、I6 | 要 | [inducement_steps](inducement_steps.md) (済・V11 不合格 2026-12-28: 日本語なし 45 件に国内企業/大学事案が 15 件以上含まれ消失 >1 のため `LEDGER_IMPLICATION_GATE` を `0ea0e555` で撤去・次の教師送り) |
| IS-11 | 被害業種の「未知の値」の信号が死んでいる | LOW・S (作業は jobs JB-13 に含む) | jobs JB-13　型: I1、I8 |  | [inducement_steps](inducement_steps.md) (JB-13 で済: 2485785a, 2026-12-28) |
| IS-12 | 既定値への寄せ (測るだけ) | LOW・S | jobs M3　型: I1 |  | [inducement_steps](inducement_steps.md) (済: 91c0a349, 配備・PG 実行確認済 2026-12-28) |
| IS-13 | 教師の固定部が本番の今の prompt と違う step がある | MEDIUM・M | LM-10　型: I8 |  | [inducement_steps](inducement_steps.md) (済: 2f19c60e, 8 step 登録済 2026-12-28) |
| RP-01 | main のテストが赤い | HIGH・M | M12 の隔離 |  | [repo](repo.md) (済: 9fe4be33, e9827b18, 321162ce) |
| RP-02 | DETECT_NONCLAIM_GATE=shadow が塊を飛ばす | MEDIUM・S | なし |  | [repo](repo.md) (済: 9ee01807, 配備済 2026-12-27) |
| RP-03 | 常設の問いの指示が本番の prompt に届かない | MEDIUM・S | なし | 要 | [repo](repo.md) (済: 9550abf6, 配備済 2026-12-27) |
| RP-04 | 自動の関門が無い | HIGH・M | RP-01, 05-08 | 要 | [repo](repo.md) (済: da6e9e4e, hooksPath 有効化 2026-12-27; CI 緑確認 2026-12-28) |
| RP-05 | テストが外部と通信する | MEDIUM・S | なし |  | [repo](repo.md) (済: da5ced0c, 321162ce) |
| RP-06 | テストが git 管理外の data に依存 | MEDIUM・S | なし |  | [repo](repo.md) (済: d830eb0a) |
| RP-07 | mypy 33 件 | MEDIUM・S | RP-01 |  | [repo](repo.md) (済: 1d9c8be1) |
| RP-08 | ruff と format の残り | LOW・S | なし |  | [repo](repo.md) (済: 81c6987b) |
| RP-09 | frontend の不安定な test と未使用の依存 | LOW・S | なし |  | [repo](repo.md) (済: fddfea70, 7173aafb, 配備済 2026-12-27) |
| RP-10 | AGENTS.md に誤りがある | HIGH・M | FL-02, host M4 |  | [repo](repo.md) (済: c15531ce) |
| RP-11 | AGENTS.md が長い | MEDIUM・M | RP-10 | 要 | [repo](repo.md) (済: bf9183c4) |
| RP-12 | 置き換えた物が残る | MEDIUM・M | 各台帳 |  | [repo](repo.md) (済: 7b2d3ce9, 14dc327b, 8e04843e, bf9183c4; M11 gates 15 passed + knip 0 件) |
| RP-13 | ブランチ 86・worktree 64 | MEDIUM・S | RP-04 の後 | 要 | [repo](repo.md) (済: 2026-12-28 bundle 作成・63 worktree 削除・95 枝削除/8 タグ化・残 6 枝) |
| RP-14 | 使われていない script | LOW・M | RP-01, M11 の script 検査 | 要 | [repo](repo.md) (済: 3c64d367; 204 本を training/archive へ移動、未完了束用 4 本は残置) |
| RP-15 | 文書の状態が実装と違う・リンク切れ | LOW・S | なし |  | [repo](repo.md) (済: d5d09ff2) |
| RP-16 | push 前の検査の対象語が公開済みの 2 ファイルにある | HIGH・S | なし | 要 | [repo](repo.md) (済: 5fd7fda9) |
| RP-17 | home の path が 2 行 | LOW・S | なし |  | [repo](repo.md) (済: 1235a754) |
| RP-18 | 本体 checkout の未追跡ファイル | LOW・S | なし | 要 | [repo](repo.md) (済: 2026-12-28 `data/scratch/1227/` 移動・非秘密 `*.bak` 退避削除・`.env.bak.*` 未開封残置) |
| RP-19 | 大きいファイル | LOW・S | M11 gates |  | [repo](repo.md) (済: 16c2d772) |
| RP-20 | source の文字列を調べる test | MEDIUM・S | M11 gates |  | [repo](repo.md) (済: 16c2d772) |
| RP-21 | テストが docker を動かし data/ に書く | LOW・S | なし |  | [repo](repo.md) (済: da5ced0c, 321162ce) |
| RP-22 | 利用者の判断待ちが散らばる | LOW・S | 全台帳 |  | [repo](repo.md) (済: dae71e7b) |
| RP-23 | 充足率の監視 2 本が 12-23 から母集団 0 で止まっている | HIGH・S | なし |  | [repo](repo.md) (済: f34ca3e4, 配備済 2026-12-27; 週次確認待ち) |
| RP-24 | 運用の文書の記述が実装と違う | MEDIUM・M | FL-01, FL-02, RP-10 |  | [repo](repo.md) (済: 462cb381) |
| RP-25 | 公開リポの commit に個人のメールアドレスが入っている | MEDIUM・S | なし | 要 | [repo](repo.md) |
