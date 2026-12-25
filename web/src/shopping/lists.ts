import { useMemo, useSyncExternalStore } from 'react';
import { addChosen, type Chosen, encodeChosen, listPath, readChosen } from './selection';

/**
 * The shopping lists this browser remembers (#390). One is the current one: the header's link opens and
 * counts it, and a recipe's "Add to list" adds to it. The ones before it are kept for the tabs and the
 * history that still lead to them.
 *
 * An address (`?r=…`) says what a list held when it was made. That opens the list, once: from then on its
 * history entry carries a `Mark` of the list it showed, and the list as remembered wins over the address.
 * So neither Back nor a tab reloaded at an old address brings back a list without what was added since.
 */
export interface Lists {
  current: string | null;
  /** By id, the one changed or opened last at the end. */
  kept: Record<string, Kept>;
}

interface Kept {
  chosen: Chosen[];
  /** Counts its changes. */
  revision: number;
}

/**
 * What a history entry of the list page keeps in its state: the list it showed, as of which change. The
 * page makes a change by going to its address, marked one change ahead; it is remembered once shown.
 */
export interface Mark {
  list: string;
  revision: number;
}

export const CHOSEN_KEY = 'recipeasy.shopping';

/** Lists kept; the ones changed or opened longest ago go first. */
export const MAX_LISTS = 20;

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

function parse(text: string): Lists {
  let value: unknown;
  try {
    value = JSON.parse(text || '{}');
  } catch {
    value = {};
  }
  // As first kept: the entries of one list.
  if (Array.isArray(value)) {
    return { current: 'first', kept: { first: { chosen: readChosen(value), revision: 0 } } };
  }
  const { current, kept } = record(value);
  const lists: Lists = { current: typeof current === 'string' ? current : null, kept: {} };
  for (const [id, one] of Object.entries(record(kept))) {
    const { chosen, revision } = record(one);
    if (Array.isArray(chosen) && typeof revision === 'number') {
      lists.kept[id] = { chosen: readChosen(chosen), revision };
    }
  }
  return lists;
}

const load = () => parse(stored());

function store({ current, kept }: Lists) {
  const text = JSON.stringify({
    current,
    kept: Object.fromEntries(
      Object.entries(kept).map(([id, { chosen, revision }]) => [
        id,
        { chosen: chosen.map(encodeChosen), revision },
      ]),
    ),
  });
  try {
    localStorage.setItem(CHOSEN_KEY, text);
    unsaved = null;
  } catch {
    unsaved = text;
  }
  emit();
}

/** The remembered lists, kept up to date as they change here or in another tab. */
export function useLists(): Lists {
  const text = useSyncExternalStore(subscribe, stored);
  return useMemo(() => parse(text), [text]);
}

const chosenOf = (lists: Lists, id: string | null): Chosen[] =>
  (id === null ? undefined : lists.kept[id])?.chosen ?? [];

/** The recipes on the current list; none when there is no list. */
export const currentChosen = (lists: Lists): Chosen[] => chosenOf(lists, lists.current);

export const loadChosen = (): Chosen[] => currentChosen(load());

// Not crypto.randomUUID: it is missing on plain http, as on the home network.
const newId = () => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;

/** Remember what a list holds now, as the current one. */
function keep(id: string, chosen: Chosen[]): Mark {
  const lists = load();
  const { [id]: before, ...others } = lists.kept;
  if (before !== undefined && listPath(before.chosen) === listPath(chosen)) {
    showList(id);
    return { list: id, revision: before.revision };
  }
  const revision = (before?.revision ?? 0) + 1;
  const last = Object.entries(others).slice(-(MAX_LISTS - 1));
  store({ current: id, kept: { ...Object.fromEntries(last), [id]: { chosen, revision } } });
  return { list: id, revision };
}

/** Change the current list, or start one. */
export const saveChosen = (chosen: Chosen[]): Mark => keep(load().current ?? newId(), chosen);

/** Make a list the current one, now that it is looked at. */
export function showList(id: string): void {
  const lists = load();
  if (lists.kept[id] !== undefined && lists.current !== id) store({ ...lists, current: id });
}

/** A list opened from its address: one of its own, unless it is just what the current one holds. */
export function openList(chosen: Chosen[]): Mark {
  const lists = load();
  const same = lists.current !== null && listPath(currentChosen(lists)) === listPath(chosen);
  return keep(same ? lists.current! : newId(), chosen);
}

/** The run of changes made one after another on this page, that Back and Forward can step through. */
let run: { list: string; from: number; to: number } | null = null;

/** Remember a change made to a list on its own page. */
export function changeList(list: string, chosen: Chosen[]): Mark {
  const before = load().kept[list]?.revision ?? 0;
  const mark = keep(list, chosen);
  const from = run?.list === list && run.to === before ? run.from : before;
  run = { list, from, to: mark.revision };
  return mark;
}

/** Where the list page stands, at an address with this mark in its history entry. */
export type Place =
  | { at: 'here' }
  /** At a list not opened before. */
  | { at: 'new' }
  /** At a change to remember: just made, or undone by Back, or made again by Forward. */
  | { at: 'change'; list: string }
  /** The address is out of date, or names no list. */
  | { at: 'elsewhere'; to: string; mark: Mark };

export function placeOf(lists: Lists, mark: Mark | null, address: Chosen[], named: boolean): Place {
  // An address of nothing readable opens nothing: the list there was stays the current one.
  if (mark === null && named) return { at: address.length === 0 ? 'here' : 'new' };
  const id = mark === null ? lists.current : mark.list;
  const kept = id === null ? undefined : lists.kept[id];
  // Unknown since signing out, or gone for newer ones: shown by its address, and not remembered again.
  if (id === null || kept === undefined) return { at: 'here' };
  const to = listPath(kept.chosen);
  if (to === listPath(address)) return { at: 'here' };
  if (mark !== null) {
    const stepping = run?.list === id && run.to === kept.revision && mark.revision >= run.from;
    if (mark.revision > kept.revision || stepping) return { at: 'change', list: id };
  }
  return { at: 'elsewhere', to, mark: { list: id, revision: kept.revision } };
}

/** Forget the lists on this device: another account, or nobody, uses it now (#47). */
export function forgetLists(): void {
  unsaved = null;
  try {
    localStorage.removeItem(CHOSEN_KEY);
  } catch {
    // Nothing stored.
  }
  emit();
}

/** A recipe added to a list from its own page, and how many copies like it were there before. */
export interface AddedCopy {
  list: string;
  one: Chosen;
  before: number;
}

const copiesOf = (one: Chosen, chosen: Chosen[]) =>
  chosen.filter((other) => encodeChosen(other) === encodeChosen(one)).length;

/** Whether an added copy is on its list still, at the scale it was added at. */
export const isStillOn = ({ list, one, before }: AddedCopy, lists: Lists): boolean =>
  copiesOf(one, chosenOf(lists, list)) > before;

/** Add a recipe to the current list; null when it is full. */
export function addToList(one: Chosen): AddedCopy | null {
  const chosen = loadChosen();
  const next = addChosen(chosen, one);
  if (next === chosen) return null;
  return { list: saveChosen(next).list, one, before: copiesOf(one, chosen) };
}

/** Take an added copy off its list, unless it has gone, or was rescaled there, since. */
export function undoAdd(added: AddedCopy): void {
  const lists = load();
  if (!isStillOn(added, lists)) return;
  const chosen = chosenOf(lists, added.list);
  const at = chosen.findLastIndex((other) => encodeChosen(other) === encodeChosen(added.one));
  keep(
    added.list,
    chosen.filter((_, index) => index !== at),
  );
}
