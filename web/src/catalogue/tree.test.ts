import { describe, expect, it } from 'vitest';
import type { CategoryOut } from '../api/generated/recipeasy.schemas';
import { categoryTree, insideOf } from './tree';

const cat = (id: string, name: string, parent_id: string | null = null): CategoryOut => ({
  id,
  name,
  parent_id,
  implied_flags: {},
});

// Pantry > (Tree nuts > Pistachios, Flours), and Baking apart; given out of order on purpose.
const CATEGORIES = [
  cat('pist', 'Pistachios', 'nuts'),
  cat('baking', 'Baking'),
  cat('nuts', 'Tree nuts', 'pantry'),
  cat('pantry', 'Pantry'),
  cat('flour', 'Flours', 'pantry'),
];

describe('categoryTree', () => {
  it('lists each category after its parent, siblings by name, with its depth and path', () => {
    expect(
      categoryTree(CATEGORIES).map(({ category, depth, path }) => [category.id, depth, path]),
    ).toEqual([
      ['baking', 0, 'Baking'],
      ['pantry', 0, 'Pantry'],
      ['flour', 1, 'Pantry / Flours'],
      ['nuts', 1, 'Pantry / Tree nuts'],
      ['pist', 2, 'Pantry / Tree nuts / Pistachios'],
    ]);
  });

  it('shows a category whose parent is missing, or caught in a cycle, at the top', () => {
    const odd = [cat('lost', 'Lost', 'gone'), cat('a', 'A', 'b'), cat('b', 'B', 'a')];
    expect(categoryTree(odd).map(({ category, depth }) => [category.id, depth])).toEqual([
      ['lost', 0],
      ['a', 0],
      ['b', 0],
    ]);
  });
});

describe('insideOf', () => {
  it('is the category and every category under it, however deep', () => {
    expect(insideOf(CATEGORIES, 'pantry')).toEqual(new Set(['pantry', 'nuts', 'pist', 'flour']));
    expect(insideOf(CATEGORIES, 'nuts')).toEqual(new Set(['nuts', 'pist']));
    expect(insideOf(CATEGORIES, 'baking')).toEqual(new Set(['baking']));
  });
});
