# 事前登録: s26 の参照先つき Grok 要約の教師 v3 (S26-LINKED-TEACHER-V3)

固定: 2026-11-12 (Opus・Fable の生成と監査の前)。この文書のコミットが実行の前にあること。

## §0 位置づけ (v1・v2 と別の設計)

- v1 (11-10)・v2 (11-12) は事前登録の再監査で不合格 (どちらも違反なし 23/30 = 0.767、違反 0.267 件/例)。11-12 の調べで監査の不具合は無く、
  違反は本物 (確度の語の脱落・範囲/因果の拡大・URL から作った語・事象と無関係な一般論)。依頼文に決まりを足す方式はもぐらたたきだった。
- 利用者 11-12 の指示「v3 に作り直す」(s26 から外すのは不同意)。v3 は**依頼文の追加ではなく生成の構造を変えた別の設計**:
  1. 引用を先に選ぶ (attribute-first-then-generate): Opus が投稿と参照先から事象に関係する文だけを原文のまま抜く。材料に逐語で在るか機械で照合し、無ければ落とす。
  2. 引用だけで書く (quote-then-answer): 段 1 の引用だけを材料に、本番の要約と同じ形で書く。学習に残すのは本番の入力 (参照先つきの合成版) と段 2 の出力だけ。
  3. 機械の検査: 既存の検査 (thin v2 + v2 の語) + 決定論の 4 つ (確度の語の対応・範囲の語・KEV/CVE の対応・URL 由来の語)。違反は 1 回だけ直し、なお違反なら落とす。
  4. 全数の監査と直し: 全行を Opus で主張ごとに照らす (v1・v2 と同じ監査の問い)。違反の行は指摘の箇所だけ直して再監査し、直らなければ落とす。
  5. 独立の最終監査: 段 4 の後に固定の種で抜いた標本を **Fable 5.2 (claude-fable-5-2)** で盲検。直した Opus と別の審査役。
- 線は v1・v2 と同じ (違反なし >= 0.8 かつ 違反 <= 0.2 件/例)。v3 が不合格なら学習に使わない (候補ファイルに退避のみ)。

## §1 材料

- `data/mlx/teacher/summary_s26_linked_v3_items.json` (sha256 `9fa7e954758af807a81c9c123efb8d8028f0a77ec0f0993ea09b360340692bc1`、51 件)。
  v1 と同じ母集団ファイル (229 行、10-29..11-10 JST の linked_context つき Grok 投稿。再抽出の DB 読み取りは本セッションでは許可されず行っていない)
  に、v1 と同じ除外 (guard_s26・data/eval 全体・EVAL-S26・judge 標本・使える参照先なし・重複投稿) を**現在の状態で**当て、件数の上限 (v1 の 40+12) を外して全件にした。
  v1 の 52 件のうち 37 件が重なり、14 件は現在の除外で新たに候補に入った (v1 の上限で落ちていたもの)。11-10 以降の新しい linked_context は材料に含まない。
- 本番の入力 (`user`) は v1 と同じ合成版の描画 (本番の rubric と一致を確認済み)。

## §2 固定するもの

- スクリプト `data/mlx/s26_teacher/linked_teacher_s26_v3.py` (sha256 `82e8a41e808d45d9a471e9e47e54c1b3e3c6b9cc5a8d5a86da183ad11495426e`、git 管理外)。
  段 1 の依頼 sha256 `c353e572264c65d95c28d46d11760ab73938906a6b4834574075a9d22f769fb5`、段 2 の依頼 (指摘なし) `755634913f5080ce382e100d8c46f3127bedfe21bfc8895a0deb0127ab53ddb5`。
- 生成・監査役 claude-opus-5-5 medium (bridge)。最終監査役 claude-fable-5-2 medium (同じ監査の問い)。
- 段 1: 引用は 12 字以上・最大 30 個・空白を除いて材料に部分一致するものだけ残す。残りが 0 件の行は落とす。
- 段 3: 機械検査に落ちたら指摘つきで 1 回だけ直し、なお落ちたら捨てる (reserve はない)。
- 段 4: 監査で違反 0 → 採用。違反あり → 指摘つきで 1 回直し (機械検査も再度)、再監査で 0 のときだけ採用。
- **段 5 の標本**: 段 4 の完了後に `random.Random(53).sample(sorted(採用行のうち v1・v2 の再監査の標本に入っていない行), min(30, その数))`。
  v1・v2 の再監査の標本 (37 件、v1 items と 28 件重なる) は最終監査から外す (学習の行には残り、段 4 の全数の監査は受ける)。該当が 30 未満なら全件が標本。
- 合格の線 (Fable の判定): 違反なし >= 0.8 かつ 平均違反 <= 0.2 件/例。合格なら採用行の全件を `summary_s26_linked_v3.jsonl` に出す。不合格なら `_candidate.jsonl` に退避し、取り込みには使わない。標本の取り直し・線の変更・例外の採用をしない。
- Opus の上限 380・Fable の上限 40。利用の上限の応答が出たら止めて途中を保存して報告。裁定のロック `data/eval/adjudication.lock`・`adjudication_ledger.jsonl` に段ごとに記録 (Fable は other_calls_charged)。
- 取り込みの口は `build_dataset_s24` の `S25_LINKED_SUMMARY_TEACHER` (TEACHER_DIR からの相対名)。dataset へは取り込まない。

## §拡張 (v3x): 11-12 に利用者が承認した追加の材料

固定: 2026-11-12 (拡張の Opus・Fable の呼び出しの前)。上の §0〜§2 の設計・段・関門・検査 script (sha `82e8a41e…5426e`) は**変えない**。

- 承認: 利用者 11-12「grok の教師を増やして良いです」+ 本番 DB の読み取り (`docker exec postgres psql -U kuebiko -d kuebiko`、SELECT のみ。書き込み・DDL・.env 読みなし)。
- 新しい母集団: `articles` のうち linked_context あり・`article_id LIKE 'grok:%'`・status=posted・summary/category あり・`created_at` が v1 の pool の最終時刻 (2026-11-10T04:20:15Z) **より後**かつ 2026-11-11 20:15:01Z (抽出時点の最大) **以下**。34 件。
  書き出し `data/mlx/teacher/summary_s26_linked_pool_ext.json` (sha256 `315bd313c6056c2b41b6f81e13f46b3da919c5e4790f2e07d0eb1279b8efda37`)。
- 除外: v1 と同じ (guard_s26・data/eval 全体の sweep・EVAL-S26・judge 標本・gold44・s25 の linked/thin 教師・使える参照先なし・同じ tweet の重複) + v1 pool と v3 items に既にある tweet。件数の上限なし。
  結果 23 件 (使える参照先なし 11、その他の除外 0)。`summary_s26_linked_v3x_items.json` sha256 `572cc0663a08420d08bdef55aed1b8ed5ad1133640e8657413c4811dc684a1ef`。抽出 script `linked_teacher_s26_v3x_prep.py` (sha256 `7e04a475110c4cfdc19420ab8c6f27e5addf694e39cdecd57fa493fa1359022e`)。
- 実行の口 `data/mlx/s26_teacher/linked_teacher_s26_v3x.py` (sha256 `436eadf448230952ede75daa5d40582d7fd59e29fe875f2f365123418d4fafe6`): v3 の module を import し、出力先・予算 (Opus 250・Fable 30)・最終監査の標本の対象だけを差し替える。段の実装・依頼文 (引用 sha `c353e572…769fb5`・書き sha `75563491…8ddb5`)・検査・線は v3 と同一 (`check` で確認)。
- 最終監査 (Fable claude-fable-5-2) の標本: **拡張の完了 (段 4 まで) の後に**、`random.Random(53).sample(sorted(採用した新しい行のうち v1・v2・v3 の監査の標本に入っていない行), min(30, その数))`。新しい行の採用数が少なければ全件。v3 の最終監査 14 件と合わせた件数 (30 に届かなければ届かないと報告) を併記する。
- 合格の線は v3 と同じ (拡張の標本で違反なし >= 0.8 かつ 平均違反 <= 0.2 件/例)。合格なら新しい行を既存の v3 の 27 行と合わせ `summary_s26_linked_v3x.jsonl` に出す (元の `summary_s26_linked_v3.jsonl` は変えない)。不合格なら新しい行は `summary_s26_linked_v3x_ext_candidate.jsonl` に退避し v3x は作らない。標本の取り直し・線の変更・例外の採用をしない。
- 記録: `data/eval/adjudication_ledger.jsonl` に段ごと (item `S26-LINKED-TEACHER-V3X`、Fable は other_calls_charged)。ロックは `data/eval/adjudication.lock`。
- 実行の記録 (11-12): 共通ロックの取り合いで待ちが長いため、口 `linked_teacher_s26_v3x.py` にロックの待ち間隔 15 秒 (段 1 は 300 秒)・専用ロック `data/eval/adjudication_s26_linked.lock` (調整役の指示、final 段から) を足した。設計・依頼文・検査・予算・線は不変。最終の口の sha256 `e4751261566de6412fd064f03ea11eb0dd61bbbab9a981cc5972fd1ad97fe14c`。
- 結果 (11-12): 新しい母集団 34 -> 除外後 23 -> 採用 15。Fable の最終監査 (拡張の標本 15 件 = 全件、seed 53) は違反なし 15/15・平均違反 0.0 で合格。v3 の 14 件と合わせ 28/29 (Fable の件数は 29 で 30 に 1 届かない)。合計 42 行を `summary_s26_linked_v3x.jsonl` に出した。
