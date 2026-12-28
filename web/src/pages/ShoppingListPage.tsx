import { useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router';
import { checkServer, isRefusal } from '../api/errors';
import { useGetShoppingList, useGetVariantShoppingList } from '../api/generated/recipeasy';
import type { ShoppingListView } from '../api/generated/recipeasy.schemas';
import { ScaleControl } from '../recipe/ScaleControl';
import { formatFactor } from '../recipe/format';
import { scaleFromParams, scaleToParams, scaleToQuery } from '../recipe/scale';
import { useUnitPreference } from '../recipe/useUnitPreference';
import { forRecipes, listText, PROBLEM_LABELS, unsummedLines } from '../shopping/format';
import {
  CopyAndPrint,
  CopyStatus,
  ListSettings,
  NeedsReviewAlert,
  UnitsControl,
} from '../shopping/parts';
import { ShoppingRows } from '../shopping/ShoppingRows';
import { useCopy } from '../shopping/useCopy';
import { useMarks } from '../shopping/useMarks';
import { isolated } from '../text';

/**
 * Everything to buy for a recipe or one of its variants (/recipes/:id[/variants/:vid]/shopping-list):
 * every sub-recipe's ingredients added up by the backend, at the recipe page's scale and units.
 */
export function ShoppingListPage() {
  const { recipeId = '', variantId } = useParams();
  const [searchParams, setSearchParams] = useSearchParams();
  const scale = scaleFromParams(searchParams);
  const [units, setUnits] = useUnitPreference();
  const params = { ...scaleToQuery(scale), units };
  // Keep showing the list while a new scale or unit loads, but never another recipe's (or variant's).
  const keepFrom =
    (path: string) =>
    <T,>(previous: T | undefined, previousQuery?: { queryKey: readonly unknown[] }) =>
      previousQuery?.queryKey[0] === path ? previous : undefined;
  const base = useGetShoppingList(recipeId, params, {
    query: {
      enabled: variantId === undefined,
      placeholderData: keepFrom(`/api/recipes/${recipeId}/shopping-list`),
    },
  });
  const ofVariant = useGetVariantShoppingList(recipeId, variantId ?? '', params, {
    query: {
      enabled: variantId !== undefined,
      placeholderData: keepFrom(`/api/recipes/${recipeId}/variants/${variantId}/shopping-list`),
    },
  });
  const query = variantId === undefined ? base : ofVariant;
  const recipePath =
    variantId === undefined ? `/recipes/${recipeId}` : `/recipes/${recipeId}/variants/${variantId}`;
  const back = `${recipePath}${searchParams.size > 0 ? `?${searchParams}` : ''}`;
  // The last list shown, so a refused scale (422) or a failed refetch keeps it on screen with the error
  // beside the controls: TanStack drops placeholder data once the new query fails.
  const [lastShown, setLastShown] = useState<ShoppingListView | null>(null);
  if (query.data !== undefined && !query.isPlaceholderData && query.data !== lastShown) {
    setLastShown(query.data);
  }
  const sameList = (shown: ShoppingListView | null) =>
    shown !== null && shown.id === recipeId && (shown.variant?.id ?? undefined) === variantId;
  const list = query.data ?? (sameList(lastShown) ? (lastShown ?? undefined) : undefined);

  // A variant goes by its own name, as its page does (#283).
  const titleOf = (shown: ShoppingListView) => shown.variant?.name ?? shown.title;
  const marks = useMarks(variantId === undefined ? recipeId : `${recipeId}_${variantId}`, [
    // The one recipe there is, whatever its scale: the list is its own, and its variant has another.
    { id: recipeId, factor: 1 },
  ]);
  // What is still to buy: not what is ticked, or at home.
  const [copy, copyText] = useCopy(() => {
    if (list === undefined) return '';
    const { todo, home } = marks.sort(list.items);
    return listText({ ...list, items: todo }, titleOf(list), home);
  });
  const [settingsOpen, setSettingsOpen] = useState(false);

  if (list === undefined) {
    if (!query.isError) return <p role="status">Loading shopping list…</p>;
    return (
      <div role="alert" className="error">
        <p>
          {query.error.status === 404
            ? 'Recipe not found.'
            : checkServer('Could not make the shopping list', 'reload')}
        </p>
        <p>
          <Link to="/">All recipes</Link>
        </p>
      </div>
    );
  }

  const title = titleOf(list);

  return (
    <article className="shopping-list">
      <p className="back recipe-nav">
        <Link to={back}>Back to the recipe</Link>
        <CopyAndPrint onCopy={copyText} />
      </p>
      <h1>
        Shopping list: <bdi>{title}</bdi>
      </h1>
      <CopyStatus copy={copy} />
      <ListSettings
        summary="Scale and units"
        open={settingsOpen}
        needed={query.isError && isRefusal(query.error)}
        onToggle={setSettingsOpen}
      >
        <section className="controls" aria-label="Scale and units">
          <ScaleControl
            key={recipeId}
            factor={list.factor}
            yieldQuantity={list.yield_quantity}
            yieldUnit={list.yield_unit}
            extraYields={list.extra_yields}
            measuredWeightG={list.measured_weight_g}
            targetsMeasuredWeight={list.targets_measured_weight}
            initialKind={scale?.kind}
            initialYieldUnit={scale?.kind === 'yield' ? scale.unit : undefined}
            initialWeightUnit={scale?.kind === 'weight' ? scale.unit : undefined}
            onChange={(next) =>
              setSearchParams(scaleToParams(next, searchParams), { replace: true })
            }
          />
          <UnitsControl units={units} onChange={setUnits} />
        </section>
      </ListSettings>
      {query.isError && (
        <p role="alert" className="notice notice-error no-print">
          Could not update the list; showing it as last loaded.
        </p>
      )}
      <NeedsReviewAlert stale={list.needs_review} />
      <Flagged list={list} />
      {/* A flagged sub-recipe's contents are unknown, not empty: never claim there is nothing to buy. */}
      {list.items.length === 0 && list.flagged.length === 0 ? (
        <p className="muted">Nothing to buy: this recipe has no ingredients.</p>
      ) : list.items.length === 0 ? null : (
        <ShoppingRows
          items={list.items}
          marks={marks}
          lead={summary(list)}
          about="Every sub-recipe's ingredients are added up. Optional amounts are given apart, not added in."
          sourcesOf={(item) => ({ heading: null, lines: unsummedLines(item) })}
          neededOf={(item) => [item.needs]}
        />
      )}
    </article>
  );
}

/** What the list is for: "Scaled 1.5×, makes 2 cakes", "Makes 2 cakes", or "For 1 recipe" with neither to say. */
function summary(list: ShoppingListView): string {
  const makes = list.yield_text && isolated(list.yield_text);
  if (list.factor === 1) return makes ? `Makes ${makes}` : forRecipes(1);
  return `Scaled ${formatFactor(list.factor)}${makes ? `, makes ${makes}` : ''}`;
}

function Flagged({ list }: { list: ShoppingListView }) {
  if (list.flagged.length === 0) return null;
  return (
    <section className="shopping-flagged" aria-label="Needs checking">
      <ul className="flags">
        {list.flagged.map((flag) => (
          <li key={`${flag.line_id}-${flag.problem}`} className="flag">
            <span aria-hidden="true">⚠ </span>
            {isolated(flag.title)}: {PROBLEM_LABELS[flag.problem]}
          </li>
        ))}
      </ul>
    </section>
  );
}
