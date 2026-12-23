import { beforeEach, describe, expect, it, vi } from 'vitest';
import { NONE, part, total } from './fixtures';
import { toBuy } from './format';
import {
  carried,
  cleared,
  EMPTY,
  loadMarks,
  MARKS_KEY,
  type Markable,
  MAX_LISTS,
  saveMarks,
  sortOut,
  toggled,
  withHome,
} from './marks';

/** An item needing amounts, its row reading `buy` (what its grams come to, unless a test says). */
const item = (
  id: string,
  needs: Record<string, number>,
  staple = false,
  buy?: string,
): Markable => ({
  ingredient_id: id,
  staple,
  needs: Object.entries(needs).map(([what, amount]) => ({ what, amount })),
  required: { totals: [total({ text: buy ?? `${Object.values(needs)[0]} g` })], others: [] },
  optional: NONE,
});
const butter = (grams: number) => item('butter', { g: grams });
const salt = item('salt', { 'word pinch': 1 }, true, '1 pinch');

const where = (marks: typeof EMPTY, items: Markable[], chosen = ['cake']) => {
  const sorted = sortOut(items, marks, 'list', chosen);
  const ids = (of: { ingredient_id: string }[]) => of.map((i) => i.ingredient_id);
  return {
    todo: ids(sorted.todo),
    done: ids(sorted.done),
    home: ids(sorted.home),
    more: [...sorted.more],
  };
};
const tick = (of: Markable, marks = EMPTY, recipes = ['cake'], list = 'list') =>
  toggled(marks, list, recipes, of, recipes);

beforeEach(() => localStorage.clear());

describe('ticks', () => {
  it('puts a ticked item in the basket, and back', () => {
    const ticked = tick(butter(170));
    expect(where(ticked, [butter(170)])).toEqual({
      todo: [],
      done: ['butter'],
      home: [],
      more: [],
    });
    const back = tick(butter(170), ticked);
    expect(where(back, [butter(170)])).toEqual({ todo: ['butter'], done: [], home: [], more: [] });
    expect(back.lists).toEqual({}); // nothing kept for a list with no ticks
  });

  it('brings an item back when more of it is needed than was ticked, never for less', () => {
    const ticked = tick(butter(170));
    expect(where(ticked, [butter(171)])).toMatchObject({ todo: ['butter'], more: ['butter'] });
    expect(where(ticked, [butter(100)])).toMatchObject({ done: ['butter'], more: [] });
    // Ticked again, it is ticked at the new amount.
    const again = tick(butter(340), ticked);
    expect(where(again, [butter(340)])).toMatchObject({ done: ['butter'], more: [] });
  });

  it('does not take float noise for more', () => {
    const ticked = tick(butter(0.3));
    expect(where(ticked, [butter(0.1 + 0.2)])).toMatchObject({ done: ['butter'] });
  });

  it('brings an item back for a kind of amount it was not ticked at', () => {
    const ticked = tick(butter(170));
    const withLine = item('butter', { g: 170, 'line Sample tart: to taste': 1 });
    expect(where(ticked, [withLine])).toMatchObject({ todo: ['butter'], more: ['butter'] });
  });

  it('keeps a tick while what to buy is the same, though a little more is needed', () => {
    const lemons = (need: number, buy: string) =>
      item('lemon', { 'count piece each': need }, false, buy);
    const ticked = tick(lemons(2, '2'));
    expect(where(ticked, [lemons(2.2, '2')])).toMatchObject({ done: ['lemon'], more: [] });
    expect(where(ticked, [lemons(2.4, '3')])).toMatchObject({ todo: ['lemon'], more: ['lemon'] });
    // The same words with another unsummed line, or a new kind of amount, are not the same.
    const taste = part({ excluded: 'sub_recipe_amount_unknown', recipe_title: 'Sample tart' });
    const more = { ...lemons(2, '2'), required: { ...lemons(2, '2').required, others: [taste] } };
    more.needs = [...more.needs, { what: 'line Sample tart: ', amount: 1 }];
    expect(where(ticked, [more])).toMatchObject({ todo: ['lemon'], more: ['lemon'] });
    const twice = { ...more, required: { ...more.required, others: [taste, taste] } };
    twice.needs = [more.needs[0]!, { what: 'line Sample tart: ', amount: 2 }];
    expect(where(tick(more), [twice])).toMatchObject({ todo: ['lemon'] });
  });

  it('keeps each list its own ticks', () => {
    const ticked = tick(butter(170), EMPTY, ['cake'], 'cake');
    expect(where(ticked, [butter(170)])).toMatchObject({ todo: ['butter'], more: [] });
  });

  it('holds a tick only while a recipe it was made for is chosen', () => {
    const cake = tick(butter(170));
    const both = carried(cake, 'list', ['cake', 'tart']);
    expect(both).toBe(cake); // nothing changed, nothing to write
    expect(where(both, [butter(170)], ['cake', 'tart'])).toMatchObject({ done: ['butter'] });
    // The cake off the list: the tart's own butter was never bought, however little it is.
    expect(where(both, [butter(20)], ['tart'])).toMatchObject({ todo: ['butter'], more: [] });
    const tart = carried(both, 'list', ['tart']);
    expect(tart.lists).toEqual({});
    // Forgotten, not only hidden: the cake back next week starts unticked.
    expect(where(tart, [butter(170)], ['tart', 'cake'])).toMatchObject({ todo: ['butter'] });
  });

  it('narrows a tick for two recipes to the one that stays', () => {
    const both = tick(butter(170), EMPTY, ['cake', 'tart']);
    const tart = carried(both, 'list', ['tart']);
    expect(where(tart, [butter(70)], ['tart'])).toMatchObject({ done: ['butter'] });
    expect(where(carried(tart, 'list', ['cake']), [butter(100)])).toMatchObject({
      todo: ['butter'],
    });
  });

  it('clears the ticks of one list, not what is at home', () => {
    let marks = tick(butter(170));
    marks = tick(butter(50), marks, ['tart'], 'other');
    marks = withHome(marks, 'list', item('flour', { g: 1 }), true);
    marks = cleared(marks, 'list');
    expect(Object.keys(marks.lists)).toEqual(['other']);
    expect(marks.home).toEqual({ flour: true });
  });

  it('keeps the lists ticked last, a bounded number', () => {
    let marks = EMPTY;
    for (let i = 0; i < MAX_LISTS; i += 1) marks = tick(butter(1), marks, ['x'], `r${i}`);
    marks = tick(salt, marks, ['x'], 'r0'); // used again: now the newest
    marks = tick(butter(1), marks, ['x'], 'new');
    expect(Object.keys(marks.lists)).toHaveLength(MAX_LISTS);
    expect(Object.keys(marks.lists)).toContain('r0');
    expect(Object.keys(marks.lists)).not.toContain('r1');
  });
});

describe('at home', () => {
  it('starts with the staples, and moves any item there and back', () => {
    expect(where(EMPTY, [butter(170), salt])).toMatchObject({ todo: ['butter'], home: ['salt'] });
    const moved = withHome(EMPTY, 'list', butter(170), true);
    expect(where(moved, [butter(500), salt])).toMatchObject({ todo: [], home: ['butter', 'salt'] });
    const bought = withHome(moved, 'list', salt, false);
    expect(where(bought, [butter(170), salt])).toMatchObject({ todo: ['salt'], home: ['butter'] });
    // Back to what it starts as: nothing kept.
    expect(withHome(bought, 'list', salt, true).home).toEqual({ butter: true });
  });

  it('comes back unticked', () => {
    const ticked = tick(butter(170));
    const away = withHome(ticked, 'list', butter(170), true);
    const back = withHome(away, 'list', butter(170), false);
    expect(where(back, [butter(170)])).toMatchObject({ todo: ['butter'], more: [] });
  });
});

describe('what the device remembers', () => {
  const TICK = { recipes: ['cake'], needs: { g: 170 }, buy: toBuy(butter(170)) };

  it('reads back what it saved', () => {
    const marks = withHome(tick(butter(170)), 'list', salt, false);
    expect(saveMarks(marks)).toBe(true);
    expect(loadMarks()).toEqual({
      lists: { list: { butter: TICK } },
      home: { salt: false },
    });
  });

  it.each([
    'not json',
    'null',
    '[]',
    '7',
    '{"lists":[],"home":3}',
    '{"lists":{"list":{"butter":{"recipes":"cake","needs":{"g":170},"buy":"170 g"}}}}',
    '{"lists":{"list":{"butter":{"recipes":["cake"],"needs":{"g":"170"},"buy":"170 g"},"egg":4}},"home":{"x":"yes"}}',
    '{"lists":{"list":{"butter":{"recipes":["cake"],"needs":{"g":170}}}}}',
  ])('starts empty from %s', (stored) => {
    localStorage.setItem(MARKS_KEY, stored);
    expect(loadMarks()).toEqual(EMPTY);
  });

  it('keeps what can be read beside what cannot', () => {
    const lists = { list: { egg: 4, butter: TICK }, bad: 1 };
    localStorage.setItem(MARKS_KEY, JSON.stringify({ lists, home: { a: true, b: 2 } }));
    expect(loadMarks()).toEqual({ lists: { list: { butter: TICK } }, home: { a: true } });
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
