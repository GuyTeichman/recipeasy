/** An ingredient line as the original writes it; `nth`: how many lines before it read the same. */
export interface WrittenLine {
  text: string;
  nth: number;
}

/** Where a line stands in the original's text, however its spaces are laid out there; null if it does not. */
export function findLine(text: string, line: WrittenLine): { start: number; end: number } | null {
  const words = line.text.split(/\s+/).filter(Boolean);
  if (words.length === 0) return null;
  const pattern = words.map((word) => word.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('\\s+');
  // Whole words only: "1 egg" is not in "11 eggs".
  const found = [
    ...text.matchAll(new RegExp(`(?<![\\p{L}\\p{N}])${pattern}(?![\\p{L}\\p{N}])`, 'giu')),
  ];
  const match = found[line.nth] ?? found[0];
  return match === undefined ? null : { start: match.index, end: match.index + match[0].length };
}
