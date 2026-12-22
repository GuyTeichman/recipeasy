import { useMemo } from 'react';
import { useListAllVariants, useListRecipes } from '../api/generated/recipeasy';
import type { ItemNames } from './conflict';

/** Every recipe's title and variant's name by id, as far as loaded: sub-recipe lines hold only ids. */
export function useItemNames(): ItemNames {
  const { data: recipes } = useListRecipes();
  const { data: variants } = useListAllVariants();
  return useMemo(
    () =>
      new Map([
        ...(recipes ?? []).map((recipe) => [recipe.id, recipe.title] as const),
        ...(variants ?? []).map((variant) => [variant.id, variant.name] as const),
      ]),
    [recipes, variants],
  );
}
