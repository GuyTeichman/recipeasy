import { beforeEach, describe, expect, it, vi } from 'vitest';
import {
  carried,
  cleared,
  EMPTY,
  loadMarks,
  MARKS_KEY,
  MAX_LISTS,
  saveMarks,
  sortOut,
  ticksOf,
  toggled,
  withHome,
} from './marks';

const item = (id: string, needs: Record<string, number>, staple = false) => ({
  ingredient_id: id,
  staple,
  needs: Object.entries(needs).map(([what, amount]) => ({ what, amount })),
});
const butter = (grams: number) => item('butter', { g: grams });
const salt = item('salt', { 'word pinch': 1 }, true);

const where = (marks: typeof EMPTY, items: ReturnType<typeof item>[], recipes = ['cake']) => {
  const sorted = sortOut(items, marks, 'list', recipes);
  const ids = (of: { ingredient_id: string }[]) => of.map((i) => i.ingredient_id);
  return {
    todo: ids(sorted.todo),
    done: ids(sorted.done),
    home: ids(sorted.home),
    more: [...sorted.more],
  };
};

beforeEach(() => localStorage.clear());

describe('ticks', () => {
  it('puts a ticked item in the basket, and back', () => {
    const ticked = toggled(EMPTY, 'list', ['cake'], butter(170));
    expect(where(ticked, [butter(170)])).toEqual({
      todo: [],
      done: ['butter'],
      home: [],
      more: [],
    });
    const back = toggled(ticked, 'list', ['cake'], butter(170));
    expect(where(back, [butter(170)])).toEqual({ todo: ['butter'], done: [], home: [], more: [] });
    expect(back.lists).toEqual({}); // nothing kept for a list with no ticks
  });

  it('brings an item back when more of it is needed than was ticked, never for less', () => {
    const ticked = toggled(EMPTY, 'list', ['cake'], butter(170));
    expect(where(ticked, [butter(171)])).toMatchObject({ todo: ['butter'], more: ['butter'] });
    expect(where(ticked, [butter(100)])).toMatchObject({ done: ['butter'], more: [] });
    // Ticked again, it is ticked at the new amount.
    const again = toggled(ticked, 'list', ['cake'], butter(340));
    expect(where(again, [butter(340)])).toMatchObject({ done: ['butter'], more: [] });
  });

  it('does not take float noise for more', () => {
    const ticked = toggled(EMPTY, 'list', ['cake'], butter(0.3));
    expect(where(ticked, [butter(0.1 + 0.2)])).toMatchObject({ done: ['butter'] });
  });

  it('brings an item back for a kind of amount it was not ticked at', () => {
    const ticked = toggled(EMPTY, 'list', ['cake'], butter(170));
    const withLine = item('butter', { g: 170, 'line Sample tart: to taste': 1 });
    expect(where(ticked, [withLine])).toMatchObject({ todo: ['butter'], more: ['butter'] });
  });

  it('keeps each list its own ticks', () => {
    const ticked = toggled(EMPTY, 'list', ['cake'], butter(170));
    expect(ticksOf(ticked, 'cake', ['cake'])).toEqual({});
    expect(ticksOf(ticked, 'list', ['cake'])).toEqual({ butter: { g: 170 } });
  });

  it('carries ticks while the selection keeps a recipe, and drops them for a list of others', () => {
    const ticked = toggled(EMPTY, 'list', ['cake'], butter(170));
    const both = carried(ticked, 'list', ['cake', 'tart']);
    const tart = carried(both, 'list', ['tart']);
    expect(ticksOf(tart, 'list', ['tart'])).toEqual({ butter: { g: 170 } });
    // Never through the tart: a new list.
    expect(ticksOf(ticked, 'list', ['tart'])).toEqual({});
    expect(carried(ticked, 'list', ['tart']).lists).toEqual({});
    expect(carried(both, 'list', ['tart', 'cake'])).not.toBe(both);
    expect(carried(both, 'list', ['cake', 'tart'])).toBe(both); // nothing changed, nothing to write
  });

  it('clears the ticks of one list, not what is at home', () => {
    let marks = toggled(EMPTY, 'list', ['cake'], butter(170));
    marks = toggled(marks, 'other', ['tart'], butter(50));
    marks = withHome(marks, 'list', ['cake'], item('flour', { g: 1 }), true);
    marks = cleared(marks, 'list');
    expect(Object.keys(marks.lists)).toEqual(['other']);
    expect(marks.home).toEqual({ flour: true });
  });

  it('keeps the lists ticked last, a bounded number', () => {
    let marks = EMPTY;
    for (let i = 0; i < MAX_LISTS; i += 1) marks = toggled(marks, `r${i}`, ['x'], butter(1));
    marks = toggled(marks, 'r0', ['x'], salt); // used again: now the newest
    marks = toggled(marks, 'new', ['x'], butter(1));
    expect(Object.keys(marks.lists)).toHaveLength(MAX_LISTS);
    expect(Object.keys(marks.lists)).toContain('r0');
    expect(Object.keys(marks.lists)).not.toContain('r1');
  });
});

describe('at home', () => {
  it('starts with the staples, and moves any item there and back', () => {
    expect(where(EMPTY, [butter(170), salt])).toMatchObject({ todo: ['butter'], home: ['salt'] });
    const moved = withHome(EMPTY, 'list', ['cake'], butter(170), true);
    expect(where(moved, [butter(500), salt])).toMatchObject({ todo: [], home: ['butter', 'salt'] });
    const bought = withHome(moved, 'list', ['cake'], salt, false);
    expect(where(bought, [butter(170), salt])).toMatchObject({ todo: ['salt'], home: ['butter'] });
    // Back to what it starts as: nothing kept.
    expect(withHome(bought, 'list', ['cake'], salt, true).home).toEqual({ butter: true });
  });

  it('comes back unticked', () => {
    const ticked = toggled(EMPTY, 'list', ['cake'], butter(170));
    const away = withHome(ticked, 'list', ['cake'], butter(170), true);
    const back = withHome(away, 'list', ['cake'], butter(170), false);
    expect(where(back, [butter(170)])).toMatchObject({ todo: ['butter'], more: [] });
  });
});

describe('what the device remembers', () => {
  it('reads back what it saved', () => {
    const marks = withHome(
      toggled(EMPTY, 'list', ['cake'], butter(170)),
      'list',
      ['cake'],
      salt,
      false,
    );
    expect(saveMarks(marks)).toBe(true);
    expect(loadMarks()).toEqual({
      lists: { list: { recipes: ['cake'], ticks: { butter: { g: 170 } } } },
      home: { salt: false },
    });
  });

  it.each([
    'not json',
    'null',
    '[]',
    '7',
    '{"lists":[],"home":3}',
    '{"lists":{"list":{"recipes":"cake","ticks":{}}}}',
    '{"lists":{"list":{"recipes":["cake"],"ticks":{"butter":{"g":"170"},"egg":4}}},"home":{"x":"yes"}}',
  ])('starts empty from %s', (stored) => {
    localStorage.setItem(MARKS_KEY, stored);
    expect(loadMarks()).toEqual(EMPTY);
  });

  it('keeps what can be read beside what cannot', () => {
    localStorage.setItem(
      MARKS_KEY,
      '{"lists":{"list":{"recipes":["cake"],"ticks":{"egg":4,"butter":{"g":170}}},"bad":1},"home":{"a":true,"b":2}}',
    );
    expect(loadMarks()).toEqual({
      lists: { list: { recipes: ['cake'], ticks: { butter: { g: 170 } } } },
      home: { a: true },
    });
  });

  it('says when storage is off', () => {
    const broken = () => {
      throw new Error('denied');
    };
    vi.stubGlobal('localStorage', { getItem: broken, setItem: broken });
    expect(loadMarks()).toBeNull();
    expect(saveMarks(EMPTY)).toBe(false);
    vi.unstubAllGlobals();
  });
});
