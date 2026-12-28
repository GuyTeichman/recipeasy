/**
 * The import review's last, optional step (#532): "New ingredients", for the ingredients the saved
 * recipe uses that have no category and no recorded flag. Which those are is asked of the server
 * (the review creates an ingredient the moment "Create" is pressed, so the page cannot tell).
 */
import type { QueryClient } from '@tanstack/react-query';
import {
  getListIngredientsNeedingDetailsQueryKey,
  listIngredientsNeedingDetails,
} from '../api/generated/recipeasy';
import type { FlagOut } from '../api/generated/recipeasy.schemas';
import { animalDerivedOnSave } from '../ingredient-form/draft';

export const newIngredientsPath = (importId: string) => `/imports/${importId}/new-ingredients`;

/**
 * Where a saved import goes on to: its "New ingredients" step when the server lists any of the
 * recipe's ingredients as needing details, else the recipe. With no answer (offline, an error), the
 * recipe: it is saved already, and the step is optional.
 */
export async function afterSaving(
  queryClient: QueryClient,
  importId: string,
  recipeId: string,
): Promise<string> {
  // The cook waits on it after pressing save: past a few seconds, the recipe, as with no answer.
  const controller = new AbortController();
  let timer: ReturnType<typeof setTimeout> | undefined;
  const late = new Promise<never>((_, reject) => {
    timer = setTimeout(() => {
      controller.abort();
      reject(new Error('no answer in time'));
    }, NEEDING_DETAILS_WAIT_MS);
  });
  try {
    const asked = listIngredientsNeedingDetails(recipeId, { signal: controller.signal });
    const needing = await Promise.race([asked, late]);
    if (needing.length === 0) return `/recipes/${recipeId}`;
    queryClient.setQueryData(getListIngredientsNeedingDetailsQueryKey(recipeId), needing);
    return newIngredientsPath(importId);
  } catch {
    return `/recipes/${recipeId}`;
  } finally {
    clearTimeout(timer);
  }
}

/** How long saving waits to learn whether any ingredient needs details. */
export const NEEDING_DETAILS_WAIT_MS = 5_000;

/** Shown on every card once a category is picked: the commonest allergens. */
const ALWAYS_SHOWN = ['gluten', 'dairy', 'egg'];

/**
 * The flags a card shows unfolded once a category is picked, in the guide's order: the commonest
 * allergens and every flag recorded yes (what the category says the ingredient is). The rest are
 * folded away, for the cook to open.
 */
export function featuredFlags(rows: readonly FlagOut[], flags: Record<string, boolean>): string[] {
  return rows
    .filter((row) => flags[row.key] === true || ALWAYS_SHOWN.includes(row.key))
    .map((row) => row.key);
}

/**
 * The flags shown unfolded now: those featured at the last pick, and animal-derived while saving
 * would fill it in or refuse it, so what is said about it is in sight.
 */
export function shownFlags(
  rows: readonly FlagOut[],
  featured: readonly string[],
  flags: Record<string, boolean>,
): { shown: FlagOut[]; folded: FlagOut[] } {
  const animal = animalDerivedOnSave(flags) !== null;
  const isShown = (key: string) => featured.includes(key) || (animal && key === 'animal_derived');
  return {
    shown: rows.filter((row) => isShown(row.key)),
    folded: rows.filter((row) => !isShown(row.key)),
  };
}
