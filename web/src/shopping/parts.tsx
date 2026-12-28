import type { ReactNode } from 'react';
import { DisplayPreference, type NeedsReviewView } from '../api/generated/recipeasy.schemas';
import { EditLink } from '../offline/OfflineParts';
import { UNIT_LABELS } from '../recipe/format';
import { needsReviewTitle } from './format';
import type { CopyState } from './useCopy';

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
    <p role="status" className={copy === 'failed' ? 'notice notice-error no-print' : 'muted no-print'}>
      {copy === 'copied' ? 'Copied.' : 'Could not copy: select the list and copy it instead.'}
    </p>
  );
}

/**
 * What the list is made from (recipes, scales, units), folded above it so that the list comes first;
 * open while `needed`, there being nothing to shop for before it is set or put right.
 */
export function ListSettings({
  summary,
  open,
  needed = false,
  onToggle,
  children,
}: {
  summary: string;
  open: boolean;
  needed?: boolean;
  onToggle: (open: boolean) => void;
  children: ReactNode;
}) {
  return (
    <details
      className="list-settings no-print"
      open={open || needed}
      onToggle={(event) => {
        // The scale controls inside fold too: theirs bubbles up here.
        if (event.target !== event.currentTarget) return;
        // Fired too when it is drawn open because `needed`: only the cook's own toggle is a choice to keep.
        const { open: now } = event.currentTarget;
        if (now !== (open || needed)) onToggle(now);
      }}
    >
      <summary>{summary}</summary>
      {children}
    </details>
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
    <div role="alert" className="notice notice-error">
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
