import { describe, expect, it } from 'vitest';
import { emptyLine, type LineDraft } from './draft';
import { headedLines, moveLine, nameGroup, passHeading, removeHeading } from './groups';

const line = (key: string, groupLabel = ''): LineDraft => ({ ...emptyLine(), key, groupLabel });
const words = (lines: readonly LineDraft[]) => lines.map((l) => `${l.key}:${l.groupLabel}`);
const none = new Set<string>();

/** a, b in Cake; c, d in Icing. */
const cake = [line('a', 'Cake'), line('b', 'Cake'), line('c', 'Icing'), line('d', 'Icing')];

describe('headedLines', () => {
  it('puts a heading where the group changes, and none above lines in no group', () => {
    expect([...headedLines(cake, none)]).toEqual(['a', 'c']);
    expect([...headedLines([line('a'), line('b')], none)]).toEqual([]);
  });

  it('marks where a group ends too, and ignores spaces round a label', () => {
    const lines = [line('a', 'Cake'), line('b', 'Cake '), line('c')];
    expect([...headedLines(lines, none)]).toEqual(['a', 'c']);
  });

  it('keeps a heading being typed, blank or the same as the one above it', () => {
    const lines = [line('a', 'Cake'), line('b', 'Cake'), line('c')];
    expect([...headedLines(lines, new Set(['b']))]).toEqual(['a', 'b', 'c']);
  });
});

describe('nameGroup', () => {
  it('names every line under the heading, and no other', () => {
    expect(words(nameGroup(cake, 'c', 'Glaze', new Set(['a', 'c'])))).toEqual([
      'a:Cake',
      'b:Cake',
      'c:Glaze',
      'd:Glaze',
    ]);
  });
});

describe('removeHeading', () => {
  it('gives its lines to the group above, or to none', () => {
    const heads = new Set(['a', 'c']);
    expect(words(removeHeading(cake, 'c', heads))).toEqual([
      'a:Cake',
      'b:Cake',
      'c:Cake',
      'd:Cake',
    ]);
    expect(words(removeHeading(cake, 'a', heads))).toEqual(['a:', 'b:', 'c:Icing', 'd:Icing']);
  });
});

describe('moveLine', () => {
  it('swaps two lines of one group', () => {
    const moved = moveLine(cake, 1, -1, none);
    expect(words(moved.lines)).toEqual(['b:Cake', 'a:Cake', 'c:Icing', 'd:Icing']);
    expect(moved.joined).toBeNull();
  });

  it('takes a line past a heading into the group on its other side, in its place', () => {
    const up = moveLine(cake, 2, -1, none);
    expect(words(up.lines)).toEqual(['a:Cake', 'b:Cake', 'c:Cake', 'd:Icing']);
    expect(up.joined).toBe('Cake');

    const down = moveLine(cake, 1, 1, none);
    expect(words(down.lines)).toEqual(['a:Cake', 'b:Icing', 'c:Icing', 'd:Icing']);
    expect(down.joined).toBe('Icing');
  });

  it('keeps a heading not named yet where it stands', () => {
    const lines = [line('a'), line('b'), line('c')];
    // The heading is above b: b moved up leaves it above c; a moved down takes it.
    const up = moveLine(lines, 1, -1, new Set(['b']));
    expect([words(up.lines), [...up.added]]).toEqual([['a:', 'b:', 'c:'], ['c']]);
    const down = moveLine(lines, 0, 1, new Set(['b']));
    expect([words(down.lines), [...down.added]]).toEqual([['a:', 'b:', 'c:'], ['a']]);
    // Within its group, the heading stays above whichever line is first.
    const within = moveLine(lines, 2, -1, new Set(['b']));
    expect([words(within.lines), [...within.added]]).toEqual([['a:', 'c:', 'b:'], ['c']]);
  });
});

describe('passHeading', () => {
  it('hands a removed line’s heading to the next line of its group', () => {
    const lines = [line('a'), line('b'), line('c')];
    expect([...passHeading(lines, 'b', new Set(['b']))]).toEqual(['c']);
    expect([...passHeading(lines, 'c', new Set(['c']))]).toEqual([]);
    expect([...passHeading(lines, 'b', new Set(['b', 'c']))]).toEqual(['c']);
  });
});
