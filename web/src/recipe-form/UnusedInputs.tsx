import type { RecipeDraft } from './draft';
import { usageNotes } from './usage';

/**
 * What the steps leave unused or use twice (#484): each ingredient, and each step but the last,
 * should be used once, or in parts that make the whole. Named for the cook to settle before saving.
 * Not a live region: it changes with every tick, and is read where it stands. Nothing when all is
 * well.
 */
export function UnusedInputs({
  draft,
  name,
}: {
  draft: Pick<RecipeDraft, 'lines' | 'steps'>;
  /** A line by its key, as the steps' "Uses" lists name it; null for a blank one. */
  name: (lineKey: string) => string | null;
}) {
  const notes = usageNotes(draft, name);
  if (notes.length === 0) return null;
  return (
    <ul
      className="unused-inputs notice notice-warning"
      aria-label="How the steps use the ingredients"
    >
      {notes.map((note, index) => (
        // Two lines of one name can give the same note: its place keeps them apart.
        <li key={`${index}:${note}`}>{note}</li>
      ))}
    </ul>
  );
}
