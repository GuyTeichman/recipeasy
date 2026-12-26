/**
 * A few muted words after a name: shown as "200 g oats · used in step 2", read as "200 g oats, used
 * in step 2". Each way is one piece of text, so neither loses its spaces.
 */
export function Aside({ text }: { text: string }) {
  return (
    <span className="muted">
      <span aria-hidden="true">{` · ${text}`}</span>
      <span className="sr-only">{`, ${text}`}</span>
    </span>
  );
}
