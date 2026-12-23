import type { NeedView } from '../api/generated/recipeasy.schemas';

/**
 * What the cook marks on a shopping list, remembered on this device (#380): the ticks of each list,
 * and what is at home.
 *
 * A tick is kept with everything the item needed when it was ticked (`needs`: unrounded, the same in
 * any units). It holds for as long as that covers what is needed now, so a list scaled up, or a recipe
 * added, brings the item back instead of hiding the larger amount; needing less leaves it ticked.
 *
 * Ticks belong to a list: one recipe's own, or the list across chosen recipes. The chosen recipes may
 * change while shopping, so their ticks stay as long as the selection keeps one of its recipes; a
 * selection of other recipes is another list, and starts with none. What is at home is the kitchen's,
 * whatever the list: the staples the server names, but for what the cook moved.
 */
export interface Marks {
  /** By list, the one ticked last at the end. */
  lists: Record<string, { recipes: string[]; ticks: Ticks }>;
  /** Where the cook moved an ingredient: true at home, false to buy. Only where it is not so already. */
  home: Record<string, boolean>;
}

/** By ingredient, what it needed when it was ticked. */
export type Ticks = Record<string, Record<string, number>>;

/** The parts of a list's item that marks are about. */
export interface Markable {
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

/** The ticks of a list for this selection of recipes: none when the list was for other recipes. */
export function ticksOf(marks: Marks, list: string, recipes: string[]): Ticks {
  const found = marks.lists[list];
  return found?.recipes.some((id) => recipes.includes(id)) ? found.ticks : {};
}

/** The items to buy, in the basket and at home, and the ids of those to buy that were ticked at less. */
export function sortOut<T extends Markable>(
  items: readonly T[],
  marks: Marks,
  list: string,
  recipes: string[],
): { todo: T[]; done: T[]; home: T[]; more: Set<string> } {
  const ticks = ticksOf(marks, list, recipes);
  const sorted = { todo: [] as T[], done: [] as T[], home: [] as T[], more: new Set<string>() };
  for (const item of items) {
    const ticked = ticks[item.ingredient_id];
    if (marks.home[item.ingredient_id] ?? item.staple) sorted.home.push(item);
    else if (ticked !== undefined && covers(ticked, item.needs)) sorted.done.push(item);
    else {
      sorted.todo.push(item);
      if (ticked !== undefined) sorted.more.add(item.ingredient_id);
    }
  }
  return sorted;
}

function covers(ticked: Record<string, number>, needs: NeedView[]): boolean {
  return needs.every(({ what, amount }) => amount <= (ticked[what] ?? 0) * (1 + NOISE));
}

/** The marks with an item ticked at what it needs now, or unticked. */
export function toggled(marks: Marks, list: string, recipes: string[], item: Markable): Marks {
  const { [item.ingredient_id]: ticked, ...others } = ticksOf(marks, list, recipes);
  if (ticked !== undefined && covers(ticked, item.needs)) {
    return withTicks(marks, list, recipes, others);
  }
  const needs = Object.fromEntries(item.needs.map(({ what, amount }) => [what, amount]));
  return withTicks(marks, list, recipes, { ...others, [item.ingredient_id]: needs });
}

/** The marks with a list's ticks carried to its selection as it is now; the same marks if it did not change. */
export function carried(marks: Marks, list: string, recipes: string[]): Marks {
  const found = marks.lists[list];
  if (found === undefined || found.recipes.join() === recipes.join()) return marks;
  return withTicks(marks, list, recipes, ticksOf(marks, list, recipes));
}

/** The marks with nothing on a list ticked. */
export function cleared(marks: Marks, list: string): Marks {
  return withTicks(marks, list, [], {});
}

/** The marks with an item moved to what is at home, or back to buy, where it is not ticked. */
export function withHome(
  marks: Marks,
  list: string,
  recipes: string[],
  item: Markable,
  atHome: boolean,
): Marks {
  const { [item.ingredient_id]: _moved, ...home } = marks.home;
  const { [item.ingredient_id]: _ticked, ...ticks } = ticksOf(marks, list, recipes);
  return {
    ...withTicks(marks, list, recipes, ticks),
    home: atHome === item.staple ? home : { ...home, [item.ingredient_id]: atHome },
  };
}

function withTicks(marks: Marks, list: string, recipes: string[], ticks: Ticks): Marks {
  const { [list]: _before, ...others } = marks.lists;
  if (Object.keys(ticks).length === 0) return { ...marks, lists: others };
  const kept = Object.entries(others).slice(-(MAX_LISTS - 1));
  return { ...marks, lists: { ...Object.fromEntries(kept), [list]: { recipes, ticks } } };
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
  for (const [key, stored] of Object.entries(record(value))) {
    const { recipes, ticks } = record(stored);
    if (!Array.isArray(recipes) || !recipes.every((id) => typeof id === 'string')) continue;
    const read = Object.entries(record(ticks))
      .map(([id, needs]) => [id, only(needs, isNumber)] as const)
      .filter(([, needs]) => Object.keys(needs).length > 0);
    if (read.length > 0) lists[key] = { recipes, ticks: Object.fromEntries(read) };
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
