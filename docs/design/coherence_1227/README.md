# 全体の整合の立て直し — 設計資料

状態: **設計は完了。実装は Antigravity が行う。入口は [docs/handoff/coherence_1227_for_antigravity.md](../../handoff/coherence_1227_for_antigravity.md)**。作成 2026-12-27。確認の基準は main `e04164b4` と同日の本番のデータ。

積み重ねてきた改善の間に生じたずれ（形だけ残ったもの、つながっていないもの、食い違うもの）を、コード・データ・本番の動きから洗い出し、原因ごとに直すための設計である。11 の領域で 223 項目にまとめた（「仕組みの側がモデルの誤りを誘っている」箇所の 38 の step の総点検と、取り下げ・変更なしの項目を含む）。重大度 HIGH は 58 件。全体を 10 の原因と 14 の仕組みにまとめた。

## 読む順

| 順 | 文書 | 中身 |
|---|---|---|
| 1 | [01_overview.md](01_overview.md) | 概要設計。分かった事実、10 の原因、統合後の姿（14 の仕組み）、段の構成、残る限界、効果の測り方 |
| 2 | [04_decisions.md](04_decisions.md) | 利用者の判断の一覧。決めた 62 件、利用者の操作、測ってから決まるもの、全件の記録 |
| 3 | [03_procedure.md](03_procedure.md) | 実施手順。6 段・50 の束、共通の進め方、並行できる組、止める条件 |
| 4 | [05_worklist.md](05_worklist.md) | 作業の一覧。03 の束を 1 行 1 単位にしたチェックリスト。実装はここの上から進め、進み具合を付ける |
| 5 | [02_detail/](02_detail/) | 詳細設計。項目 1 件ごとの仕様 |

## 詳細設計の構成

| 文書 | 領域 | 項目 | 全部を定める仕組み |
|---|---|---|---|
| [index.md](02_detail/index.md) | 全項目の一覧 | 223 | — |
| [appendix.md](02_detail/appendix.md) | 共有する名前、新しい旗・表・スクリプト・所見のキー、同じファイルを変える項目の順、最終の点検で直した食い違い | — | — |
| [host.md](02_detail/host.md) | ホストと運用 | HO-01〜20 | M4 ホスト側の運用、M5 外部バックアップ |
| [jobs.md](02_detail/jobs.md) | ジョブと流れ | JB-01〜23 | M2 ジョブの結果の契約、M3 記憶を持つ所見 |
| [flags.md](02_detail/flags.md) | 旗と設定 | FL-01〜15 | M1 旗の読み口と名簿 |
| [data.md](02_detail/data.md) | データ | DA-01〜24 | M10 保存物の台帳、M9 の母集団と根のヘルパ |
| [surfaces.md](02_detail/surfaces.md) | 画面と公開面 | SF-01〜34 | M6 許可名簿への投影、M7 静的版の能力 |
| [models.md](02_detail/models.md) | モデル・step・プロンプト | LM-01〜13、LM-01b | M8 呼び出しと要約の通り道、M10 のモデルの成果物 |
| [analysis.md](02_detail/analysis.md) | 分析の層どうしの整合 | AN-01〜21 | M9 判断ごとの正本 |
| [content.md](02_detail/content.md) | 出力の中身の正しさ | CT-01〜16 | M13 出力の関門の登録簿 |
| [inducement.md](02_detail/inducement.md) | 仕組みが誘う誤り（事象ニュース・台帳・総括ほか）。教師データの点検 | IN-01〜18 | M14 誘発の除去、読み比べ（再生）の手順、次の教師に入れること |
| [inducement_steps.md](02_detail/inducement_steps.md) | 仕組みが誘う誤り（全 38 step の総点検）。切り詰めの台帳 | IS-01〜13 | — |
| [pilot_result.md](02_detail/pilot_result.md) | 最初の試しの結果と、設計への反映 | — | — |
| [repo.md](02_detail/repo.md) | 文書・テスト・リポジトリ | RP-01〜25 | M11 置き換えの完了の定義、M12 規律の土台 |
| [verification.md](02_detail/verification.md) | 実験の計画（V01〜V23）。共通の決まり、停止の手順、判定ごとの動き（5.0） | — | — |

各項目の節は、重大度・規模 / 現状 / 原因 / 変更 / データの移行 / テスト / 確認 / 戻し方 / 完了の条件 / 利用者の判断 / コミット の欄を持つ。

## 使い方

0. 実装する人は、先に[引き継ぎ書](../../handoff/coherence_1227_for_antigravity.md)を読む。
1. 判断は決まっている（04_decisions.md §1、§2）。本番への操作は、実行のときに利用者の承認を取る。
2. [05_worklist.md](05_worklist.md) の最初の未チェックの行から順に進める（順は 03_procedure.md の束の順）。各行の項目は、02_detail の節のとおりに実装する。
3. 着手の前に、節の「現状」が今の main と同じかを確かめる（main は動いている）。違えば節を先に直す。
4. 進み具合は 05_worklist.md の行に付ける。束が終わったら、index.md にも済みの印を付け、01_overview.md §10 の指標を測り直す。

## この資料に無いもの

- 調査の台帳（指摘ごとの根拠、本番の行の id、全件の一覧の元データ）は git 管理外の `data/eval/coherence_1227/ledgers/` にある。本番の id と運用の細部を含むため、リポジトリには入れていない。
- 設計は、テストを実行して確かめたものではない。各節の「現状」は読み取りで確かめた事実、「変更」は提案である。実装のときに、節のテストを先に書いて確かめる。
- Grok の取り込みの停止は対象外である。食い違い（conflict）の検出は作らない（[discrepancy_check_redesign_1226.md](../discrepancy_check_redesign_1226.md) §5.9）。

この資料は、2026-12-27 の最初の提案 `system_coherence_review_1227.md` を置き換える。
