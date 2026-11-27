/** 出力の上限で途中で切れた状況総括の版に添える注記 (サーバが `truncated_note` を返す)。 */
export function TruncatedNote({ note }: { note?: string }) {
  if (!note) return null;
  return (
    <p
      role="note"
      className="my-2 rounded border border-warning/40 bg-surface-1 px-3 py-2 text-xs text-warning"
    >
      {note}
    </p>
  );
}
