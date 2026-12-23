import type { NeedView } from '../api/generated/recipeasy.schemas';
import { type Amounted, toBuy } from './format';

/**
 * What the cook marks on a shopping list, remembered on this device (#380): the ticks of each list,
 * and what is at home.
 *
 * A tick is kept with everything the item needed when it was ticked (`needs`: unrounded, the same in
 * any units), what its row said to buy, and the recipes that needed it. It holds while one of those
 * recipes is still on the list, and while what is needed now is covered, or reads the same to buy (2
 * lemons for 2 and for 2.2). So a list scaled up, or a recipe added, brings the item back instead of
 * hiding the larger amount, and a new recipe's flour is never taken for the flour bought for one
 * that has left the list. Needing less leaves it ticked.
 *
 * Each recipe's own list has its ticks, and so does the list across chosen recipes. What is at home is
 * the kitchen's, whatever the list: the staples the server names, but for what the cook moved.
 */
export interface Marks {
  /** By list, the one ticked last at the end. */
  lists: Record<string, Ticks>;
  /** Where the cook moved an ingredient: true at home, false to buy. Only where it is not so already. */
  home: Record<string, boolean>;
}

/** By ingredient. */
export type Ticks = Record<string, Tick>;

/** An item as it was when it was ticked. */
export interface Tick {
  /** The recipes on the list that needed it, less any taken off since. */
  recipes: string[];
  needs: Record<string, number>;
  /** What its row said to buy (`toBuy`). */
  buy: string;
}

/** The parts of a list's item that marks are about. */
export interface Markable extends Amounted {
  ingredient_id: string;
  staple: boolean;
  needs: NeedView[];
}

export const MARKS_KEY = 'recipeasy.shopping-marks.v1';

/** Ticks are kept for this many lists; the ones ticked longest ago go first. */
export const MAX_LISTS = 20;

export const EMPTY: Marks = { lists: {}, home: {} };

/** Well under what a shown amount rounds to, and well over the noise of adding floats up. */
const NOISE = 1e-6;

/** The ticks of a list that hold for these chosen recipes, each for those of its recipes among them. */
function ticksOf(marks: Marks, list: string, chosen: string[]): Ticks {
  const ticks: Ticks = {};
  for (const [id, tick] of Object.entries(marks.lists[list] ?? {})) {
    const recipes = tick.recipes.filter((recipe) => chosen.includes(recipe));
    if (recipes.length > 0) ticks[id] = { ...tick, recipes };
  }
  return ticks;
}

/** The items to buy, in the basket and at home, and the ids of those to buy that were ticked for less. */
export function sortOut<T extends Markable>(
  items: readonly T[],
  marks: Marks,
  list: string,
  chosen: string[],
): { todo: T[]; done: T[]; home: T[]; more: Set<string> } {
  const ticks = ticksOf(marks, list, chosen);
  const sorted = { todo: [] as T[], done: [] as T[], home: [] as T[], more: new Set<string>() };
  for (const item of items) {
    const ticked = ticks[item.ingredient_id];
    if (marks.home[item.ingredient_id] ?? item.staple) sorted.home.push(item);
    else if (ticked !== undefined && covers(ticked, item)) sorted.done.push(item);
    else {
      sorted.todo.push(item);
      if (ticked !== undefined) sorted.more.add(item.ingredient_id);
    }
  }
  return sorted;
}

function covers(tick: Tick, item: Markable): boolean {
  // An amount of a new kind, or one more unsummed line, is never the same to buy.
  const same = tick.buy === toBuy(item);
  return item.needs.every(({ what, amount }) => {
    const ticked = tick.needs[what];
    return ticked !== undefined && (same || amount <= ticked * (1 + NOISE));
  });
}

/** The marks with an item ticked as it is now, for the recipes on the list that need it, or unticked. */
export function toggled(
  marks: Marks,
  list: string,
  chosen: string[],
  item: Markable,
  recipes: string[],
): Marks {
  const { [item.ingredient_id]: ticked, ...others } = ticksOf(marks, list, chosen);
  if (ticked !== undefined && covers(ticked, item)) return withTicks(marks, list, others);
  const needs = Object.fromEntries(item.needs.map(({ what, amount }) => [what, amount]));
  const tick = { recipes, needs, buy: toBuy(item) };
  return withTicks(marks, list, { ...others, [item.ingredient_id]: tick });
}

/** The marks without what a list's ticks were for and is no longer chosen; the same marks if nothing went. */
export function carried(marks: Marks, list: string, chosen: string[]): Marks {
  const gone = Object.values(marks.lists[list] ?? {}).some((tick) =>
    tick.recipes.some((recipe) => !chosen.includes(recipe)),
  );
  return gone ? withTicks(marks, list, ticksOf(marks, list, chosen)) : marks;
}

/** The marks with nothing on a list ticked. */
export function cleared(marks: Marks, list: string): Marks {
  return withTicks(marks, list, {});
}

/** The marks with an item moved to what is at home, or back to buy, where it is not ticked. */
export function withHome(marks: Marks, list: string, item: Markable, atHome: boolean): Marks {
  const { [item.ingredient_id]: _moved, ...home } = marks.home;
  const { [item.ingredient_id]: _ticked, ...ticks } = marks.lists[list] ?? {};
  return {
    ...withTicks(marks, list, ticks),
    home: atHome === item.staple ? home : { ...home, [item.ingredient_id]: atHome },
  };
}

function withTicks(marks: Marks, list: string, ticks: Ticks): Marks {
  const { [list]: _before, ...others } = marks.lists;
  if (Object.keys(ticks).length === 0) return { ...marks, lists: others };
  const kept = Object.entries(others).slice(-(MAX_LISTS - 1));
  return { ...marks, lists: { ...Object.fromEntries(kept), [list]: ticks } };
}

/** The marks this device remembers, without anything it cannot read; null when storage is off. */
export function loadMarks(): Marks | null {
  let text: string | null;
  try {
    text = localStorage.getItem(MARKS_KEY);
  } catch {
    return null;
  }
  try {
    const stored = record(JSON.parse(text ?? '{}'));
    return { lists: readLists(stored.lists), home: only(stored.home, isBoolean) };
  } catch {
    return EMPTY;
  }
}

/** Remember the marks on this device; false when it cannot. */
export function saveMarks(marks: Marks): boolean {
  try {
    localStorage.setItem(MARKS_KEY, JSON.stringify(marks));
    return true;
  } catch {
    return false;
  }
}

function readLists(value: unknown): Marks['lists'] {
  const lists: Marks['lists'] = {};
  for (const [list, stored] of Object.entries(record(value))) {
    const ticks: Ticks = {};
    for (const [id, tick] of Object.entries(record(stored))) {
      const { recipes, needs, buy } = record(tick);
      const read = only(needs, isNumber);
      if (typeof buy !== 'string' || Object.keys(read).length === 0) continue;
      if (!Array.isArray(recipes) || !recipes.every((one) => typeof one === 'string')) continue;
      ticks[id] = { recipes, needs: read, buy };
    }
    if (Object.keys(ticks).length > 0) lists[list] = ticks;
  }
  return lists;
}

const isBoolean = (value: unknown): value is boolean => typeof value === 'boolean';
const isNumber = (value: unknown): value is number => typeof value === 'number';

function record(value: unknown): Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};
}

/** The entries of a stored object whose values are of the right type. */
function only<T>(value: unknown, is: (value: unknown) => value is T): Record<string, T> {
  const kept: Record<string, T> = {};
  for (const [key, entry] of Object.entries(record(value))) if (is(entry)) kept[key] = entry;
  return kept;
}
