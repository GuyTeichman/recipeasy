import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useParams } from 'react-router';
import { LoadError } from '../api/LoadError';
import {
  useGetImport,
  useListIngredients,
  useListRecipes,
  useListUnits,
} from '../api/generated/recipeasy';
import type { RecipeSummaryOut, UnitOut } from '../api/generated/recipeasy.schemas';
import { ImportReview } from '../import-review/ImportReview';
import { ImportWithVariants } from '../import-review/ImportWithVariants';
import { useWaitingImports } from '../import-review/useWaitingImports';
import { variantsOf } from '../import-review/variantProposal';
import { takenNames } from '../recipe-form/names';
import { useOpenedOnce } from '../recipe-form/useOpenedOnce';

export { DISCARD_IMPORT_QUESTION } from '../import-review/useDiscardImport';

const NO_UNITS: UnitOut[] = [];
const NO_RECIPES: RecipeSummaryOut[] = [];

/**
 * /imports/:importId: the draft in the recipe form, beside the original; save it as a recipe or discard
 * it. One that came with variants is saved with them on one page (#378), and its recipe reviewed at
 * /imports/:importId/recipe (`recipeOnly`).
 */
export function ImportReviewPage({ recipeOnly = false }: { recipeOnly?: boolean }) {
  const { importId = '' } = useParams();
  // While a model reads it elsewhere (another window, a batch run), look again every few seconds.
  const job = useGetImport(importId, {
    query: {
      refetchInterval: (query) => (query.state.data?.extraction.state === 'running' ? 5000 : false),
    },
  });
  // One more each time a model reads the import: its review starts afresh from the new draft.
  const [readings, setReadings] = useState(0);
  /** The import whose review the cook had start afresh from a draft changed elsewhere. */
  const [reloaded, setReloaded] = useState<string | null>(null);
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
  // Without the list, as for an import with no variants.
  const imports = useWaitingImports();
  const variants = variantsOf(imports.data ?? [], importId);
  // The ordinary review holds what is typed: found while it does, the variants wait for it to be saved.
  const [typed, setTyped] = useState<string | null>(null);
  const listsReady = useOpenedOnce(
    importId,
    !units.isPending && !recipes.isPending && !imports.isPending,
  );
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
      <LoadError what="the import" />
    );
  }
  if (ingredients.data === undefined && ingredients.isError) {
    return <LoadError what="the ingredients to match against" />;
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
  const shared = {
    job: job.data,
    names,
    recipeTitles,
    taken,
    known,
    units: units.data ?? NO_UNITS,
  };
  const visit = `${importId}:${readings}`;
  if (variants.length > 0 && !recipeOnly && typed !== visit) {
    return <ImportWithVariants key={importId} {...shared} variants={variants} />;
  }
  return (
    <ImportReview
      // Another import's review, or a new reading of this one, starts afresh.
      key={`${visit}:${recipeOnly}`}
      {...shared}
      onRead={onRead}
      onReload={async () => {
        const { isSuccess } = await job.refetch();
        if (isSuccess) {
          setReloaded(importId);
          onRead(importId);
        }
        return isSuccess;
      }}
      reloaded={reloaded === importId}
      recipes={recipes.data ?? NO_RECIPES}
      unitsFailed={units.isError}
      isBase={recipeOnly && variants.length > 0}
      variantsFound={!recipeOnly && variants.length > 0}
      onUnsavedChange={(unsaved) => {
        if (!recipeOnly) setTyped(unsaved ? visit : null);
      }}
    />
  );
}
