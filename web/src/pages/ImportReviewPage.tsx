import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useParams } from 'react-router';
import { LoadError } from '../api/LoadError';
import { useQueryClient } from '@tanstack/react-query';
import {
  getGetImportQueryKey,
  getImport,
  useGetImport,
  useListIngredients,
  useListIngredientsNeedingDetails,
  useListRecipes,
  useListUnits,
} from '../api/generated/recipeasy';
import type { ImportJobOut, RecipeSummaryOut, UnitOut } from '../api/generated/recipeasy.schemas';
import { ImportReview } from '../import-review/ImportReview';
import { ImportWithVariants } from '../import-review/ImportWithVariants';
import { afterReading } from '../import-review/extract';
import { newIngredientsPath } from '../import-review/needingDetails';
import { useWaitingImports } from '../import-review/useWaitingImports';
import { variantsOf } from '../import-review/variantProposal';
import { takenNames } from '../recipe-form/names';
import { useOpenedOnce } from '../recipe-form/useOpenedOnce';
import { isOffline } from '../offline/connection';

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
  const queryClient = useQueryClient();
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
  /** The last reading this review has seen the end of. */
  const [seen, setSeen] = useState<{ id: string; at: string | null } | null>(null);
  const onRead = (id: string, at: string | null) => {
    if (id !== shown.current) return;
    setSeen({ id, at });
    setReadings((n) => n + 1);
  };
  /** The review that holds something typed no reading may replace. */
  const [holding, setHolding] = useState<string | null>(null);
  const review = `${importId}:${readings}:${recipeOnly}`;
  // One that ended without this page being told (in another window, a batch run, or after the connection
  // dropped) brings a new draft: start the review afresh from it, unless that would lose what was typed.
  const readAt = job.data?.model_read_at;
  if (readAt !== undefined && (seen?.id !== importId || seen.at !== readAt)) {
    setSeen({ id: importId, at: readAt });
    if (seen?.id === importId && holding !== review) setReadings((n) => n + 1);
  }
  // Whoever saw it end, the lists a reading changes are asked for again: the variants it found among them.
  // This page may see the end first, even of a reading asked for here (its reload as the reading starts
  // can come back after a quick one ended), and the review it starts afresh follows that reading no more.
  const readSeen = useRef<{ id: string; at: string | null } | null>(null);
  useEffect(() => {
    if (readAt === undefined) return;
    const was = readSeen.current;
    readSeen.current = { id: importId, at: readAt };
    if (was?.id === importId && was.at !== readAt) void afterReading(queryClient, importId);
  }, [importId, readAt, queryClient]);
  const ingredients = useListIngredients();
  // Saved, and come back to (Back from its "New ingredients" step): the way to that step again (#532).
  const savedAs = job.data?.status === 'saved' ? job.data.recipe_id : null;
  const needing = useListIngredientsNeedingDetails(savedAs ?? '', {
    query: { enabled: savedAs !== null },
  });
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
        {/* As the server says now: one cached by an earlier visit may be filled in since. */}
        {needing.isFetchedAfterMount && !needing.isFetching && (needing.data?.length ?? 0) > 0 && (
          <p>
            Some of its ingredients have no category or diet flags yet, so its diet tags read
            “unknown”. <Link to={newIngredientsPath(importId)}>Fill them in</Link>
          </p>
        )}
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
    return (
      <ImportWithVariants
        key={importId}
        {...shared}
        variants={variants}
        // Come to from a review started afresh, whose button pressed is gone.
        focusHeading={reloaded === importId}
      />
    );
  }
  return (
    <ImportReview
      // Another import's review, or a new reading of this one, starts afresh.
      key={review}
      {...shared}
      onRead={onRead}
      onReload={async () => {
        const { isSuccess, data } = await job.refetch();
        if (isSuccess) {
          setReloaded(importId);
          onRead(importId, data.model_read_at);
        }
        return isSuccess;
      }}
      onRestart={async () => {
        // The server's draft, asked once; else, or while offline (where the offline copy would answer),
        // the one last had from it: this page's last save is put in the cache as it is stored.
        const key = getGetImportQueryKey(importId);
        await queryClient.cancelQueries({ queryKey: key });
        if (!isOffline()) {
          try {
            queryClient.setQueryData(key, await getImport(importId));
          } catch {
            // Gone on with from the one last had.
          }
        }
        setReloaded(importId);
        onRead(importId, queryClient.getQueryData<ImportJobOut>(key)?.model_read_at ?? null);
      }}
      reloaded={reloaded === importId}
      recipes={recipes.data ?? NO_RECIPES}
      unitsFailed={units.isError}
      isBase={recipeOnly && variants.length > 0}
      variantsFound={!recipeOnly && variants.length > 0}
      onUnsavedChange={(unsaved) => {
        if (!recipeOnly) setTyped(unsaved ? visit : null);
      }}
      onHoldingChange={(holds) => setHolding(holds ? review : null)}
    />
  );
}
