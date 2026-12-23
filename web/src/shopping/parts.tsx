import type { ReactNode } from 'react';
import {
  DisplayPreference,
  type NeedsReviewView,
  type ShoppingAmountsView,
  type ShoppingCategoryView,
  type SourcedAmountsView,
} from '../api/generated/recipeasy.schemas';
import { EditLink } from '../offline/OfflineParts';
import { NOTE_LABELS, UNIT_LABELS } from '../recipe/format';
import {
  assumedText,
  excludedLabel,
  groupItems,
  groupLabel,
  needsReviewTitle,
  partText,
  totalText,
  untranslatedText,
} from './format';
import type { CopyState } from './useCopy';
import { isolated } from '../text';

/**
 * The list's items, each top-level category a section under its heading, the uncategorised last
 * under "Other" (#178); with no categories at all, one plain list. Printing shows the same.
 */
export function ShoppingItems<
  T extends { ingredient_id: string; category: ShoppingCategoryView | null },
>({ items, render }: { items: readonly T[]; render: (item: T) => ReactNode }) {
  const groups = groupItems(items);
  const list = (of: readonly T[]) => (
    <ul className="shopping-items">
      {of.map((item) => (
        <li key={item.ingredient_id} className="shopping-item">
          {render(item)}
        </li>
      ))}
    </ul>
  );
  if (groups.every((group) => group.category === null)) return list(items);
  return (
    <>
      {groups.map((group) => (
        <section
          key={group.category?.id ?? ''}
          className="shopping-group"
          aria-label={groupLabel(group)}
        >
          <h2 className="shopping-group-heading" dir="auto">
            {groupLabel(group)}
          </h2>
          {list(group.items)}
        </section>
      ))}
    </>
  );
}

// The pieces both shopping lists share: one recipe's (/recipes/:id/shopping-list) and several's (/shopping-list).

/** "Copy as text" and "Print". */
export function CopyAndPrint({ onCopy }: { onCopy: () => void }) {
  return (
    <span className="shopping-actions">
      <button type="button" className="button-link" onClick={onCopy}>
        Copy as text
      </button>
      <button type="button" className="button-link" onClick={() => window.print()}>
        Print
      </button>
    </span>
  );
}

/** What became of the last copy. */
export function CopyStatus({ copy }: { copy: CopyState }) {
  if (copy === 'idle') return null;
  return (
    <p role="status" className={copy === 'failed' ? 'inline-error no-print' : 'muted no-print'}>
      {copy === 'copied' ? 'Copied.' : 'Could not copy: select the list and copy it instead.'}
    </p>
  );
}

/** The units to show the amounts in. */
export function UnitsControl({
  units,
  onChange,
}: {
  units: DisplayPreference;
  onChange: (units: DisplayPreference) => void;
}) {
  return (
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
              onChange={() => onChange(preference)}
            />
            {UNIT_LABELS[preference]}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

/** Every variant in the tree whose changes no longer all apply, each linked to its editor. */
export function NeedsReviewAlert({ stale }: { stale: NeedsReviewView[] }) {
  if (stale.length === 0) return null;
  return (
    <div role="alert" className="inline-error">
      {stale.map((one) => (
        <p key={one.variant_id}>
          {needsReviewTitle(one)} needs review: some of its changes no longer apply, so this list
          may not be what you meant.{' '}
          <EditLink to={`/recipes/${one.recipe_id}/variants/${one.variant_id}/edit`}>
            Fix {needsReviewTitle(one)}
          </EditLink>
        </p>
      ))}
    </div>
  );
}

type Part = (ShoppingAmountsView | SourcedAmountsView)['others'][number];

/**
 * An item's totals, then the lines not added up beside them, each saying where it is from (`where`,
 * by default the recipe it is in) and why; `shares` says where the totals come from.
 */
export function ShoppingAmounts({
  amounts,
  optional = false,
  where = (part) => part.recipe_title,
  shares = '',
}: {
  amounts: ShoppingAmountsView | SourcedAmountsView;
  optional?: boolean;
  where?: (part: Part) => string;
  shares?: string;
}) {
  return (
    <div className={optional ? 'shopping-amounts optional' : 'shopping-amounts'}>
      {optional && <span className="optional">Optional: </span>}
      {amounts.totals.map((total, index) => {
        const original = untranslatedText(total);
        return (
          <span key={index}>
            {index > 0 && ' + '}
            <bdi className="amount" title={original ? `Recipe says: ${original}` : undefined}>
              {totalText(total)}
            </bdi>
            {total.note && <span className="line-note"> {NOTE_LABELS[total.note]}</span>}
            {total.assumed && <span className="line-note"> ({assumedText(total)})</span>}
          </span>
        );
      })}
      {shares && <span className="shopping-shares">{shares}</span>}
      {amounts.others.length > 0 && (
        <ul className="shopping-others" aria-label="Not added up">
          {amounts.others.map((part, index) => (
            <li key={index}>
              {amounts.totals.length > 0 && '+ '}
              <bdi className="amount">{partText(part)}</bdi>{' '}
              <span className="muted">
                ({isolated(where(part))}: {excludedLabel(part)})
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
