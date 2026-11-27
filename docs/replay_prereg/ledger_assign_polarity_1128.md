# 台帳の証拠 (supports / contradicts の行) の適合率と向きの測定 (事前登録、2026-11-28)

[ledger_assign_precision_1128.md](ledger_assign_precision_1128.md) の続き。前回は母集団の 87% が neutral で、評価に使われる
supports / contradicts の行は標本 6 件しかなく率が推定できなかった。ラベル付けの前に書く。

## 標本

- 母集団: `added_at >= 2026-11-18T06:00:00` (JST 11-18 15:00) かつ `weak_at IS NULL` かつ `polarity IN ('supports','contradicts')`。238 行 (supports 220・contradicts 18)
- 無作為 50 行: `(situation_id, article_id)` 昇順に並べ `random.Random(1128).sample(pop, 50)`
- 固定: `data/eval/ledger_assign_1128/items_polar.jsonl` (gitignore 配下)。sha256 = `88670e80d75daad455c5dd1aac9646c412e7f877fcbc475a56c9e95cadc54d9c`
- 再構成: `data/eval/ledger_assign_1128/pop_polar.py`。内訳: seed supports 31・anchor supports 10・standing_declarative supports 4・seed contradicts 2・token supports 1・token contradicts 1・nation supports 1

## 正解

Opus 5.5 (medium、ホストの bridge)、状況の題・現在の判定文、記事の題・要約・本文先頭 3,000 字を見せ (本番の assigned_by・polarity は渡さない)、
1 回の問いで 2 つを答えさせる: (1) 関連する根拠か (前回と同じ基準・文面)、(2) 向き = supports (判定文を支える) / contradicts (反証する) / neither (関連はあるが支えも反証もしない・関連しない)。
独立 2 回 (2 回目は札を足す)、(1) が割れた行は境界で適合率の分母から除く。向きは両回一致した行だけ。上限 110 回 (想定 100)、並列 5。

## 指標と線

- **適合率** = (1) が yes の割合 (境界除く)。**線 80% 以上**。Wilson 下限も報告。標本は一様抽出で重みなし
- **向きの正しさ** = 適合 yes の行のうち、本番の polarity と Opus の向きが一致する割合。supports / contradicts 別にも出す (contradicts は件数が少なく参考)。線は置かない (報告のみ)
- 結果を見て線・定義を動かさない

## 結果

### 1. supports / contradicts の行の適合率と向き (Opus 2 回、呼び出し 100 回)

- 2 回の判定は 50 行すべてで (1) が一致 (境界 0)。**適合率 = 48/50 = 96.0%** (Wilson 95% 86.5〜98.9、下限が線 80% を超える = **達成**)
- 誤り 2 件: 常設の問いの根拠 1 (別グループの類似キャンペーン)・anchor 由来 1 (同じ型の別グループ)。層別: seed 33/33・anchor 9/10・standing_declarative 3/4・token 2/2・nation 1/1
- **向きの正しさ** (適合 yes の 48 行、2 回の向きが一致した行だけ一致とみなす): **38/48 = 79.2%** (Wilson 65.7〜88.3)。2 回で向きが割れた 2 行を除けば 38/46 = 82.6%
  - 本番 supports 45 行: supports 38・contradicts 3・neither 2・割れ 2
  - 本番 contradicts 3 行: Opus は 3 行とも supports (件数が少なく参考)
  - ずれの型 (理由文の通読): (1) 判定文が「未確認・虚偽の可能性」を主張していて、同じ事案を事実として報じる記事は Opus が「反証」と読む (台帳側は supports)、(2) 同じ原因の別の被害報道を「直接の文脈 = neither」と読む、(3) 反証の記事を本番が contradicts とし Opus は同一事案の続報として supports と読む。向きの定義 (判定文の何に対して支持か) が曖昧で、Opus の基準と台帳の基準が一致しない行が約 2 割
- 解釈: 評価に使われる行 (13%) の関連は 96% 正しく、前回の全体 51.7% の誤りは評価に引用されなかった neutral の行に集中している。向きは約 8 割で、目標は未設定

### 2. neutral の行の消費者と害の判定 (コード読み、Opus なし)

母集団の件数 (本番、weak 除く、DB は SELECT のみ): neutral 8,815 = 評価済み (assessed_at あり、ACH が読んで neutral と付けた) 5,255 + 未評価 (assessed_at なし = 読まれたが引用されず) 3,560、supports 3,345、contradicts 426。weak 印の行は別に 4,698 (評価・表示から外れる)。
常設の問い 10 本の直近 30 日の根拠は 計 526 行中 neutral 約 470 (約 9 割)。

行く先の別に整理 (`_NOT_WEAK` = `weak_at IS NULL`、評価済み = `assessed_at IS NOT NULL`):

| # | 消費者 | 場所 | 対象 | 読者の見る出力が変わるか |
|---|---|---|---|---|
| 1 | 状況の一覧の根拠件数 `evidence_count` / `assessed_count` | src/ui/api/situations.py:48,68-69 → situation_store.py `evidence_state_counts` (:742〜) | 非 weak 全行 (neutral・未評価込み) | **変わる**: 画面の件数。間違った neutral が件数を水増し |
| 2 | 状況の詳細の根拠一覧 | src/ui/api/situations.py:123-130 (LIMIT 100) | 非 weak 全行。評価済みを先頭、未評価の割当を続けて表示 | **変わる**: 関係ない記事が「根拠」として並ぶ (未評価は「未評価の割当」と区別表示) |
| 3 | 常設の問いのカード `evidence_related_30d` / `evidence_direct_30d` | src/ui/services/standing_posture.py:167-176,215-216 | 全行 (weak も未評価も含む。weak_at の条件なし) | **変わる**: 件数・日本被害の件数 |
| 4 | 同 `evidence_proximity_30d` (直接/間接/不明) | src/assessment/standing_proximity.py:36 (count_proximity)、standing_posture.py:177 | 全行 (weak 条件なし) | **変わる** |
| 5 | 常設の問いの確度の上限 (H-P1 を leading にする場合、日本の直接の根拠が無ければ moderate 上限) | src/assessment/standing.py:516 (`has_jp_direct_evidence`) | 全行 (weak・評価済み・polarity の条件なし。日本被害の記事が 1 本でもあれば真) | **変わる (確度)**: 別事案の日本被害の記事が neutral で結ばれているだけで上限が外れる。最も影響が大きい |
| 6 | 出典基盤 → 確度 `final_confidence` | src/assessment/stateful.py:1809-1810 (`evidence_ids_by_situation` の全行 + 新着 → `compute_source_basis` src/cti/source_basis.py:614) | 非 weak 全行の記事の出典数・階層・KEV・CVE | **変わる (確度・理由文)**: 無関係な記事が出典数を増やし確度を押し上げうる |
| 7 | 改訂の入力の判定時の japan_related・pir_ids の再導出 | src/assessment/stateful.py:1164-1170 | 非 weak 全行の entity | **変わる**: 日本関連の印・salience |
| 8 | ACH 改訂の LLM プロンプトへの記事の供給 | 新着 (stateful.py:1340 の `unread_evidence` = read_at が NULL の非 weak 行、1 状況 20 件まで) と、standing の再評価 (:1364 `evidence_article_ids` 8 件) | 未読の割当 (新しい割当は read_at NULL で入る) | **変わる**: 間違った割当は LLM が読み、neutral・未引用なら無害に落ちるが、誤って引用されれば claim・確度に影響。読まれた時点で read_at が付く |
| 9 | 改訂のプロンプトの「前回の主要証拠抜粋」 | stateful.py:1616 → situation_store.py `evidence_excerpts` (:803〜、評価済み・excerpt あり・supports/contradicts 優先で neutral は残り枠) | 評価済みの neutral も入る | 変わる (LLM への文脈。5 件上限、supports/contradicts が先) |
| 10 | 射影の根拠 `evidence_items` → 状況総括・STIX | stateful.py:1154 → situation_store.py:721、src/cti/stix/situation.py:161 | 評価済み・非 weak の新しい順 (neutral 込み) | 変わる (総括の証拠欄・STIX)。ただし評価済み = ACH が読んで採用した行 |
| 11 | 発生の確度 (occurrence_floor) | src/assessment/occurrence_floor.py:53 → `evidence_bases` | 評価済み・非 weak で basis が公表・確認の行のみ (name_relevance で関連を確認してから) | 通常は変わらない (名前の一致の関門あり) |
| 12 | 状況総括のパターン属性 | src/storage/repo_judgment_attrs.py:41-46 | 評価済み・非 weak・期間内 (polarity は問わない) | 変わる (パターンの束ね・共通の手口の件数)。評価済みの neutral 込み |
| 13 | 二重開設の救済 | src/assessment/dup_rescue.py:117-121 | 評価済み・非 weak・supports だけ | 変わらない (neutral を除外済み) |
| 14 | 深夜 deep-review の窓 | src/assessment/deep_review.py:36 → `evidence_ids_added_since` | 非 weak 全行 | 変わる (当日の再評価の対象の選定) |
| 15 | 未読の根拠の見張り | src/ui/services/ledger_unread_watch.py:24 | read_at NULL・非 weak | ハートビートの数字のみ |
| 16 | purge の保護 | src/storage/repo_dedup.py:696 | situation_evidence に在る記事は消さない (weak も含む全行) | 読者の出力は変わらない (保持が増えるだけ) |
| 17 | fill-rate の母集団 | src/ui/services/fill_rate_audit.py:130 | assigned_by が standing 系の行 | 監査のみ |

読者が見る出力に効く経路は 1〜7・9・10・12・14。**特に害が大きいのは 5 (常設の問いの確度の上限が全行で決まる)・6 (確度が全行の出典で決まる)・3/4 (標準の非 weak・未評価の条件が無いカード件数)**。
neutral の行は ACH の評価 (引用) の外にあるので、「読まれて neutral のまま = 背景」の行が多く、評価の結論 (見立て) そのものは supports/contradicts で決まる (13% の行は 96% 正しい)。ただし確度 (5・6) と件数 (1〜4) は neutral を数えるため、間違った neutral が読者の見る数字・確度に直接乗る。

### 3. 最小の対処案 (実装はしない)

1. **標準の定義を 1 つ足す**: 「評価に数える行 = 非 weak かつ (assessed_at IS NOT NULL かつ polarity が supports / contradicts)」を `situation_store` に 1 か所の SQL 断片 (`_COUNTED_EVIDENCE`) として持ち、確度と件数の 5・6・3・4・1 がそれを使う (neutral・未評価は「割当」として別の件数に分ける)。
2. 最小の一手は **5 と 3・4 に `weak_at IS NULL` と `polarity IN ('supports','contradicts')` を足す** (standing.py:516、standing_posture.py:167-176、standing_proximity.py:36 の 3 か所の WHERE)。3/4 は weak が混ざっている (weak 除外の欠落) ので、これだけでも件数が減り weak の誤りが外れる。
3. 6 (出典基盤) は `prior_aids` を `evidence_ids_by_situation` の全行から supports/contradicts の評価済みへ絞る案を、**確度の分布がどう変わるか shadow で比べてから** (確度の変更は読者への影響が大きいため旗つきで)。
4. その前に 3 を測ると効果が分かる: 常設の問いの確度を neutral 抜きで再計算し、差が出る問いの数を数える。

結果を見て線・定義は動かしていない。
- 成果物 (gitignore): `data/eval/ledger_assign_1128/{items_polar.jsonl,pop_polar.py,label_polar.py,labels_polar.json}`
