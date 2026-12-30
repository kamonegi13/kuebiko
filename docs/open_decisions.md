# 未決の判断一覧 (Open Decisions)

> 運用・設計の文書に散らばっていた利用者の判断待ちを 1 か所に集約した一覧 (RP-22)。
> 決まったらこの表から行を消し、元の文書に結果を記録する。
> `docs/design/coherence_1227/04_decisions.md` および flags `FL-01` / `FL-08` で決定済みの事項は載せない。

| 日付 | 問い | 推奨 | 元の文書 |
|---|---|---|---|
| 2026-11-18 | 台帳の意味的根拠付け (semantic grounding) を実装するか | 現在の構造関門・再評価の効果を見た上で要否を判断 | [ledger_semantic_grounding_design.md](ledger_semantic_grounding_design.md) |
| 2026-11-17 | §11 の既存台帳データの掃除スクリプトを本番 DB に適用するか | バックアップ取得後に dry-run 結果を見て承認 | [ledger_upstream_fixes_2026_11_17.md](ledger_upstream_fixes_2026_11_17.md) |
| 2026-11-28 | 事象同一性 v3 の読み取り変更 (event_identity_reading_v3) を採用するか | `coherence_1227` の V 系評価完了後に要否を再判定 | [event_identity_reading_v3_proposal.md](event_identity_reading_v3_proposal.md) |
| 2026-11-15 | §7 の精度目標・未決定の閾値を本確定するか | 現行の週次監査実測値で線を確定する | [accuracy_targets.md](accuracy_targets.md) |
| 2026-12-12 | 全体構造再設計のうち未実装部分 (per-org v5 本番化・根拠付き生成の残り) を進めるか | per-org 記録の消費側設計が固まってから段階適用 | [design/structure_redesign_1212.md](design/structure_redesign_1212.md) |
| 2026-12-18 | 機能整理の残り (文書分割など) を追加実施するか | `coherence_1227` の RP-14 / RP-11 完了後に残差だけ判断 | [design/feature_consolidation_1218.md](design/feature_consolidation_1218.md) |
| 2026-11-10 | §5 のインテリジェンス要件階層化 (PIR/SIR/EEI) の残り項目の扱い | 現行 SIR 運用に支障がなければ追加階層は保留 | [intelligence_requirements_layering.md](intelligence_requirements_layering.md) |
| 2026-11-12 | §7 の PIR ブリーフ構成の未確定項目を反映するか | 現行 `morning-brief` の視認性評価を見て判断 | [pir_brief_design.md](pir_brief_design.md) |
| 2026-12-10 | s27 教師計画のうち次期サイクルへ回す残件の優先順位 | 現行 S 枠 (`RESIDENT_SLOTS["S"]`) の課題計測後に決定 | [s27_teacher_plan.md](s27_teacher_plan.md) |
| 2026-11-15 | PIR 概念 LLM 判定の案 D の採否 | 現行の `pir_evaluator` と shadow 比較して判断 | [pir_concept_llm_judge_design.md](pir_concept_llm_judge_design.md) |
| 2026-11-28 | 重複排除ルール I-4 を確定ラインで再確認・適用するか | 再確認の replay で偽陽性 0 を確かめてから判断 | [replay_prereg/dedup_rule_i2_i4.md](replay_prereg/dedup_rule_i2_i4.md) |
| 2026-12-13 | `vuln_notability` P1 の 14 日観察判定 | 実測ログを集計して維持または調整を決定 | [replay_prereg/vuln_notability_1213.md](replay_prereg/vuln_notability_1213.md) |
| 2026-12-12 | `per_org_record` v5 を教師および本番記録形式として採用するか | 消費側 API/UI の設計と合わせて採否を決定 | [replay_prereg/per_org_record_v5_pilot.md](replay_prereg/per_org_record_v5_pilot.md) |
| 2026-11-06 | `geo_leadlag` 月次比較の本実行を行うか | dry-run 結果が十分なら定期実行せず閉じる | [replay_prereg/geo_leadlag_monthly.md](replay_prereg/geo_leadlag_monthly.md) |
| 2026-12-08 | `PIR_FOCUS_CLAIM_GATE` (shadow、期限 2027-01-15) の本判定 | 2027-01-15 までに判定して ON 化または削除 | [replay_prereg/pir_focus_claim.md](replay_prereg/pir_focus_claim.md) |
| 2026-11-28 | 事象ニュース埋め込み候補の次段量しきい値事前登録を実施するか | 現行 grouping 精度が不足した場合のみ実施 | [replay_prereg/eventnews_field_embed_candidates.md](replay_prereg/eventnews_field_embed_candidates.md) |
| 2026-12-14 | `O3-ALERT-REPLAY` (期限 2026-12-28) を実行して速報閾値を確定するか | 期限までに replay するか不要として取り下げ | [replay_prereg/o3_alerts.md](replay_prereg/o3_alerts.md) |
| 2026-12-11 | 中露語記事の翻訳検証 (`cnru_translate`) を実行するか取り下げるか | `TRANSLATE_FIDELITY_GATE=ident` 稼働中のため必要性を再判断し不要なら終了 | [replay_prereg/cnru_translate.md](replay_prereg/cnru_translate.md) |
| 2026-12-05 | 短本文記事 S 枠評価 (`thin_body_s`) を現行 S 枠で再実行するか終了とするか | 切替済のため不要なら終了 (superseded) として閉じる | [replay_prereg/thin_body_s.md](replay_prereg/thin_body_s.md) |
| 2026-11-20 | §3 の triage 価値検証の選択肢の採否 | 現行平らな rubric での週次監査結果を見て選択 | [replay_prereg/triage_value_probe.md](replay_prereg/triage_value_probe.md) |
| 2026-12-28 | 世界知識の扱い: ローカル KB (`kb_entities`・国税庁法人番号・GeoNames・NVD CPE 等) による決定論的エンティティ解決と LLM 入力への最小事実カード注入・下流ゲート連携を実施するか | **Stage 1 全 5 旗有効化完了 (2026-12-30, `2be39a22`)**: `KB_NTA_FALLBACK`/`KB_GEO_ORG_HQ`/`KB_STIX_CANONICAL_ORG`/`KB_ORG_ALIAS_MERGE`/`KB_JAPAN_EVIDENCE` すべて `final=1`（`KB_VICTIM_DOMAIN_FILTER=shadow`）。Stage 2 は次期 SFT (`workflow_prompt_optimization` Wave 3 統合) で実施 | [design/local_kb_world_knowledge/README.md](design/local_kb_world_knowledge/README.md) |
| 2026-12-30 | 全 35 LLM ステップのワークフロー・プロンプト適正化（2 層分離: 横断共通層 L0/L1/L2・予算/出力切断可視化・`IndexedSource.shown_text` 接地・`STATIC_FIRST`＋タスク固有最適化）を実施するか | **実装・配備進行中 (2026-12-30、Claude Opus Go)**: `WF-P01`/`P03` 実測済（`WF-3-08a2` 要）、`WF-0a`・`WF-1`・`WF-0b` 実装完了。利用者承認により 12/31 待ちを前倒しし `WF-0a/1` 配備 → `WF-0b` 評価 → `WF-2`/`WF-G` → `WF-3` へ進行中 | [design/workflow_prompt_optimization/README.md](design/workflow_prompt_optimization/README.md) |
