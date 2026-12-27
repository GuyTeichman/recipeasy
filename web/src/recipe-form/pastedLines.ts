/**
 * Lines pasted into the recipe form (#426): what the server read of them, shown for the cook to
 * check, and the ticked ones added to the draft as ordinary lines. Nothing here fetches.
 */
import type { PastedLineOut } from '../api/generated/recipeasy.schemas';
import { type LineDraft, newKey, type RecipeDraft } from './draft';
import { formLine } from './formLine';

/** One pasted line as the preview shows it. */
export interface PastedLine {
  key: string;
  /** The line as written. */
  text: string;
  /** The form's line for it, keyed by `key`; null for a line that could not be read. */
  line: LineDraft | null;
  /** For a line read but matched to no ingredient, its name as written: to choose or create. */
  unmatched: string | null;
}

/** The server's reading of pasted lines as the preview's lines, in order. */
export function previewLines(read: readonly PastedLineOut[]): PastedLine[] {
  return read.map(({ line, ingredient_name }) => {
    const key = newKey();
    if (line.status === 'unparsed') return { key, text: line.text, line: null, unmatched: null };
    // A match is taken only with its name: an ingredient deleted since is no match.
    const item =
      line.ingredient_id && ingredient_name
        ? { kind: 'ingredient' as const, id: line.ingredient_id, name: ingredient_name }
        : null;
    return {
      key,
      text: line.text,
      line: { key, ...formLine(line, item) },
      unmatched: item === null ? (line.name ?? line.text) : null,
    };
  });
}

/** The draft with the ticked lines that were read added after its last line, in that line's group. */
export function addPasted(
  draft: RecipeDraft,
  items: readonly PastedLine[],
  ticked: ReadonlySet<string>,
): RecipeDraft {
  const groupLabel = draft.lines.at(-1)?.groupLabel ?? '';
  const added = items.flatMap(({ key, line }) =>
    line !== null && ticked.has(key) ? [{ ...line, groupLabel }] : [],
  );
  return { ...draft, lines: [...draft.lines, ...added] };
}
