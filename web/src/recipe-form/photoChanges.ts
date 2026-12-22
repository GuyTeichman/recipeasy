/** What the photo editors share: the accepted types, error wording, and how a change reaches the cache. */
import { useQueryClient } from '@tanstack/react-query';
import { createContext, useContext } from 'react';
import {
  getGetRecipeQueryKey,
  getListAllVariantsQueryKey,
  getListRecipesQueryKey,
} from '../api/generated/recipeasy';
import type { RecipeOut } from '../api/generated/recipeasy.schemas';

/** What the file picker offers; the server still checks the content, whatever the picker allowed. */
export const ACCEPTED_TYPES = 'image/jpeg,image/png,image/webp';

/**
 * Why a photo upload or remove failed, in the server's own words when it gave any, so its limits
 * are stated in one place. Over its body limit the server refuses with a plain-text 413 and no
 * detail, hence the fallback.
 */
export function photoErrorText(action: 'upload' | 'remove' | 'change', error: unknown): string {
  const { status, info } = (error ?? {}) as { status?: number; info?: { detail?: unknown } };
  const detail = info?.detail;
  const prefix = `Could not ${action} the photo`;
  if (typeof detail === 'string' && detail.trim() !== '') {
    return `${prefix}: ${detail.trim().replace(/\.$/, '')}.`;
  }
  if (status === 413) return `${prefix}: the file is too large.`;
  if (status === undefined) return `${prefix}. Check that the server is running, then try again.`;
  return `${prefix}. Try again.`;
}

/**
 * Told of each photo change saved to the server, one call per write. The edit page counts them: each
 * adds one to the recipe's revision, so its form's save expects the revision it loaded plus these,
 * and a save made elsewhere meanwhile still shows as a conflict (#106).
 */
export const PhotoWriteContext = createContext<() => void>(() => undefined);

/**
 * Record a photo change on the recipe `recipeId` (its photo or a step photo). The cached recipe is
 * updated in place (re-reading it would refetch the recipe under the form); the list and this
 * recipe's views are invalidated, so an open one refetches even when the change lands after the
 * editor has been left.
 */
export function useRecipePhotoChanged(recipeId: string) {
  const queryClient = useQueryClient();
  const wrote = useContext(PhotoWriteContext);
  return (update: (recipe: RecipeOut) => RecipeOut) => {
    wrote();
    queryClient.setQueryData(getGetRecipeQueryKey(recipeId), (cached) =>
      cached === undefined ? cached : update(cached),
    );
    void queryClient.invalidateQueries({
      predicate: ({ queryKey: [path] }) =>
        typeof path === 'string' &&
        // The variant list too: a variant without a photo of its own shows its base's (#283).
        (path === getListRecipesQueryKey()[0] ||
          path === getListAllVariantsQueryKey()[0] ||
          path.startsWith(`/api/recipes/${recipeId}/`)),
    });
  };
}
