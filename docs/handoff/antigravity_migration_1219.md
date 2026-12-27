# 引き継ぎ: Antigravity への開発移行 (2026-12-19)

> 状態 (2026-12-28 棚卸し): sections 3-5 stale: s27 switched, off flags deleted, threat page built, ADVERSARY flags gone; setup/bridge sections current (linked from AGENTS.md)

日常の開発を **Antigravity** へ移し、**Claude Code** は複雑な設計とセカンドオピニオンに使う。
**2026-12-24 改訂: 計画・教師の作成・学習・評価も Antigravity に移し、Claude は bridge 経由で呼ぶ** (§7、AGENTS.md §14)。
この文書は、Antigravity のエージェントが**ゼロから作業を始められる**ための引き継ぎ。最上位の規則は [AGENTS.md](../../AGENTS.md)。

> 公開リポジトリの文書なので、運用者に固有の情報 (所属・実ドメイン・資格情報・実インシデント) は書かない。そうした文脈は git 管理外の `CLAUDE.local.md` / `.env` / `data/` にある。

## 0. 最初に読むもの (この順)

1. [AGENTS.md](../../AGENTS.md) — 目的・構成・開発方針・**絶対の制約 (§4)**・運用の注意 (§7)・**複数エージェントの決まり (§14)**
2. この文書 (現状・進行中・未決)
3. `data/eval/auto_plan_1216/PROGRESS.md` (git 管理外、s27 の作業の詳細な記録)
4. 変更履歴が必要なとき: [docs/changelog_flags.md](../changelog_flags.md) (旗・挙動の変更ログ)、[docs/llm_stack_history.md](../llm_stack_history.md) (LLM 割当の履歴)
5. 旗の現在値: [config/runtime_flags.yaml](../../config/runtime_flags.yaml) (SSoT)

## 1. 設定・記録の共用 (済み)

| 対象 | 状態 |
|---|---|
| 最上位ガイド | `AGENTS.md` が SSoT。`CLAUDE.md` は `@AGENTS.md` を読むだけ (Claude Code 固有の事項のみ)。Antigravity は `AGENTS.md` を読む |
| 利用者の共通ルール (コーディング規約・テスト・git・セキュリティ・レビュー) | `bash scripts/sync_agent_config.sh` が `~/.claude/rules` の主要なものを `.agents/rules/10-user-global-rules.md` に連結 (git 管理外)。**元を直したら再実行** |
| 記録 (memory) | Claude Code の自動記録 (`~/.claude/projects/<project>/memory/`、非公開) を `.agents/memory` へリンク。索引は `.agents/memory/MEMORY.md`。**手順書・過去の失敗の教訓が入っている。作業前に索引を見る** |
| 設定 (旗・割当・購読・ルーティングなど) | 実行時の SSoT は **DB (config_store)** で、どちらのツールからも同じ API (`http://127.0.0.1:8001/api/v1/...`) で読み書きする。版履歴つきで戻せる (§12) |
| `.env` | 共通 (リポジトリ直下、git 管理外)。中身を文書・ログ・コミットに出さない |

**Claude Code 固有で移っていないもの** (必要なら手動で): MCP サーバの接続設定、Claude Code の hooks、`~/.claude/skills` (約 150 個)、サブエージェント定義。
Antigravity 側の置き場は公式の [rules](https://antigravity.google/docs/rules)・[customization](https://antigravity.google/docs/customization-discovery) を確認して設定する (パスは版で変わる)。

## 2. 作業の基本 (コマンド)

```bash
# 開発環境 (Python 3.12 / uv)
uv sync
uv run ruff check src tests && uv run ruff format --check src tests
uv run mypy src/
uv run pytest tests/unit -q -p no:cacheprovider      # 全体で約 5 分 (10,870 件)

# フロント (React SPA)
cd frontend && npx tsc --noEmit && npx vitest run && npm run build
#   Sidebar.test の login 導線は、負荷が高いと 5 秒でタイムアウトすることがある (単独で再実行すれば通る)

# 本番 (Docker、app サービスだけを更新する。tunnel を再作成しない)
docker tag kuebiko:latest kuebiko:pre-<変更名>-<日付>     # 戻し先
docker compose build kuebiko readonly
docker compose up -d kuebiko readonly                      # 毎時 :16-:29 / :35-:57 に行う (AGENTS.md §7)
curl -s http://127.0.0.1:8001/api/v1/jobs | python3 -m json.tool   # 次回実行時刻

# DB の読み取り (必ず statement_timeout を付ける)
docker exec postgres psql -U kuebiko -d kuebiko -At -c "SET statement_timeout='20s'; SELECT ..."
```

## 3. 今日 (12-18〜19) の変更 (本番に反映済み)

| 変更 | 戻し先イメージ |
|---|---|
| 将来予測の画面・API・週次 spike の「予測」の記録と表示を廃止。問いのカードに「次に見る兆候」、日次ブリーフに「兆候が発火した情勢 (24h)」 | `kuebiko:pre-forecast-removal-1218` |
| サイドバーのナビを `tabGroup` で束ねる (ルートは不変、上部に切り替え帯 `TabGroupStrip`)。「問い」と「状況分析」を「問いと状況」に統合 (13 項目) | `kuebiko:pre-nav-tabs-1218` / `kuebiko:pre-nav13-1219` |
| 購読ソース: arXiv (URL 移転)・KELA (セレクタ)・Jamestown (WordPress の REST API を購読できるようにした `tools/wp_json_feed.py`) を修復。一覧の「要対処」の誤分類を修正 (`pages/subscriptions/classify.ts`)。Bunnie Studios を無効化 | `kuebiko:pre-sources-fix-1218` |
| 期日超過の旗の台帳 ([docs/design/flag_ledger_1218.md](../design/flag_ledger_1218.md))、7 個を延長 (registry に条件・期日) | (設定のみ) |

整理の全体案と実施記録: [docs/design/feature_consolidation_1218.md](../design/feature_consolidation_1218.md)。

**購読を外す基準 (利用者の決定)**: たまにでも価値のあるものが出るソースは購読する (そのための triage)。外すのは**長期に価値のあるものが全く出ない**ときだけ。直近 30 日の件数や落選数では判断しない (統計の `posted` は分析専用の記事を数えない)。

## 4. 進行中の作業

### 4.1 s27 (S 枠のモデル置き換え) の教師データ — **Opus を使う作業は利用者の承認と週の枠の確認が要る**

- 教師データ: `data/mlx/dataset_s27_rb8_det19` (train 6,208 / valid 364)。関門 13 項目 PASS・M7 違反 0・評価データとの重なり 0 (新規)。
- 付け直しの手順・基準: [docs/replay_prereg/s27_det19_relabel.md](../replay_prereg/s27_det19_relabel.md) (§5 が追補)、定義: `docs/replay_prereg/s27_teacher_definitions_v1.md`。
- **凍結の盲検**: 種 1219 は不合格 (違反 3.8%)。全行の点検と直しを足して**最後の再試行 (種 1220、732 行 × 2 名)** を途中まで実行 (235/1,464 判定)。**続きの実行**:
  ```bash
  env FREEZE_SEED=1220 FREEZE_TAG=s27_det19_freeze2 FREEZE_CAP_USD=190 CLAUDECODE_USAGE_TAG=s27_det19_freeze2 \
    uv run python data/mlx/s27_teacher/det19/freeze/blind_det19.py run
  env FREEZE_SEED=1220 uv run python data/mlx/s27_teacher/det19/freeze/blind_det19.py report   # 判定
  ```
  合格 (課題ごとに 2 名とも違反 1 行まで・全体 2% 以下) なら**学習の承認を利用者に求める** (学習の起動は承認の後)。不合格なら違反を原因別に数え直して利用者に判断を仰ぐ。
- Opus の呼び出しはホストの `claude-bridge` (利用者の Claude の契約) を使う。**Antigravity から実行するスクリプトでも同じ枠を消費する**。累計の上限は利用者の決定 (約 $2,400、使用 約 $2,230)。週の枠が少ないときは回さない。
- 切替の計画: [docs/design/s27_upstream_first_plan_1217.md](../design/s27_upstream_first_plan_1217.md)。切替前の確認事項は `data/eval/auto_plan_1216/s27_prep/`。

### 4.2 期日超過の旗 27 個の裁定 (Opus が要る)

[docs/design/flag_ledger_1218.md](../design/flag_ledger_1218.md) の B (判定待ち)。事前登録の線に従って裁定し、採用 (1 にして分岐を削除) か撤去かを決める。**枠が戻ってから**。

### 4.3 off の旗 17 個の削除

[docs/design/feature_consolidation_1218.md](../design/feature_consolidation_1218.md) の B-2。本番値が 0 で再開条件のない旗。**1 旗 1 コミット**で、旗ごとに呼び手・テスト・スクリプトを確認して削除する (PAIR_JUDGE_V2 の部品は 1 経路の判定が借りているので先に移す)。

### 4.4 「脅威状況」画面 (タブでなく 1 画面へ再構成) — 設計の提案、**着手前に利用者の承認**

「問い」「SIR / Spotlight」「現況」「国家情勢」を、国を軸に 1 画面へ作り直す案。結合の鍵は確認済み (問いは `nation` = cn / kp / ru / ir を持ち、Spotlight は PIR ごと、国家情勢は国 (iso) ごと)。

```
① 総括 (期間の全般の判断 3〜4 文 + 前回からの変化)
② 姿勢ボード: 行 = 中国・北朝鮮・ロシア・イラン・横断 (金銭目的・破壊妨害・諜報) × 列 = 事前配置 / 平時の水準超え (10 問が一望)
③ 今週見る兆候 (全問を横断した上位 5 件: 発火 + 次に見る)
④ 国を選ぶ → その国のパネル (2 問の答え・推移 / Spotlight の要旨 / 国家情勢のボード / 現況の関連事案)
⑤ 全体の動き (現況の連鎖・波及) と点検 (台帳)
```

- 段 1: 既存の API (`/api/v1/questions`・`/api/v1/spotlight`・`/api/v1/intel-graph/situation/nations`) だけで新画面を作る。旧画面は詳細として残す。写し (`/app`) の書き出しも足す。
- 段 2: 現況の判定を国ごとに構造化して返す API を足す (現況の文章は国別に分かれていない)。
- 段 3: 旧画面を畳む。
- 要確認: 国と SIR のひもづけ (イランに専用の SIR があるか)。画面の名前 (案: 「脅威状況」)。

## 5. 未決の判断 (利用者)

- ADVERSARY_TIER / ADVERSARY_IOC_GATE を撤去するか (対象の購読が 0 件)。
- TRIAGE_BLOCKED_MATERIAL を撤去するか (12-03〜12-11 に 3 件のみ)。
- 配信の多さの対策 (push が 1 日 約 50 件。alert 以外をまとめ投稿にする案ほか) — **今は保留**。X (Twitter) への投稿 — **今は保留**。
- 知識で補う課題 (被害国・業種) を学習外 (Wikidata・GLEIF・法人番号の全件データ・自前の履歴) で埋める案 — 測定の設計から (Opus なし)。
- KEV の状態変化の通知 (P2) — 12-27 以降に P0 の判定を見てから。

## 6. 落とし穴 (過去の事故から。詳細は memory の索引)

- **本番の DB を読むときの `SET statement_timeout`** を忘れると、重い SELECT が起動時の DDL と収集を止める。
- **他者の未コミットの変更を add しない**。`git status` で自分の変更だけを名指しで add する。
- **評価・学習を本番コンテナの中で回さない** (GPU を取り合って収集が段の上限を超える)。
- **デプロイは app サービス限定** (`kuebiko readonly`)。全 service に掛けると tunnel の URL が変わる。
- **共有のスクラッチパッドで同名のスクリプトを使わない** (担当ごとにサブフォルダ)。
- 学習済みモデルの**入力の形** (プロンプト・印・書式) を変えるときは、教師・しきい値・ML も同時に変える。**片方だけ戻さない**。
- 公開面 (`/news`・`/app`) は本文を持たない。関門 (`_FORBIDDEN_KEYS`・`_final_gate`) を緩めない。

## 7. Claude をいつ・どう呼ぶか (2026-12-24 改訂: bridge 経由だけ)

Antigravity のモデル選択にある Claude は枠が少ないので使わない。ホストの bridge (LaunchAgent `com.cti.claude-code-bridge`、`127.0.0.1:8010`) を通し、利用者の Claude の契約の枠を使う。

- **向いている**: 複数の部品にまたがる設計 (例: 4.4 の段 2 のバックエンド)、学習・評価の枠組みの設計、方針の別視点での検討、大きな変更の差分レビュー、セキュリティ観点のレビュー。
- **呼び方の例**:

  ```bash
  uv run python scripts/ask_claude.py --health      # 疎通と使用量

  # 差分のセカンドオピニオン (Claude はリポジトリを読めないので、規約も渡す)。
  # main...HEAD はコミット済みの分だけ。未コミットの変更は git diff で渡す
  git diff main...HEAD | uv run python scripts/ask_claude.py --stdin --tag review:<name> --file AGENTS.md \
    "この差分を、AGENTS.md の規約と §4 の制約に照らしてレビューしてください。重大な問題・見落とし・より単純な案を挙げてください"

  # 設計の相談 (関係するファイルを --file で並べ、回答を残す)
  uv run python scripts/ask_claude.py --tag design:<name> --file docs/design/<計画>.md --file src/<関係するコード>.py \
    --out data/eval/<作業名>_claude.md "<質問>"
  ```

- 終了コード: 0 = 成功 / 1 = 失敗 / 2 = 入力の誤り (差分が空、作業名に日本語など。送信前に止まる) / 3 = Claude が拒否。
- **使わないもの**: `data/mlx/s27_teacher/det19/freeze/claude_1220/run_claude_freeze_1220.py` (Antigravity 内蔵の Claude を使う `run_workflow` 用)。盲検は bridge を使う `freeze/blind_det19.py` で行う。
- bridge が落ちているとき: `launchctl kickstart -k gui/$(id -u)/com.cti.claude-code-bridge`。**実行中の生成も切れる**ので、先に `lsof -nP -iTCP:8010 -sTCP:ESTABLISHED` で使用中でないか見る。
- Claude Code に作業させたら、結果は AGENTS.md・docs・コミットに残す (口頭の合意で済ませない)。逆に Antigravity で進めた作業の状態も、docs/handoff か進捗ファイルに書いてから替える。

## 8. 動作の確認 (この移行の)

- `AGENTS.md` (約 74 KB。旧 CLAUDE.md は 306 KB だった) には、旧 CLAUDE.md のうち §7 の変更ログの表 (231 KB) と §2 の LLM 割当の履歴 (7 KB) を除いた全文が入っている。移動した 2 つは `docs/` へ無変更で移した (行の欠落なしを検算済み)。
- 文書・コード・テストにある「CLAUDE.md §N」は AGENTS.md の §N を指す (216 ファイル、書き換えない)。
- `scripts/sync_agent_config.sh --dry-run` で、作るものを確認できる。
