import { useQueryClient } from '@tanstack/react-query';
import { useMemo } from 'react';
import {
  createIngredient,
  getListAllVariantsQueryKey,
  getListIngredientsQueryKey,
  getListRecipesQueryKey,
  listAllVariants,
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
 * the ingredient, recipe and variant lists in the query cache and filters them here; the picker's
 * pause before searching keeps that cheap. `excludeRecipeId` keeps a recipe from being its own
 * sub-recipe, itself or as one of its variants. `variants` offers recipes' variants too: for a form
 * that also shows and changes which variant a line uses (`subRecipeVariant`).
 */
export function useCatalogue(
  excludeRecipeId?: string,
  { variants: withVariants = false }: { variants?: boolean } = {},
): Catalogue {
  const queryClient = useQueryClient();
  return useMemo(
    () => ({
      offersVariants: withVariants,
      search: async (query: string): Promise<SearchResult[]> => {
        const [ingredients, recipes, variants] = await Promise.all([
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
          withVariants
            ? queryClient
                .fetchQuery({
                  queryKey: getListAllVariantsQueryKey(),
                  queryFn: ({ signal }) => listAllVariants({ signal }),
                  staleTime: STALE_MS,
                  // Not tried again: the other results would wait for it.
                  retry: false,
                })
                // Without the variants, the ingredients and recipes are still worth offering.
                .catch(() => [])
            : [],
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
          (r) => [r.title, ...r.aliases],
          (r) => r.title,
        ).map((r): LineItem => ({ kind: 'recipe', id: r.id, name: r.title }));
        // By its name and its base's together too: a variant of a ganache may be called just "Vegan".
        const variantItems = rank(
          variants.filter((v) => v.recipe_id !== excludeRecipeId && v.problem !== 'unreadable'),
          query,
          (v) => [v.name, `${v.name} ${v.base_title}`, `${v.base_title} ${v.name}`],
          (v) => `${v.base_title} ${v.name}`,
        ).map((v): SearchResult => ({
          kind: 'recipe',
          id: v.recipe_id,
          name: v.base_title,
          variantId: v.id,
          variantName: v.name,
        }));
        return [...ingredientItems, ...recipeItems, ...variantItems];
      },
      createIngredient: async (name: string): Promise<LineItem> => {
        const created = await createIngredient({ name });
        await queryClient.invalidateQueries({ queryKey: getListIngredientsQueryKey() });
        return { kind: 'ingredient', id: created.id, name: created.name };
      },
    }),
    [queryClient, excludeRecipeId, withVariants],
  );
}
