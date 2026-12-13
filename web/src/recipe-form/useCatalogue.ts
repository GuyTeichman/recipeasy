import { useQueryClient } from '@tanstack/react-query';
import { useMemo } from 'react';
import {
  createIngredient,
  getListIngredientsQueryKey,
  getListRecipesQueryKey,
  listIngredients,
  listRecipes,
} from '../api/generated/recipeasy';
import type { LineItem } from './draft';
import type { Catalogue, SearchResult } from './IngredientPicker';

/** Matches shown per kind, so a short query doesn't list the whole catalogue. */
const LIMIT = 8;
/** The lists are refetched at most this often while picking. */
const STALE_MS = 30_000;

/** A search key: case, accents and spacing ignored, like the backend's name key. */
export function searchKey(value: string): string {
  return value
    .normalize('NFKD')
    .replace(/\p{M}/gu, '')
    .toLowerCase()
    .split(/\s+/u)
    .filter(Boolean)
    .join(' ');
}

/** Best matches first: a name that starts with the query, then one that contains it, alphabetically. */
export function rank<T>(
  items: readonly T[],
  query: string,
  names: (item: T) => string[],
  label: (item: T) => string,
) {
  const key = searchKey(query);
  const scored = items.flatMap((item) => {
    const keys = names(item).map(searchKey);
    if (keys.some((name) => name.startsWith(key))) return [{ item, score: 0 }];
    if (keys.some((name) => name.includes(key))) return [{ item, score: 1 }];
    return [];
  });
  scored.sort((a, b) => a.score - b.score || label(a.item).localeCompare(label(b.item)));
  return scored.slice(0, LIMIT).map(({ item }) => item);
}

/**
 * The catalogue for the recipe form, through the API. The API has no search endpoint, so this keeps
 * the ingredient and recipe lists in the query cache and filters them here; the picker's pause
 * before searching keeps that cheap. `excludeRecipeId` keeps a recipe from being its own sub-recipe.
 */
export function useCatalogue(excludeRecipeId?: string): Catalogue {
  const queryClient = useQueryClient();
  return useMemo(
    () => ({
      search: async (query: string): Promise<SearchResult[]> => {
        const [ingredients, recipes] = await Promise.all([
          queryClient.fetchQuery({
            queryKey: getListIngredientsQueryKey(),
            queryFn: ({ signal }) => listIngredients({ signal }),
            staleTime: STALE_MS,
          }),
          queryClient.fetchQuery({
            queryKey: getListRecipesQueryKey(),
            queryFn: ({ signal }) => listRecipes({ signal }),
            staleTime: STALE_MS,
          }),
        ]);
        const ingredientItems = rank(
          ingredients,
          query,
          (i) => [i.name, ...i.aliases],
          (i) => i.name,
        ).map((i): SearchResult => ({
          kind: 'ingredient',
          id: i.id,
          name: i.name,
          aliases: i.aliases,
        }));
        const recipeItems = rank(
          recipes.filter((r) => r.id !== excludeRecipeId),
          query,
          (r) => [r.title],
          (r) => r.title,
        ).map((r): LineItem => ({ kind: 'recipe', id: r.id, name: r.title }));
        return [...ingredientItems, ...recipeItems];
      },
      createIngredient: async (name: string): Promise<LineItem> => {
        const created = await createIngredient({ name });
        await queryClient.invalidateQueries({ queryKey: getListIngredientsQueryKey() });
        return { kind: 'ingredient', id: created.id, name: created.name };
      },
    }),
    [queryClient, excludeRecipeId],
  );
}
