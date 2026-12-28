import type { NeedView } from '../api/generated/recipeasy.schemas';
import { type Amounted, toBuy } from './format';

/**
 * What the cook marks on a shopping list, remembered on this device (#380): the ticks of each list,
 * and what is at home.
 *
 * A tick is kept with what each recipe on the list needed of the item when it was ticked (unrounded,
 * the same in any units), and what its row said to buy. It covers only what the recipes still on the
 * list needed then: what a recipe needed goes when it does, so nothing bought for it is taken for a
 * recipe added since. The tick holds while that covers what is needed now, or, until one of its
 * recipes leaves, while the row reads the same to buy (2 lemons for 2 and for 2.2). So a list scaled
 * up, or a recipe added, brings the item back instead of hiding the larger amount. Needing less
 * leaves it ticked, and what that spares can cover another recipe, as all it was bought for is there.
 *
 * A recipe and its variant are two entries of a list, and so are two copies of one of them, which are
 * told apart by their place and their scale (`follow`).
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
  /** Each recipe on the list that needed it, less any taken off since, and any other copy of those. */
  bought: Bought[];
  /** What its row said to buy (`toBuy`); null once a recipe it was for has left, as that was for all. */
  buy: string | null;
}

type Needs = Record<string, number>;

/** One recipe on a list. */
export interface Entry {
  /** Its recipe's id, with its variant's if it is one: never the same for a recipe and its variant. */
  id: string;
  factor: number;
}

/** What a recipe on the list needed when the item was ticked: nothing for a copy added since. */
interface Bought extends Entry {
  needs: Needs;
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

/** The ticks of a list as they hold for these chosen recipes, without those made for none of them. */
function ticksOf(marks: Marks, list: string, chosen: readonly Entry[]): Ticks {
  const ticks: Ticks = {};
  for (const [id, tick] of Object.entries(marks.lists[list] ?? {})) {
    const bought = follow(tick.bought, chosen);
    const left = bought.filter(isBought).length;
    if (left === 0) continue;
    ticks[id] = { bought, buy: left < tick.bought.filter(isBought).length ? null : tick.buy };
  }
  return ticks;
}

/**
 * What was bought for each chosen recipe that a tick is about, its other copies included.
 *
 * A list keeps its order, so while the same recipes are on it, but for one's scale at most, each is the
 * one that was in its place. Once one has left or come, copies of one recipe are told apart by their
 * scale: one at the same scale is the same one, and any other has been rescaled, or is new. When it
 * cannot be told which of them left, the least bought is taken to be what stayed. (Two at one scale are
 * the same to the cook: the one bought for stays.)
 */
function follow(before: readonly Bought[], chosen: readonly Entry[]): Bought[] {
  const copies = chosen.filter(({ id }) => before.some((one) => one.id === id));
  const inPlace =
    copies.length === before.length && copies.every(({ id }, at) => id === before[at]!.id);
  if (inPlace && copies.filter(({ factor }, at) => factor !== before[at]!.factor).length <= 1)
    return copies.map(({ id, factor }, at) => ({ id, factor, needs: before[at]!.needs }));
  const rest = [...before].sort((a, b) => amountOf(a) - amountOf(b));
  const take = (is: (one: Bought) => boolean) => {
    const found = rest.findIndex(is);
    return found < 0 ? undefined : rest.splice(found, 1)[0];
  };
  const same = copies.map(({ id, factor }) => {
    const unchanged = (one: Bought) => one.id === id && one.factor === factor;
    return take((one) => unchanged(one) && isBought(one)) ?? take(unchanged);
  });
  return copies.map(({ id, factor }, index) => {
    const was = same[index] ?? take((one) => one.id === id);
    return { id, factor, needs: was?.needs ?? {} };
  });
}

const isBought = ({ needs }: Bought) => Object.keys(needs).length > 0;

/** To compare copies of one recipe by: they need the same things, each by its scale. */
const amountOf = ({ needs }: Bought) =>
  Object.values(needs).reduce((sum, amount) => sum + amount, 0);

/** The items to buy, in the basket and at home, and the ids of those to buy that were ticked for less. */
export function sortOut<T extends Markable>(
  items: readonly T[],
  marks: Marks,
  list: string,
  chosen: readonly Entry[],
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
  const covered: Needs = {};
  for (const { needs } of tick.bought) {
    for (const [what, amount] of Object.entries(needs))
      covered[what] = (covered[what] ?? 0) + amount;
  }
  return item.needs.every(({ what, amount }) => {
    const ticked = covered[what];
    return ticked !== undefined && (same || amount <= ticked * (1 + NOISE));
  });
}

/** The marks with an item ticked as it is now, or unticked; `needed` is what each chosen recipe needs of it. */
export function toggled(
  marks: Marks,
  list: string,
  chosen: readonly Entry[],
  item: Markable,
  needed: readonly NeedView[][],
): Marks {
  const { [item.ingredient_id]: ticked, ...others } = ticksOf(marks, list, chosen);
  if (ticked !== undefined && covers(ticked, item)) return withTicks(marks, list, others);
  const all = chosen.map(({ id, factor }, index) => ({
    id,
    factor,
    needs: Object.fromEntries((needed[index] ?? []).map(({ what, amount }) => [what, amount])),
  }));
  const ids = new Set(all.filter(isBought).map(({ id }) => id));
  const tick = { bought: all.filter(({ id }) => ids.has(id)), buy: toBuy(item) };
  return withTicks(marks, list, { ...others, [item.ingredient_id]: tick });
}

/** The marks with a list's ticks as they hold for what is now chosen; the same marks if nothing changed. */
export function carried(marks: Marks, list: string, chosen: readonly Entry[]): Marks {
  const ticks = ticksOf(marks, list, chosen);
  const same = JSON.stringify(ticks) === JSON.stringify(marks.lists[list] ?? {});
  return same ? marks : withTicks(marks, list, ticks);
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

/**
 * The marks with a list's ticks from before brought back, beside those made since, which win where both
 * tick an item. What the recipes then on the list did not need goes once it is shown (`carried`).
 */
export const withTicksBack = (marks: Marks, list: string, before: Ticks | undefined): Marks =>
  withTicks(marks, list, { ...before, ...marks.lists[list] });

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
      const { bought, buy } = record(tick);
      if (typeof buy !== 'string' && buy !== null) continue;
      // One without what each recipe needed (as first kept) cannot say what is covered once one leaves.
      const read = Array.isArray(bought) ? bought.map(readBought) : [];
      if (read.every((one) => one !== null) && read.some(isBought))
        ticks[id] = { bought: read, buy };
    }
    if (Object.keys(ticks).length > 0) lists[list] = ticks;
  }
  return lists;
}

function readBought(value: unknown): Bought | null {
  const { id, factor, needs } = record(value);
  if (typeof id !== 'string' || !isNumber(factor)) return null;
  return { id, factor, needs: only(needs, isNumber) };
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
