// 事象 1 件の詳細ビュー。**一覧ページと dashboard widget の両方から使う**ため、
// ページから切り出して共有している (ドロワーの中身を 2 箇所に複製しない)。
//
// **通常ニュース (ArticleReadView) を基準にし、事象ニュース固有のものを差し込む**
// (2026-08-24)。事象ニュースを前面に出して通常ニュースを置き換えていく前提のため、
// 「事象ニュース独自の画面」ではなく「記事画面の上位互換」として作る:
//
//  - **単独記事の事象は ArticleReadView をそのまま埋め込む**。記事が 1 件なら中身は
//    通常ニュースと同一で、そこから更にドロワーを開かせるのは純粋な遠回り。本文
//    (日本語訳・IoC コピー含む) まで 1 枚で読み切れる
//  - 複数記事の事象も **節の並びを記事画面に合わせる**
//    (ヘッダ → 判定 → エンティティ → 要点/要約 → 本文 → 固有節)
//
// 表示の原則 (docs/event_news_design.md §3):
//  - 生成本文と原記事を構造で区別する (セクション名に「生成」と明記)。構成記事は全件出す
//  - 裏取りは「独立媒体数 × tier」。記事数を裏取りとして見せない
//  - メタデータは **決定論の集約** (LLM を通らない) なので、生成本文とは別カードに置く

import { useQuery } from "@tanstack/react-query";
import { formatJst } from "../../utils/date";
import { citeDates } from "../../utils/citeDate";
import { buildSections } from "../../public/sections";
import { QueryError } from "../../components/QueryState";
import { vocabLabel } from "../../hooks/useVocab";
import { ArticleReadView, IMPORTANCE_TONE } from "../article/ArticleReadView";
import {
  PMESII_LABELS,
  fetchArticleDetail,
  type ArticleDetailResponse,
} from "../../api/article";
import { JudgementCard, type Judgement, type JudgementValue } from "../../components/analysis/JudgementCard";
import { EntitySection } from "../../components/analysis/EntitySection";
import { EventNoteEditor } from "./EventNoteEditor";
import { useCapability } from "../../hooks/useCapability";
import { intentLabel, isHypothesisIntent } from "../../utils/diamond";
import { sectorLabel } from "../../components/geo/sectorColors";
import { countryLabel } from "../../utils/countryLabels";
import { useChannelMeta } from "../../components/channel";
import {
  fetchEventNewsDetail,
  type EventNewsDetail,
  type EventNewsFact,
  type EventNewsFacet,
  type EventNewsListItem,
  fetchEventRelations,
  type DerivedEventRelation,
} from "../../api/eventnews";

const MIRROR = import.meta.env.VITE_MIRROR === "1";

const CARD = "bg-surface-1 border border-border-subtle rounded-lg p-4";
const CARD_LABEL = "text-fg-muted text-xs uppercase";

// 読む面の様式は **公開ページ (PublicNewsSite の LeadSummary / KeyPoints) と同じ**。
// 要約は灰の面、要点はアクセントの面で、どちらも枠を持つ — 拾い読みで目に入る
// ようにするための区別なので、外すと役目を失う (2026-08-29 利用者指摘で戻した)。
const SUMMARY_PANEL = "rounded-lg border border-border-subtle bg-surface-2 px-4 py-3.5";
const SUMMARY_LABEL = "text-[13px] font-semibold tracking-wide text-fg-subtle";
const POINTS_PANEL = "rounded-lg border border-accent/25 bg-accent/[0.06] px-4 py-3.5";
const POINTS_LABEL = "text-[13px] font-semibold tracking-wide text-accent";
// 本文に続く補足 (但し書き / 相違 / 未確認)。要約と同じ地だが、ラベルは控えめ。
const READ_PANEL = SUMMARY_PANEL;
const READ_LABEL = SUMMARY_LABEL;

/** 裏取り = 独立媒体数。記事数では表さない (docs/event_news_design.md §3-3)。 */
export function SourceChip({
  item,
}: {
  item: Pick<EventNewsListItem, "independent_sources" | "state_media_count" | "unclassified_sources">;
}) {
  const solo = item.independent_sources <= 1;
  return (
    <span
      className={`px-1 rounded ${solo ? "bg-warning-soft text-warning" : "bg-surface-2 text-fg-muted"}`}
      title={solo ? "裏取りがまだ無い単独報" : "同一事象を報じた独立媒体の数"}
    >
      {solo ? "1 媒体のみ" : `独立 ${item.independent_sources} 媒体`}
      {item.state_media_count > 0 && <span className="text-critical"> ・国営 {item.state_media_count}</span>}
    </span>
  );
}

/** facts を段落へまとめ、文末に控えめな出典番号を置く。
 *
 * 出典番号は **素の記事リンク** (`/app/article/:id`) にする。ArticlePeek の
 * グローバル・クリックインターセプトがこれを捕捉して右ドロワーで開くため、
 * 履歴統合 (バックで閉じる) や再入 guard をこちらで再実装しなくて済む。
 */
function CiteLink({
  index,
  articleId,
  date,
}: {
  index: number;
  articleId: string | undefined;
  date?: string;
}) {
  if (index <= 0 || !articleId) return null;
  const label = date ? `[${index}・${date}]` : `[${index}]`;
  return (
    <a
      href={`/app/article/${encodeURIComponent(articleId)}`}
      title={`出典 [${index}] を開く`}
      className="align-super text-[12px] font-mono text-fg-subtle hover:text-accent ml-0.5 mr-0.5 no-underline"
    >
      {label}
    </a>
  );
}

function Paragraph({
  facts,
  articleIdOf,
  dateMap,
}: {
  facts: EventNewsFact[];
  articleIdOf: (n: number) => string | undefined;
  dateMap?: ReadonlyMap<number, string>;
}) {
  return (
    <p className="m-0 break-words">
      {facts.map((f, i) => (
        <span key={i}>
          {f.text}
          <CiteLink
            index={f.source_index}
            articleId={articleIdOf(f.source_index)}
            date={dateMap?.get(f.source_index)}
          />
        </span>
      ))}
    </p>
  );
}

/** 本文。**節を持つ版は節見出しつきで組む** (公開面と同じ `buildSections` を使う。
 *  組み方を 2 つ持つとどちらかが古くなる)。節を持たない古い版は段落だけで描く。 */
function Body({
  facts,
  articleIdOf,
  dateMap,
}: {
  facts: EventNewsFact[];
  articleIdOf: (n: number) => string | undefined;
  dateMap?: ReadonlyMap<number, string>;
}) {
  const sections = buildSections(facts);
  const paragraphs = new Map<number, EventNewsFact[]>();
  for (const f of facts) {
    const key = f.paragraph || 1;
    const list = paragraphs.get(key);
    if (list) list.push(f);
    else paragraphs.set(key, [f]);
  }
  return (
    <div className="text-sm text-fg-muted leading-relaxed mt-3 space-y-4">
      {sections.length > 0
        ? sections.map((sec) => (
            <section key={sec.key} className="space-y-2">
              <div className="text-[13px] font-semibold tracking-wide text-accent">{sec.label}</div>
              {sec.paragraphs.map((para, i) => (
                <Paragraph
                  key={i}
                  facts={para as EventNewsFact[]}
                  articleIdOf={articleIdOf}
                  dateMap={dateMap}
                />
              ))}
            </section>
          ))
        : [...paragraphs.keys()]
            .sort((a, b) => a - b)
            .map((k) => (
              <Paragraph
                key={k}
                facts={paragraphs.get(k)!}
                articleIdOf={articleIdOf}
                dateMap={dateMap}
              />
            ))}
    </div>
  );
}

/** 集計 facet → 共有カードの値。複数記事なら件数を添える。 */
function facetValues(
  f: EventNewsFacet | null | undefined,
  withCounts: boolean,
  labelOf?: (value: string) => string,
): JudgementValue[] | null {
  if (!f) return null;
  return f.values.map((v) => ({
    value: v.value,
    label: (labelOf ? labelOf(v.value) : vocabLabel(f.vocab, v.value)) || v.value,
    articles: withCounts ? v.articles : undefined,
  }));
}

/** 構成記事の判定を、記事画面と **同じカード・同じ行** で見せる。 */
function EventJudgement({ d }: { d: EventNewsDetail }) {
  const chMeta = useChannelMeta();
  const j = d.metadata.judgement;
  const multi = d.members.length > 1;
  const judgement: Judgement = {
    intent: facetValues(j.intent, multi, (v) => intentLabel(v)),
    intentConfidence: (j.intent_confidence ?? [])
      .map((c) => ({
        label: vocabLabel("confidence", c.value),
        hypothesis: isHypothesisIntent(c.value),
        articles: multi ? c.articles : undefined,
      }))
      .filter((c) => c.label),
    texts: (j.texts ?? []).map((t) => ({
      label: t.label,
      // 出典番号は複数記事のときだけ意味を持つ (1 件なら自明)
      items: t.items.map((it) => ({ text: it.text, sourceIndex: multi ? it.source_index : undefined })),
    })),
    stance: facetValues(j.stance, multi),
    victim: [
      [
        ...(facetValues(j.victim_sector, multi, (v) => sectorLabel(v)) ?? []),
        ...(facetValues(j.victim_country, multi, (v) => countryLabel(v)) ?? []),
      ],
    ],
    delivery:
      (j.channel?.values.length ?? 0) > 0 ? (
        <>
          {j.channel!.values.map((v, i) => (
            <span key={v.value}>
              {i > 0 && <span className="text-fg-subtle"> / </span>}
              <span className="text-fg">{chMeta(v.value).label}</span>
              {multi && <span className="text-fg-subtle text-xs ml-0.5 tnum">({v.articles})</span>}
            </span>
          ))}
        </>
      ) : null,
    pmesii: (j.pmesii ?? [])
      .map((x) => ({
        label: PMESII_LABELS.find((p) => p.key === x.axis)?.label ?? x.axis,
        articles: multi ? x.articles : undefined,
      })),
    extraRows: [
      {
        label: "裏取り",
        node: (
          <>
            独立 {d.independent_sources} 媒体
            {/* 内訳を出す。「3 媒体」がニュース 3 社なのか X の転載 3 件なのかで
                意味が全く違うため、数だけを見せない (docs/event_news_design.md §3-3)。 */}
            {d.corroboration.length > 0 && (
              <span className="text-fg-subtle">
                {" — "}
                {d.corroboration
                  .map((c) => `${vocabLabel("source_tier", c.tier) || c.tier} ${c.media}`)
                  .join(" ・ ")}
              </span>
            )}
            {d.state_media_count > 0 && (
              <span className="text-critical"> ・国営 {d.state_media_count}</span>
            )}
          </>
        ),
      },
    ],
  };
  return <JudgementCard j={judgement} />;
}

/** 「別事象だが関連」— 分割の由来リンク。分割は読み手から一覧性を奪う
    (同一アクターの別被害者が別ページになる) ので、同一性を偽らずにここで返す。 */
function RelatedCard({
  d,
  onOpenItem,
}: {
  d: EventNewsDetail;
  onOpenItem?: (id: string) => void;
}) {
  const rel = d.related;
  if (!rel || (!rel.parent && rel.children.length === 0)) return null;
  const row = (r: { id: string; headline: string; member_count: number }, tag: string) => (
    <li key={r.id} className="flex items-start gap-2">
      <span className="text-[11px] text-fg-subtle border border-border-subtle rounded px-1.5 py-0.5 shrink-0 mt-0.5">
        {tag}
      </span>
      {onOpenItem ? (
        <button
          type="button"
          onClick={() => onOpenItem(r.id)}
          className="text-left text-fg hover:text-accent underline decoration-border-default underline-offset-2"
        >
          {r.headline || r.id}
        </button>
      ) : (
        <span>{r.headline || r.id}</span>
      )}
    </li>
  );
  return (
    <div className={CARD}>
      <p className={CARD_LABEL}>関連する事象</p>
      <p className="text-xs text-fg-subtle mt-1 mb-2 m-0">
        同一の事象ではないが、同じ一連の掲載・作戦から分かれたもの
      </p>
      <ul className="space-y-1.5 m-0 p-0 list-none">
        {rel.parent && row(rel.parent, "本体")}
        {rel.children.map((c) => row(c, "関連"))}
      </ul>
    </div>
  );
}

/** 事象から導いた関係 (2026-09-27)。指標の線 (被害組織・CVE・主題アクター・珍しい道具) から計算し、
 *  盲検で精度の出た種類だけを backend が返す。根拠の指標を必ず並べる (なぜ繋がったかを読めるように)。 */
function DerivedRelationsCard({
  itemId,
  onOpenItem,
}: {
  itemId: string;
  onOpenItem?: (id: string) => void;
}) {
  const relQ = useQuery({
    queryKey: ["eventRelations", itemId],
    queryFn: () => fetchEventRelations(itemId),
    staleTime: 10 * 60 * 1000,
  });
  if (relQ.error && !relQ.data) {
    return (
      <div className={CARD}>
        <p className={CARD_LABEL}>つながる事象</p>
        <QueryError what="つながる事象" error={relQ.error} onRetry={() => void relQ.refetch()} />
      </div>
    );
  }
  const rels = relQ.data?.relations ?? [];
  if (rels.length === 0) return null;
  const incident = rels.filter((r) => r.rel_type !== "same_actor");
  const sameActor = rels.filter((r) => r.rel_type === "same_actor");
  return (
    <div className={CARD}>
      <p className={CARD_LABEL}>つながる事象</p>
      {incident.length > 0 && (
        <RelationGroup
          title="同じ出来事の関連"
          note="続報・別の側面・まとめ記事。記事の内容と共有する指標から判定 (確率の高いものだけ)"
          rels={incident}
          onOpenItem={onOpenItem}
        />
      )}
      {sameActor.length > 0 && (
        <RelationGroup
          title="同じアクター"
          note="主題の攻撃者が同じ別の事象 (同じ作戦とは限らない)。内容の近い順に最大 5 件"
          rels={sameActor}
          onOpenItem={onOpenItem}
        />
      )}
    </div>
  );
}

function RelationGroup({
  title,
  note,
  rels,
  onOpenItem,
}: {
  title: string;
  note: string;
  rels: DerivedEventRelation[];
  onOpenItem?: (id: string) => void;
}) {
  return (
    <div className="mt-2">
      <p className="text-sm font-medium text-fg m-0">{title}</p>
      <p className="text-xs text-fg-subtle mt-0.5 mb-2 m-0">{note}</p>
      <ul className="space-y-1.5 m-0 p-0 list-none">
        {rels.map((r) => (
          <li key={`${r.rel_type}-${r.item_id}`} className="flex items-start gap-2">
            {r.rel_type !== "same_actor" && (
              <span className="text-[11px] text-fg-subtle border border-border-subtle rounded px-1.5 py-0.5 shrink-0 mt-0.5">
                {r.label}
              </span>
            )}
            <div className="min-w-0">
              {onOpenItem ? (
                <button
                  type="button"
                  onClick={() => onOpenItem(r.item_id)}
                  className="text-left text-fg hover:text-accent underline decoration-border-default underline-offset-2"
                >
                  {r.headline || r.item_id}
                </button>
              ) : (
                <span>{r.headline || r.item_id}</span>
              )}
              {r.basis.length > 0 && (
                <div className="text-[11px] text-fg-subtle">{r.basis.join(" / ")}</div>
              )}
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** 構成記事カード。記事ドロワーへ入る動線 (§3-1: 折りたたみは可・省略は不可)。 */
function MembersCard({ d }: { d: EventNewsDetail }) {
  return (
    <details className={CARD} open>
      <summary className={`${CARD_LABEL} cursor-pointer select-none`}>
        原記事 {d.members.length} 件{d.news ? "（[N] は本文の出典番号）" : ""}
      </summary>
      <ul className="space-y-1 mt-3">
        {d.members.map((m) => (
          <li key={m.article_id} className="flex items-start gap-2 border border-border-subtle rounded px-3 py-2">
            <span className="font-mono text-xs text-accent shrink-0 mt-0.5">[{m.index}]</span>
            <div className="flex-1 min-w-0">
              {/* 素の記事リンク = ArticlePeek のインターセプトが右ドロワーで開く。
                  SF-34: 写しに記事詳細が無い (has_detail === false) 場合は出典 URL へ。 */}
              {m.has_detail === false ? (
                <div className="flex flex-wrap items-baseline gap-x-2">
                  <a
                    href={m.url}
                    target="_blank"
                    rel="noopener noreferrer"
                    data-peek-ignore
                    className="text-sm text-fg hover:text-accent hover:underline leading-snug"
                  >
                    {m.title}
                  </a>
                  <span className="text-xs text-fg-subtle">公開版に詳細はありません</span>
                </div>
              ) : (
                <a
                  href={`/app/article/${encodeURIComponent(m.article_id)}`}
                  className="block text-sm text-fg hover:text-accent hover:underline leading-snug"
                  title="この記事を開く"
                >
                  {m.title}
                </a>
              )}
              <div className="text-[13px] text-fg-subtle flex flex-wrap items-center gap-x-2 mt-0.5">
                <span>{m.feed_title}</span>
                <span>{vocabLabel("source_tier", m.source_tier) || m.source_tier}</span>
                {m.account_class && (
                  <span className="text-accent">
                    {vocabLabel("account_class", m.account_class) || m.account_class}
                  </span>
                )}
                {m.published_at && <span className="tnum">{formatJst(m.published_at)}</span>}
                {m.contributed_new_facts && <span className="text-accent">新しい事実を追加</span>}
                <a
                  href={m.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  data-peek-ignore
                  className="hover:text-accent"
                >
                  元記事 ↗
                </a>
              </div>
              {/* 写しは記事ドロワー側の本文を持たないため、媒体・見出し・要約・リンクを
                  この行で完結させる (docs: 本文は出典でお読みください)。 */}
              {MIRROR && m.summary && (
                <p className="text-sm text-fg-muted leading-relaxed whitespace-pre-wrap mt-1.5 mb-0">
                  {m.summary}
                </p>
              )}
            </div>
          </li>
        ))}
      </ul>
    </details>
  );
}

/** 単独記事の事象 = 中身は通常ニュースと同一。**記事ビューをそのまま埋め込む**。
 *
 * ここから更に記事ドロワーを開かせるのは遠回りでしかない (記事は 1 件しかない)。
 * 本文・日本語訳・IoC コピーまで含めて 1 枚で読み切れるようにする。
 */
function SingleArticleBody({ d }: { d: EventNewsDetail }) {
  const articleId = d.members[0]?.article_id ?? "";
  const { data, isLoading, error } = useQuery<ArticleDetailResponse>({
    queryKey: ["article-detail", articleId],
    queryFn: () => fetchArticleDetail(articleId),
    enabled: articleId !== "",
    retry: false,
  });

  return (
    <div className="space-y-4">
      {/* 事象ニュース固有の差し込み: 裏取りの状態 */}
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <SourceChip item={d} />
        <span className="text-fg-subtle">
          他媒体が報じると事象として統合され、本文が生成される
        </span>
      </div>
      {isLoading && <div className="text-fg-subtle text-sm">読み込み中…</div>}
      {(error || (!isLoading && !data)) && (
        <div className="text-critical text-sm bg-surface-1 border border-border-subtle rounded-lg px-4 py-3">
          記事を取得できませんでした
          {/* 取得できなくても事象側が持つ要約だけは読ませる (空振りで終わらせない) */}
          {d.members[0]?.summary && (
            <p className="text-sm text-fg-muted leading-relaxed whitespace-pre-wrap mt-2 mb-0">
              {d.members[0].summary}
            </p>
          )}
        </div>
      )}
      {data && <ArticleReadView data={data} variant="peek" />}
    </div>
  );
}

// 要約の正しさの簡易な目安 (2026-09-26)。点数ではなく **欠けたものの一覧** を出す — 1 本の
// 網羅率は記事の長さ・種類で揺れるため (要点照合で較正済み、scripts/calibrate_fidelity.py)。
export function FidelityNote({ fidelity }: { fidelity: NonNullable<NonNullable<EventNewsDetail["news"]>["fidelity"]> }) {
  const { checked, missing } = fidelity;
  return (
    <div className={READ_PANEL}>
      <div className={`${READ_LABEL} mb-1.5`}>構成記事の固有情報との照合</div>
      {missing.length === 0 ? (
        <p className="m-0 text-sm text-fg-muted">
          構成記事から抽出した固有情報 {checked} 件は、すべて要約に含まれている。
        </p>
      ) : (
        <>
          <p className="m-0 mb-1.5 text-sm text-fg-muted">
            構成記事から抽出した固有情報 {checked} 件のうち、要約に無いもの {missing.length} 件:
          </p>
          <div className="flex flex-wrap gap-1.5">
            {missing.map((m) => (
              <span
                key={`${m.type}:${m.value}`}
                className="text-xs px-1.5 py-0.5 rounded bg-surface-2 border border-border-subtle text-fg-muted"
                title={vocabLabel("entity_type", m.type) || m.type}
              >
                {m.value}
              </span>
            ))}
          </div>
        </>
      )}
      <p className="m-0 mt-2 text-xs text-fg-subtle">
        機械的な文字列照合（CVE・アクター・マルウェア・被害組織・製品・ベンダ）。訳語や言い換えは拾えない。
      </p>
    </div>
  );
}

export function EventNewsDetailBody({
  id,
  onOpenItem,
}: {
  id: string;
  /** 関連事象リンクの遷移先 (ドロワーの id を差し替える)。無ければ非リンク表示。 */
  onOpenItem?: (id: string) => void;
}) {
  const cap = useCapability();
  const { data, isFetching, error } = useQuery({
    queryKey: ["eventnews", id],
    queryFn: () => fetchEventNewsDetail(id),
  });

  if (isFetching && !data) return <div className="text-fg-subtle text-sm">読み込み中…</div>;
  if (error) return <div className="text-critical text-sm">エラー: {String(error)}</div>;
  if (!data) return null;
  const d: EventNewsDetail = data;
  // 記事 1 件の事象は中身が通常ニュースそのもの。記事ビューを埋め込み、
  // 事象側のヘッダを重ねない (見出し・重要度・時刻が二重になるため)。
  if (!d.news && d.members.length === 1) return <SingleArticleBody d={d} />;
  const articleIdOf = (n: number) => d.members.find((m) => m.index === n)?.article_id;
  const dateMap = citeDates(d.members);
  const headline = d.news?.headline ?? d.members[0]?.title ?? "事象";
  const spanDays = Math.round(
    (new Date(d.last_reported_at).getTime() - new Date(d.first_reported_at).getTime()) / 86_400_000,
  );

  return (
    <div className="space-y-5">
      {/* ヘッダ — 記事ドロワーと同じ並び (メタ行 → 見出し → 時間軸) */}
      <div className="space-y-2">
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className={`font-semibold ${IMPORTANCE_TONE[d.importance] || "text-fg-subtle"}`}>
            {vocabLabel("importance", d.importance)}
          </span>
          <SourceChip item={d} />
          {d.members.length > 1 && <span className="text-fg-muted">{d.members.length} 記事を統合</span>}
          {d.status === "updated" && (
            <span className="px-1 rounded bg-accent/15 text-accent">更新</span>
          )}
          {d.best_source_tier && d.best_source_tier !== "news" && (
            <span className="text-fg-subtle">{d.best_source_tier}</span>
          )}
          <span className="text-fg-subtle ml-auto tnum">最新報道 {formatJst(d.last_reported_at)}</span>
        </div>
        <h2 className="m-0 text-xl font-bold text-fg leading-snug">{headline}</h2>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs pt-0.5">
          <span className="text-fg-subtle">時間軸</span>
          <span className="text-fg tnum">初報 {formatJst(d.first_reported_at)}</span>
          {/* 0-1 日は「同日〜翌日」で情報量が無いので出さない (記事側の報道ラグと同じ流儀) */}
          {spanDays >= 2 && (
            <span className="text-warning tnum" title="初報から最新報道までの期間">
              継続 {spanDays} 日
            </span>
          )}
          {d.news && (
            <span className="text-fg-subtle ml-auto">
              生成 v{d.news.version} · {d.news.model} · {formatJst(d.news.generated_at)}
            </span>
          )}
        </div>
      </div>

      {d.news ? (
        <>
          {/* ⚠ ラベルは公開面と揃える。BLUF は散文の**要約**、箇条書きが**要点**で
              別物 (2026-08-25 利用者指摘)。片方だけ「要点」と呼ぶと語が割れる。 */}
          <div className={SUMMARY_PANEL}>
            <p className={`${SUMMARY_LABEL} m-0 mb-1.5`}>要約 (kuebiko 生成)</p>
            <p className="m-0 text-[17px] leading-[1.85] text-fg whitespace-pre-wrap">{d.news.bluf}</p>
          </div>

          {(d.news.key_points ?? []).length > 0 && (
            <div className={POINTS_PANEL}>
              <p className={`${POINTS_LABEL} m-0 mb-2`}>要点</p>
              <ul className="m-0 p-0 list-none space-y-1.5">
                {(d.news.key_points ?? []).map((point, i) => (
                  <li key={i} className="flex gap-2 text-[16px] leading-[1.85] text-fg">
                    <span aria-hidden className="mt-[0.55em] size-1.5 shrink-0 rounded-full bg-accent/70" />
                    <span>{point}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          <details className="border-t border-border-subtle pt-3" open>
            <summary className={`${READ_LABEL} cursor-pointer select-none`}>
              本文 (kuebiko 生成・{new Set(d.news.facts.map((f) => f.paragraph || 1)).size} 段落)
            </summary>
            <Body facts={d.news.facts} articleIdOf={articleIdOf} dateMap={dateMap} />
          </details>

          {(d.related_identifiers ?? []).length > 0 && (
            <div className={READ_PANEL}>
              <div className={`${READ_LABEL} mb-1.5`}>記事に出てくるほかの識別子</div>
              <div className="flex flex-wrap gap-1.5">
                {(d.related_identifiers ?? []).map((ident) => (
                  <span
                    key={`${ident.kind}:${ident.value}`}
                    className="inline-flex items-center gap-1 text-xs px-2 py-0.5 rounded bg-surface-1 border border-border-subtle text-fg-muted font-mono"
                  >
                    <span className="text-[12px] uppercase text-fg-subtle">{ident.kind}</span>
                    <span className="text-fg">{ident.value}</span>
                    {ident.sources.map((idx) => {
                      const aid = articleIdOf(idx);
                      return aid ? (
                        <a
                          key={idx}
                          href={`/app/article/${encodeURIComponent(aid)}`}
                          className="text-fg-subtle hover:text-accent no-underline"
                        >
                          [{idx}]
                        </a>
                      ) : (
                        <span key={idx} className="text-fg-subtle">
                          [{idx}]
                        </span>
                      );
                    })}
                  </span>
                ))}
              </div>
            </div>
          )}

          {(d.news.caveats ?? []).length > 0 && (
            <div className={READ_PANEL}>
              <div className={`${READ_LABEL} mb-1.5`}>読むうえでの但し書き</div>
              <ul className="m-0 pl-4 space-y-1">
                {(d.news.caveats ?? []).map((c, i) => (
                  <li key={i} className="text-sm text-fg-muted leading-relaxed">
                    {c.text}
                    <CiteLink
                      index={c.source_index}
                      articleId={articleIdOf(c.source_index)}
                      date={dateMap.get(c.source_index)}
                    />
                  </li>
                ))}
              </ul>
            </div>
          )}

          {d.news.discrepancies.length > 0 && (
            <div className={READ_PANEL}>
              <div className={`${READ_LABEL} mb-1.5`}>ソース間の相違</div>
              <ul className="list-disc pl-5 text-sm text-fg-muted leading-relaxed space-y-1 m-0">
                {d.news.discrepancies.map((x, i) => (
                  <li key={i}>
                    {x.text}
                    <CiteLink
                      index={x.source_index}
                      articleId={articleIdOf(x.source_index)}
                      date={dateMap.get(x.source_index)}
                    />
                  </li>
                ))}
              </ul>
            </div>
          )}

          {d.news.unknowns.length > 0 && (
            <div className={READ_PANEL}>
              <div className={`${READ_LABEL} mb-1.5`}>未確認・不明</div>
              <ul className="list-disc pl-5 text-sm text-fg-muted leading-relaxed space-y-1 m-0">
                {d.news.unknowns.map((x, i) => <li key={i}>{x}</li>)}
              </ul>
            </div>
          )}

          {d.news.fidelity && <FidelityNote fidelity={d.news.fidelity} />}
        </>
      ) : (
        /* 複数記事だが生成がまだ (または失敗した) 状態。空振りで終わらせない。 */
        <div className={READ_PANEL}>
          <div className={`${READ_LABEL} mb-1.5`}>要約 (原記事)</div>
          <p className="text-sm text-fg leading-relaxed whitespace-pre-wrap m-0">
            {d.members[0]?.summary}
          </p>
          <p className="text-xs text-fg-subtle mt-3 pt-3 border-t border-border-subtle m-0">
            統合本文は次の生成で作られる。それまでは最初に報じた記事の要約を表示している。
          </p>
        </div>
      )}

      {/* 分析メタ (判定 / エンティティ) は **本文の後ろ**。読むものを先に置く
          — 判定の箱を先頭に積むと、記事に辿り着く前に分析画面を読まされる
          (単独記事のドロワーと同じ扱い。2026-08-29 利用者指摘)。
          描画は共有コンポーネント (components/analysis/*)。 */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <EventJudgement d={d} />
        <EntitySection
          subjectActors={d.metadata.subject_actors}
          subjectActorSource={d.metadata.subject_actors.length > 0 ? "aggregate" : null}
          groups={d.metadata.entities}
          note="構成記事の抽出結果を集計（数字 = 言及した記事数）"
          stixHref={cap.canUseServer ? `/api/v1/eventnews/${encodeURIComponent(d.id)}/stix` : undefined}
        />
      </div>

      <MembersCard d={d} />
      <RelatedCard d={d} onOpenItem={onOpenItem} />
      <DerivedRelationsCard itemId={d.id} onOpenItem={onOpenItem} />
      {/* 写し・閲覧専用は write API を持たないため出さない (保存不可の入力欄を見せない)。 */}
      {cap.canWrite && <EventNoteEditor itemId={d.id} />}

      {d.news && <p className="text-xs text-fg-subtle m-0">{d.note}</p>}
    </div>
  );
}
