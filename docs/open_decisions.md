# 未決の判断一覧 (Open Decisions)

> 運用・設計の文書に散らばっていた利用者の判断待ちを 1 か所に集約した一覧 (RP-22)。
> 決まったらこの表から行を消し、元の文書に結果を記録する。
> `docs/design/coherence_1227/04_decisions.md` および flags `FL-01` / `FL-08` で決定済みの事項は載せない。

| 日付 | 問い | 推奨 | 元の文書 |
|---|---|---|---|
| 2026-11-18 | 台帳の意味的根拠付け (semantic grounding) を実装するか | Phase 3 後 2 週 O4 盲検で最終判定 (`P4-08`) | [ledger_semantic_grounding_design.md](ledger_semantic_grounding_design.md) |
| 2026-11-28 | 事象同一性 v3 の読み取り変更 (event_identity_reading_v3) を採用するか | Phase 4 (`P4-04`) 単一エンジン統合時に要否を再判定 | [event_identity_reading_v3_proposal.md](event_identity_reading_v3_proposal.md) |
| 2026-11-28 | 重複排除ルール I-4 を確定ラインで再確認・適用するか | Phase 4 (`P4-04`) 統合時に replay 偽陽性 0 を確かめて判定 | [replay_prereg/dedup_rule_i2_i4.md](replay_prereg/dedup_rule_i2_i4.md) |
| 2026-12-13 | `vuln_notability` P1 の観察判定 | Phase 1 (`P1-10`) `s27_structural_gates` 4 旗評価と同時に確定 | [replay_prereg/vuln_notability_1213.md](replay_prereg/vuln_notability_1213.md) |
| 2026-12-12 | `per_org_record` v5 を教師および本番記録形式として採用するか | Phase 1 (`P1-12a/b`) `article_victims` 60 記事監査で採否確定 | [replay_prereg/per_org_record_v5_pilot.md](replay_prereg/per_org_record_v5_pilot.md) |
| 2026-12-28 | ローカル KB (`kb_entities` 等) の Stage 2 展開 | Stage 1 完了 (`2be39a22`)。`P2-GATE` 案 1 確定（現行 SFT 維持・Phase 3–4 骨格収束優先） | [design/local_kb_world_knowledge/README.md](design/local_kb_world_knowledge/README.md) |
| 2026-12-30 | 全 35 LLM ステップのワークフロー・プロンプト適正化 & North Star 統合 | `docs/design/north_star_master/00..05.md` へ一本化。Phase 0–1 完了・`P2-GATE` 案 1 ($0 現行 SFT 維持) 利用者承認済 (2026-12-31) → `P2-03`/`P3-01..02`/Phase 4 実行中 | [design/north_star_master/00_overview.md](design/north_star_master/00_overview.md) |

> **2026-12-31 クローズ済 (Phase 0-13b, 14 件)**: 精度目標確定 (`north_star_kpi_rules.md` へ一本化)、全体構造再設計・機能整理の残件・s27 教師計画・PIR 階層/ブリーフ/概念 LLM 判定・`geo_leadlag` 月次比較・埋め込み候補しきい値・`O3-ALERT-REPLAY`・`cnru_translate`・`thin_body_s`・`triage_value_probe`・§11 既存台帳掃除は、`north_star_master` (Phase 0–4) へ統合または superseded としてクローズ。
> **2027-01-01 クローズ済 (Phase 2a / 第 1 波・第 2 波)**: `PIR_FOCUS_CLAIM_GATE`・`TRANSLATE_RETAIN_LINES_V2` (`tag_line` 常時化・`code_line_v2` 撤去)・`SUBJECT_HARM_GATE`・`EVENTNEWS_ISOLATED_MEMBER`・`EVENTNEWS_CAVEAT_ASOF`・`SUMMARY_EVENT_DATE_CHECK`・`LEDGER_REFRESH_GATE` (弱規則構造分離で代替) を 10 項目手順で完全撤去。残余観測フラグの次期判定: `ALERT_DEMOTION_V2` (`2027-01-08`、標本不足時延長) / `HEALTH_FINDINGS` (`2027-01-11` 合成障害注入後) / `DENIED_DETERMINISTIC_FILL` (`2027-01-17`) / `LEDGER_IDENTIFIER_CHECK` (第 2 波デプロイ後 7 日 + `n>=30`)。
