import { type LineDraft, moveItem } from './draft';

/*
 * Group headings over the ingredient lines. A group is only its lines' labels: a heading stands where
 * the label changes. One being named may be blank, or read as its neighbour does, on the way: the
 * form keeps those headings by the key of the line under them (`kept`), until the cook leaves it
 * (`settleHeading`). So no heading stays that saving the recipe would lose.
 */

type Keys = ReadonlySet<string>;

const label = (line: LineDraft | undefined) => line?.groupLabel.trim() ?? '';

/** The keys of the lines with a heading above them. */
export function headedLines(lines: readonly LineDraft[], kept: Keys): Set<string> {
  return new Set(
    lines
      .filter((line, index) => kept.has(line.key) || label(line) !== label(lines[index - 1]))
      .map((line) => line.key),
  );
}

/** The lines parted before each of `starts`, a list for each group; the first may have no heading. */
export function lineGroups(lines: readonly LineDraft[], starts: Keys): LineDraft[][] {
  const groups: LineDraft[][] = [];
  for (const line of lines) {
    if (groups.length === 0 || starts.has(line.key)) groups.push([]);
    groups.at(-1)!.push(line);
  }
  return groups;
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

/** A heading being named: above which line, its name before (null for a new one), and those shown. */
export interface Naming {
  key: string;
  from: string | null;
  headed: Keys;
}

/** What became of a heading once left. */
export interface Settled {
  lines: LineDraft[];
  /** The lines whose headings are gone. */
  gone: string[];
  /** Why, if any is: it was left without a name, or one next to it has the same. */
  why: 'unnamed' | 'same' | null;
  /** The name of the group its lines are in now. */
  name: string;
}

/**
 * What leaving a heading makes of it. Without a name it goes, and its lines join the group above, or
 * none; with the name of the heading above or below, the two are one, as they would be once saved.
 * Lines in no group after a group are stored so: their blank heading, not touched, stays.
 */
export function settleHeading(lines: readonly LineDraft[], naming: Naming): Settled {
  const { key, from, headed } = naming;
  const start = lines.findIndex((line) => line.key === key);
  const named = label(lines[start]);
  if (start === -1 || (named === '' && from?.trim() === ''))
    return { lines: [...lines], gone: [], why: null, name: named };
  const next = named === '' ? removeHeading(lines, key, headed) : [...lines];
  const name = label(next[start]);
  const below = next[start + linesUnder(lines, key, headed).length];
  const gone = [
    ...(named === '' || (start > 0 && label(next[start - 1]) === name) ? [key] : []),
    ...(below !== undefined && label(below) === name ? [below.key] : []),
  ];
  return {
    lines: next,
    gone,
    why: named === '' ? 'unnamed' : gone.length > 0 ? 'same' : null,
    name,
  };
}

/**
 * One step up or down. Past a heading, the line keeps its place and joins the group on the other
 * side (`joined`, its name); otherwise it changes places with the line there.
 */
export function moveLine(
  lines: readonly LineDraft[],
  index: number,
  delta: -1 | 1,
): { lines: LineDraft[]; joined: string | null } {
  const line = lines[index]!;
  const other = lines[index + delta];
  if (other === undefined || label(other) === label(line))
    return { lines: moveItem(lines, index, delta), joined: null };
  const { groupLabel } = other;
  return {
    lines: lines.map((each) => (each === line ? { ...each, groupLabel } : each)),
    joined: groupLabel.trim(),
  };
}
