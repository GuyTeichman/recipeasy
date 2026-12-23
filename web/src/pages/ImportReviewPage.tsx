import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useParams } from 'react-router';
import {
  useGetImport,
  useListIngredients,
  useListRecipes,
  useListUnits,
} from '../api/generated/recipeasy';
import type { RecipeSummaryOut, UnitOut } from '../api/generated/recipeasy.schemas';
import { ImportReview } from '../import-review/ImportReview';
import { takenNames } from '../recipe-form/names';
import { useOpenedOnce } from '../recipe-form/useOpenedOnce';

export { DISCARD_IMPORT_QUESTION } from '../import-review/useDiscardImport';

const NO_UNITS: UnitOut[] = [];
const NO_RECIPES: RecipeSummaryOut[] = [];

/** /imports/:importId: the draft in the recipe form, beside the original; save it as a recipe or discard it. */
export function ImportReviewPage() {
  const { importId = '' } = useParams();
  // While a model reads it elsewhere (another window, a batch run), look again every few seconds.
  const job = useGetImport(importId, {
    query: {
      refetchInterval: (query) => (query.state.data?.extraction.state === 'running' ? 5000 : false),
    },
  });
  // One more each time a model reads the import: its review starts afresh from the new draft.
  const [readings, setReadings] = useState(0);
  // The import on screen now: a reading that ends after the cook moved on must not reset another one.
  const shown = useRef(importId);
  useEffect(() => {
    shown.current = importId;
  }, [importId]);
  const onRead = (id: string) => {
    if (id === shown.current) setReadings((n) => n + 1);
  };
  // A reading elsewhere that ends brings a new draft: start the review afresh from it.
  const runningState = job.data?.extraction.state;
  const [wasRunning, setWasRunning] = useState(false);
  if (runningState === 'running' && !wasRunning) setWasRunning(true);
  if (runningState !== undefined && runningState !== 'running' && wasRunning) {
    setWasRunning(false);
    setReadings((n) => n + 1);
  }
  const ingredients = useListIngredients();
  const units = useListUnits({ query: { staleTime: Infinity } });
  // Names a sub-recipe the cook picked before saving progress (#220); without the list, "Recipe".
  const recipes = useListRecipes();
  const listsReady = useOpenedOnce(importId, !units.isPending && !recipes.isPending);
  const recipeTitles = useMemo(
    () => new Map((recipes.data ?? []).map((r) => [r.id, r.title])),
    [recipes.data],
  );
  // Saved recipes' titles and other names, so a name one of them has is refused as it is typed (#268).
  const taken = useMemo(() => takenNames(recipes.data ?? []), [recipes.data]);
  // Matches and candidates carry only an id; the catalogue names them, as it is now.
  const names = useMemo(
    () => new Map((ingredients.data ?? []).map((i) => [i.id, i.name])),
    [ingredients.data],
  );
  // What each ingredient already answers to, so a correction offers only a name it lacks (#177).
  const known = useMemo(
    () => new Map((ingredients.data ?? []).map((i) => [i.id, i])),
    [ingredients.data],
  );

  // Only while there is nothing to show: a later background reload that fails must not replace the
  // review, which holds the only copy of what was typed since progress was saved.
  if (job.data === undefined && job.isError) {
    return job.error.status === 404 ? (
      <>
        <h1>Import not found</h1>
        <p>
          <Link to="/imports">All imports</Link>
        </p>
      </>
    ) : (
      <p role="alert" className="error">
        Could not load the import. Check that the server is running, then reload.
      </p>
    );
  }
  if (ingredients.data === undefined && ingredients.isError) {
    return (
      <p role="alert" className="error">
        Could not load the ingredients to match against. Check that the server is running, then
        reload.
      </p>
    );
  }
  if (job.data === undefined || ingredients.data === undefined || !listsReady) {
    return <p role="status">Loading import…</p>;
  }
  if (job.data.status === 'saved') {
    return (
      <>
        <p className="back">
          <Link to="/imports">All imports</Link>
        </p>
        <h1>Import saved</h1>
        <p>
          This import has been saved as a recipe.{' '}
          {job.data.recipe_id && <Link to={`/recipes/${job.data.recipe_id}`}>Open the recipe</Link>}
        </p>
      </>
    );
  }
  return (
    <ImportReview
      // Another import's review, or a new reading of this one, starts afresh.
      key={`${importId}:${readings}`}
      job={job.data}
      onRead={onRead}
      names={names}
      recipeTitles={recipeTitles}
      recipes={recipes.data ?? NO_RECIPES}
      taken={taken}
      known={known}
      units={units.data ?? NO_UNITS}
      unitsFailed={units.isError}
    />
  );
}
