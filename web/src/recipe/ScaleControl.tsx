import { useEffect, useId, useRef, useState } from 'react';
import { formatFactor } from './format';
import {
  GRAMS_PER,
  isValidScale,
  MAX_FACTOR,
  parseAmount,
  type Scale,
  WEIGHT_UNITS,
  type WeightUnit,
  weightBase,
} from './scale';

const PRESETS = [0.5, 1, 2, 3];
/** How long typing must pause before a typed value is sent, so "36" does not first ask for "3". */
export const TYPING_DELAY_MS = 300;

interface ScaleControlProps {
  /** The factor the shown recipe is scaled by. */
  factor: number;
  /** The shown (scaled) yield, and its unit; null when the recipe has no yield to scale to. */
  yieldQuantity: number | null;
  yieldUnit: string | null;
  /** What the shown (scaled) recipe weighs; null when it was never weighed (#175). */
  measuredWeightG: number | null;
  /** Whether the backend takes a target weight against that measured weight (`targets_measured_weight`). */
  targetsMeasuredWeight: boolean;
  /** How the page was scaled when it opened (from the URL). */
  initialKind?: Scale['kind'];
  /** The unit of a target weight the page opened with. */
  initialWeightUnit?: WeightUnit;
  onChange: (scale: Scale | null) => void;
}

function trimmed(value: number): string {
  return String(Number(value.toFixed(2)));
}

/** The unit a weight reads best in: kilograms from 1 kg up, else grams. */
const naturalUnit = (grams: number): WeightUnit => (grams >= 1000 ? 'kg' : 'g');

/**
 * Scale a recipe by a factor, to a target yield, or to a target weight (through its measured
 * weight). Only valid values are passed on.
 */
export function ScaleControl({
  factor,
  yieldQuantity,
  yieldUnit,
  measuredWeightG,
  targetsMeasuredWeight,
  initialKind = 'factor',
  initialWeightUnit,
  onChange,
}: ScaleControlProps) {
  const canTargetYield = yieldQuantity !== null && yieldUnit !== null;
  // The unscaled yield and weight: a target is checked through the factor it implies.
  const baseYield = yieldQuantity !== null ? yieldQuantity / factor : null;
  const baseWeight = weightBase(measuredWeightG, targetsMeasuredWeight, factor);
  const canTargetWeight = baseWeight !== null;
  // The weight shown now, in grams.
  const shownWeight = baseWeight === null ? null : baseWeight * factor;
  const startKind =
    (initialKind === 'yield' && !canTargetYield) || (initialKind === 'weight' && !canTargetWeight)
      ? 'factor'
      : initialKind;
  const [kind, setKind] = useState<Scale['kind']>(startKind);
  const [unit, setUnit] = useState<WeightUnit>(
    () => initialWeightUnit ?? naturalUnit(shownWeight ?? 0),
  );
  const shownIn = (next: Scale['kind'], inUnit: WeightUnit) =>
    trimmed(
      next === 'yield'
        ? (yieldQuantity ?? 1)
        : next === 'weight'
          ? (shownWeight ?? 0) / GRAMS_PER[inUnit]
          : factor,
    );
  const [text, setText] = useState(() => shownIn(startKind, unit));
  const id = useId();
  const hintId = `${id}-hint`;
  const weightNoteId = `${id}-weight-note`;
  const base = kind === 'weight' ? baseWeight : baseYield;
  const valid = isValidScale(kind, parseAmount(text), base, unit);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);

  const send = (scale: Scale | null) => {
    clearTimeout(timer.current);
    onChange(scale);
  };

  const choose = (next: Scale['kind']) => {
    clearTimeout(timer.current);
    setKind(next);
    // Start from what is shown now, so switching changes nothing until the number is edited.
    setText(shownIn(next, unit));
  };

  const scaleOf = (amount: number, inUnit: WeightUnit): Scale | null => {
    if (kind === 'factor') return amount === 1 ? null : { kind, value: amount };
    if (kind === 'weight') return { kind, value: amount, unit: inUnit };
    return { kind, value: amount };
  };

  const edit = (value: string) => {
    setText(value);
    clearTimeout(timer.current);
    const amount = parseAmount(value);
    if (!isValidScale(kind, amount, base, unit)) return;
    const scale = scaleOf(amount, unit);
    timer.current = setTimeout(() => onChange(scale), TYPING_DELAY_MS);
  };

  const chooseUnit = (next: WeightUnit) => {
    clearTimeout(timer.current);
    setUnit(next);
    // The same weight in the new unit: nothing changes until the number is edited.
    setText(shownIn('weight', next));
  };

  const preset = (value: number) => {
    setKind('factor');
    setText(trimmed(value));
    send(value === 1 ? null : { kind: 'factor', value });
  };

  let hint = `Enter a number above 0, up to ${MAX_FACTOR}.`;
  if (kind !== 'factor' && base !== null) {
    // Three significant figures: 0.024 must not show as 0.02, which would be refused.
    const per = kind === 'weight' ? GRAMS_PER[unit] : 1;
    const low = String(Number((base / MAX_FACTOR / per).toPrecision(3)));
    const high = String(Number(((base * MAX_FACTOR) / per).toPrecision(3)));
    const label = kind === 'weight' ? unit : (yieldUnit ?? '');
    hint = `Enter an amount from ${low} to ${high} ${label}.`.replace(' .', '.');
  }

  return (
    <fieldset className="scale-control">
      <legend>Scale</legend>
      <div className="segmented" role="radiogroup" aria-label="Scale by">
        <label>
          <input
            type="radio"
            name={`${id}-kind`}
            checked={kind === 'factor'}
            onChange={() => choose('factor')}
          />
          By factor
        </label>
        {canTargetYield && (
          <label>
            <input
              type="radio"
              name={`${id}-kind`}
              checked={kind === 'yield'}
              onChange={() => choose('yield')}
            />
            To yield
          </label>
        )}
        <label className={canTargetWeight ? undefined : 'segment-disabled'}>
          <input
            type="radio"
            name={`${id}-kind`}
            checked={kind === 'weight'}
            disabled={!canTargetWeight}
            aria-describedby={canTargetWeight ? undefined : weightNoteId}
            onChange={() => choose('weight')}
          />
          To weight
        </label>
      </div>
      {!canTargetWeight && (
        <p id={weightNoteId} className="field-hint scale-note">
          {measuredWeightG !== null
            ? 'Its yield is a weight already: scale it to yield.'
            : 'To scale to a weight, weigh the whole recipe and save it as its measured weight.'}
        </p>
      )}
      <div className="scale-row">
        <label className="scale-input">
          <span>{kind === 'factor' ? 'Factor' : kind === 'weight' ? 'Weighs' : 'Makes'}</span>
          <input
            type="text"
            inputMode="decimal"
            autoComplete="off"
            value={text}
            onChange={(event) => edit(event.target.value)}
            aria-invalid={!valid}
            aria-describedby={valid ? undefined : hintId}
          />
          {kind === 'yield' && <span>{yieldUnit}</span>}
        </label>
        {kind === 'weight' && (
          <select
            className="scale-unit"
            aria-label="Weight unit"
            value={unit}
            onChange={(event) => chooseUnit(event.target.value as WeightUnit)}
          >
            {WEIGHT_UNITS.map((option) => (
              <option key={option} value={option}>
                {option}
              </option>
            ))}
          </select>
        )}
        {kind === 'factor' && (
          <div className="presets">
            {PRESETS.map((value) => (
              <button
                key={value}
                type="button"
                aria-pressed={factor === value}
                onClick={() => preset(value)}
              >
                {value === 0.5 ? '½×' : formatFactor(value)}
              </button>
            ))}
          </div>
        )}
      </div>
      {!valid && (
        <p id={hintId} className="field-hint">
          {hint}
        </p>
      )}
    </fieldset>
  );
}
