// 「脅威状況」統合画面 (段 2: 国別に構造化した現況 API を利用 / 段 3: 旧 4 タブを 1 項目に統合)。
//
// 視覚階層 (要点と細部を明確に分ける):
//   - Primary (結論・要点): surface-2 + 左アクセントバー + text-fg 太字
//   - Signal (確度・変化・発火): 意味色トークン (critical=高 / warning=中・変化・発火 / accent=操作)
//   - Detail (根拠・全文・長文): 控えめな bg/surface-1 + 明確なボタン型の開閉トグル
import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ChevronDown, ChevronRight } from "lucide-react";
import { api } from "../api/client";
import { questionsApi, type PostureCard } from "../api/jpci";
import { SPOTLIGHT_DEFAULT_PERIOD, spotlightApi, type SpotlightSummary } from "../api/spotlight";
import type { SynthesisByNationBucket, SynthesisByNationJudgment } from "../api/types";
import { pageContainer } from "../components/Page";
import { SectionHeading } from "../components/SectionHeading";
import { SynthesisProse } from "../components/SynthesisProse";
import { POSTURE_CONF_TONE } from "../components/jpci/Badges";
import { vocabLabel } from "../hooks/useVocab";
import {
  FOCUS_NATIONS,
  buildPostureMatrix,
  countJudgmentsByConfidence,
  pickTopIndicators,
  questionsForNation,
  resolveCountrySpotlight,
  sortJudgmentsByPriority,
  splitLeadSentence,
  type FocusNation,
} from "./threatSituation/model";

const NATION_WINDOW_DAYS = "30";
const DEFAULT_JUDGMENTS_SHOWN = 5;

const CONF_LEFT_BAR: Record<string, string> = {
  high: "border-l-critical",
  moderate: "border-l-warning",
  low: "border-l-border-strong",
};

const TOGGLE_BTN_CLS =
  "inline-flex items-center gap-1 rounded-md border border-border-default bg-surface-2 " +
  "px-2.5 py-1 text-[12px] text-fg-muted hover:text-fg hover:border-border-emphasized " +
  "transition-colors cursor-pointer";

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
    <div className="space-y-2">
      {cards.map((q) => {
        const moved = movedIds.has(q.situation_id);
        const bar = q.assessed ? (CONF_LEFT_BAR[q.confidence] ?? "border-l-border-strong") : "border-l-border-default";
        return (
          <div
            key={q.situation_id}
            className={`border-l-2 pl-2.5 py-0.5 space-y-1 ${bar}`}
          >
            <div className="flex flex-wrap items-center gap-1.5">
              <span
                className={`px-1.5 py-px rounded border text-[11px] font-semibold ${
                  q.assessed
                    ? (POSTURE_CONF_TONE[q.confidence] ?? "border-border-default text-fg-subtle")
                    : "border-border-default text-fg-subtle bg-surface-3/40"
                }`}
              >
                {q.assessed ? vocabLabel("confidence", q.confidence) : "未評価"}
              </span>
              {moved && (
                <span className="px-1.5 py-px rounded border border-warning/40 bg-warning-soft text-[11px] text-warning font-semibold">
                  変化あり
                </span>
              )}
            </div>
            <div className={`text-[12.5px] leading-snug line-clamp-2 ${q.assessed ? "text-fg font-medium" : "text-fg-subtle"}`}>
              {q.leading_label || q.question}
            </div>
          </div>
        );
      })}
    </div>
  );
}

function QuestionSummaryCard({ q, moved }: { q: PostureCard; moved: boolean }) {
  const [expanded, setExpanded] = useState(false);
  const bar = q.assessed ? (CONF_LEFT_BAR[q.confidence] ?? "border-l-border-strong") : "border-l-border-default";
  const parts = splitLeadSentence(q.claim || "");

  return (
    <article
      className={`rounded-lg border border-border-default border-l-4 ${bar} bg-bg/40 p-3.5 space-y-2.5`}
    >
      {/* 問い (控えめな見出し) */}
      <div className="space-y-1.5">
        <div className="text-[12px] text-fg-muted leading-snug">{q.question}</div>
        <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
          <span
            className={`px-1.5 py-px rounded border font-semibold ${
              q.assessed
                ? (POSTURE_CONF_TONE[q.confidence] ?? "border-border-default text-fg-subtle")
                : "border-border-default text-fg-subtle bg-surface-3/40"
            }`}
          >
            {q.assessed ? vocabLabel("confidence", q.confidence) : "未評価"}
          </span>
          {moved && (
            <span className="px-1.5 py-px rounded border border-warning/40 bg-warning-soft text-warning font-semibold">
              24h 以内に変化
            </span>
          )}
          <span className="text-fg-subtle">評価根拠 {q.evidence_counted_30d} 件 (30 日)</span>
        </div>
      </div>

      {/* 答えの要点 (ここを最も目立たせる) */}
      {!q.assessed ? (
        <p className="m-0 text-[12.5px] text-fg-subtle">帰属済みの証拠が無く未評価</p>
      ) : (
        <div className="space-y-2">
          <div className="rounded bg-surface-2 px-3 py-2 space-y-1">
            <div className="text-[10.5px] font-semibold tracking-wider text-accent uppercase">
              答えの要点
            </div>
            <div className="text-[14px] font-bold leading-snug text-fg">
              {q.leading_label || parts.lead}
            </div>
            {q.leading_label && parts.lead && (
              <p className="m-0 text-[12.5px] leading-relaxed text-fg-muted">{parts.lead}</p>
            )}
          </div>

          {parts.rest && (
            <div className="space-y-1.5">
              <button
                type="button"
                onClick={() => setExpanded((v) => !v)}
                className={TOGGLE_BTN_CLS}
              >
                {expanded ? <ChevronDown className="size-3.5" /> : <ChevronRight className="size-3.5" />}
                {expanded ? "細部を閉じる" : "根拠・細部を表示"}
              </button>
              {expanded && (
                <div className="rounded-md border border-border-subtle bg-surface-1 px-3 py-2.5 text-fg-muted">
                  <SynthesisProse text={parts.rest} collapsedHeight={0} />
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </article>
  );
}

function JudgmentRow({ j }: { j: SynthesisByNationJudgment }) {
  const [open, setOpen] = useState(false);
  const parts = splitLeadSentence(j.claim);
  const bar = CONF_LEFT_BAR[j.confidence] ?? "border-l-border-strong";

  return (
    <li className={`rounded-md border border-border-subtle border-l-2 ${bar} bg-bg/30 px-3 py-2.5 space-y-1.5`}>
      <div className="flex flex-wrap items-center gap-2 text-[11px]">
        <span
          className={`px-1.5 py-px rounded border font-semibold ${
            POSTURE_CONF_TONE[j.confidence] ?? "border-border-default text-fg-subtle"
          }`}
        >
          {vocabLabel("confidence", j.confidence)}
        </span>
        <span className="text-fg-subtle">根拠 {j.evidence_count} 件</span>
        {j.ledger_now?.differs && (
          <span className="px-1.5 py-px rounded border border-warning/40 bg-warning-soft text-warning font-semibold">
            台帳で更新あり
          </span>
        )}
      </div>
      <div className="text-[13px] font-medium leading-relaxed text-fg">{parts.lead}</div>
      {parts.rest && (
        <div>
          <button type="button" onClick={() => setOpen((v) => !v)} className={TOGGLE_BTN_CLS}>
            {open ? <ChevronDown className="size-3" /> : <ChevronRight className="size-3" />}
            {open ? "細部を閉じる" : "続きを表示"}
          </button>
          {open && (
            <p className="m-0 mt-1.5 text-[12.5px] leading-relaxed text-fg-muted pl-2 border-l border-border-default">
              {parts.rest}
            </p>
          )}
        </div>
      )}
    </li>
  );
}

function CollapsibleAnalysis({
  title,
  text,
}: {
  title: string;
  text: string;
}) {
  const [open, setOpen] = useState(false);
  const preview = splitLeadSentence(text).lead;
  const hasMore = text.trim() !== preview.trim() && text.trim().length > 0;

  return (
    <div className="rounded-lg border border-border-subtle bg-surface-1 p-3.5 space-y-2">
      <div className="flex items-center justify-between gap-2">
        <h4 className="m-0 text-[13px] font-semibold text-fg-muted">{title}</h4>
        {hasMore && (
          <button type="button" onClick={() => setOpen((v) => !v)} className={TOGGLE_BTN_CLS}>
            {open ? <ChevronDown className="size-3.5" /> : <ChevronRight className="size-3.5" />}
            {open ? "折りたたむ" : "全文を読む"}
          </button>
        )}
      </div>
      {!open ? (
        <p className="m-0 text-[13px] leading-relaxed text-fg-muted line-clamp-2">
          {preview || "特記なし。"}
        </p>
      ) : (
        <div className="rounded-md bg-bg/40 border border-border-subtle px-3 py-2.5">
          <SynthesisProse text={text || "特記なし。"} collapsedHeight={0} />
        </div>
      )}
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
  const sortedJudgments = sortJudgmentsByPriority(bucket?.judgments ?? []);
  const confCounts = countJudgmentsByConfidence(sortedJudgments);
  const related = bucket?.events ?? [];

  const [onlyPriority, setOnlyPriority] = useState(false);
  const [showAllJudgments, setShowAllJudgments] = useState(false);

  // 国を切り替えたらフィルタと展開状態をリセットする
  useEffect(() => {
    setOnlyPriority(false);
    setShowAllJudgments(false);
  }, [code]);

  const filteredJudgments = onlyPriority
    ? sortedJudgments.filter((j) => j.confidence === "high" || j.confidence === "moderate")
    : sortedJudgments;
  const visibleJudgments = showAllJudgments
    ? filteredJudgments
    : filteredJudgments.slice(0, DEFAULT_JUDGMENTS_SHOWN);
  const hiddenCount = Math.max(0, filteredJudgments.length - visibleJudgments.length);

  const { data: sitData, isLoading: sitLoading } = useQuery({
    queryKey: ["situation", nation.iso, NATION_WINDOW_DAYS],
    queryFn: () => api.situation(nation.iso, NATION_WINDOW_DAYS),
  });

  return (
    <div className="bg-surface-1 border border-border-default rounded-lg overflow-hidden">
      {/* パネル見出し帯 (背景を 1 段明るくして国のまとまりを明確化) */}
      <div className="bg-surface-2 border-b border-border-default px-4 py-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2.5">
          <h3 className="m-0 text-[16px] font-bold text-fg">{nation.label}</h3>
          <span className="text-[11.5px] text-fg-muted">
            常設の問い {nationQs.length} 問 / 判定 {sortedJudgments.length} 件
          </span>
        </div>
        <div className="flex flex-wrap gap-2 text-[12px]">
          <a href="/app/questions" className="rounded border border-border-default bg-surface-1 px-2 py-0.5 text-accent hover:border-accent/50 no-underline">
            問いの詳細 →
          </a>
          <a href="/app/intel/pmesii" className="rounded border border-border-default bg-surface-1 px-2 py-0.5 text-accent hover:border-accent/50 no-underline">
            国家情勢の詳細 →
          </a>
          {spotlight.item && (
            <a
              href={`/app/pir/${encodeURIComponent(spotlight.item.pir_id)}`}
              className="rounded border border-border-default bg-surface-1 px-2 py-0.5 text-accent hover:border-accent/50 no-underline"
            >
              Spotlight 詳細 →
            </a>
          )}
        </div>
      </div>

      <div className="p-4 space-y-5">
        {/* 問いの答え */}
        <div className="space-y-2.5">
          <h4 className="m-0 text-[12.5px] font-semibold tracking-wide text-fg-muted">
            問いの答え
          </h4>
          {nationQs.length === 0 ? (
            <p className="m-0 text-[13px] text-fg-subtle">この国に紐づく常設の問いはありません。</p>
          ) : (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
              {nationQs.map((q) => (
                <QuestionSummaryCard key={q.situation_id} q={q} moved={movedIds.has(q.situation_id)} />
              ))}
            </div>
          )}
        </div>

        {/* Spotlight の要旨 */}
        <div className="border-t border-border-subtle pt-4 space-y-2">
          <h4 className="m-0 text-[12.5px] font-semibold tracking-wide text-fg-muted">
            Spotlight の要旨 (直近 7 日)
          </h4>
          {spotlight.note && (
            <p className="m-0 rounded border border-warning/30 bg-warning-soft px-3 py-1.5 text-[12px] text-warning">
              {spotlight.note}
            </p>
          )}
          {spotlight.item ? (
            <div className="rounded-r-md border-l-2 border-l-accent bg-surface-2/70 px-3.5 py-2.5 space-y-1">
              <div className="text-[11.5px] text-fg-muted">
                {spotlight.item.pir_title} · 記事 {spotlight.item.article_count} 件
              </div>
              <p className="m-0 text-[13.5px] font-medium text-fg leading-relaxed">
                {spotlight.item.headline}
              </p>
            </div>
          ) : (
            <p className="m-0 text-[13px] text-fg-subtle">表示できる Spotlight はありません。</p>
          )}
        </div>

        {/* 国家情勢ボードの要約 */}
        <div className="border-t border-border-subtle pt-4 space-y-2">
          <h4 className="m-0 text-[12.5px] font-semibold tracking-wide text-fg-muted">
            国家情勢 (過去 {NATION_WINDOW_DAYS} 日)
          </h4>
          {sitLoading ? (
            <p className="m-0 text-[12px] text-fg-subtle">読み込み中…</p>
          ) : sitData ? (
            <div className="grid grid-cols-2 md:grid-cols-4 gap-2.5 text-[12px]">
              <div className="rounded-md border border-critical/25 bg-critical-soft px-3 py-2">
                <div className="text-critical/90 text-[11px] font-medium">攻撃者 (帰属)</div>
                <div className="text-[18px] font-bold text-fg">{sitData.cyber?.total ?? 0}</div>
              </div>
              <div className="rounded-md border border-warning/25 bg-warning-soft px-3 py-2">
                <div className="text-warning/90 text-[11px] font-medium">標的 (被害)</div>
                <div className="text-[18px] font-bold text-fg">{sitData.cyber_target?.total ?? 0}</div>
              </div>
              <div className="rounded-md border border-accent/25 bg-accent-subtle px-3 py-2">
                <div className="text-accent-hover text-[11px] font-medium">言及 (政策・態勢)</div>
                <div className="text-[18px] font-bold text-fg">{sitData.cyber_mention?.total ?? 0}</div>
              </div>
              <div className="rounded-md border border-border-default bg-surface-2 px-3 py-2">
                <div className="text-fg-muted text-[11px] font-medium">地政学 (当事国)</div>
                <div className="text-[18px] font-bold text-fg">{sitData.geopolitical?.total ?? 0}</div>
              </div>
            </div>
          ) : (
            <p className="m-0 text-[12px] text-fg-subtle">国家情勢データがありません。</p>
          )}
        </div>

        {/* 現況の判定 (確度順 + 件数チップ + フィルタ + 展開ボタン) */}
        <div className="border-t border-border-subtle pt-4 space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <h4 className="m-0 text-[12.5px] font-semibold tracking-wide text-fg-muted">
                現況の判定 (確度順)
              </h4>
              {sortedJudgments.length > 0 && (
                <div className="flex items-center gap-1.5 text-[11px]">
                  <span className={`px-1.5 py-px rounded border font-semibold ${POSTURE_CONF_TONE.high}`}>
                    高 {confCounts.high}
                  </span>
                  <span className={`px-1.5 py-px rounded border font-semibold ${POSTURE_CONF_TONE.moderate}`}>
                    中 {confCounts.moderate}
                  </span>
                  <span className={`px-1.5 py-px rounded border font-semibold ${POSTURE_CONF_TONE.low}`}>
                    低 {confCounts.low}
                  </span>
                </div>
              )}
            </div>
            {sortedJudgments.length > 0 && (
              <div className="inline-flex rounded-md border border-border-default overflow-hidden text-[11.5px]">
                <button
                  type="button"
                  onClick={() => setOnlyPriority(false)}
                  className={`px-2.5 py-1 cursor-pointer ${
                    !onlyPriority ? "bg-accent-soft text-accent-hover font-semibold" : "bg-surface-2 text-fg-muted hover:text-fg"
                  }`}
                >
                  すべて
                </button>
                <button
                  type="button"
                  onClick={() => setOnlyPriority(true)}
                  className={`px-2.5 py-1 border-l border-border-default cursor-pointer ${
                    onlyPriority ? "bg-accent-soft text-accent-hover font-semibold" : "bg-surface-2 text-fg-muted hover:text-fg"
                  }`}
                >
                  高・中のみ
                </button>
              </div>
            )}
          </div>

          {filteredJudgments.length === 0 ? (
            <p className="m-0 text-[12.5px] text-fg-subtle">
              該当する判定はありません。
            </p>
          ) : (
            <div className="space-y-2">
              <ul className="m-0 p-0 list-none space-y-2">
                {visibleJudgments.map((j) => (
                  <JudgmentRow key={j.id} j={j} />
                ))}
              </ul>
              {hiddenCount > 0 && (
                <button
                  type="button"
                  onClick={() => setShowAllJudgments(true)}
                  className={TOGGLE_BTN_CLS}
                >
                  <ChevronDown className="size-3.5" />
                  他 {hiddenCount} 件を表示
                </button>
              )}
              {showAllJudgments && filteredJudgments.length > DEFAULT_JUDGMENTS_SHOWN && (
                <button
                  type="button"
                  onClick={() => setShowAllJudgments(false)}
                  className={TOGGLE_BTN_CLS}
                >
                  <ChevronRight className="size-3.5 rotate-[-90deg]" />
                  上位 {DEFAULT_JUDGMENTS_SHOWN} 件だけ表示
                </button>
              )}
            </div>
          )}
        </div>

        {/* 現況の関連事案 */}
        {related.length > 0 && (
          <div className="border-t border-border-subtle pt-4 space-y-1.5">
            <h4 className="m-0 text-[12.5px] font-semibold tracking-wide text-fg-muted">
              現況の関連事案
            </h4>
            <ul className="m-0 p-0 list-none space-y-1.5">
              {related.map((ev, i) => (
                <li key={`${ev.label}-${i}`} className="text-[13px] leading-relaxed">
                  <span className="font-semibold text-fg mr-2">{ev.label}</span>
                  <span className="text-fg-muted">{ev.summary}</span>
                </li>
              ))}
            </ul>
          </div>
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
  const headParts = splitLeadSentence(latestSyn?.headline ?? "");
  const movedCount = summary?.moved ?? 0;

  return (
    <div className={`${pageContainer("wide")} space-y-7`}>
      {/* ① 総括 (エグゼクティブサマリ帯: 最も強く目立たせる) */}
      <section className="rounded-lg border border-border-default border-l-4 border-l-accent bg-surface-2 p-5 space-y-3">
        <div className="flex flex-wrap items-center gap-2 text-[12px]">
          <span className="rounded border border-border-default bg-surface-1 px-2 py-0.5 text-fg-muted">
            常設の問い <strong className="text-fg">{summary?.total ?? 0}</strong> 問
          </span>
          <span
            className={`rounded border px-2 py-0.5 font-semibold ${
              movedCount > 0
                ? "border-warning/40 bg-warning-soft text-warning"
                : "border-border-default bg-surface-1 text-fg-muted"
            }`}
          >
            直近 {summary?.window_hours ?? 24}h 変化 {movedCount} 問
          </span>
          {latestSyn && (
            <span className="text-fg-subtle">
              週次現況 {latestSyn.period_start.slice(0, 10)} 〜 {latestSyn.period_end.slice(0, 10)}{" "}
              (記事 {latestSyn.article_count} 件)
            </span>
          )}
        </div>
        {headParts.lead ? (
          <div className="space-y-1.5">
            <p className="m-0 text-[16px] leading-[1.65] font-bold text-fg">{headParts.lead}</p>
            {headParts.rest && (
              <p className="m-0 text-[13px] leading-[1.75] text-fg-muted">{headParts.rest}</p>
            )}
          </div>
        ) : (
          <p className="m-0 text-[16px] font-bold text-fg">
            常設の問い {summary?.total ?? 0} 問の最新状況
          </p>
        )}
      </section>

      {/* ② 姿勢ボード */}
      <section>
        <SectionHeading title="姿勢ボード" note="行を選ぶと下の国パネルを切り替えます" sticky />
        <div className="overflow-x-auto border border-border-default rounded-lg bg-surface-1">
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-border-default bg-surface-2 text-[12px] text-fg-muted">
                <th className="py-2.5 px-3 w-[190px]">対象</th>
                <th className="py-2.5 px-3">
                  事前配置
                  <span className="block text-[10.5px] font-normal text-fg-subtle">
                    日本の重要インフラへの準備
                  </span>
                </th>
                <th className="py-2.5 px-3">
                  平時の水準超え
                  <span className="block text-[10.5px] font-normal text-fg-subtle">
                    活動量の高まり
                  </span>
                </th>
              </tr>
            </thead>
            <tbody>
              {matrix.map((row) => {
                const isSelected = row.isNation && selected === row.key;
                return (
                  <tr
                    key={row.key}
                    onClick={() => {
                      if (row.isNation) setSelected(row.key as FocusNation["code"]);
                    }}
                    className={`border-b border-border-subtle last:border-b-0 transition-colors ${
                      row.isNation ? "cursor-pointer hover:bg-surface-2/60" : ""
                    } ${isSelected ? "bg-accent-subtle" : ""}`}
                  >
                    <td
                      className={`py-3 px-3 align-top text-[13px] font-semibold border-l-4 ${
                        isSelected ? "border-l-accent text-accent-hover" : "border-l-transparent text-fg"
                      }`}
                    >
                      {row.isNation ? (
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            setSelected(row.key as FocusNation["code"]);
                          }}
                          className="text-left cursor-pointer"
                        >
                          {row.label}
                        </button>
                      ) : (
                        <span className="text-fg-muted font-medium">{row.label}</span>
                      )}
                    </td>
                    <td className="py-3 px-3 align-top">
                      <MatrixCell cards={row.prepos} movedIds={movedIds} />
                    </td>
                    <td className="py-3 px-3 align-top">
                      <MatrixCell cards={row.baseline} movedIds={movedIds} />
                    </td>
                  </tr>
                );
              })}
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
          <ul className="m-0 p-0 list-none space-y-1.5">
            {topIndicators.map((it) => {
              const isFired = it.kind === "fired";
              return (
                <li
                  key={`${it.situationId}-${it.kind}-${it.indicator}`}
                  className={`rounded-md border border-border-subtle border-l-4 px-3.5 py-2.5 text-[13px] flex flex-wrap items-center gap-2.5 ${
                    isFired
                      ? "border-l-warning bg-warning-soft"
                      : "border-l-border-emphasized bg-surface-1"
                  }`}
                >
                  <span
                    className={`text-[11px] font-bold px-2 py-0.5 rounded shrink-0 ${
                      isFired
                        ? "bg-warning text-bg"
                        : "border border-border-emphasized text-fg-muted bg-surface-2"
                    }`}
                  >
                    {isFired ? "発火" : "次に見る"}
                  </span>
                  <span className="text-[12px] font-semibold text-fg-muted shrink-0">
                    {it.nationLabel}
                  </span>
                  <span className={isFired ? "text-fg font-semibold" : "text-fg-muted"}>
                    {it.indicator}
                  </span>
                </li>
              );
            })}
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
              className={`px-3.5 py-1.5 text-[13px] rounded-md border transition-colors cursor-pointer ${
                selected === n.code
                  ? "bg-accent-soft border-accent text-accent-hover font-semibold"
                  : "bg-surface-1 border-border-default text-fg-muted hover:text-fg hover:border-border-emphasized"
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

      {/* ⑤ 全体の動き と 点検 (補助情報のため既定は折りたたみ) */}
      <section className="space-y-3">
        <SectionHeading title="全体の動きと点検" note="現況の連鎖・波及 (既定は要点 1 文)" sticky />
        {latestSyn ? (
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
            <CollapsibleAnalysis title="連鎖" text={latestSyn.chain_section || "特記なし。"} />
            <CollapsibleAnalysis title="波及" text={latestSyn.spillover_section || "特記なし。"} />
          </div>
        ) : (
          <p className="m-0 text-[13px] text-fg-subtle">週次現況はまだ生成されていません。</p>
        )}
        <div className="text-[12px] flex flex-wrap gap-2 border-t border-border-subtle pt-3">
          <a href="/app/intel/synthesis" className="rounded border border-border-default bg-surface-1 px-2.5 py-1 text-accent hover:border-accent/50 no-underline">
            現況 (台帳・点検) を開く →
          </a>
          <a href="/app/questions" className="rounded border border-border-default bg-surface-1 px-2.5 py-1 text-accent hover:border-accent/50 no-underline">
            PIR (問い) 一覧 →
          </a>
          <a href="/app/pir" className="rounded border border-border-default bg-surface-1 px-2.5 py-1 text-accent hover:border-accent/50 no-underline">
            SIR / Spotlight 一覧 →
          </a>
          <a href="/app/intel/pmesii" className="rounded border border-border-default bg-surface-1 px-2.5 py-1 text-accent hover:border-accent/50 no-underline">
            国家情勢ボード →
          </a>
        </div>
      </section>
    </div>
  );
}
