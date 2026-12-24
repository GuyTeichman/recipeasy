import { describe, expect, it } from 'vitest';
import { FILTER_KINDS, type FilterKind, valuesOf, withFilter, withoutFilter } from './filters';
import {
  activeFilterCount,
  EMPTY_SEARCH,
  readSearchState,
  type SearchState,
  writeSearchState,
} from './searchState';

const A = '0b6c1d2e-0000-4000-8000-0000000000a1';
const B = '0b6c1d2e-0000-4000-8000-0000000000b2';

function kind(id: FilterKind['id']): FilterKind {
  return FILTER_KINDS.find((candidate) => candidate.id === id)!;
}

describe('filter kinds', () => {
  // Everything a search can be narrowed by, in the address as it has always been written.
  it.each([
    ['derived', 'vegan', '?derived=vegan'],
    ['tags', A, `?tag=${A}`],
    ['excludeTags', A, `?exclude_tag=${A}`],
    ['ingredients', A, `?ingredient=${A}`],
    ['excludeIngredients', A, `?exclude_ingredient=${A}`],
    ['categories', A, `?category=${A}`],
    ['excludeCategories', A, `?exclude_category=${A}`],
    ['maxWorkMin', '30', '?max_work=30'],
    ['maxTotalMin', '90', '?max_total=90'],
    ['maxComplexity', '4', '?max_complexity=4'],
  ] as const)('%s is added, read back and taken away', (id, value, address) => {
    const added: SearchState = { ...EMPTY_SEARCH, ...withFilter(EMPTY_SEARCH, kind(id), value) };
    expect(`?${writeSearchState(added)}`).toBe(address);
    const read = readSearchState(new URLSearchParams(address));
    expect(valuesOf(read, kind(id))).toEqual([value]);
    expect(FILTER_KINDS.flatMap((every) => valuesOf(read, every))).toEqual([value]);
    expect({ ...read, ...withoutFilter(read, kind(id), value) }).toEqual(EMPTY_SEARCH);
  });

  it('counts the same filters as the search state does', () => {
    const state = readSearchState(
      new URLSearchParams(`tag=${A}&tag=${B}&derived=vegan&max_work=0&max_complexity=3`),
    );
    expect(FILTER_KINDS.flatMap((every) => valuesOf(state, every))).toHaveLength(5);
    expect(activeFilterCount(state)).toBe(5);
  });

  it('adds to a list, and replaces a limit', () => {
    const state = { ...EMPTY_SEARCH, tags: [A], maxTotalMin: 60 };
    expect(withFilter(state, kind('tags'), B)).toEqual({ tags: [A, B] });
    expect(withFilter(state, kind('tags'), A)).toEqual({ tags: [A] });
    expect(withFilter(state, kind('maxTotalMin'), '90')).toEqual({ maxTotalMin: 90 });
  });

  it('takes away only the one named', () => {
    const state = { ...EMPTY_SEARCH, ingredients: [A, B], excludeIngredients: [] };
    expect(withoutFilter(state, kind('ingredients'), A)).toEqual({ ingredients: [B] });
  });

  it('never adds a diet tag the search does not take', () => {
    expect(withFilter(EMPTY_SEARCH, kind('derived'), 'keto')).toEqual({ derived: [] });
  });
});
