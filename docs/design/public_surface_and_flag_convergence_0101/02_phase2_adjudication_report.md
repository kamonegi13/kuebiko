# Phase 2a / 2b 待機フラグ前倒し判定 ブラインド Opus 裁定レポート（2027-01-01）

- **根拠計画**: [00_plan.md](00_plan.md) v3 §2（Opus 監査・データ適合性再検証済）
- **実施条件**: ホスト Claude bridge（`http://127.0.0.1:8010`, `ClaudeCodeClient(model="opus")`, `CLAUDECODE_USAGE_TAG=phase2_flag_convergence_0101`, `CLAUDECODE_EFFORT=medium`）、全 36 呼出・拒否 0 件（実績費用約 \$6.06 相当）。
- **プロトコル**: すべての shadow 確率・ルール名・システム判定（`max_p` / `p_no` / `denied` / `would_channel` / `rule` / `iso`）を伏せた **完全ブラインド形式** で裁定し、全不一致＋通過標本を抽出・記録した。生データは `data/eval/phase2_flag_convergence_0101/` に保存。

---

## 1. 総括判定一覧

| ID | 旗名 | 対象標本（世代適合済） | ブラインド Opus 実測 | 合格線 | 判定・推奨アクション |
|---|---|---|---|---|---|
| **A2** | `PIR_FOCUS_CLAIM_GATE`（＋`FORM`/`JUDGE`） | 不採用確定済 | **PR-3a (`a6e8bbe0`) で 10 項目完全削除済**（-1,191 行） | 削除 | **完了済** |
| **A1** | `HEALTH_FINDINGS` | 12/28〜1/1 正常稼働（4 日） | 異常なし（二値トグル最終化ラチェットに従い `judging` 維持） | 疑似障害確認後削除 | **疑似障害注入で `#ops` 通知確認後、旧 heartbeat と同時削除** |
| **A3** | `TRANSLATE_RETAIN_LINES_V2` | `12/25` 以降の全独立記事 **84 件**（`tag` 70 / `code` 14） | `retain` **82/84 (97.6%, 95%CI 91.7–99.3%)**、誤り **2 件**（`tag` 70/70 = 100%, `code` 12/14 = 85.7%） | 誤り **4 件以下** | **合格 → `1` 昇格推奨**（1 配備 1 系統） |
| **A7** | `EVENTNEWS_ISOLATED_MEMBER` | 12/28〜1/1 全 **24** 独立組（31 記録） | `isolated_unrelated` **1/24 (4.2%)**、`same_event` **22/24 (91.7%)**、`unclear` 1 | V23 高精度 | **明確に不合格 → 10 項目削除推奨** |
| **A9-1** | `EVENTNEWS_CAVEAT_ASOF` (`event_caveat_asof`) | 12/28〜1/1 全 **37** 件 | `right` **31/37 (83.8% ≥ 80%)** だが **`worse_after_fix=yes` 6 件** | right ≥ 80% **かつ** worse = **0** | **不合格（`worse=0` 違反）→ 10 項目削除または対象語見直し** |
| **A9-2** | `LEDGER_IDENTIFIER_CHECK` (`ledger_identifier`) | 12/28〜1/1 全 **35** 件 | `right` **5/35 (14.3%)**、`wrong` **28/35 (80.0%)**、`worse=yes` 26 件 | right ≥ 90% かつ worse = 0 | **明確に不合格 → 10 項目削除推奨**（参照証拠範囲不足による大量誤検知） |
| **A9-3** | `SUMMARY_EVENT_DATE_CHECK` (`summary_event_weekday`) | 12/28〜1/1 全 **24** 件 | `right` **17/24 (70.8% < 90%)**、`worse_after_fix=yes` **9/24 (37.5%)** | right ≥ 90% かつ worse = 0 | **明確に不合格 → 10 項目削除推奨**（発生日ではなく公表日の曜日へずらし破壊） |
| **A5** | `LEDGER_REFRESH_GATE` | 12/28〜1/1 無作為層別 **100/242** 組 | `drop` 66/100 (66.0%)、**誤除外 `keep` 17/100 (17.0%)**、`unclear` 17 | **誤除外 0 件** | **明確に不合格 → 10 項目削除推奨** |
| **A6** | `SUBJECT_HARM_GATE` | 12/25〜12/31 全 **37** 件 | `denied=true` の降格 **2/2 件とも誤除外**（財務局 LAN 不審アクセス・JETRO 29,122 人/6,358 社漏洩） | **誤除外 0 件** | **明確に不合格 → 10 項目削除推奨** |
| **B2** | `DENIED_DETERMINISTIC_FILL` | 取得時入力限定 (`victim_orgs=[]`) 全 **19** 件（`12/28`〜 5 件） | **19/19 (100.0%, 95%CI 83.2–100.0%)**、誤り **0 件**（全件 `jp_legal_form`・全件 DB 既存 ISO 空） | 30 件（強化線 74 件）以上で誤り 0 件 | **精度 100% だが標本不足 (`n=19 < 30`)** → `shadow` 継続（または 19/19 0 誤りで早期 `1` 昇格を利用者判断） |
| **B1** | `ALERT_DEMOTION_V2` | ライブ `alert_demotion_v2_shadow` **0 件** | — | 7 日実稼働後（1/8 以降） | **計画どおり 1/8 以降へ据置** |

---

## 2. 各項目の詳細所見（不一致・通過標本）

### A3 `TRANSLATE_RETAIN_LINES_V2`（合格：`82/84 = 97.6%`）
- **単一記事バイアス排除**: `created_at >= '2026-12-25'` の全記事に対し `classify_lines()` を実行し、1 記事 1 行上限で **84 独立記事**（`tag_line_v2`: 70、`code_line_v2`: 14）を全数評価。
- **通過標本（抜粋）**:
  - `a3_001` (`tag`): `middle east, strait of hormuz, islamic revolutionary guard corps (irgc), iran`（記事末尾タグ列）
  - `a3_002` (`code`): `grep -Rn "request_terminate_timeout" /etc/php*/ /etc/php-fpm* 2>/dev/null`（コマンド行）
- **誤り全 2 件（いずれも `code_line_v2`・軽微）**:
  1. `a3_035`: `- A ticket summary containing ===OUTER_PRIVESC_DONE===.`（IOC を含む箇条書き英文）
  2. `a3_045`: `- $5 million in cbBTC, Coinbase’s own bitcoin-backed token`（`$` + camelCase `cbBTC` に反応）
- **判定**: 誤り 2 件 ≤ 4 件の合格線をクリア（`tag_line_v2` は 70/70 = 100%）。**`TRANSLATE_RETAIN_LINES_V2=1` 昇格を推奨**。

### A7 `EVENTNEWS_ISOLATED_MEMBER`（不合格：`1/24 = 4.2%`）
- 24 独立組中 **22/24 (91.7%)** が同一事象（誤検出）。代表例:
  - 同一サプライチェーン侵害の波及被害（PCS 不正アクセスに伴う損保ジャパン・REXEV）
  - 同一脆弱性 `CVE-2026-136270` の PoC 公開記事
  - 同一法案に対するアナリスト解説・署名拒否・条項解説
  - 同一集団（Dark Storm Team）による仏空港・仏銀行への一連の DDoS 作戦
- **結論**: `max_p < 0.5` は「別角度の報道・波及被害・PoC」を孤立記事と誤認するため、本番適用すると事象統合の網羅性を大きく毀損する。**不採用（10 項目削除）を推奨**。

### A9 M13 content gates 3 種（3 種とも不合格）
1. **`event_caveat_asof` (`EVENTNEWS_CAVEAT_ASOF`)**:
   - `right` **31/37 (83.8%)** だが、`worse_after_fix=yes` が **6 件**（合格線 `worse=0` 違反）。
   - 6 件はいずれも時点に依存しない技術注意・分析上の限界・主張全般の未検証注記（例: `a9_event_caveat_asof_030`「記事は、DDoS 攻撃の主張、サービス障害、運用への影響のいずれも独自には確認されていないとしている」へ古い時点を前置すると、後に確認済みになったかのような誤読を誘発）。
2. **`ledger_identifier` (`LEDGER_IDENTIFIER_CHECK`)**:
   - `right` **5/35 (14.3%)**、`wrong` **28/35 (80.0%)**、`worse=yes` **26 件**。
   - 状況に紐づく複数証拠記事に実在する CVE / CVSS / アクター名 / 修正版番号を未裏付けと大量誤検知（チェック時の比較対象証拠が不足している構造欠陥）。
3. **`summary_event_weekday` (`SUMMARY_EVENT_DATE_CHECK`)**:
   - `right` **17/24 (70.8% < 90%)**、`worse_after_fix=yes` **9/24 (37.5%)**。
   - 侵害発生日（例: 12/24 木）が正しく保存されているのに、本文中の公表日・SEC 提出日（火）の曜日へ自動補正して日付を破壊するケースが多発。また年誤り（2025 vs 2026）は曜日補正では直らない。

### A5 `LEDGER_REFRESH_GATE`（不合格：誤除外 `17/100 = 17.0%`）
- 100 組のブラインド裁定で `drop` 66 / `keep` **17** / `unclear` 17。
- 誤除外（`keep`）の代表例:
  - `a5_001` / `a5_019`: Citrix Endpoint Management クラウド侵害（CVE-2026-90436）の同一事案報道
  - `a5_004`: アクル不正アクセスに伴うビタブリッドジャパンの波及被害
  - `a5_006` / `a5_009`: CISA KEV への CVE-2026-149358 追加一次情報
  - `a5_018`: Vodafone 英国顧客 2.5 万人未満影響の同一事案
  - `a5_079`: ノジマ不正アクセス流出の顧客通知メール続報
- **結論**: `assign_gate` が毎時規則割当の正統な一次情報・波及被害・続報を 17% 誤除外するため **不採用（10 項目削除）を推奨**。

### A6 `SUBJECT_HARM_GATE`（不合格：`denied=true` 降格 2/2 とも重大な誤除外）
- 全 37 件のうち `denied=true` かつ降格（`alert → japan_watch`）された **2 件すべてが重大な国内実被害の誤降格**:
  1. `grok-x-2137572079012921490` (`p_no=0.9797`): **「財務局、財務局 LAN への不審なアクセスを検知し調査を開始」**
  2. `rss:https://rocket-boys.co.jp/?p=54658` (`p_no=0.9924`): **「ジェトロの調査委託先にサイバー攻撃、2 万 9,122 人分の個人情報と海外進出日系企業 6,358 社分の回答が漏洩」**
- さらに未較正時（`calibrated=false`）には、ベネッセ・イオンネットスーパー・日本 KFC・JFA・兵庫県立人と自然の博物館・Credit Saison・網走バス等の国内実被害 10 件も `would_channel=japan_watch` へ降格されていた。
- **結論**: 国内重大インシデントの `#alert` 見逃しに直結するため **不採用（10 項目削除）を推奨**。

### B2 `DENIED_DETERMINISTIC_FILL`（精度 `19/19 = 100%`・標本不足）
- 事後バックフィル済みの `article_entities.victim_org` を完全に遮断し、取得時入力（`title` + `body`, `victim_orgs=[]`）のみで全 170 遮断記事を再生したところ、`DENIED_SAFE_RULES` (`jp_legal_form`) に一致したのは **19 件**（全 19 件とも DB 上 `victim_country_iso` が空、うち `12/28` 以降は 5 件）。
- ブラインド Opus 裁定では **19/19 (100.0%, 95%CI 83.2–100.0%)** が `JP` と完全一致（誤り 0 件。例: Aoba-BBT、射水ケーブルネットワーク、東洋水産、ベルク等）。
- **結論**: 精度は完璧だが統計標本基準（旗定義 30 件 / 強化線 74 件）に未達のため、原則は `shadow` 継続（1/17 期日待ち）。ただし全件が決定論的な日本語法人格・国内漏洩見出しであり誤り 0/19 のため、利用者判断で早期 `1` 昇格も選択可能。
