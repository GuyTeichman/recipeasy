import { beforeEach, describe, expect, it, vi } from 'vitest';
import { NONE, part, total } from './fixtures';
import { toBuy } from './format';
import {
  carried,
  cleared,
  EMPTY,
  type Entry,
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

/** Recipes on a list: 'cake', or 'cake x2' for one at twice its scale. */
const on = (...entries: string[]): Entry[] =>
  entries.map((entry) => {
    const [id = '', factor = '1'] = entry.split(' x');
    return { id, factor: Number(factor) };
  });

const where = (marks: typeof EMPTY, items: Markable[], chosen = ['cake']) => {
  const sorted = sortOut(items, marks, 'list', on(...chosen));
  const ids = (of: { ingredient_id: string }[]) => of.map((i) => i.ingredient_id);
  return {
    todo: ids(sorted.todo),
    done: ids(sorted.done),
    home: ids(sorted.home),
    more: [...sorted.more],
  };
};
/** Tick an item that one recipe alone needs. */
const tick = (of: Markable, marks = EMPTY, recipe = 'cake', list = 'list') =>
  toggled(marks, list, on(recipe), of, [of.needs]);
/** Tick butter that several recipes need, each its own grams of it. */
const tickButter = (grams: Record<string, number>) =>
  toggled(
    EMPTY,
    'list',
    on(...Object.keys(grams)),
    butter(Object.values(grams).reduce((sum, one) => sum + one, 0)),
    Object.values(grams).map((g) => (g > 0 ? butter(g).needs : [])),
  );
const now = (marks: typeof EMPTY, ...chosen: string[]) => carried(marks, 'list', on(...chosen));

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
    const ticked = tick(butter(170), EMPTY, 'cake', 'cake');
    expect(where(ticked, [butter(170)])).toMatchObject({ todo: ['butter'], more: [] });
  });

  it('holds a tick only while a recipe it was made for is chosen', () => {
    const cake = tick(butter(170));
    const both = now(cake, 'cake', 'tart');
    expect(both).toBe(cake); // nothing changed, nothing to write
    expect(where(both, [butter(170)], ['cake', 'tart'])).toMatchObject({ done: ['butter'] });
    // The cake off the list: the tart's own butter was never bought, however little it is.
    expect(where(both, [butter(20)], ['tart'])).toMatchObject({ todo: ['butter'], more: [] });
    const tart = now(both, 'tart');
    expect(tart.lists).toEqual({});
    // Forgotten, not only hidden: the cake back next week starts unticked.
    expect(where(tart, [butter(170)], ['tart', 'cake'])).toMatchObject({ todo: ['butter'] });
  });

  it('narrows a tick for two recipes to the one that stays', () => {
    const both = tickButter({ cake: 100, tart: 70 });
    const tart = now(both, 'tart');
    expect(where(tart, [butter(70)], ['tart'])).toMatchObject({ done: ['butter'] });
    expect(where(now(tart, 'cake'), [butter(100)])).toMatchObject({
      todo: ['butter'],
    });
  });

  it('does not cover a new recipe with what was bought for one that left', () => {
    // 200 g for the cake and 100 g for the tart; the cake goes, and a stew needing 200 g comes.
    const ticked = tickButter({ cake: 200, tart: 100 });
    const tart = now(ticked, 'tart');
    expect(where(tart, [butter(100)], ['tart'])).toMatchObject({ done: ['butter'] });
    const stew = now(tart, 'tart', 'stew');
    // 100 + 200 = 300 g is no more than was ticked, but only the tart's 100 g of it is still here.
    const back = { todo: ['butter'], done: [], more: ['butter'] };
    expect(where(stew, [butter(300)], ['tart', 'stew'])).toMatchObject(back);
    expect(where(stew, [butter(101)], ['tart', 'stew'])).toMatchObject(back);
    // Both changes at once, before anything was written, come to the same.
    expect(where(ticked, [butter(300)], ['tart', 'stew'])).toMatchObject(back);
  });

  it('takes the same words for enough only while all it was bought for is there', () => {
    // 1.2 lemons for the cake and 0.8 for the tart: 2 to buy, and still 2 for 2.2.
    const lemons = (need: number) => item('lemon', { 'count piece each': need }, false, '2');
    const ticked = toggled(EMPTY, 'list', on('cake', 'tart'), lemons(2), [
      lemons(1.2).needs,
      lemons(0.8).needs,
    ]);
    expect(where(ticked, [lemons(2.2)], ['cake', 'tart'])).toMatchObject({ done: ['lemon'] });
    // The cake replaced by a stew needing 1.2: "2" again, but 1.2 of them are not bought.
    expect(where(ticked, [lemons(2)], ['tart', 'stew'])).toMatchObject({ todo: ['lemon'] });
  });

  it('tells a recipe from its variant', () => {
    const cake = tickButter({ cake: 200 });
    expect(where(cake, [butter(150)], ['cake_vegan'])).toMatchObject({
      todo: ['butter'],
      more: [],
    });
    expect(now(cake, 'cake_vegan').lists).toEqual({});
    // Both on the list, 200 g and 150 g, and the recipe itself removed: 150 g is left.
    const both = now(tickButter({ cake: 200, cake_vegan: 150 }), 'cake_vegan');
    expect(where(both, [butter(150)], ['cake_vegan'])).toMatchObject({ done: ['butter'] });
    expect(where(both, [butter(151)], ['cake_vegan'])).toMatchObject({ todo: ['butter'] });
  });

  it('tells copies of a recipe apart by their scale', () => {
    // The cake at 1 and at 2: 200 g and 400 g.
    const ticked = tickButter({ cake: 200, 'cake x2': 400 });
    const small = now(ticked, 'cake');
    expect(where(small, [butter(200)], ['cake'])).toMatchObject({ done: ['butter'] });
    expect(where(small, [butter(300)], ['cake', 'stew'])).toMatchObject({ todo: ['butter'] });
    const large = now(ticked, 'cake x2');
    expect(where(large, [butter(400)], ['cake x2'])).toMatchObject({ done: ['butter'] });
    expect(where(large, [butter(401)], ['cake x2', 'stew'])).toMatchObject({ todo: ['butter'] });
    // Which one went cannot be told: the least is taken as bought.
    const either = now(ticked, 'cake x1.5');
    expect(where(either, [butter(300)], ['cake x1.5'])).toMatchObject({ todo: ['butter'] });
  });

  it('knows a copy added after the tick from the one it was made for', () => {
    const added = now(tickButter({ cake: 200 }), 'cake', 'cake x0.5');
    expect(where(added, [butter(300)], ['cake', 'cake x0.5'])).toMatchObject({ todo: ['butter'] });
    // The one it was made for goes: the other's 100 g was never bought.
    const half = now(added, 'cake x0.5');
    expect(where(half, [butter(100)], ['cake x0.5'])).toMatchObject({ todo: ['butter'], more: [] });
    // The other one goes, or a second just like the first: as before it came.
    for (const other of ['cake x0.5', 'cake']) {
      const back = now(now(tickButter({ cake: 200 }), 'cake', other), 'cake');
      expect(where(back, [butter(200)])).toMatchObject({ done: ['butter'] });
    }
  });

  it('follows a recipe through a change of its scale', () => {
    // The first cake halved and the second kept, then the second removed: 200 g were for the first.
    const halved = now(tickButter({ cake: 200, 'cake x2': 400 }), 'cake x0.5', 'cake x2');
    expect(where(halved, [butter(500)], ['cake x0.5', 'cake x2'])).toMatchObject({
      done: ['butter'],
    });
    const first = now(halved, 'cake x0.5');
    expect(where(first, [butter(100)], ['cake x0.5'])).toMatchObject({ done: ['butter'] });
    expect(where(first, [butter(201)], ['cake x0.5', 'stew'])).toMatchObject({ todo: ['butter'] });
  });

  describe('with the same recipe twice at one scale', () => {
    /** Butter ticked for these copies of the cake, 200 g each at its own scale. */
    const tickCopies = (...copies: string[]) => {
      const needed = on(...copies).map(({ factor }) => butter(200 * factor).needs);
      const all = needed.reduce((sum, [need]) => sum + need!.amount, 0);
      return toggled(EMPTY, 'list', on(...copies), butter(all), needed);
    };
    const ticked = { todo: [], done: ['butter'], more: [] };
    const short = { todo: ['butter'], done: [], more: ['butter'] };

    it('keeps one bought for both ticked when either goes, for its own amount alone', () => {
      const both = tickCopies('cake', 'cake');
      expect(where(both, [butter(400)], ['cake', 'cake'])).toMatchObject(ticked);
      const one = now(both, 'cake');
      expect(where(one, [butter(200)], ['cake'])).toMatchObject(ticked);
      // The other's 200 g left with it: not there for a stew, nor for the copy added again.
      expect(where(now(one, 'cake', 'stew'), [butter(201)], ['cake', 'stew'])).toMatchObject(short);
      expect(where(now(one, 'cake', 'cake'), [butter(400)], ['cake', 'cake'])).toMatchObject(short);
    });

    it('asks for what a copy added after the tick needs, and no more once either goes', () => {
      const added = now(tickCopies('cake'), 'cake', 'cake');
      expect(where(added, [butter(400)], ['cake', 'cake'])).toMatchObject(short);
      const one = now(added, 'cake');
      expect(where(one, [butter(200)], ['cake'])).toMatchObject(ticked);
      expect(where(now(one, 'cake', 'stew'), [butter(201)], ['cake', 'stew'])).toMatchObject(short);
    });

    it('covers both once ticked again for both', () => {
      const added = now(tickCopies('cake'), 'cake', 'cake');
      const again = toggled(added, 'list', on('cake', 'cake'), butter(400), [
        butter(200).needs,
        butter(200).needs,
      ]);
      expect(where(again, [butter(400)], ['cake', 'cake'])).toMatchObject(ticked);
      expect(where(now(again, 'cake'), [butter(200)], ['cake'])).toMatchObject(ticked);
    });

    it('knows the copy that was bought for from the other through a change of its scale', () => {
      // 200 g bought for the first, a second added, the first halved: 100 g of it are for that one.
      const halved = now(now(tickCopies('cake'), 'cake', 'cake'), 'cake x0.5', 'cake');
      expect(where(halved, [butter(300)], ['cake x0.5', 'cake'])).toMatchObject(short);
      // The second goes: the first was bought for.
      const first = now(halved, 'cake x0.5');
      expect(where(first, [butter(100)], ['cake x0.5'])).toMatchObject(ticked);
      // The first goes: nothing was bought for the second.
      expect(now(halved, 'cake').lists).toEqual({});
    });

    it('knows it through the scales passed on the way, the other copy’s included', () => {
      // Bought at 2 (400 g), the other at 1 added since; the first typed over 1 on its way to 1.5.
      const added = now(tickCopies('cake x2'), 'cake x2', 'cake');
      const typed = now(now(added, 'cake', 'cake'), 'cake x1.5', 'cake');
      const first = now(typed, 'cake x1.5');
      expect(where(first, [butter(300)], ['cake x1.5'])).toMatchObject(ticked);
      expect(now(typed, 'cake').lists).toEqual({});
    });
  });

  it('clears the ticks of one list, not what is at home', () => {
    let marks = tick(butter(170));
    marks = tick(butter(50), marks, 'tart', 'other');
    marks = withHome(marks, 'list', item('flour', { g: 1 }), true);
    marks = cleared(marks, 'list');
    expect(Object.keys(marks.lists)).toEqual(['other']);
    expect(marks.home).toEqual({ flour: true });
  });

  it('keeps the lists ticked last, a bounded number', () => {
    let marks = EMPTY;
    for (let i = 0; i < MAX_LISTS; i += 1) marks = tick(butter(1), marks, 'x', `r${i}`);
    marks = tick(salt, marks, 'x', 'r0'); // used again: now the newest
    marks = tick(butter(1), marks, 'x', 'new');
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
  const TICK = {
    bought: [{ id: 'cake', factor: 1, needs: { g: 170 } }],
    buy: toBuy(butter(170)),
  };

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
    '{"lists":{"list":{"butter":{"bought":"cake","buy":"170 g"}}}}',
    '{"lists":{"list":{"butter":{"bought":[],"buy":"170 g"}}}}',
    '{"lists":{"list":{"butter":{"bought":[{"id":"cake","factor":1,"needs":{"g":"170"}}],"buy":"170 g"},"egg":4}},"home":{"x":"yes"}}',
    '{"lists":{"list":{"butter":{"bought":[{"id":"cake","needs":{"g":170}}],"buy":"170 g"}}}}',
    '{"lists":{"list":{"butter":{"bought":[{"id":"cake","factor":1,"needs":{"g":170}}]}}}}',
  ])('starts empty from %s', (stored) => {
    localStorage.setItem(MARKS_KEY, stored);
    expect(loadMarks()).toEqual(EMPTY);
  });

  it('keeps what can be read beside what cannot', () => {
    const lists = { list: { egg: 4, butter: TICK }, bad: 1 };
    localStorage.setItem(MARKS_KEY, JSON.stringify({ lists, home: { a: true, b: 2 } }));
    expect(loadMarks()).toEqual({ lists: { list: { butter: TICK } }, home: { a: true } });
  });

  it('forgets a tick that does not say what each recipe needed, not what is at home', () => {
    // As kept before: 300 g for the cake and the tart, but not how much of it was for which.
    const old = { recipes: ['cake', 'tart'], needs: { g: 300 }, buy: toBuy(butter(300)) };
    localStorage.setItem(
      MARKS_KEY,
      JSON.stringify({ lists: { list: { butter: old } }, home: { salt: false } }),
    );
    const marks = loadMarks()!;
    expect(marks).toEqual({ lists: {}, home: { salt: false } });
    expect(where(marks, [butter(300)], ['cake', 'tart'])).toMatchObject({ todo: ['butter'] });
  });

  it('reads back a tick some of whose recipes have left', () => {
    const marks = now(tickButter({ cake: 200, tart: 100 }), 'tart');
    saveMarks(marks);
    expect(loadMarks()).toEqual(marks);
    expect(where(loadMarks()!, [butter(100)], ['tart'])).toMatchObject({ done: ['butter'] });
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
