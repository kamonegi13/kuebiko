// 注目すべき脆弱性の専用ページ。ダッシュボードのウィジェットは上位だけなので、全件を階層順に読む。
// 判定 (階層・理由) は backend が SSoT。ここは並べて絞り込むだけ。

import { useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { PageHeader, pageContainer } from "../components/Page";
import { Empty, Loading, WidgetError } from "./dashboard/shared";
import { VULN_TIER_LABEL, VULN_TIER_HINT } from "./dashboard/widgets/overview";
import { fetchNotableVulnerabilities, filterVulns, isJapanRelated, VULN_TIERS } from "../api/vulnerabilities";
import type { VulnItem, VulnTier } from "../api/overview";
import { formatJst } from "../utils/date";
import { actorHref } from "../utils/intelNav";

function VulnCard({ v }: { v: VulnItem }) {
  return (
    <li className="bg-surface-1 border border-border-subtle rounded-lg p-3 min-w-0">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[13.5px]">
        {v.cves.map((c) => (
          <a key={c} href={`https://nvd.nist.gov/vuln/detail/${c}`} target="_blank" rel="noopener noreferrer"
            className="font-mono text-accent hover:underline">{c}</a>
        ))}
        {v.kev && <span className="px-1 rounded bg-critical-soft text-critical text-[12px] font-semibold">KEV</span>}
        {isJapanRelated(v) && <span className="px-1 rounded bg-warning-soft text-warning text-[12px] font-semibold">日本関連</span>}
        {v.cvss != null && <span className="tnum text-fg-muted">CVSS {v.cvss}</span>}
      </div>
      <a href={`/app/article/${encodeURIComponent(v.article_id)}`}
        className="mt-1 block text-sm text-fg hover:text-accent break-words">
        {v.headline ?? v.title}
      </a>
      {v.reasons.length > 0 && (
        <div className="mt-1 flex flex-wrap gap-1">
          {v.reasons.map((r) => (
            <span key={r} className="px-1.5 rounded bg-surface-muted text-fg-muted text-[12px]">{r}</span>
          ))}
        </div>
      )}
      {v.actors && v.actors.length > 0 && (
        <div className="mt-1.5 flex flex-wrap items-center gap-1 text-[12px]">
          <span className="text-fg-subtle">関連アクター:</span>
          {v.actors.map((a) => (
            <a
              key={a.actor_id}
              href={actorHref(a.actor_id)}
              title={
                a.basis === "subject"
                  ? `主体帰属 (${a.count}件)`
                  : `関連言及 (${a.count}件・非まとめ記事)`
              }
              className={`px-1.5 py-px rounded border no-underline transition-colors ${
                a.basis === "subject"
                  ? "bg-accent-soft border-accent/30 text-accent-hover font-medium hover:bg-accent/25"
                  : "border-border-subtle text-fg-muted hover:text-fg hover:border-border-default"
              }`}
            >
              {a.canonical}
              {a.nation ? ` (${a.nation.toUpperCase()})` : ""}
              {a.basis === "mention" ? " *" : ""}
            </a>
          ))}
        </div>
      )}
      <div className="mt-1 text-[12px] text-fg-subtle">最終の主題記事 {formatJst(v.created_at)}</div>
    </li>
  );
}

function FilterChip({ active, onClick, children }: { active: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <button type="button" onClick={onClick} aria-pressed={active}
      className={`px-2.5 py-1 rounded-full border text-[13px] ${active ? "bg-accent-soft text-accent-hover border-accent" : "border-border-subtle text-fg-muted hover:text-fg"}`}>
      {children}
    </button>
  );
}

export function VulnerabilitiesPage() {
  const { data, isError, isLoading } = useQuery({
    queryKey: ["vulnerabilities-notable"],
    queryFn: fetchNotableVulnerabilities,
    staleTime: 60_000,
  });
  const [tier, setTier] = useState<VulnTier | null>(null);
  const [japanOnly, setJapanOnly] = useState(false);

  const shown = filterVulns(data?.cards ?? [], tier, japanOnly);
  const summary = data?.summary;

  return (
    <div className={pageContainer("wide")}>
      <PageHeader
        title="注目すべき脆弱性"
        subtitle={data ? `${formatJst(data.as_of)} 時点。悪用が確認された脆弱性と、備えるべき脆弱性を階層順に並べます。` : undefined}
      />
      {isError && <WidgetError />}
      {isLoading && <Loading />}
      {summary && (
        <>
          <div className="mt-3 flex flex-wrap gap-2" role="group" aria-label="絞り込み">
            <FilterChip active={tier === null} onClick={() => setTier(null)}>すべて {summary.total}</FilterChip>
            {VULN_TIERS.map((t) => (
              <FilterChip key={t} active={tier === t} onClick={() => setTier(tier === t ? null : t)}>
                {VULN_TIER_LABEL[t].label} {summary.by_tier[t] ?? 0}
              </FilterChip>
            ))}
            <FilterChip active={japanOnly} onClick={() => setJapanOnly(!japanOnly)}>
              日本関連だけ {summary.japan}
            </FilterChip>
          </div>
          <p className="mt-2 text-[12px] text-fg-subtle">新規 (状態が 7 日以内に変わった) {summary.new} 件</p>
          {shown.length === 0 ? (
            <div className="mt-4"><Empty>条件に合う脆弱性はありません。</Empty></div>
          ) : (
            VULN_TIERS.filter((t) => shown.some((v) => v.tier === t)).map((t) => {
              const group = shown.filter((v) => v.tier === t);
              return (
                <section key={t} className="mt-5">
                  <h2 className="m-0 text-base font-semibold text-fg">
                    <span className={`px-1.5 rounded text-[13px] ${VULN_TIER_LABEL[t].cls}`}>{VULN_TIER_LABEL[t].label}</span>
                    <span className="ml-2 tnum text-fg-muted text-sm">{group.length} 件</span>
                  </h2>
                  <p className="mt-1 mb-2 text-[12px] text-fg-subtle">{VULN_TIER_HINT[t]}</p>
                  <ul className="m-0 p-0 list-none grid gap-2 grid-cols-1 md:grid-cols-2">
                    {group.map((v) => <VulnCard key={v.cves.join(",")} v={v} />)}
                  </ul>
                </section>
              );
            })
          )}
        </>
      )}
    </div>
  );
}
