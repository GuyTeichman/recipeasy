import type { QuantityHintOut, UnitOut } from '../api/generated/recipeasy.schemas';
import type { LineDraft, LineItem, RecipeDraft } from '../recipe-form/draft';
import type { Catalogue } from '../recipe-form/IngredientPicker';
import { focusInput } from './focusInput';
import { LineMatch } from './LineMatch';
import { hintText, suggestionText, UNWEIGHED_TEXT } from './quantityChecks';
import { markLabel, type Review } from './review';
import type { AliasOffers } from './useAliasOffers';
import type { QuantityChecks } from './useQuantityChecks';
import { isolated } from '../text';

/** Under a line of the form: its amount to check, if any, and what the import matched it to. */
export function LineReview({
  line,
  choose,
  current,
  review,
  amounts,
  aliases,
  names,
  units,
  catalogue,
}: {
  line: LineDraft;
  choose: (item: LineItem) => void;
  current: RecipeDraft;
  review: Review;
  amounts: QuantityChecks;
  aliases: AliasOffers;
  /** The catalogue's ingredients by id. */
  names: ReadonlyMap<string, string>;
  units: readonly UnitOut[];
  catalogue: Catalogue;
}) {
  const imported = review.lines[line.key];
  const lineHints = amounts.hints.filter((hint) => hint.keys.includes(line.key));
  return (
    <>
      {imported?.originalAmount && (
        <p className="field-hint">From the original: {isolated(imported.originalAmount)}</p>
      )}
      {lineHints.map((hint) => (
        <QuantityHintNote
          key={hint.keys.join(' ')}
          hint={hint}
          ingredientName={names.get(hint.ingredient_id) ?? 'This ingredient'}
          units={units}
          lineLabel={markLabel(`lines.${line.key}`, current)}
          dismiss={() => {
            amounts.dismiss(hint);
            // The note and its button go: focus moves to the amount it was about.
            focusInput(`lines.${line.key}.quantity_text`);
          }}
        />
      ))}
      {amounts.unweighed.includes(line.key) && (
        <p className="review-note notice notice-warning">{UNWEIGHED_TEXT}</p>
      )}
      {imported && (
        <LineMatch
          line={line}
          imported={imported}
          choose={choose}
          catalogue={catalogue}
          alias={aliases.offerFor(line)}
          remembered={aliases.ticked(line)}
          aliasError={aliases.errors[line.key] ?? null}
          toggleRemember={() => aliases.toggle(line)}
        />
      )}
    </>
  );
}

/**
 * A hint that a line's amount is far from what recipes use: what was measured, what is typical and
 * where that comes from, and the likely slip as a question. Words only: the cook retypes the amount
 * if the original says otherwise, and "Looks right" hides the note. Nothing is changed or blocked.
 */
export function QuantityHintNote({
  hint,
  ingredientName,
  units,
  lineLabel,
  dismiss,
  className = 'review-note notice notice-warning quantity-hint',
}: {
  hint: QuantityHintOut;
  ingredientName: string;
  units: readonly UnitOut[];
  lineLabel: string;
  dismiss: () => void;
  className?: string;
}) {
  const question = suggestionText(hint, units);
  return (
    <div className={className} role="note" aria-label={`Amount to check on ${lineLabel}`}>
      <span>
        <strong>Check this amount.</strong> {hintText(hint, isolated(ingredientName))}
        {question && <> {question}</>}
        <span className="quantity-hint-source"> Typical range: {hint.source}.</span>
      </span>
      <button
        type="button"
        className="button quiet"
        aria-label={`The amount on ${lineLabel} looks right: hide this note`}
        onClick={dismiss}
      >
        Looks right
      </button>
    </div>
  );
}
