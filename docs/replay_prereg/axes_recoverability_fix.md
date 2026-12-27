# 事前登録: AXES_RECOVERABILITY_FIX (深刻度の軸の recoverability の矛盾を直す) — 2026-11-28

判定の前に固定する (Opus はまだ走らせない)。旗は `AXES_RECOVERABILITY_FIX=0|shadow|1`、本番は shadow。

## 1. 仮説
`cti/severity_axes.normalize_recoverability` が矛盾した組を直した後の値は、記事の本文に照らして
「元の値より正しい (または少なくとも偽でない)」。向きは 2 つ。
- A (damage_to_unknown): impact が被害ありなのに recoverability=not_applicable → unknown にする
- B (no_damage_to_not_applicable): impact が none/attempted なのに recoverability が not_applicable 以外 → not_applicable にする

## 2. 母集団 (shadow ログの id 欠落は DB で補う)
shadow ログは 11-28 のデプロイまで `article_id` が null (既存 137 件 + 本日分) で、記事に戻せない。
**ただし shadow は出力を変えないので、矛盾した組は `article_severity_axes` にそのまま保存されている。**
母集団は DB から id つきで取る (ログの件数とほぼ一致することを確かめる)。
```
model='kuebiko-sft:s26r' (11-17 以降の本番の軸の割当) の行で
  A: impact NOT IN ('none','attempted') AND recoverability='not_applicable'   -- 11-28 時点 152 行
  B: impact IN ('none','attempted')     AND recoverability<>'not_applicable'  -- 11-28 時点 4 行
```
s24ci65 の行 (A 529・B 44、10-27〜11-17) は別のモデルなので判定に使わない (別表で参考に数えるだけ)。
除外は数えて書く (本文が空・取得失敗の記事の数)。

## 3. 標本
- A: 152 行から 40 件。`ORDER BY md5(article_id || 'axes-recov-1128') LIMIT 40` (乱数種を固定)。impact の種類で層化しない
  (母集団の比のまま。種類ごとの n が小さいので区間は併記)。母集団が 152 を超えて増えても標本は 11-28 時点の行から取る。
- B: 4 行の全件 (n が小さいので割合の線は置かず、全件を個別に報告する)。
- 日付を空けない: 標本の抽出は prereg のコミットの後。

## 4. 問い (Opus 5.5・中、盲検、2 回独立、割れたら unclear)
記事 (題 + 本文。本文が空なら要約) だけを渡す。**元の軸の値・規則名・向きは渡さない。**
1. 被害は発生したか: none / attempted / 発生 (damage)
2. 被害が発生した場合、復旧の見通しは本文から決められるか: 決められる (regular / extended / not_recoverable のどれか) / 記載なし (unknown)
   (水準の定義は `cti/severity_axes` の recoverability の説明をそのまま使う)

## 5. 採点
A の 1 行は次のどれか。
- **right**: 被害は発生 かつ 復旧は「記載なし」 → 修正後の unknown が本文と一致
- **lossy**: 被害は発生 かつ 復旧が本文から決められる (水準が特定できる) → unknown は「記載なし」と書くので情報を失う (偽ではないが誤り)
- **mis-targeted**: 被害が none/attempted → 直す対象は recoverability でなく impact (修正後の unknown は誤り。正しい出力は not_applicable)
B の 1 行は **right** = 被害が none/attempted (not_applicable が本文と一致)、**mis-targeted** = 被害が発生 (元の recoverability が正しく impact が誤り。修正は正しい情報を壊す)。

## 6. 合否の線 (結果を見る前に固定)
- A: right ≥ 60% かつ mis-targeted ≤ 15% (40 件、Wilson 区間を併記)。lossy は right に数えない
- B: 4 件のうち mis-targeted 0 件
- 両方満たせば `AXES_RECOVERABILITY_FIX=1` を推奨。A だけ満たすなら B の分岐を旗に分ける (コード) まで shadow。
  A が満たなければ、直し方は「unknown」でなく「impact を疑って recoverability を触らない」(= 矛盾を記録だけ) に倒す案を検討
- 区間の下側が線を割るときは判定不能とし、標本を 40 → 80 に増やす (増やすのは 1 回だけ)

## 7. 前提の確認 (判定の前に別に確かめる)
`recoverability` は `severity_axes.py` と保存の層にしか出ず、**本番の消費者 (重要度・配信・画面・集計) は見当たらない**
(`scripts/m3b_routing_replay.py` だけ)。つまり旗の効果は教師データ・将来の ML の入力の整合に限られる。
CLAUDE.md §7 の「write-only 列を作らない」に当たるので、判定が「消費者を作るか列を外す」の議論を先に促す。
消費者が無いままなら、判定の値は小さく、`=1` にするより旗ごと撤去 (矛盾は教師を作る側で除く) でもよい。

## 8. いつ判定できるか
母集団は DB に既にあるので **標本の抽出と Opus の判定はいつでも可** (shadow ログの新しい id つきイベントは待たなくてよい)。
新しいイベント (11-28 08:37 JST のデプロイ以降は `article_id` つき、A ≈ 14 件/日・B ≈ 0.4 件/日) は、標本を 80 に増やす場合の追加の材料。
B は s26r では 11 日で 4 件と稀で、B の線は割合でなく全件の個別報告にとどめる。

---

> 結果 (2026-12-28 棚卸し): (never judged, flag removed) — AXES_RECOVERABILITY_FIX removed 12-25 (was off)
