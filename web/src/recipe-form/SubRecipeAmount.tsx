import { useEffect, useState } from 'react';
import type { UnitOut } from '../api/generated/recipeasy.schemas';
import { READ_DELAY_MS } from './AmountNote';
import {
  type AmountMode,
  amountChoices,
  amountMode,
  otherWay,
  type SizeState,
  switchAmount,
} from './amountSwitch';

/**
 * A sub-recipe line's switch (#388): which way the line counts its sub-recipe (Batches, the yield's
 * own word such as Biscuits, Weight), the amount the other ways read-only beside it ("= ½ batch"), and
 * what the sub-recipe makes. Switching converts the amount through the batch; where that cannot be
 * done it says what is missing and leaves the line as it was. One polite live region says the
 * read-back once typing settles, and a refusal at once.
 */
export function SubRecipeAmount({
  quantityText,
  unit,
  name,
  label,
  size,
  units,
  onSwitch,
}: {
  quantityText: string;
  unit: string | null;
  /** The sub-recipe's title. */
  name: string;
  /** The line's name for a screen reader: "line 2". */
  label: string;
  size: SizeState;
  units: readonly UnitOut[];
  onSwitch: (next: { quantityText: string; unit: string }) => void;
}) {
  const mode = amountMode(unit, size, units);
  const choices = amountChoices(quantityText, unit, size, units);
  // Why the last switch was refused, for the amount it was refused for: a new amount clears it.
  const [refused, setRefused] = useState<{ problem: string; text: string; unit: string | null }>();
  const problem =
    refused !== undefined && refused.text === quantityText && refused.unit === unit
      ? refused.problem
      : null;
  const other = otherWay(quantityText, unit, size, units);
  const makes = typeof size === 'object' ? size.makes : null;

  // The read-back as typing leaves it, for the live region: not a word per keystroke.
  const [settled, setSettled] = useState(other);
  useEffect(() => {
    const timer = setTimeout(() => setSettled(other), READ_DELAY_MS);
    return () => clearTimeout(timer);
  }, [other]);

  const choose = (to: AmountMode) => {
    if (to === mode) return;
    const next = switchAmount(quantityText, unit, to, size, name, units);
    if ('problem' in next) setRefused({ problem: next.problem, text: quantityText, unit });
    else {
      setRefused(undefined);
      onSwitch(next);
    }
  };

  return (
    <div className="sub-amount">
      <div className="sub-amount-row">
        {choices.length > 1 && (
          <div className="amount-switch" role="group" aria-label={`Count ${name} on ${label} in`}>
            {choices.map(([value, text]) => (
              <button
                className="button"
                key={value}
                type="button"
                aria-pressed={mode === value}
                onClick={() => choose(value)}
              >
                {text}
              </button>
            ))}
          </div>
        )}
        {other !== null && <span className="sub-amount-other">{other}</span>}
      </div>
      {makes !== null && (
        <p className="field-hint">
          <bdi>{name}</bdi> {makes}
        </p>
      )}
      {/* The line's one live region: a refusal, shown; else the settled read-back, for the ear. */}
      <p className="sub-amount-live" aria-live="polite">
        {problem !== null ? (
          <span className="field-note">{problem}</span>
        ) : (
          settled !== null && (
            <span className="sr-only">{`${name}, ${label}: ${settled.slice(2)}`}</span>
          )
        )}
      </p>
    </div>
  );
}
