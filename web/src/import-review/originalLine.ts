/** An ingredient line as the original writes it; `nth`: how many lines before it read the same. */
export interface WrittenLine {
  text: string;
  nth: number;
}

/** Every place a line stands in a text, however its spaces are laid out there, in order. */
function matches(text: string, line: WrittenLine): { start: number; end: number }[] {
  const words = line.text.split(/\s+/).filter(Boolean);
  if (words.length === 0) return [];
  const pattern = words.map((word) => word.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('\\s+');
  // Whole words only: "1 egg" is not in "11 eggs".
  return [
    ...text.matchAll(new RegExp(`(?<![\\p{L}\\p{N}])${pattern}(?![\\p{L}\\p{N}])`, 'giu')),
  ].map((match) => ({ start: match.index, end: match.index + match[0].length }));
}

/** Where a line stands in the original's text, however its spaces are laid out there; null if it does not. */
export function findLine(text: string, line: WrittenLine): { start: number; end: number } | null {
  const found = matches(text, line);
  return found[line.nth] ?? found[0] ?? null;
}

/**
 * Where a line stands on a PDF's pages (#344): the page (from 0) and its place in that page's
 * text, counting the lines that read the same across all the pages; null if on none.
 */
export function findLineOnPages(
  pages: readonly string[],
  line: WrittenLine,
): { page: number; start: number; end: number } | null {
  const found = pages.flatMap((text, page) => matches(text, line).map((at) => ({ page, ...at })));
  return found[line.nth] ?? found[0] ?? null;
}
