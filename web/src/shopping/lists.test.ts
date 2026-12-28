import { beforeEach, describe, expect, it } from 'vitest';
import {
  addToList,
  CHOSEN_KEY,
  forgetLists,
  loadChosen,
  loadMyList,
  myMark,
  placeOf,
  saveChosen,
  takeLink,
  undoAdd,
  undoTake,
} from './lists';
import { type Chosen, encodeChosen, MAX_CHOSEN } from './selection';

const id = (n: number) => `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`;
const recipe = (n: number): Chosen => ({ recipeId: id(n), variantId: null, scale: null });
const cake = recipe(1);
const tart = recipe(2);
const dip: Chosen = { recipeId: id(3), variantId: null, scale: { kind: 'factor', value: 2 } };

beforeEach(forgetLists);

describe('my list', () => {
  it('is what was saved last', () => {
    expect(loadChosen()).toEqual([]);
    saveChosen([cake, dip]);
    expect(loadChosen()).toEqual([cake, dip]);
    saveChosen([]);
    expect(loadChosen()).toEqual([]);
  });

  it('is read from what earlier versions kept, and never where unreadable', () => {
    localStorage.setItem(CHOSEN_KEY, JSON.stringify(['nonsense', encodeChosen(dip)]));
    expect(loadChosen()).toEqual([dip]);
    addToList(cake);
    expect(loadChosen()).toEqual([dip, cake]);
    localStorage.setItem(CHOSEN_KEY, '{not json');
    expect(loadChosen()).toEqual([]);
    localStorage.setItem(CHOSEN_KEY, '{"current":"a","kept":{"a":{"chosen":7}}}');
    expect(loadChosen()).toEqual([]);
  });

  it('is the current one of the lists kept before #472, and the others go once it changes', () => {
    const old = {
      current: 'b',
      kept: {
        a: { chosen: [encodeChosen(tart)], revision: 4 },
        b: { chosen: [encodeChosen(cake)], revision: 2 },
      },
    };
    localStorage.setItem(CHOSEN_KEY, JSON.stringify(old));
    expect(loadMyList()).toEqual({ id: 'b', chosen: [cake], revision: 2 });
    addToList(dip);
    expect(JSON.parse(localStorage.getItem(CHOSEN_KEY)!)).toEqual({
      current: 'b',
      kept: { b: { chosen: [encodeChosen(cake), encodeChosen(dip)], revision: 3 } },
    });
  });

  it('is made, empty, when its history entry is first marked', () => {
    expect(loadMyList().id).toBeNull();
    const mark = myMark();
    expect(loadMyList()).toEqual({ id: mark.list, chosen: [], revision: mark.revision });
    expect(myMark()).toEqual(mark);
  });

  it('has an addition undone, unless it went since', () => {
    saveChosen([cake]);
    const added = addToList(dip)!;
    expect(loadChosen()).toEqual([cake, dip]);
    undoAdd(added);
    expect(loadChosen()).toEqual([cake]);
    const again = addToList(dip)!;
    saveChosen([cake]);
    undoAdd(again);
    expect(loadChosen()).toEqual([cake]);
  });

  it('is not changed by an addition undone after another account signed in', () => {
    saveChosen([cake]);
    const added = addToList(dip)!;
    forgetLists();
    saveChosen([dip]);
    undoAdd(added);
    expect(loadChosen()).toEqual([dip]);
  });
});

describe('a list from a link', () => {
  it('made my list replaces it, and Undo brings it back', () => {
    saveChosen([cake, dip]);
    const taken = takeLink([tart], false);
    expect(loadChosen()).toEqual([tart]);
    expect(taken).toMatchObject({ added: 1, refused: 0, chosen: [tart] });
    expect(undoTake(taken)).toBe(true);
    expect(loadChosen()).toEqual([cake, dip]);
  });

  it('added to my list goes after what is on it, a recipe on both twice', () => {
    saveChosen([cake, dip]);
    const taken = takeLink([tart, cake], true);
    expect(loadChosen()).toEqual([cake, dip, tart, cake]);
    expect(taken).toMatchObject({ added: 2, refused: 0 });
    expect(undoTake(taken)).toBe(true);
    expect(loadChosen()).toEqual([cake, dip]);
  });

  it('added to an empty list is that list', () => {
    const taken = takeLink([tart, dip], true);
    expect(loadChosen()).toEqual([tart, dip]);
    expect(taken.added).toBe(2);
    undoTake(taken);
    expect(loadChosen()).toEqual([]);
  });

  it('added to a list with room for some adds those, in order, and counts the rest', () => {
    saveChosen(Array<Chosen>(MAX_CHOSEN - 2).fill(cake));
    const taken = takeLink([tart, dip, recipe(4)], true);
    expect(taken).toMatchObject({ added: 2, refused: 1 });
    expect(loadChosen().slice(-3)).toEqual([cake, tart, dip]);
    expect(loadChosen()).toHaveLength(MAX_CHOSEN);
  });

  it('is not undone over a change made to my list since, here or in another tab', () => {
    saveChosen([cake]);
    const taken = takeLink([tart], false);
    addToList(dip);
    expect(undoTake(taken)).toBe(false);
    expect(loadChosen()).toEqual([tart, dip]);
  });
});

describe('where the list page stands', () => {
  const at = (mark: ReturnType<typeof myMark> | null, address: Chosen[], named = true) =>
    placeOf(loadMyList(), mark, address, named).at;

  it('shows my list at its own address, marked or not yet', () => {
    saveChosen([cake]);
    expect(at(null, [cake])).toBe('mine');
    expect(at(myMark(), [cake])).toBe('here');
  });

  it('takes the plain address to my list', () => {
    saveChosen([cake]);
    expect(placeOf(loadMyList(), null, [], false)).toEqual({
      at: 'elsewhere',
      to: `/shopping-list?r=${id(1)}`,
      mark: myMark(),
    });
    forgetLists();
    expect(at(null, [], false)).toBe('mine');
  });

  it('shows my list at an address that holds the same recipes in another order', () => {
    saveChosen([tart, cake, dip]);
    expect(at(null, [dip, cake, tart])).toBe('mine');
    expect(at(myMark(), [cake, dip, tart])).toBe('here');
    expect(at(null, [tart, cake])).toBe('link');
    expect(at(null, [tart, cake, dip, cake])).toBe('link');
    expect(at(null, [tart, cake, { ...dip, scale: null }])).toBe('link');
  });

  it('shows any other address as a list from a link, my list empty or not', () => {
    expect(at(null, [tart])).toBe('link');
    saveChosen([cake]);
    expect(at(null, [tart])).toBe('link');
    expect(at(null, [cake, tart])).toBe('link');
  });

  it('shows a list marked before another account signed in as one from a link', () => {
    saveChosen([cake]);
    const mark = myMark();
    forgetLists();
    saveChosen([tart]);
    expect(at(mark, [cake])).toBe('link');
  });

  it('takes an entry of my list as it was to my list as it is', () => {
    saveChosen([cake]);
    const before = myMark();
    addToList(tart);
    expect(placeOf(loadMyList(), before, [cake], true)).toEqual({
      at: 'elsewhere',
      to: `/shopping-list?r=${id(1)}&r=${id(2)}`,
      mark: myMark(),
    });
  });

  it('remembers a change marked one ahead of my list', () => {
    saveChosen([cake]);
    const { list, revision } = myMark();
    expect(at({ list, revision: revision + 1 }, [cake, tart])).toBe('change');
  });
});
