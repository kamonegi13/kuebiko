# 事前登録: s27 教師 det17 の ach_aux (ground) と ach の直し (2026-12-16)

結果を見る前に固定する。対象は `data/mlx/dataset_s27_rb8_det16/{train,valid}.jsonl` の `[task: ach_aux]` / `[task: ach]` 行。
発端は `data/eval/auto_plan_1216/A0_counts.md` の疑問 1・2。成果物は det16 を編集せず、det17 の組み立てが当てる**差し替えオーバーレイ**
(`data/mlx/s27_teacher/det17/ach/overlay.jsonl`) だけ。本番・DB・git・デプロイは触らない。

## 0. 事実の確認 (A0 + 今回の読み取り、直しの前)

- ach_aux 83 行 (train 77 / valid 6) は出力の形が 3 つ。**証拠欄 (evidence) 形式 = 初回 ACH (ground) 18 行** (train 15 / valid 3)、
  reviews 形式 = red-team (adversarial) 42 行、claim 形式 = claim の書き直し 23 行。contradicts 欄を持つのは ground だけ。
- ground 18 行は全行が contradicts を 1 件以上持つ (K6、`DECISIONS.md` K6 + `lib.det_issues` の「contradicts が 0 件」関門 + 関門 13 `ach_aux_no_contradicts`)。
  目視で、その contradicts の多くが「詳細を明らかにしていない」「has not shared」「remains unconfirmed」のような**情報の欠落**を反証に仕立てたもの、
  または leading への反証になっていない記述 (別の仮説の話・仮説と無関係な技術記述) である。入力プロンプトが「不在の事実も必ず含める」「**双方**を対称に拾う」と書き、
  K6 が「逐語で取れる反証が無い行は落とす」と決めていたため、設計側が弱い反証を作らせている。
- reviews・claim 形式: contradicts 欄が無いので同じ型の誤りは構造上ありえない。red-team の `strongest_counter` は台帳に無いことを根拠に使うのが課題の性質で、
  不在系の語に当たる 44/63 件の `refutes_leading` は**すべて false** (不在だけでは覆らないと自分で書いている)。**直す対象にしない** (許容、根拠は上のとおり)。
- ach 188 行 (train 179 / valid 9): supports を挙げながら leading の consistent が前回から増えない行 = train 67 / valid 1 (A0 の再現。supports ≥ 1 は train 136 / valid 6)。
  うち全仮説の集計が前回と完全に同じ = train 18。

## 1. 直す対象を決める決定論の規則 (Opus を呼ぶ前)

- **ground**: evidence 形式の ach_aux 行を**全件** (18 行)。全行が K6 により contradicts を 1 件以上持つため。
- **ach**: 出力の evidence に `polarity=supports` が 1 件以上あり、かつ出力の leading の `consistent` − 前回集計の leading の `consistent` ≤ 0 の行 (train 67 + valid 1 = 68 行)。
  これを**候補**とする。候補は直す対象ではなく、(b) の判定に回す行。

## 2. (a) K6 の新しい文言 (ground)

K6 (ground): contradicts は、**本文に書かれた、leading 仮説に反する事実**があるときだけ付ける。次は反証にしない (neutral にするか載せない):
情報の欠落 (「詳細を明らかにしていない」「公表していない」「確認されていない (調査中・未確定の意)」「記載がない」「今後の分析で明らかになる」)、
仮説の定義の反証例に当たらない記述、別の仮説にだけ関係する記述、一般論・背景。反証になるのは、ソース自身が事実として述べる内容 (例: 当局・被害組織・研究者が
「データの外部流出は確認されていない」と**調べた結果として**述べる、「複数の独立した確認がある」、「汎用ツールが広域に出回っている」) で、leading の「反証例」
(プロンプトの仮説メニュー) に当たるもの。**該当する本文が無ければ contradicts は 0 件でよい** (その行は `meta.k6_no_counter=true`)。反証を作るために本文に無い不在を足さない。
`ach` の「反証・不在は本文にあれば拾う (件数の下限なし)」(D5) は不変。他の約束 (K1〜K5, K7, K8) は変えない。K6 の関門 (`det_issues` の「contradicts が 0 件」と
関門 13 `ach_aux_no_contradicts`) はこの行群に対して**効かせない** (関門 13 の扱いは申し送り: report.md)。

直し方: 現在の出力と上の K6 を渡し、各 contradicts を 1 件ずつ「事実の反証 / 情報の欠落 / 反証になっていない」に分けさせ、事実の反証でないものは polarity を
neutral (または実際の向き) に直し、本文に本物の反証があれば逐語で足してよい (evidence の上限 8 件・excerpt 100 字以内)。polarity を直した結果として hypotheses の集計・leading・
confidence・key_assumptions・implication に矛盾が出るなら、整合するところまで直す。他は変えない。機械の検査 (`lib.det_issues`、contradicts 0 件の検査だけ除く) を通し、
独立の監査 1 回 (K1〜K8 + 本節) を通す。直し・再監査は 2 回まで。2 回で通らない行は `remove` (det16 の元の行は K6 の欠陥を持つので学習に使わない。ach_fix_1128 の drop と同じ扱い)。
**出力が現在と同一 (全 contradicts が事実の反証だった) の行は overlay に入れない。**

## 3. (b) ach: polarity と集計の対応

**機械では区別できない部分がある**ことを先に認める。supports の抜粋が前回の既存抜粋・前回の claim に逐語である場合は再報道 (K4) と機械で決められるが、
A0 の候補 68 行のうちその条件を満たすのは 1 行 (既存抜粋は 3 件だけ、新着ソースは別の文で同じ一次情報を伝える) で、残りは同じ一次情報の言い換えか
新しい独立の事実かを本文の意味で読まないと決められない。したがって**判定は 2 段**:

1. 機械: 候補行のうち、supports の抜粋がすべて前回の【前回までの判定】欄 (claim・既存の主要証拠抜粋) に逐語 (記号・空白を除いて) で在る行は
   「再報道 (正当な 0 加算)」とし許容する。全仮説の集計が前回と完全に同じで、かつ上の条件を満たさない行も候補のまま次へ。
2. Opus 2 回の独立判定 (別の乱数・別のキャッシュ鍵): 各 supports 抜粋について「(i) 前回の判定欄にある事実の再報道 / (ii) 他の新着ソースと同じ一次情報 /
   (iii) 独立した新しい事実」を分類させ、(iii) が 1 件以上あるのに leading の consistent が増えていなければ `miss`、すべて (i)(ii) なら `ok`。
   **2 回とも `miss` の行だけを直す** (= 区別できる誤り)。1 回でも `ok` なら**許容** (区別できない・K4 の正当な 0 加算を含みうる)。許容の根拠は
   「再報道かの境目は意味判断で、2 名の独立判定が割れる行は誤りと断定できない」。

直し方 (`miss` の行): 現在の出力と K4 の明確化 (「(iii) 独立した新しい事実 1 件につき、その事実が整合する仮説の consistent、整合しない仮説の inconsistent を前回に加算する。
leading の consistent は (iii) の supports の数だけ増える (再報道は加算しない)」) を渡し、**集計 (hypotheses) の加算だけ**を直し、その結果 leading・confidence が
変わるなら整合するところまで直す。evidence・claim・implication は集計から導かれる矛盾が出ない限り変えない。K4 の「確度を独立した強い証拠なしに上げない」は維持。
機械の検査 (`lib.det_issues` 全項目) + 監査 1 回。直し・再監査は 2 回まで。2 回で通らない行は**overlay に入れず det16 のまま** (理由を report.md に記録。ach は
行全体に誤りがあるとまでは言えないため remove しない)。

## 4. (c) 合格線

- 検証対象: overlay に `replace` として入る**全行** (標本が少ないので全件。ground は最大 18、ach は最大 68)。「新しい無作為標本」は、この全件が元の
  標本 (ach_fix_1128 の監査で見た行) に依存しない独立の判定を受ける、という意味で満たす。
- 採点: 独立 2 名の Opus (claude-opus-5-5、effort high、**元の行・直しの履歴を見せない盲検**。入力のプロンプトと最終の出力だけ、別の指示文・別のキャッシュ鍵)。
  ground の違反 = (G1) contradicts に情報の欠落の型 (「公表していない」「確認されていない (未確定の意)」「記載なし」等) が残る、(G2) contradicts が leading の反証例に当たらない・
  本文の事実でない、(G3) leading と矛盾する・本文に無い抜粋 (逐語でない)。ach の違反 = (T1) 独立した新しい supports があるのに leading の consistent が増えていない、
  (T2) 再報道・同じ一次情報を独立として二重に加算している、(T3) 集計と evidence の polarity が明らかに矛盾する (直した行が新しく作った不整合)。
  **2 名のうち 1 名でも違反と判定した行を違反行に数える**。
- **合格線: 直した行 (replace) の違反行の割合 ≤ 2%** (n < 50 なら 0 件、50 ≤ n では 1 件まで)。ground と ach は別々に判定し、両方が満たすこと。
  この率は**初回の採点**で決める (違反行の再修理は後に行うが、線の判定には使わない)。
- 初回で違反の行は直しを 1 回やり直して 2 名で再採点する。再採点でも違反の行は overlay から外す (ground は `remove`、ach は det16 のまま)。
  初回の率が線を超えたら、report.md に「線に届かず」と明記し、overlay は再採点を通った行だけで作る (採用の判断は caller)。
- 参考 (線ではない): 許容した ach 行 (候補のうち直さなかった行) から無作為に最大 20 行を、同じ 2 名で T1 だけ採点し、許容の中の取りこぼしの率を報告する。
  ground で contradicts が 0 件になった行の割合・overlay に入った行の件数・Opus の回数・費用も報告。

## 5. (d) 戻し方 (結果を見る前に固定)

- det16 のファイルは**編集しない**。overlay は行の差し替え指示 `{"split","line","action":"replace|remove","row"}` だけで、**適用は det17 の組み立て側**。
  overlay を使わなければ det16 のまま。
- `backup.jsonl` に差し替え・削除される det16 の**元の行を丸ごと** (split・line・元の行 JSON・元の行の sha256) 退避する。
  overlay の各 `row.meta` に `det17_ach_reason` (変更理由)・`det16_line_sha256` (元の行全体の sha)・`det16_input_sha` (元の `meta.input_sha`) を入れ、適用側が行番号の取り違えを
  sha で検出できる。
- 1 行だけ戻すには、overlay からその行を消す (または backup の行を `replace` で当てる)。全部戻すには overlay を適用しない。
- Opus 消費は `data/claude_bridge_usage.jsonl` のタグ `s27_det17_ach` で集計 (`data/eval/opus_run_1209/common.py:spent_usd` の方式、開始時刻以降)。

---

> 結果 (2026-12-28 棚卸し): superseded by det28c
