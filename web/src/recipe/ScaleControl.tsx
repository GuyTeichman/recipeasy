import { useEffect, useId, useRef, useState } from 'react';
import { formatFactor } from './format';
import { isValidScale, MAX_FACTOR, parseAmount, type Scale } from './scale';

const PRESETS = [0.5, 1, 2, 3];
/** How long typing must pause before a typed value is sent, so "36" does not first ask for "3". */
export const TYPING_DELAY_MS = 300;

interface ScaleControlProps {
  /** The factor the shown recipe is scaled by. */
  factor: number;
  /** The shown (scaled) yield, and its unit; null when the recipe has no yield to scale to. */
  yieldQuantity: number | null;
  yieldUnit: string | null;
  /** How the page was scaled when it opened (from the URL). */
  initialKind?: Scale['kind'];
  onChange: (scale: Scale | null) => void;
}

function trimmed(value: number): string {
  return String(Number(value.toFixed(2)));
}

/** Scale a recipe by a factor or to a target yield. Only valid values are passed on. */
export function ScaleControl({
  factor,
  yieldQuantity,
  yieldUnit,
  initialKind = 'factor',
  onChange,
}: ScaleControlProps) {
  const canTargetYield = yieldQuantity !== null && yieldUnit !== null;
  // The unscaled yield: a target is checked through the factor it implies.
  const baseYield = yieldQuantity !== null ? yieldQuantity / factor : null;
  const startKind = canTargetYield ? initialKind : 'factor';
  const [kind, setKind] = useState<Scale['kind']>(startKind);
  const [text, setText] = useState(() =>
    trimmed(startKind === 'yield' && yieldQuantity !== null ? yieldQuantity : factor),
  );
  const id = useId();
  const hintId = `${id}-hint`;
  const valid = isValidScale(kind, parseAmount(text), baseYield);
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
    setText(trimmed(next === 'factor' ? factor : (yieldQuantity ?? 1)));
  };

  const edit = (value: string) => {
    setText(value);
    clearTimeout(timer.current);
    const amount = parseAmount(value);
    if (!isValidScale(kind, amount, baseYield)) return;
    const scale = amount === 1 && kind === 'factor' ? null : { kind, value: amount };
    timer.current = setTimeout(() => onChange(scale), TYPING_DELAY_MS);
  };

  const preset = (value: number) => {
    setKind('factor');
    setText(trimmed(value));
    send(value === 1 ? null : { kind: 'factor', value });
  };

  let hint = `Enter a number above 0, up to ${MAX_FACTOR}.`;
  if (kind === 'yield' && baseYield !== null) {
    // Three significant figures: 0.024 must not show as 0.02, which would be refused.
    const low = String(Number((baseYield / MAX_FACTOR).toPrecision(3)));
    const high = String(Number((baseYield * MAX_FACTOR).toPrecision(3)));
    hint = `Enter an amount from ${low} to ${high} ${yieldUnit ?? ''}.`.replace(' .', '.');
  }

  return (
    <fieldset className="scale-control">
      <legend>Scale</legend>
      {canTargetYield && (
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
          <label>
            <input
              type="radio"
              name={`${id}-kind`}
              checked={kind === 'yield'}
              onChange={() => choose('yield')}
            />
            To yield
          </label>
        </div>
      )}
      <div className="scale-row">
        <label className="scale-input">
          <span>{kind === 'factor' ? 'Factor' : 'Makes'}</span>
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
