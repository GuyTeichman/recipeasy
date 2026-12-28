import { useState } from 'react';
import { Navigate, useLocation, useParams } from 'react-router';
import { LoadError } from '../api/LoadError';
import {
  useGetImport,
  useGetRecipe,
  useListIngredientsNeedingDetails,
} from '../api/generated/recipeasy';
import type { IngredientOut } from '../api/generated/recipeasy.schemas';
import { NewIngredients } from '../import-review/NewIngredients';
import { useFormLists } from '../ingredient-form/useFormLists';
import type { SavedState } from './RecipeViewPage';

/**
 * /imports/:importId/new-ingredients (#532): the review's last, optional step, once the import is
 * saved. What it lists is asked of the server, so a reload or coming back shows it as it stands.
 */
export function ImportNewIngredientsPage() {
  const { importId = '' } = useParams();
  const location = useLocation();
  const job = useGetImport(importId);
  const recipeId = job.data?.status === 'saved' ? job.data.recipe_id : null;
  const enabled = recipeId !== null;
  const needing = useListIngredientsNeedingDetails(recipeId ?? '', { query: { enabled } });
  const recipe = useGetRecipe(recipeId ?? '', { query: { enabled } });
  const lists = useFormLists();
  // The list as the server gives it now, never one cached by an earlier visit; then kept as first
  // had: a card saved here drops out of the server's, and stays on screen.
  const fresh = needing.isFetchedAfterMount && !needing.isFetching;
  const [listed, setListed] = useState<IngredientOut[] | null>(null);
  if (listed === null && fresh && needing.data !== undefined) setListed(needing.data);
  const [savedState] = useState(() => location.state as SavedState | null);

  if (job.data === undefined) {
    if (job.isError) {
      return job.error.status === 404 ? (
        <Navigate to="/imports" replace />
      ) : (
        <LoadError what="the import" />
      );
    }
    return <p role="status">Loading…</p>;
  }
  // Not saved yet (or saved as no recipe): the review is where it is. Come to from the review, the
  // import cached is the one in review, until it is asked for again.
  if (recipeId === null) {
    if (job.isFetching) return <p role="status">Loading…</p>;
    return <Navigate to={`/imports/${importId}`} replace />;
  }
  const toRecipe = <Navigate to={`/recipes/${recipeId}`} replace state={savedState ?? undefined} />;
  if (listed === null) {
    // Told nothing, the recipe: it is saved, and the step is optional.
    if (fresh && needing.isError) return toRecipe;
    return <p role="status">Loading…</p>;
  }
  if (listed.length === 0) return toRecipe;
  return (
    <NewIngredients
      {...lists}
      ingredients={listed}
      recipeId={recipeId}
      title={recipe.data?.title}
      saved={savedState}
    />
  );
}
