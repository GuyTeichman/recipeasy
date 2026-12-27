// What the search page shows before anything is typed (#392): the recipes opened on this device, and
// the ones changed last by the server's dates. Only page keys are kept here (a recipe's id, or
// "recipeId/variantId"); names come from the recipe and variant lists, so a renamed recipe shows its
// new name, and one that is gone shows nothing. Storage can throw (disabled, private mode); then
// nothing is remembered, and the page still works.
import type { RecipeSummaryOut, VariantListEntryOut } from '../api/generated/recipeasy.schemas';
import { pageKey, type PageKey } from '../offline/policy';

export const OPENED_KEY = 'recipeasy.recentlyOpened';
/** Most pages remembered as recently opened, and shown. */
export const OPENED_LIMIT = 8;
/** Most recipes and variants shown as recently changed. */
export const CHANGED_LIMIT = 8;

/** A recipe or variant the start of search links to. */
export interface RecentEntry {
  key: PageKey;
  href: string;
  /** The recipe's title, or the variant's own name. */
  title: string;
  /** A variant's base recipe's title; null for a recipe. */
  variantOf: string | null;
  /** When the server last saved it. */
  updatedAt: string;
}

/** `key` opened now: first, once, the least recent past the limit dropped. Pure. */
export function recordOpened(keys: readonly PageKey[], key: PageKey): PageKey[] {
  return [key, ...keys.filter((k) => k !== key)].slice(0, OPENED_LIMIT);
}

/** The recently opened pages, most recent first; none when nothing readable is stored. */
export function readOpened(): PageKey[] {
  try {
    const stored: unknown = JSON.parse(localStorage.getItem(OPENED_KEY) ?? '[]');
    return Array.isArray(stored)
      ? stored.filter((key): key is string => typeof key === 'string').slice(0, OPENED_LIMIT)
      : [];
  } catch {
    return [];
  }
}

function saveOpened(keys: readonly PageKey[]) {
  try {
    localStorage.setItem(OPENED_KEY, JSON.stringify(keys));
  } catch {
    // Not remembered: search starts without it.
  }
}

/** The cook opened a recipe's or a variant's page. */
export function noteOpened(recipeId: string, variantId?: string) {
  saveOpened(recordOpened(readOpened(), pageKey(recipeId, variantId)));
}

/** Forget what was opened here, as signing out forgets the account's other traces on the device. */
export function forgetOpened() {
  try {
    localStorage.removeItem(OPENED_KEY);
  } catch {
    // Nothing stored.
  }
}

function entries(
  recipes: readonly RecipeSummaryOut[],
  variants: readonly VariantListEntryOut[],
): Map<PageKey, RecentEntry> {
  const found = new Map<PageKey, RecentEntry>();
  for (const recipe of recipes) {
    found.set(recipe.id, {
      key: recipe.id,
      href: `/recipes/${recipe.id}`,
      title: recipe.title,
      variantOf: null,
      updatedAt: recipe.updated_at,
    });
  }
  for (const variant of variants) {
    const key = pageKey(variant.recipe_id, variant.id);
    found.set(key, {
      key,
      href: `/recipes/${variant.recipe_id}/variants/${variant.id}`,
      title: variant.name,
      variantOf: variant.base_title,
      updatedAt: variant.updated_at,
    });
  }
  return found;
}

/** The opened pages named from the lists, in order; a page whose recipe or variant is gone is left out. */
export function openedEntries(
  keys: readonly PageKey[],
  recipes: readonly RecipeSummaryOut[],
  variants: readonly VariantListEntryOut[],
): RecentEntry[] {
  const known = entries(recipes, variants);
  return keys.flatMap((key) => known.get(key) ?? []);
}

/** Forget on the device the opened pages the lists (both read in full) no longer hold. */
export function pruneOpened(
  recipes: readonly RecipeSummaryOut[],
  variants: readonly VariantListEntryOut[],
) {
  const stored = readOpened();
  const kept = openedEntries(stored, recipes, variants).map((entry) => entry.key);
  if (kept.length !== stored.length) saveOpened(kept);
}

/** Every recipe and variant by when it was last saved, newest first, at most `limit`. */
export function recentlyChanged(
  recipes: readonly RecipeSummaryOut[],
  variants: readonly VariantListEntryOut[],
  limit = CHANGED_LIMIT,
): RecentEntry[] {
  return [...entries(recipes, variants).values()]
    .sort((a, b) => b.updatedAt.localeCompare(a.updatedAt) || a.title.localeCompare(b.title))
    .slice(0, limit);
}
