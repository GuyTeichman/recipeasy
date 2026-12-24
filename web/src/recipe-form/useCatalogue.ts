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

/** How well a name matches: 0 is it, 1 starts with it, 2 contains it; null does not. */
function closeness(name: string, key: string): number | null {
  const at = searchKey(name).indexOf(key);
  if (at === -1) return null;
  return at > 0 ? 2 : searchKey(name) === key ? 0 : 1;
}

/** The closest of `names`; Infinity when none matches. */
const closest = (names: readonly string[], key: string) =>
  Math.min(...names.map((name) => closeness(name, key) ?? Infinity));

interface Ranked {
  score: number;
  result: SearchResult;
}

/**
 * The best matches among `items`, by their own names or an alias, alphabetically where equal. A match
 * says which alias it was found by when no name of its own is as close to what was typed.
 */
function rank<T>(
  items: readonly T[],
  query: string,
  {
    names,
    aliases = () => [],
    result,
  }: {
    names: (item: T) => string[];
    /** Each alias, and the ways of writing it that find the item. */
    aliases?: (item: T) => { alias: string; as: string[] }[];
    result: (item: T) => SearchResult;
  },
): Ranked[] {
  const key = searchKey(query);
  const ranked = items.flatMap((item) => {
    const own = closest(names(item), key);
    let score = own;
    let matchedAlias: string | undefined;
    for (const { alias, as } of aliases(item)) {
      const found = closest(as, key);
      if (found < score) [score, matchedAlias] = [found, alias];
    }
    if (score === Infinity) return [];
    return [
      { score, result: { ...result(item), ...(matchedAlias !== undefined && { matchedAlias }) } },
    ];
  });
  const label = ({ result: { name, variantName } }: Ranked) => `${name} ${variantName ?? ''}`;
  ranked.sort((a, b) => a.score - b.score || label(a).localeCompare(label(b)));
  return ranked.slice(0, LIMIT);
}

const alone = (aliases: readonly string[]) => aliases.map((alias) => ({ alias, as: [alias] }));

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
        const aliasesOf = new Map(recipes.map((r) => [r.id, r.aliases]));
        const matches = [
          ...rank(ingredients, query, {
            names: (i) => [i.name],
            aliases: (i) => alone(i.aliases),
            result: (i) => ({ kind: 'ingredient', id: i.id, name: i.name, aliases: i.aliases }),
          }),
          ...rank(
            recipes.filter((r) => r.id !== excludeRecipeId),
            query,
            {
              names: (r) => [r.title],
              aliases: (r) => alone(r.aliases),
              result: (r) => ({ kind: 'recipe', id: r.id, name: r.title }),
            },
          ),
          // By its name and its base's together too: a variant of a ganache may be called just "Vegan".
          ...rank(
            variants.filter((v) => v.recipe_id !== excludeRecipeId && v.problem !== 'unreadable'),
            query,
            {
              names: (v) => [v.name, `${v.name} ${v.base_title}`, `${v.base_title} ${v.name}`],
              aliases: (v) =>
                (aliasesOf.get(v.recipe_id) ?? []).map((alias) => ({
                  alias,
                  as: [`${v.name} ${alias}`, `${alias} ${v.name}`],
                })),
              result: (v) => ({
                kind: 'recipe',
                id: v.recipe_id,
                name: v.base_title,
                variantId: v.id,
                variantName: v.name,
              }),
            },
          ),
        ];
        // The closest first, whatever it is; of those as close, ingredients, recipes, then variants.
        return matches.toSorted((a, b) => a.score - b.score).map(({ result }) => result);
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
