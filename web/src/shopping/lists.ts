import { useMemo, useSyncExternalStore } from 'react';
import {
  addChosen,
  type Chosen,
  encodeChosen,
  listPath,
  MAX_CHOSEN,
  readChosen,
} from './selection';

/**
 * My list: the one shopping list this browser remembers (#472). The header's link opens and counts it,
 * and a recipe's "Add to list" adds to it.
 *
 * An address (`?r=…`) says what a list held when it was made, so a bookmark or a link still opens a list.
 * An address that holds my list opens it: from then on its history entry carries a `Mark`, and my list as
 * remembered wins over the address, so neither Back nor a tab reloaded at an old address brings back a list
 * without what was added since. Any other address is a list from a link: it is shown, and changes nothing
 * here until the cook makes it their list or adds it to theirs (`takeLink`).
 */
export interface MyList {
  /** Null until there is a list to mark. */
  id: string | null;
  chosen: Chosen[];
  /** Counts its changes. */
  revision: number;
}

/**
 * What a history entry of the list page keeps in its state: my list as it showed it, as of which change.
 * The page makes a change by going to its address, marked one change ahead; it is remembered once shown.
 */
export interface Mark {
  list: string;
  revision: number;
}

export const CHOSEN_KEY = 'recipeasy.shopping';

/** What could not be stored, for this visit: storage is off or full. */
let unsaved: string | null = null;
const listeners = new Set<() => void>();

function emit() {
  for (const listener of listeners) listener();
}

window.addEventListener('storage', ({ key }) => {
  if (key === CHOSEN_KEY || key === null) emit();
});

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
};

function stored(): string {
  if (unsaved !== null) return unsaved;
  try {
    return localStorage.getItem(CHOSEN_KEY) ?? '';
  } catch {
    return '';
  }
}

const record = (value: unknown): Record<string, unknown> =>
  typeof value === 'object' && value !== null ? (value as Record<string, unknown>) : {};

const NONE: MyList = { id: null, chosen: [], revision: 0 };

/**
 * My list from what is stored: `{current, kept: {[current]: …}}`. Before #472 `kept` held up to 20 lists,
 * and the current one is mine; before #390 it was a bare array of entries.
 */
function parse(text: string): MyList {
  let value: unknown;
  try {
    value = JSON.parse(text || '{}');
  } catch {
    value = {};
  }
  if (Array.isArray(value)) return { id: 'first', chosen: readChosen(value), revision: 0 };
  const { current, kept } = record(value);
  if (typeof current !== 'string') return NONE;
  const { chosen, revision } = record(record(kept)[current]);
  if (!Array.isArray(chosen) || typeof revision !== 'number') return NONE;
  return { id: current, chosen: readChosen(chosen), revision };
}

export const loadMyList = (): MyList => parse(stored());

/** Stored in the shape the lists had before #472, so a tab still open from before reads it too. */
function store(id: string, chosen: Chosen[], revision: number) {
  const text = JSON.stringify({
    current: id,
    kept: { [id]: { chosen: chosen.map(encodeChosen), revision } },
  });
  try {
    localStorage.setItem(CHOSEN_KEY, text);
    unsaved = null;
  } catch {
    unsaved = text;
  }
  emit();
}

/** My list, kept up to date as it changes here or in another tab. */
export function useMyList(): MyList {
  const text = useSyncExternalStore(subscribe, stored);
  return useMemo(() => parse(text), [text]);
}

/** The recipes on my list; none when there is no list. */
export const loadChosen = (): Chosen[] => loadMyList().chosen;

// Not crypto.randomUUID: it is missing on plain http, as on the home network.
const newId = () => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;

/** Remember what my list holds now. */
function keep(chosen: Chosen[]): Mark {
  const mine = loadMyList();
  if (mine.id !== null && listPath(mine.chosen) === listPath(chosen)) {
    return { list: mine.id, revision: mine.revision };
  }
  const id = mine.id ?? newId();
  const revision = mine.revision + 1;
  store(id, chosen, revision);
  return { list: id, revision };
}

/** Change my list, or start it. */
export const saveChosen = (chosen: Chosen[]): Mark => keep(chosen);

/** The mark of my list as it is now; an empty list is made for it if there is none. */
export function myMark(): Mark {
  const { id, chosen, revision } = loadMyList();
  return id === null ? keep(chosen) : { list: id, revision };
}

/** The run of changes made one after another on this page, that Back and Forward can step through. */
let run: { list: string; from: number; to: number } | null = null;

/** Remember a change made to my list on its own page. */
export function changeList(chosen: Chosen[]): Mark {
  const before = loadMyList().revision;
  const mark = keep(chosen);
  const from = run?.list === mark.list && run.to === before ? run.from : before;
  run = { list: mark.list, from, to: mark.revision };
  return mark;
}

/** Where the list page stands, at an address with this mark in its history entry. */
export type Place =
  /** At my list, as its history entry says. */
  | { at: 'here' }
  /** At my list, at an entry not marked as it yet. */
  | { at: 'mine' }
  /** At a change to remember: just made, or undone by Back, or made again by Forward. */
  | { at: 'change' }
  /** At my list as it was: it has changed since. */
  | { at: 'elsewhere'; to: string; mark: Mark }
  /** At a list other than mine: one from a link. */
  | { at: 'link' };

/** The same recipes, each at its variant and scale, as often, in any order. */
const sameRecipes = (a: Chosen[], b: Chosen[]) => {
  const key = (chosen: Chosen[]) => JSON.stringify(chosen.map(encodeChosen).sort());
  return key(a) === key(b);
};

export function placeOf(mine: MyList, mark: Mark | null, address: Chosen[], named: boolean): Place {
  const to = listPath(mine.chosen);
  // In another order it is still my list: added to it, everything would be on it twice.
  const same = sameRecipes(mine.chosen, address);
  // Unmarked, or marked as a list another account had: mine only if it holds the same, or if it is
  // the plain address, as the header's link has it.
  if (mine.id === null || mark?.list !== mine.id) {
    if (same) return { at: 'mine' };
    if (named || mine.id === null) return { at: 'link' };
    return { at: 'elsewhere', to, mark: { list: mine.id, revision: mine.revision } };
  }
  if (same) return { at: 'here' };
  const stepping = run?.list === mine.id && run.to === mine.revision && mark.revision >= run.from;
  if (mark.revision > mine.revision || stepping) return { at: 'change' };
  return { at: 'elsewhere', to, mark: { list: mine.id, revision: mine.revision } };
}

/** Forget my list on this device: another account, or nobody, uses it now (#47). */
export function forgetLists(): void {
  unsaved = null;
  run = null;
  try {
    localStorage.removeItem(CHOSEN_KEY);
  } catch {
    // Nothing stored.
  }
  emit();
}

/** A list from a link made my list, or added to it, and what my list held before. */
export interface Taken {
  before: Chosen[];
  /** My list now. */
  chosen: Chosen[];
  mark: Mark;
  /** How many of the link's recipes went on my list. */
  added: number;
  /** How many did not, as it was full. */
  refused: number;
}

/**
 * Make a list from a link my list (`adding` false), or add its recipes after mine, as many as there is
 * room for. A recipe on both is then on my list twice, both added up.
 */
export function takeLink(link: Chosen[], adding: boolean): Taken {
  const before = loadChosen();
  const room = MAX_CHOSEN - (adding ? before.length : 0);
  const taken = link.slice(0, Math.max(room, 0));
  const chosen = adding ? [...before, ...taken] : taken;
  const mark = keep(chosen);
  return { before, chosen, mark, added: taken.length, refused: link.length - taken.length };
}

/** Whether my list is still as taking a link's list left it, so that it can be undone. */
export const isUndoable = ({ mark }: Taken, mine: MyList): boolean =>
  mine.id === mark.list && mine.revision === mark.revision;

/** Put my list back as it was before a link's list was taken; never over a change made since. */
export function undoTake(taken: Taken): boolean {
  if (!isUndoable(taken, loadMyList())) return false;
  keep(taken.before);
  return true;
}

/** A recipe added to my list from its own page, and how many copies like it were there before. */
export interface AddedCopy {
  list: string;
  one: Chosen;
  before: number;
}

const copiesOf = (one: Chosen, chosen: Chosen[]) =>
  chosen.filter((other) => encodeChosen(other) === encodeChosen(one)).length;

/** Whether an added copy is on my list still, at the scale it was added at. */
export const isStillOn = ({ list, one, before }: AddedCopy, mine: MyList): boolean =>
  mine.id === list && copiesOf(one, mine.chosen) > before;

/** Add a recipe to my list; null when it is full. */
export function addToList(one: Chosen): AddedCopy | null {
  const chosen = loadChosen();
  const next = addChosen(chosen, one);
  if (next === chosen) return null;
  return { list: saveChosen(next).list, one, before: copiesOf(one, chosen) };
}

/** Take an added copy off my list, unless it has gone, or was rescaled there, since. */
export function undoAdd(added: AddedCopy): void {
  const mine = loadMyList();
  if (!isStillOn(added, mine)) return;
  const at = mine.chosen.findLastIndex((other) => encodeChosen(other) === encodeChosen(added.one));
  keep(mine.chosen.filter((_, index) => index !== at));
}
