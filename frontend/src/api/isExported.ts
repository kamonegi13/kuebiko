import staticSpec from "./staticEndpoints.json";
import type { GeoDomain, MinImportance, PmesiiAxis, SourceStatus, ThreatClass, TimeBasis } from "./geo";

function expandEndpoints(): Set<string> {
  const out = new Set<string>(staticSpec.reference);
  for (const entry of staticSpec.endpoints) {
    const entries = Object.entries(entry.params) as [string, string[]][];
    if (entries.length === 0) {
      out.add(entry.template);
      continue;
    }
    let combos: Record<string, string>[] = [{}];
    for (const [k, vals] of entries) {
      combos = combos.flatMap((c) => vals.map((v) => ({ ...c, [k]: v })));
    }
    for (const c of combos) {
      let url = entry.template;
      for (const [k, v] of Object.entries(c)) {
        url = url.replaceAll(`{${k}}`, v);
      }
      out.add(url);
    }
  }
  return out;
}

const EXPORTED_URLS = expandEndpoints();

/** staticEndpoints.json を展開した書き出し集合に URL が含まれるか (SF-32)。 */
export function isExported(url: string): boolean {
  return EXPORTED_URLS.has(url);
}

export function cyberMapUrl(
  days: number,
  threatClass: ThreatClass,
  sourceStatus: SourceStatus,
  minImportance: MinImportance,
  pmesii: PmesiiAxis,
  timeBasis: TimeBasis,
): string {
  const u = new URLSearchParams({
    days: String(days),
    threat_class: threatClass,
    source_status: sourceStatus,
    min_importance: minImportance,
    pmesii,
    time_basis: timeBasis,
  });
  return `/api/v1/geo/cyber-map?${u.toString()}`;
}

export function trendUrl(
  days: number,
  threatClass: ThreatClass,
  groupBy: "country" | "sector",
  domain: GeoDomain,
  sourceStatus: SourceStatus,
  minImportance: MinImportance,
  pmesii: PmesiiAxis,
): string {
  const u = new URLSearchParams({
    days: String(days),
    threat_class: threatClass,
    group_by: groupBy,
    domain,
    source_status: sourceStatus,
    min_importance: minImportance,
    pmesii,
  });
  return `/api/v1/geo/trend?${u.toString()}`;
}
