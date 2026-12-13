import { useListIngredients, useListRecipes } from '../api/generated/recipeasy';
import type { Names } from './changes';

/** Names for describing operations: ingredients and recipes by id, null while unknown or deleted. */
export function useNames(): Names {
  const ingredients = useListIngredients({ query: { staleTime: 30_000 } });
  const recipes = useListRecipes({ query: { staleTime: 30_000 } });
  return {
    ingredient: (id) => ingredients.data?.find((i) => i.id === id)?.name ?? null,
    recipe: (id) => recipes.data?.find((r) => r.id === id)?.title ?? null,
  };
}
