import {
  SearchRecipesDerivedItem,
  type SearchRecipesParams,
} from '../api/generated/recipeasy.schemas';

/** A derived tag a search can require to read yes. */
export type DerivedKey = SearchRecipesDerivedItem;

/**
 * What a search asks for: its words, its filters, and how the results are laid out. It lives in the
 * address, so a search can be bookmarked and the back button steps through it.
 */
export interface SearchState {
  q: string;
  tags: string[];
  excludeTags: string[];
  derived: DerivedKey[];
  ingredients: string[];
  excludeIngredients: string[];
  categories: string[];
  excludeCategories: string[];
  /** Limits in whole minutes (the API takes seconds); null for none. */
  maxWorkMin: number | null;
  maxTotalMin: number | null;
  maxComplexity: number | null;
  /** Show variants under their base recipe. */
  group: boolean;
}

export const EMPTY_SEARCH: SearchState = {
  q: '',
  tags: [],
  excludeTags: [],
  derived: [],
  ingredients: [],
  excludeIngredients: [],
  categories: [],
  excludeCategories: [],
  maxWorkMin: null,
  maxTotalMin: null,
  maxComplexity: null,
  group: false,
};

/** Longest words the API takes. */
export const MAX_QUERY = 200;
/** Most values one filter takes, as the API does. */
export const MAX_VALUES = 50;
/** The API's longest duration (366 days), in minutes. */
const MAX_MINUTES = 31_622_400 / 60;

// Ids are lowercase uuids; anything else names nothing, and sent on it would fail the whole search.
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const DERIVED_KEYS = new Set<string>(Object.values(SearchRecipesDerivedItem));

export function isDerivedKey(value: string): value is DerivedKey {
  return DERIVED_KEYS.has(value);
}

function unique<T>(values: T[]): T[] {
  return [...new Set(values)].slice(0, MAX_VALUES);
}

function ids(params: URLSearchParams, name: string): string[] {
  return unique(params.getAll(name).filter((id) => UUID.test(id)));
}

/** A whole number in [min, max] written plainly ("30"), else null. */
function wholeNumber(value: string | null, min: number, max: number): number | null {
  if (value === null || !/^\d+$/.test(value)) return null;
  const number = Number(value);
  return number >= min && number <= max ? number : null;
}

/**
 * The search an address asks for. Anything malformed (a hand-edited or old bookmark) is dropped
 * rather than sent, so it can't turn the whole search into an error.
 */
export function readSearchState(params: URLSearchParams): SearchState {
  const tags = ids(params, 'tag');
  const ingredients = ids(params, 'ingredient');
  const categories = ids(params, 'category');
  // The controls show each tag, ingredient or category as with, without or either; one named both
  // ways shows as "with", so the address must say the same.
  const without = (name: string, included: string[]) =>
    ids(params, name).filter((id) => !included.includes(id));
  return {
    // Cut to the API's limit, as the box is: longer, the search would fail with no filter to clear.
    q: (params.get('q') ?? '').slice(0, MAX_QUERY),
    tags,
    excludeTags: without('exclude_tag', tags),
    derived: unique(params.getAll('derived').filter(isDerivedKey)),
    ingredients,
    excludeIngredients: without('exclude_ingredient', ingredients),
    categories,
    excludeCategories: without('exclude_category', categories),
    maxWorkMin: wholeNumber(params.get('max_work'), 0, MAX_MINUTES),
    maxTotalMin: wholeNumber(params.get('max_total'), 0, MAX_MINUTES),
    maxComplexity: wholeNumber(params.get('max_complexity'), 1, 10),
    group: params.get('group') === '1',
  };
}

/** The address for a search: only what is set, in a fixed order. */
export function writeSearchState(state: SearchState): URLSearchParams {
  const params = new URLSearchParams();
  if (state.q.trim() !== '') params.set('q', state.q);
  const lists: [string, string[]][] = [
    ['tag', state.tags],
    ['exclude_tag', state.excludeTags],
    ['derived', state.derived],
    ['ingredient', state.ingredients],
    ['exclude_ingredient', state.excludeIngredients],
    ['category', state.categories],
    ['exclude_category', state.excludeCategories],
  ];
  for (const [name, values] of lists) for (const value of values) params.append(name, value);
  const numbers: [string, number | null][] = [
    ['max_work', state.maxWorkMin],
    ['max_total', state.maxTotalMin],
    ['max_complexity', state.maxComplexity],
  ];
  for (const [name, value] of numbers) if (value !== null) params.set(name, String(value));
  if (state.group) params.set('group', '1');
  return params;
}

/** The API request for a search: only what is set, limits in seconds. */
export function toQueryParams(state: SearchState): SearchRecipesParams {
  const params: SearchRecipesParams = {};
  const q = state.q.trim();
  if (q !== '') params.q = q;
  if (state.tags.length > 0) params.tag = state.tags;
  if (state.excludeTags.length > 0) params.exclude_tag = state.excludeTags;
  if (state.derived.length > 0) params.derived = state.derived;
  if (state.ingredients.length > 0) params.ingredient = state.ingredients;
  if (state.excludeIngredients.length > 0) params.exclude_ingredient = state.excludeIngredients;
  if (state.categories.length > 0) params.category = state.categories;
  if (state.excludeCategories.length > 0) params.exclude_category = state.excludeCategories;
  if (state.maxWorkMin !== null) params.max_work_time_s = state.maxWorkMin * 60;
  if (state.maxTotalMin !== null) params.max_total_time_s = state.maxTotalMin * 60;
  if (state.maxComplexity !== null) params.max_complexity = state.maxComplexity;
  return params;
}

/** How many filters are set (each chosen value and each limit), for the filters button. */
export function activeFilterCount(state: SearchState): number {
  const limits = [state.maxWorkMin, state.maxTotalMin, state.maxComplexity];
  return (
    state.tags.length +
    state.excludeTags.length +
    state.derived.length +
    state.ingredients.length +
    state.excludeIngredients.length +
    state.categories.length +
    state.excludeCategories.length +
    limits.filter((limit) => limit !== null).length
  );
}
