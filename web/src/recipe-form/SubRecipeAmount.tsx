import { useState } from 'react';
import type { UnitOut } from '../api/generated/recipeasy.schemas';
import {
  type AmountMode,
  amountMode,
  otherWay,
  type SizeState,
  switchAmount,
} from './amountSwitch';

const MODES: readonly [AmountMode, string][] = [
  ['batches', 'Batches'],
  ['weight', 'Weight'],
];

/**
 * A sub-recipe line's "Batches | Weight" switch (#388): which way the line counts its sub-recipe, the
 * amount the other way read-only beside it ("= ½ batch"), and what the sub-recipe makes. Switching
 * converts the amount through what a batch weighs; where that is not known it says what is missing
 * and leaves the line as it was.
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
  const mode = amountMode(unit);
  // Why the last switch was refused, for the amount it was refused for: a new amount clears it.
  const [refused, setRefused] = useState<{ problem: string; text: string; unit: string | null }>();
  const problem =
    refused !== undefined && refused.text === quantityText && refused.unit === unit
      ? refused.problem
      : null;
  const other = otherWay(quantityText, unit, size, units);
  const makes = typeof size === 'object' ? size.makes : null;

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
        <div className="amount-switch" role="group" aria-label={`Count ${name} on ${label} in`}>
          {MODES.map(([value, text]) => (
            <button
              key={value}
              type="button"
              aria-pressed={mode === value}
              onClick={() => choose(value)}
            >
              {text}
            </button>
          ))}
        </div>
        <span role="status" className="sub-amount-other">
          {other}
        </span>
      </div>
      {makes !== null && (
        <p className="field-hint">
          <bdi>{name}</bdi> {makes}
        </p>
      )}
      <p role="status" className="field-note sub-amount-problem">
        {problem}
      </p>
    </div>
  );
}
