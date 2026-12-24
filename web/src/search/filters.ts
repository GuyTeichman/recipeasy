import type { RefObject } from 'react';
import { formatDuration } from '../recipe/format';
import type { ComboOption } from './combo';
import { isDerivedKey, type SearchState } from './searchState';

/** The lists a filter's value is chosen from. */
export type Source = 'diet' | 'tags' | 'ingredients' | 'categories' | 'minutes' | 'complexity';

type ListId =
  | 'derived'
  | 'tags'
  | 'excludeTags'
  | 'ingredients'
  | 'excludeIngredients'
  | 'categories'
  | 'excludeCategories';
type LimitId = 'maxWorkMin' | 'maxTotalMin' | 'maxComplexity';

/** One kind of filter the cook can add. Its id is the field of the search it fills. */
export interface FilterKind {
  id: ListId | LimitId;
  source: Source;
  /** Names its box and its line in the menu: "With ingredient". */
  name: string;
  /** Its line in the menu, where that says more than the name. */
  menu?: string;
  /** What its row reads before the value: "Without" hazelnut. */
  reads: string;
  /** What to know while choosing. */
  hint?: string;
}

/**
 * The caveat in one line (CLAUDE.md rule 7), on screen whenever a diet filter is in force or a result
 * says what it contains.
 */
export const BEST_CASE = 'Best case, with suitable products: check brands and traces.';

const ANYWHERE = 'Anywhere in the recipe, sub-recipes and optional lines too. Other names work.';
const WHOLE_KIND = 'Includes every kind under it.';
const RECORDED = 'A recipe without this recorded is left out.';

/** Every kind of filter, in the order the menu offers them and the rows are listed. */
export const FILTER_KINDS: readonly FilterKind[] = [
  {
    id: 'derived',
    source: 'diet',
    name: 'Diet',
    menu: 'Diet: vegan, gluten free…',
    reads: 'Can be',
    // CLAUDE.md rule 7: the best case, and unknown is never a yes.
    hint: 'What a recipe can be with suitable products. One not known to be is left out.',
  },
  { id: 'tags', source: 'tags', name: 'Tagged', reads: 'Tagged' },
  { id: 'excludeTags', source: 'tags', name: 'Not tagged', reads: 'Not tagged' },
  {
    id: 'ingredients',
    source: 'ingredients',
    name: 'With ingredient',
    reads: 'With',
    hint: ANYWHERE,
  },
  {
    id: 'excludeIngredients',
    source: 'ingredients',
    name: 'Without ingredient',
    reads: 'Without',
    hint: ANYWHERE,
  },
  {
    id: 'categories',
    source: 'categories',
    name: 'With a kind of ingredient',
    reads: 'With any',
    hint: WHOLE_KIND,
  },
  {
    id: 'excludeCategories',
    source: 'categories',
    name: 'Without a kind of ingredient',
    reads: 'Without any',
    hint: WHOLE_KIND,
  },
  {
    id: 'maxWorkMin',
    source: 'minutes',
    name: 'Work time at most',
    reads: 'Work time at most',
    hint: RECORDED,
  },
  {
    id: 'maxTotalMin',
    source: 'minutes',
    name: 'Total time at most',
    reads: 'Total time at most',
    hint: RECORDED,
  },
  {
    id: 'maxComplexity',
    source: 'complexity',
    name: 'Complexity at most',
    reads: 'Complexity at most',
    hint: RECORDED,
  },
];

function isLimit(id: FilterKind['id']): id is LimitId {
  return id === 'maxWorkMin' || id === 'maxTotalMin' || id === 'maxComplexity';
}

/** What a search asks of one kind of filter: ids, or a limit as text; none when it is not used. */
export function valuesOf(state: SearchState, { id }: FilterKind): string[] {
  if (!isLimit(id)) return state[id];
  const limit = state[id];
  return limit === null ? [] : [String(limit)];
}

/** The change that adds a filter; a limit, having one value, is replaced. */
export function withFilter(
  state: SearchState,
  { id }: FilterKind,
  value: string,
): Partial<SearchState> {
  if (isLimit(id)) return { [id]: Number(value) };
  const values = [...new Set([...state[id], value])];
  return { [id]: id === 'derived' ? values.filter(isDerivedKey) : values };
}

/** The change that takes one filter away. */
export function withoutFilter(
  state: SearchState,
  { id }: FilterKind,
  value: string,
): Partial<SearchState> {
  return { [id]: isLimit(id) ? null : state[id].filter((other) => other !== value) };
}

/** Move focus to where a filter is added: the button, or the box while one is being chosen. */
export function focusAddFilter(filters: RefObject<HTMLElement | null>) {
  filters.current?.querySelector<HTMLElement>('.add-filter button, .combo-input')?.focus();
}

/** The time limits offered, in minutes. The address can hold any other. */
const TIME_LIMITS = [10, 15, 20, 30, 45, 60, 90, 120, 180, 240, 360, 480, 720, 1440, 2880];

/** A limit in words: "1 h 30 min", "4 of 10". */
export function limitText(source: 'minutes' | 'complexity', value: string): string {
  return source === 'minutes' ? formatDuration(Number(value) * 60) : `${value} of 10`;
}

export const MINUTE_OPTIONS: ComboOption[] = TIME_LIMITS.map((minutes) => ({
  id: String(minutes),
  label: limitText('minutes', String(minutes)),
  names: [`${minutes} min`], // so that "90" finds "1 h 30 min"
}));

export const COMPLEXITY_OPTIONS: ComboOption[] = Array.from({ length: 10 }, (_, i) => ({
  id: String(i + 1),
  label: limitText('complexity', String(i + 1)),
}));
