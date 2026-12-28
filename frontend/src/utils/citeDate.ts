// IN-16: 出典の記事の日付 (JST) が 2 日以上に分かれる項目だけ、出典番号に添える短い日付 (M/D) を返す。
// 同じ日付だけの項目は空 Map を返し、表示を変えない。日付が無い出典は番号だけにする。

export interface CiteDateSource {
  index: number;
  published_at?: string | null;
}

const JST_PARTS = new Intl.DateTimeFormat("en-US", {
  timeZone: "Asia/Tokyo",
  year: "numeric",
  month: "numeric",
  day: "numeric",
});

function parseJstDay(iso: string | null | undefined): { key: string; label: string } | null {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  const parts = JST_PARTS.formatToParts(d);
  const year = parts.find((p) => p.type === "year")?.value;
  const month = parts.find((p) => p.type === "month")?.value;
  const day = parts.find((p) => p.type === "day")?.value;
  if (!year || !month || !day) return null;
  return { key: `${year}-${month}-${day}`, label: `${month}/${day}` };
}

export function citeDates(citations: ReadonlyArray<CiteDateSource>): Map<number, string> {
  const days = new Set<string>();
  const labels = new Map<number, string>();
  for (const c of citations) {
    const parsed = parseJstDay(c.published_at);
    if (!parsed) continue;
    days.add(parsed.key);
    labels.set(c.index, parsed.label);
  }
  return days.size >= 2 ? labels : new Map();
}
