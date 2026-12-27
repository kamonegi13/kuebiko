// 別チャンネルの件数メモ (DA-19): alert_digest が無い旧行向け fallback 表示。

export function OtherChannelsNote({ counts }: { counts: Partial<Record<string, number>> }) {
  const alertCount = counts.alert ?? 0;
  const jwCount = counts.japan_watch ?? 0;
  const hasAny = Object.values(counts).some((v) => typeof v === "number" && v > 0);
  if (!hasAny) return null;

  return (
    <p className="text-xs text-fg-muted border-t border-border-subtle pt-2.5 m-0 tnum">
      別のチャンネル: alert {alertCount} 件・日本関連の注視 {jwCount} 件
    </p>
  );
}
