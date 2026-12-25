import { beforeEach, describe, expect, it } from 'vitest';
import {
  addToList,
  changeList,
  CHOSEN_KEY,
  forgetLists,
  loadChosen,
  MAX_LISTS,
  openList,
  saveChosen,
  showList,
  undoAdd,
} from './lists';
import { type Chosen, encodeChosen } from './selection';

const id = (n: number) => `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`;
const recipe = (n: number): Chosen => ({ recipeId: id(n), variantId: null, scale: null });
const cake = recipe(1);
const tart = recipe(2);
const dip: Chosen = { recipeId: id(3), variantId: null, scale: { kind: 'factor', value: 2 } };

beforeEach(forgetLists);

describe('the remembered lists', () => {
  it('have a current one, which is what was saved last', () => {
    expect(loadChosen()).toEqual([]);
    saveChosen([cake, dip]);
    expect(loadChosen()).toEqual([cake, dip]);
    saveChosen([]);
    expect(loadChosen()).toEqual([]);
  });

  it('are read as first kept, one list of entries, and never where unreadable', () => {
    localStorage.setItem(CHOSEN_KEY, JSON.stringify(['nonsense', encodeChosen(dip)]));
    expect(loadChosen()).toEqual([dip]);
    addToList(cake);
    expect(loadChosen()).toEqual([dip, cake]);
    localStorage.setItem(CHOSEN_KEY, '{not json');
    expect(loadChosen()).toEqual([]);
    localStorage.setItem(CHOSEN_KEY, '{"current":"a","kept":{"a":{"chosen":7}}}');
    expect(loadChosen()).toEqual([]);
  });

  it('keep the one before when another is opened, to go back to as it was left', () => {
    const first = openList([cake]);
    addToList(dip);
    const second = openList([tart]);
    expect(second.list).not.toBe(first.list);
    expect(loadChosen()).toEqual([tart]);
    showList(first.list);
    expect(loadChosen()).toEqual([cake, dip]);
  });

  it('open the current one again rather than a copy of it', () => {
    const first = openList([cake]);
    expect(openList([cake])).toEqual(first);
  });

  it('undo an addition on the list it was made on, whichever is current since', () => {
    const { list } = openList([cake]);
    const added = addToList(dip)!;
    openList([tart]);
    undoAdd(added);
    showList(list);
    expect(loadChosen()).toEqual([cake]);
  });

  it('let the ones changed longest ago go', () => {
    const lists = Array.from({ length: MAX_LISTS + 1 }, (_, n) => openList([recipe(n)]).list);
    changeList(lists.at(-1)!, []);
    showList(lists[0]!);
    expect(loadChosen()).toEqual([]); // gone: nothing to make current
    showList(lists[1]!);
    expect(loadChosen()).toEqual([recipe(1)]);
  });
});
