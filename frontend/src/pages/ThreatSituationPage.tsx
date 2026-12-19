// 「脅威状況」統合画面 (段 2: 国別に構造化した現況 API を利用 / 段 3: 旧 4 タブを 1 項目に統合)。
//
// 構成:
//   ① 総括 (週次の全般の判断 + 前回からの変化)
//   ② 姿勢ボード (中国・北朝鮮・ロシア・イラン・横断 × 事前配置 / 平時の水準超え)
//   ③ 今週見る兆候 (全問横断の上位 5 件: 発火 + 次に見る)
//   ④ 国を選ぶ → その国のパネル (問いの答え / Spotlight 要旨 / 国家情勢 / 現況の判定・関連事案)
//   ⑤ 全体の動き (現況の連鎖・波及) と点検への導線
//
// 旧画面 (PIR / SIR / 現況 / 国家情勢) は詳細ページとして残置 (各 URL は維持し戻り導線付き)。
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import { questionsApi, type PostureCard } from "../api/jpci";
import { SPOTLIGHT_DEFAULT_PERIOD, spotlightApi } from "../api/spotlight";
import { pageContainer } from "../components/Page";
import { SectionHeading } from "../components/SectionHeading";
import { SynthesisProse } from "../components/SynthesisProse";
import { POSTURE_CONF_TONE } from "../components/jpci/Badges";
import { vocabLabel } from "../hooks/useVocab";
import type { SpotlightSummary } from "../api/spotlight";
import type { SynthesisByNationBucket } from "../api/types";
import {
  FOCUS_NATIONS,
  buildPostureMatrix,
  pickTopIndicators,
  questionsForNation,
  resolveCountrySpotlight,
  type FocusNation,
} from "./threatSituation/model";

const NATION_WINDOW_DAYS = "30";

function MatrixCell({
  cards,
  movedIds,
}: {
  cards: readonly PostureCard[];
  movedIds: ReadonlySet<string>;
}) {
  if (cards.length === 0) {
    return <span className="text-[12px] text-fg-subtle">—</span>;
  }
  return (
    <div className="space-y-1.5">
      {cards.map((q) => {
        const moved = movedIds.has(q.situation_id);
        return (
          <div key={q.situation_id} className="text-[12px] leading-snug space-y-0.5">
            <div className="flex flex-wrap items-center gap-1.5">
              <span
                className={`px-1.5 rounded border text-[11px] ${
                  POSTURE_CONF_TONE[q.confidence] ?? "border-border-default text-fg-subtle"
                }`}
              >
                {q.assessed ? vocabLabel("confidence", q.confidence) : "未評価"}
              </span>
              {moved && <span className="text-[11px] text-warning font-semibold">変化あり</span>}
            </div>
            <div className="text-fg line-clamp-2">{q.leading_label || q.question}</div>
          </div>
        );
      })}
    </div>
  );
}

function NationDetailPanel({
  code,
  questions,
  movedIds,
  spotlightItems,
  bucket,
}: {
  code: FocusNation["code"];
  questions: readonly PostureCard[];
  movedIds: ReadonlySet<string>;
  spotlightItems: readonly SpotlightSummary[];
  bucket: SynthesisByNationBucket | undefined;
}) {
  const nation = FOCUS_NATIONS.find((n) => n.code === code) ?? FOCUS_NATIONS[0];
  const nationQs = questionsForNation(questions, nation.code);
  const spotlight = resolveCountrySpotlight(nation.code, spotlightItems);
  const judgments = bucket?.judgments ?? [];
  const related = bucket?.events ?? [];

  const { data: sitData, isLoading: sitLoading } = useQuery({
    queryKey: ["situation", nation.iso, NATION_WINDOW_DAYS],
    queryFn: () => api.situation(nation.iso, NATION_WINDOW_DAYS),
  });

  return (
    <div className="bg-surface-1 border border-border-subtle rounded-lg p-4 space-y-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2 border-b border-border-subtle pb-2">
        <h3 className="m-0 text-[16px] font-bold text-fg">{nation.label}</h3>
        <div className="text-[12px] text-fg-subtle flex flex-wrap gap-3">
          <a href="/app/questions" className="text-accent hover:underline">問いの詳細 →</a>
          <a href="/app/intel/pmesii" className="text-accent hover:underline">国家情勢の詳細 →</a>
          {spotlight.item && (
            <a
              href={`/app/pir/${encodeURIComponent(spotlight.item.pir_id)}`}
              className="text-accent hover:underline"
            >
              Spotlight 詳細 →
            </a>
          )}
        </div>
      </div>

      {/* 問いの答え・推移 */}
      <div className="space-y-2">
        <h4 className="m-0 text-[13px] font-semibold text-fg-muted">問いの答えと推移</h4>
        {nationQs.length === 0 ? (
          <p className="m-0 text-[13px] text-fg-subtle">この国に紐づく常設の問いはありません。</p>
        ) : (
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
            {nationQs.map((q) => (
              <div key={q.situation_id} className="border-t border-border-subtle pt-2 space-y-1.5">
                <div className="text-[13px] font-semibold text-fg">{q.question}</div>
                <div className="text-[11px] text-fg-subtle flex flex-wrap gap-2">
                  <span>{q.assessed ? vocabLabel("confidence", q.confidence) : "未評価"}</span>
                  {movedIds.has(q.situation_id) && (
                    <span className="text-warning font-semibold">24 時間以内に変化</span>
                  )}
                  <span>評価根拠 {q.evidence_counted_30d} 件 (30 日)</span>
                </div>
                {q.assessed ? (
                  <SynthesisProse text={q.claim || q.leading_label} collapsedHeight={110} />
                ) : (
                  <p className="m-0 text-[12px] text-fg-subtle">帰属済みの証拠が無く未評価</p>
                )}
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Spotlight の要旨 */}
      <div className="border-t border-border-subtle pt-3 space-y-1.5">
        <h4 className="m-0 text-[13px] font-semibold text-fg-muted">Spotlight の要旨 (直近 7 日)</h4>
        {spotlight.note && (
          <p className="m-0 text-[12px] text-warning">{spotlight.note}</p>
        )}
        {spotlight.item ? (
          <div className="space-y-1">
            <div className="text-[12px] text-fg-subtle">
              {spotlight.item.pir_title} · 記事 {spotlight.item.article_count} 件
            </div>
            <p className="m-0 text-[13px] text-fg leading-relaxed">{spotlight.item.headline}</p>
          </div>
        ) : (
          <p className="m-0 text-[13px] text-fg-subtle">表示できる Spotlight はありません。</p>
        )}
      </div>

      {/* 国家情勢ボードの要約 */}
      <div className="border-t border-border-subtle pt-3 space-y-2">
        <h4 className="m-0 text-[13px] font-semibold text-fg-muted">
          国家情勢 (過去 {NATION_WINDOW_DAYS} 日)
        </h4>
        {sitLoading ? (
          <p className="m-0 text-[12px] text-fg-subtle">読み込み中…</p>
        ) : sitData ? (
          <div className="grid grid-cols-2 md:grid-cols-4 gap-2 text-[12px]">
            <div className="border border-border-subtle rounded p-2">
              <div className="text-fg-subtle">攻撃者 (帰属)</div>
              <div className="text-[16px] font-bold text-fg">{sitData.cyber?.total ?? 0}</div>
            </div>
            <div className="border border-border-subtle rounded p-2">
              <div className="text-fg-subtle">言及 (政策・態勢)</div>
              <div className="text-[16px] font-bold text-fg">
                {sitData.cyber_mention?.total ?? 0}
              </div>
            </div>
            <div className="border border-border-subtle rounded p-2">
              <div className="text-fg-subtle">標的 (被害)</div>
              <div className="text-[16px] font-bold text-fg">{sitData.cyber_target?.total ?? 0}</div>
            </div>
            <div className="border border-border-subtle rounded p-2">
              <div className="text-fg-subtle">地政学 (当事国)</div>
              <div className="text-[16px] font-bold text-fg">{sitData.geopolitical?.total ?? 0}</div>
            </div>
          </div>
        ) : (
          <p className="m-0 text-[12px] text-fg-subtle">国家情勢データがありません。</p>
        )}
      </div>

      {/* 現況の判定 (国別に構造化、段 2) */}
      <div className="border-t border-border-subtle pt-3 space-y-2">
        <h4 className="m-0 text-[13px] font-semibold text-fg-muted">現況の判定</h4>
        {judgments.length === 0 ? (
          <p className="m-0 text-[12px] text-fg-subtle">
            今週の現況で {nation.label} に紐づく判定はありません。
          </p>
        ) : (
          <ul className="m-0 p-0 list-none space-y-2">
            {judgments.map((j) => (
              <li key={j.id} className="text-[13px] leading-relaxed space-y-0.5">
                <div className="flex flex-wrap items-center gap-2 text-[11px] text-fg-subtle">
                  <span
                    className={`px-1.5 rounded border ${
                      POSTURE_CONF_TONE[j.confidence] ?? "border-border-default text-fg-subtle"
                    }`}
                  >
                    {vocabLabel("confidence", j.confidence)}
                  </span>
                  <span>根拠 {j.evidence_count} 件</span>
                  {j.ledger_now?.differs && (
                    <span className="text-warning font-semibold">台帳で更新あり</span>
                  )}
                </div>
                <div className="text-fg">{j.claim}</div>
              </li>
            ))}
          </ul>
        )}
      </div>

      {/* 現況の関連事案 */}
      <div className="border-t border-border-subtle pt-3 space-y-1.5">
        <h4 className="m-0 text-[13px] font-semibold text-fg-muted">現況の関連事案</h4>
        {related.length === 0 ? (
          <p className="m-0 text-[12px] text-fg-subtle">
            現況の根拠に {nation.label} に紐づく事案はありません。
          </p>
        ) : (
          <ul className="m-0 p-0 list-none space-y-1.5">
            {related.map((ev, i) => (
              <li key={`${ev.label}-${i}`} className="text-[13px] leading-relaxed">
                <span className="font-semibold text-fg mr-2">{ev.label}</span>
                <span className="text-fg-subtle">{ev.summary}</span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

export function ThreatSituationPage() {
  const [selected, setSelected] = useState<FocusNation["code"]>("cn");

  const { data: qData, isLoading: qLoading, error: qError } = useQuery({
    queryKey: ["questions"],
    queryFn: questionsApi.list,
    refetchInterval: 120_000,
  });
  const { data: spotData } = useQuery({
    queryKey: ["spotlight", SPOTLIGHT_DEFAULT_PERIOD],
    queryFn: () => spotlightApi.list(SPOTLIGHT_DEFAULT_PERIOD),
  });
  const { data: byNationData } = useQuery({
    queryKey: ["synthesis-by-nation", "weekly"],
    queryFn: () => api.synthesisByNation("weekly"),
  });

  if (qLoading) return <div className={pageContainer("wide")}>読み込み中…</div>;
  if (qError) return <div className={pageContainer("wide")}>読み込みに失敗しました</div>;

  const questions = qData?.questions ?? [];
  const summary = qData?.summary;
  const movedIds = new Set(summary?.moved_ids ?? []);
  const matrix = buildPostureMatrix(questions);
  const topIndicators = pickTopIndicators(questions, movedIds, 5);
  const spotlightItems = spotData?.items ?? [];
  const latestSyn = byNationData?.has_data ? byNationData.latest : undefined;

  return (
    <div className={`${pageContainer("wide")} space-y-6`}>
      {/* ① 総括 */}
      <section>
        <div className="mb-2 text-[12px] text-fg-subtle flex flex-wrap gap-x-3 gap-y-1">
          <span>
            常設の問い {summary?.total ?? 0} 問中 {summary?.moved ?? 0} 問が直近{" "}
            {summary?.window_hours ?? 24} 時間で変化
          </span>
          {latestSyn && (
            <span>
              週次現況 {latestSyn.period_start.slice(0, 10)} 〜 {latestSyn.period_end.slice(0, 10)}{" "}
              (記事 {latestSyn.article_count} 件)
            </span>
          )}
        </div>
        {latestSyn?.headline ? (
          <SynthesisProse text={latestSyn.headline} collapsedHeight={180} />
        ) : (
          <p className="m-0 text-[16px] font-bold text-fg">
            常設の問い {summary?.total ?? 0} 問の最新状況
          </p>
        )}
      </section>

      {/* ② 姿勢ボード */}
      <section>
        <SectionHeading title="姿勢ボード" note="国・横断 × 問いの柱" sticky />
        <div className="overflow-x-auto border border-border-subtle rounded-lg bg-surface-1">
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-border-subtle text-[12px] text-fg-muted">
                <th className="py-2 px-3 w-[180px]">対象</th>
                <th className="py-2 px-3">事前配置</th>
                <th className="py-2 px-3">平時の水準超え</th>
              </tr>
            </thead>
            <tbody>
              {matrix.map((row) => (
                <tr
                  key={row.key}
                  className={`border-b border-border-subtle last:border-b-0 ${
                    row.isNation && selected === row.key ? "bg-surface-2" : ""
                  }`}
                >
                  <td className="py-2.5 px-3 align-top text-[13px] font-semibold">
                    {row.isNation ? (
                      <button
                        type="button"
                        onClick={() => setSelected(row.key as FocusNation["code"])}
                        className={`text-left hover:underline cursor-pointer ${
                          selected === row.key ? "text-accent" : "text-fg"
                        }`}
                      >
                        {row.label}
                      </button>
                    ) : (
                      <span className="text-fg-muted">{row.label}</span>
                    )}
                  </td>
                  <td className="py-2.5 px-3 align-top">
                    <MatrixCell cards={row.prepos} movedIds={movedIds} />
                  </td>
                  <td className="py-2.5 px-3 align-top">
                    <MatrixCell cards={row.baseline} movedIds={movedIds} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* ③ 今週見る兆候 */}
      <section>
        <SectionHeading title="今週見る兆候" note="全問横断の上位 5 件 (発火優先)" sticky />
        {topIndicators.length === 0 ? (
          <p className="m-0 text-[13px] text-fg-subtle">現在、表示できる監視指標はありません。</p>
        ) : (
          <ul className="m-0 p-0 list-none divide-y divide-border-subtle border border-border-subtle rounded-lg bg-surface-1">
            {topIndicators.map((it) => (
              <li key={`${it.situationId}-${it.kind}-${it.indicator}`} className="p-3 text-[13px] flex flex-wrap items-baseline gap-2">
                <span
                  className={`text-[11px] font-semibold px-1.5 rounded border ${
                    it.kind === "fired"
                      ? "border-warning text-warning"
                      : "border-border-default text-fg-subtle"
                  }`}
                >
                  {it.kind === "fired" ? "発火" : "次に見る"}
                </span>
                <span className="text-[12px] text-fg-muted">{it.nationLabel}</span>
                <span className="text-fg">{it.indicator}</span>
              </li>
            ))}
          </ul>
        )}
      </section>

      {/* ④ 国を選ぶ → その国のパネル */}
      <section>
        <SectionHeading title="国別の状況" note="姿勢ボードの行またはボタンで切替" sticky />
        <div className="flex flex-wrap gap-2 mb-3" role="tablist" aria-label="対象国">
          {FOCUS_NATIONS.map((n) => (
            <button
              key={n.code}
              type="button"
              role="tab"
              aria-selected={selected === n.code}
              onClick={() => setSelected(n.code)}
              className={`px-3 py-1.5 text-[13px] rounded border cursor-pointer ${
                selected === n.code
                  ? "bg-surface-2 border-accent text-accent font-semibold"
                  : "bg-surface-1 border-border-subtle text-fg hover:border-border-default"
              }`}
            >
              {n.label}
            </button>
          ))}
        </div>
        <NationDetailPanel
          code={selected}
          questions={questions}
          movedIds={movedIds}
          spotlightItems={spotlightItems}
          bucket={byNationData?.nations?.[selected]}
        />
      </section>

      {/* ⑤ 全体の動き と 点検 */}
      <section className="space-y-3">
        <SectionHeading title="全体の動きと点検" note="現況の連鎖・波及" sticky />
        {latestSyn ? (
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <div className="border-t border-border-subtle pt-2 space-y-1">
              <h4 className="m-0 text-[13px] font-semibold text-fg-muted">連鎖</h4>
              <SynthesisProse text={latestSyn.chain_section || "特記なし。"} collapsedHeight={140} />
            </div>
            <div className="border-t border-border-subtle pt-2 space-y-1">
              <h4 className="m-0 text-[13px] font-semibold text-fg-muted">波及</h4>
              <SynthesisProse
                text={latestSyn.spillover_section || "特記なし。"}
                collapsedHeight={140}
              />
            </div>
          </div>
        ) : (
          <p className="m-0 text-[13px] text-fg-subtle">週次現況はまだ生成されていません。</p>
        )}
        <div className="text-[12px] text-fg-subtle flex flex-wrap gap-4 border-t border-border-subtle pt-3">
          <a href="/app/intel/synthesis" className="text-accent hover:underline">
            現況 (台帳・点検) を開く →
          </a>
          <a href="/app/questions" className="text-accent hover:underline">
            PIR (問い) 一覧 →
          </a>
          <a href="/app/pir" className="text-accent hover:underline">
            SIR / Spotlight 一覧 →
          </a>
          <a href="/app/intel/pmesii" className="text-accent hover:underline">
            国家情勢ボード →
          </a>
        </div>
      </section>
    </div>
  );
}
