import { useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router';
import { useGetShoppingList, useGetVariantShoppingList } from '../api/generated/recipeasy';
import {
  DisplayPreference,
  type ShoppingAmountsView,
  type ShoppingItemView,
  type ShoppingListView,
} from '../api/generated/recipeasy.schemas';
import { ScaleControl } from '../recipe/ScaleControl';
import { formatFactor, NOTE_LABELS, UNIT_LABELS } from '../recipe/format';
import { scaleFromParams, scaleToParams, scaleToQuery } from '../recipe/scale';
import { useUnitPreference } from '../recipe/useUnitPreference';
import {
  excludedLabel,
  listText,
  needsReviewTitle,
  PROBLEM_LABELS,
  partText,
  assumedText,
  totalText,
  untranslatedText,
} from '../shopping/format';
import { variantTitle } from '../variant/changes';

type CopyState = 'idle' | 'copied' | 'failed';

/**
 * Everything to buy for a recipe or one of its variants (/recipes/:id[/variants/:vid]/shopping-list):
 * every sub-recipe's ingredients added up by the backend, at the recipe page's scale and units.
 */
export function ShoppingListPage() {
  const { recipeId = '', variantId } = useParams();
  const [searchParams, setSearchParams] = useSearchParams();
  const scale = scaleFromParams(searchParams);
  const [units, setUnits] = useUnitPreference();
  const [copy, setCopy] = useState<CopyState>('idle');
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

  if (list === undefined) {
    if (!query.isError) return <p role="status">Loading shopping list…</p>;
    return (
      <div role="alert" className="error">
        <p>
          {query.error.status === 404
            ? 'Recipe not found.'
            : 'Could not make the shopping list. Check that the server is running, then reload.'}
        </p>
        <p>
          <Link to="/">All recipes</Link>
        </p>
      </div>
    );
  }

  const title = list.variant ? variantTitle(list.title, list.variant.name) : list.title;
  const copyText = async () => {
    try {
      await navigator.clipboard.writeText(listText(list, title));
      setCopy('copied');
    } catch {
      setCopy('failed');
    }
  };

  return (
    <article className="shopping-list">
      <p className="back recipe-nav">
        <Link to={back}>Back to the recipe</Link>
        <span className="shopping-actions">
          <button type="button" className="button-link" onClick={copyText}>
            Copy as text
          </button>
          <button type="button" className="button-link" onClick={() => window.print()}>
            Print
          </button>
        </span>
      </p>
      <h1>Shopping list: {title}</h1>
      {copy !== 'idle' && (
        <p role="status" className={copy === 'failed' ? 'inline-error no-print' : 'muted no-print'}>
          {copy === 'copied' ? 'Copied.' : 'Could not copy: select the list and copy it instead.'}
        </p>
      )}
      <section className="controls" aria-label="Scale and units">
        <ScaleControl
          key={recipeId}
          factor={list.factor}
          yieldQuantity={list.yield_quantity}
          yieldUnit={list.yield_unit}
          initialKind={scale?.kind}
          onChange={(next) => setSearchParams(scaleToParams(next, searchParams), { replace: true })}
        />
        <fieldset className="units-control">
          <legend>Units</legend>
          <div className="segmented">
            {Object.values(DisplayPreference).map((preference) => (
              <label key={preference}>
                <input
                  type="radio"
                  name="units"
                  value={preference}
                  checked={units === preference}
                  onChange={() => setUnits(preference)}
                />
                {UNIT_LABELS[preference]}
              </label>
            ))}
          </div>
        </fieldset>
      </section>
      {query.isError && (
        <p role="alert" className="inline-error no-print">
          Could not update the list. Showing it as last loaded.
        </p>
      )}
      {list.needs_review.length > 0 && (
        <div role="alert" className="inline-error">
          {list.needs_review.map((stale) => (
            <p key={stale.variant_id}>
              {needsReviewTitle(stale)} needs review: some of its changes no longer apply, so this
              list may not be what you meant.{' '}
              <Link to={`/recipes/${stale.recipe_id}/variants/${stale.variant_id}/edit`}>
                Fix {needsReviewTitle(stale)}
              </Link>
            </p>
          ))}
        </div>
      )}
      <Summary list={list} />
      <Flagged list={list} />
      {/* A flagged sub-recipe's contents are unknown, not empty: never claim there is nothing to buy. */}
      {list.items.length === 0 && list.flagged.length === 0 ? (
        <p className="muted">Nothing to buy: this recipe has no ingredients.</p>
      ) : list.items.length === 0 ? null : (
        <ul className="shopping-items">
          {list.items.map((item) => (
            <Item key={item.ingredient_id} item={item} />
          ))}
        </ul>
      )}
    </article>
  );
}

function Summary({ list }: { list: ShoppingListView }) {
  const parts = [
    list.factor !== 1 && `Scaled ${formatFactor(list.factor)}`,
    list.yield_text && `makes ${list.yield_text}`,
  ].filter(Boolean);
  return (
    <p className="muted">
      {parts.length > 0 && `${parts.join(', ')}. `}
      Every sub-recipe&apos;s ingredients are added up; optional ones are listed apart.
    </p>
  );
}

function Flagged({ list }: { list: ShoppingListView }) {
  if (list.flagged.length === 0) return null;
  return (
    <section className="shopping-flagged" aria-label="Needs checking">
      <ul className="flags">
        {list.flagged.map((flag) => (
          <li key={`${flag.line_id}-${flag.problem}`} className="flag">
            <span aria-hidden="true">⚠ </span>
            {flag.title}: {PROBLEM_LABELS[flag.problem]}
          </li>
        ))}
      </ul>
    </section>
  );
}

function Item({ item }: { item: ShoppingItemView }) {
  const hasRequired = item.required.totals.length > 0 || item.required.others.length > 0;
  const hasOptional = item.optional.totals.length > 0 || item.optional.others.length > 0;
  return (
    <li className="shopping-item">
      <span className="shopping-name">{item.name}</span>
      {hasRequired && <Amounts amounts={item.required} />}
      {hasOptional && <Amounts amounts={item.optional} optional />}
    </li>
  );
}

function Amounts({
  amounts,
  optional = false,
}: {
  amounts: ShoppingAmountsView;
  optional?: boolean;
}) {
  return (
    <div className={optional ? 'shopping-amounts optional' : 'shopping-amounts'}>
      {optional && <span className="optional">Optional: </span>}
      {amounts.totals.map((total, index) => {
        const original = untranslatedText(total);
        return (
          <span key={index}>
            {index > 0 && ' + '}
            <span className="amount" title={original ? `Recipe says: ${original}` : undefined}>
              {totalText(total)}
            </span>
            {total.note && <span className="line-note"> {NOTE_LABELS[total.note]}</span>}
            {total.assumed && <span className="line-note"> ({assumedText(total)})</span>}
          </span>
        );
      })}
      {amounts.others.length > 0 && (
        <ul className="shopping-others" aria-label="Not added up">
          {amounts.others.map((part, index) => (
            <li key={index}>
              {amounts.totals.length > 0 && '+ '}
              <span className="amount">{partText(part)}</span>{' '}
              <span className="muted">
                ({part.recipe_title}: {excludedLabel(part)})
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
