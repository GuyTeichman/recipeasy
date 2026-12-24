import { describe, expect, it } from 'vitest';
import { emptyLine, type LineDraft } from './draft';
import {
  headedLines,
  lineGroups,
  moveLine,
  nameGroup,
  removeHeading,
  settleHeading,
} from './groups';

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

describe('lineGroups', () => {
  it('parts the lines at each heading, the first ones having none', () => {
    const keys = (heads: string[]) =>
      lineGroups(cake, new Set(heads)).map((group) => group.map((l) => l.key).join(''));
    expect(keys(['a', 'c'])).toEqual(['ab', 'cd']);
    expect(keys(['c'])).toEqual(['ab', 'cd']);
    expect(keys([])).toEqual(['abcd']);
    expect(lineGroups([], none)).toEqual([]);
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
    const moved = moveLine(cake, 1, -1);
    expect(words(moved.lines)).toEqual(['b:Cake', 'a:Cake', 'c:Icing', 'd:Icing']);
    expect(moved.joined).toBeNull();
  });

  it('takes a line past a heading into the group on its other side, in its place', () => {
    const up = moveLine(cake, 2, -1);
    expect(words(up.lines)).toEqual(['a:Cake', 'b:Cake', 'c:Cake', 'd:Icing']);
    expect(up.joined).toBe('Cake');

    const down = moveLine(cake, 1, 1);
    expect(words(down.lines)).toEqual(['a:Cake', 'b:Icing', 'c:Icing', 'd:Icing']);
    expect(down.joined).toBe('Icing');
  });
});

describe('settleHeading', () => {
  /** What leaving the heading above `key` does, once it reads `name`; it read `from` before. */
  const left = (lines: LineDraft[], key: string, name: string, from: string | null = 'Old') => {
    const headed = new Set([...headedLines(lines, none), key]);
    const settled = settleHeading(nameGroup(lines, key, name, headed), { key, from, headed });
    return { ...settled, lines: words(settled.lines) };
  };

  it('keeps a heading with a name of its own', () => {
    expect(left(cake, 'c', 'Glaze')).toEqual({
      lines: ['a:Cake', 'b:Cake', 'c:Glaze', 'd:Glaze'],
      gone: [],
      why: null,
      name: 'Glaze',
    });
  });

  it('gives the lines of a heading left without a name to the group above, or to none', () => {
    expect(left(cake, 'c', ' ')).toEqual({
      lines: ['a:Cake', 'b:Cake', 'c:Cake', 'd:Cake'],
      gone: ['c'],
      why: 'unnamed',
      name: 'Cake',
    });
    expect(left(cake, 'a', '')).toMatchObject({
      lines: ['a:', 'b:', 'c:Icing', 'd:Icing'],
      gone: ['a'],
      name: '',
    });
    // One just added in the middle of a group.
    expect(left(cake, 'd', '', null)).toMatchObject({
      lines: ['a:Cake', 'b:Cake', 'c:Icing', 'd:Icing'],
      gone: ['d'],
      why: 'unnamed',
      name: 'Icing',
    });
  });

  it('makes one group of two in a row with one name, above or below', () => {
    expect(left(cake, 'c', 'Cake ')).toMatchObject({ gone: ['c'], why: 'same', name: 'Cake' });
    expect(left(cake, 'a', 'Icing')).toMatchObject({ gone: ['c'], why: 'same', name: 'Icing' });
    const three = [line('a', 'Cake'), line('b', 'Icing'), line('c', 'Cake')];
    expect(left(three, 'b', 'Cake')).toMatchObject({ gone: ['b', 'c'], why: 'same' });
    expect(left(three, 'b', '')).toMatchObject({ gone: ['b', 'c'], why: 'unnamed' });
  });

  it('leaves the end of a group as it was stored: lines after it that are in none', () => {
    const lines = [line('a', 'Cake'), line('b')];
    expect(left(lines, 'b', '', '')).toEqual({
      lines: ['a:Cake', 'b:'],
      gone: [],
      why: null,
      name: '',
    });
  });
});
