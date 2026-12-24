import { type LineDraft, moveItem } from './draft';

/*
 * Group headings over the ingredient lines. A group is only its lines' labels: a heading stands where
 * the label changes. One the cook just added has no name yet, so the form remembers those by the key
 * of the line under them (`added`); they are not part of the recipe.
 */

type Keys = ReadonlySet<string>;

const label = (line: LineDraft | undefined) => line?.groupLabel.trim() ?? '';

/** The keys of the lines with a heading above them. */
export function headedLines(lines: readonly LineDraft[], added: Keys): Set<string> {
  return new Set(
    lines
      .filter((line, index) => added.has(line.key) || label(line) !== label(lines[index - 1]))
      .map((line) => line.key),
  );
}

/** The keys of the lines under the heading above `key`: down to the next heading. */
export function linesUnder(lines: readonly LineDraft[], key: string, headed: Keys): string[] {
  const start = lines.findIndex((line) => line.key === key);
  const end = lines.findIndex((line, index) => index > start && headed.has(line.key));
  return lines.slice(start, end === -1 ? undefined : end).map((line) => line.key);
}

/** The lines with the group under the heading above `key` named `groupLabel`. */
export function nameGroup(
  lines: readonly LineDraft[],
  key: string,
  groupLabel: string,
  headed: Keys,
): LineDraft[] {
  const under = new Set(linesUnder(lines, key, headed));
  return lines.map((line) => (under.has(line.key) ? { ...line, groupLabel } : line));
}

/** The lines without the heading above `key`: those under it join the group above, if any. */
export function removeHeading(lines: readonly LineDraft[], key: string, headed: Keys): LineDraft[] {
  const above = lines[lines.findIndex((line) => line.key === key) - 1];
  return nameGroup(lines, key, above?.groupLabel ?? '', headed);
}

/** `added` once `from` is no longer first under its heading, and `to`, if any, is. */
function handOver(added: Keys, from: string, to: string | undefined): Keys {
  if (!added.has(from)) return added;
  const next = new Set(added);
  next.delete(from);
  if (to !== undefined) next.add(to);
  return next;
}

/** `added` once the line `key` is removed: the next line of its group is under its heading then. */
export function passHeading(lines: readonly LineDraft[], key: string, added: Keys): Keys {
  const next = linesUnder(lines, key, headedLines(lines, added))[1];
  return handOver(added, key, next);
}

/**
 * One step up or down. Past a heading, the line keeps its place and joins the group on the other
 * side (`joined`, its name); otherwise it changes places with the line there.
 */
export function moveLine(
  lines: readonly LineDraft[],
  index: number,
  delta: -1 | 1,
  added: Keys,
): { lines: LineDraft[]; added: Keys; joined: string | null } {
  const line = lines[index]!;
  const other = lines[index + delta];
  if (other === undefined) return { lines: [...lines], added, joined: null };
  const headed = headedLines(lines, added);
  const [upper, lower] = delta < 0 ? [other, line] : [line, other];
  if (headed.has(lower.key)) {
    const { groupLabel } = other;
    return {
      lines: lines.map((each) => (each === line ? { ...each, groupLabel } : each)),
      added:
        delta < 0
          ? handOver(added, line.key, linesUnder(lines, line.key, headed)[1])
          : handOver(added, other.key, line.key),
      joined: groupLabel.trim(),
    };
  }
  return {
    lines: moveItem(lines, index, delta),
    added: handOver(added, upper.key, lower.key),
    joined: null,
  };
}
