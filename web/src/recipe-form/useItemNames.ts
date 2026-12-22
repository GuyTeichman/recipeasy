import { useMemo } from 'react';
import { useListAllVariants, useListRecipes } from '../api/generated/recipeasy';
import type { ItemNames } from './conflict';

/**
 * Every recipe's title and variant's name by id, for sub-recipe lines, which hold only ids. Wait
 * while `loading`: two sub-recipes not named yet read the same. `failed` when some never loaded.
 */
export function useItemNames(): { names: ItemNames; loading: boolean; failed: boolean } {
  const recipes = useListRecipes();
  const variants = useListAllVariants();
  const names = useMemo(
    () =>
      new Map([
        ...(recipes.data ?? []).map((recipe) => [recipe.id, recipe.title] as const),
        ...(variants.data ?? []).map((variant) => [variant.id, variant.name] as const),
      ]),
    [recipes.data, variants.data],
  );
  // Only the first time: a retry after a failure must not take the comparison off the screen.
  const loading = [recipes, variants].some((query) => query.isLoading && !query.isFetched);
  const missing = recipes.data === undefined || variants.data === undefined;
  return { names, loading, failed: missing && !loading };
}
