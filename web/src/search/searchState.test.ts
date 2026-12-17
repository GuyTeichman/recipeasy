import { describe, expect, it } from 'vitest';
import {
  EMPTY_SEARCH,
  activeFilterCount,
  readSearchState,
  toQueryParams,
  writeSearchState,
  type SearchState,
} from './searchState';

// Invented ids, in the lowercase uuid form the app mints.
const CAKE = '0b6c1d2e-0000-4000-8000-000000000001';
const SOUP = '0b6c1d2e-0000-4000-8000-000000000002';
const HAZELNUT = '0b6c1d2e-0000-4000-8000-000000000003';
const BUTTER = '0b6c1d2e-0000-4000-8000-000000000004';
const NUTS = '0b6c1d2e-0000-4000-8000-000000000005';
const DAIRY = '0b6c1d2e-0000-4000-8000-000000000006';

function read(query: string): SearchState {
  return readSearchState(new URLSearchParams(query));
}

const FULL: SearchState = {
  q: 'choc cake',
  tags: [CAKE],
  excludeTags: [SOUP],
  derived: ['vegan', 'gluten_free'],
  ingredients: [HAZELNUT],
  excludeIngredients: [BUTTER],
  categories: [NUTS],
  excludeCategories: [DAIRY],
  maxWorkMin: 30,
  maxTotalMin: 90,
  maxComplexity: 4,
  group: true,
};

describe('readSearchState', () => {
  it('reads an empty address as no words and no filters', () => {
    expect(read('')).toEqual(EMPTY_SEARCH);
  });

  it('reads every filter from its parameter, repeated ones in order', () => {
    expect(
      read(
        `q=choc+cake&tag=${CAKE}&exclude_tag=${SOUP}&derived=vegan&derived=gluten_free` +
          `&ingredient=${HAZELNUT}&exclude_ingredient=${BUTTER}&category=${NUTS}` +
          `&exclude_category=${DAIRY}&max_work=30&max_total=90&max_complexity=4&group=1`,
      ),
    ).toEqual(FULL);
  });

  it('drops ids that are not lowercase uuids, so a mangled bookmark cannot fail the search', () => {
    expect(read(`tag=cake&tag=${CAKE.toUpperCase()}&tag=${CAKE}`).tags).toEqual([CAKE]);
  });

  it('keeps each id once', () => {
    expect(read(`ingredient=${HAZELNUT}&ingredient=${HAZELNUT}`).ingredients).toEqual([HAZELNUT]);
  });

  it('keeps an id that is both included and excluded only as included, as the controls show it', () => {
    const state = read(`tag=${CAKE}&exclude_tag=${CAKE}&exclude_tag=${SOUP}`);
    expect(state.tags).toEqual([CAKE]);
    expect(state.excludeTags).toEqual([SOUP]);
  });

  it('drops a derived tag the API does not know', () => {
    expect(read('derived=vegan&derived=keto&derived=VEGAN').derived).toEqual(['vegan']);
  });

  it('keeps at most 50 values of a filter, the most the API takes', () => {
    const ids = Array.from(
      { length: 60 },
      (_, i) => `0b6c1d2e-0000-4000-8000-${String(i).padStart(12, '0')}`,
    );
    const state = read(ids.map((id) => `tag=${id}`).join('&'));
    expect(state.tags).toEqual(ids.slice(0, 50));
  });

  it('reads limits as whole minutes and complexity as 1 to 10, ignoring anything else', () => {
    expect(read('max_work=0&max_total=527040&max_complexity=10')).toMatchObject({
      maxWorkMin: 0,
      maxTotalMin: 527040,
      maxComplexity: 10,
    });
    for (const bad of ['-5', '1.5', 'abc', '', '527041', ' 5']) {
      expect(read(`max_work=${encodeURIComponent(bad)}`).maxWorkMin).toBeNull();
    }
    for (const bad of ['0', '11', '2.5']) {
      expect(read(`max_complexity=${bad}`).maxComplexity).toBeNull();
    }
  });

  it('cuts the words to the 200 characters the API takes, so a long link still searches', () => {
    expect(read(`q=${'a'.repeat(250)}`).q).toBe('a'.repeat(200));
  });

  it('groups only for group=1', () => {
    expect(read('group=1').group).toBe(true);
    expect(read('group=yes').group).toBe(false);
  });
});

describe('writeSearchState', () => {
  it('writes nothing for an empty search', () => {
    expect(writeSearchState(EMPTY_SEARCH).toString()).toBe('');
  });

  it('round-trips every field through the address', () => {
    expect(readSearchState(writeSearchState(FULL))).toEqual(FULL);
  });

  it('writes each value under its own parameter, limits in minutes', () => {
    expect(writeSearchState(FULL).toString()).toBe(
      `q=choc+cake&tag=${CAKE}&exclude_tag=${SOUP}&derived=vegan&derived=gluten_free` +
        `&ingredient=${HAZELNUT}&exclude_ingredient=${BUTTER}&category=${NUTS}` +
        `&exclude_category=${DAIRY}&max_work=30&max_total=90&max_complexity=4&group=1`,
    );
  });

  it('keeps a zero limit, which is a real limit, not none', () => {
    expect(writeSearchState({ ...EMPTY_SEARCH, maxWorkMin: 0 }).toString()).toBe('max_work=0');
  });

  it('leaves out words that are only spaces', () => {
    expect(writeSearchState({ ...EMPTY_SEARCH, q: '   ' }).toString()).toBe('');
  });
});

describe('toQueryParams', () => {
  it('asks for every recipe when nothing is chosen', () => {
    expect(toQueryParams(EMPTY_SEARCH)).toEqual({});
  });

  it('sends every filter under the API name, limits in seconds, without the grouping option', () => {
    expect(toQueryParams(FULL)).toEqual({
      q: 'choc cake',
      tag: [CAKE],
      exclude_tag: [SOUP],
      derived: ['vegan', 'gluten_free'],
      ingredient: [HAZELNUT],
      exclude_ingredient: [BUTTER],
      category: [NUTS],
      exclude_category: [DAIRY],
      max_work_time_s: 1800,
      max_total_time_s: 5400,
      max_complexity: 4,
    });
  });

  it('sends a zero limit and leaves out empty lists and unset limits', () => {
    expect(toQueryParams({ ...EMPTY_SEARCH, maxTotalMin: 0, tags: [CAKE] })).toEqual({
      tag: [CAKE],
      max_total_time_s: 0,
    });
  });

  it('trims the words, and sends none when only spaces were typed', () => {
    expect(toQueryParams({ ...EMPTY_SEARCH, q: '  tart ' })).toEqual({ q: 'tart' });
    expect(toQueryParams({ ...EMPTY_SEARCH, q: '   ' })).toEqual({});
  });
});

describe('activeFilterCount', () => {
  it('counts each chosen value and limit, not the words or the grouping option', () => {
    expect(activeFilterCount(EMPTY_SEARCH)).toBe(0);
    expect(activeFilterCount({ ...EMPTY_SEARCH, q: 'tart', group: true })).toBe(0);
    // 1 + 1 + 2 + 1 + 1 + 1 + 1 values, and 3 limits.
    expect(activeFilterCount(FULL)).toBe(11);
  });
});
