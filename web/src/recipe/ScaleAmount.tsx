import { type ReactNode, type Ref, useId } from 'react';
import { WEIGHT_UNITS, type WeightUnit } from './scale';
import type { ScaleInput } from './useScaleInput';

/** The amount a recipe is scaled by or to, with its unit, and what it needs when it cannot be used. */
export function ScaleAmount({
  input,
  inputRef,
  children,
}: {
  input: ScaleInput;
  inputRef?: Ref<HTMLInputElement>;
  /** More to show on the same row. */
  children?: ReactNode;
}) {
  const { kind, text, valid, hint, yields, yieldIndex, unit } = input;
  const chosenYield = yields[yieldIndex] ?? yields[0];
  const hintId = useId();
  return (
    <>
      <div className="scale-row">
        <label className="scale-input">
          <span>{kind === 'factor' ? 'Factor' : kind === 'weight' ? 'Weighs' : 'Makes'}</span>
          <input
            ref={inputRef}
            type="text"
            inputMode="decimal"
            autoComplete="off"
            value={text}
            onChange={(event) => input.edit(event.target.value)}
            aria-invalid={!valid}
            aria-describedby={valid ? undefined : hintId}
          />
          {kind === 'yield' && yields.length === 1 && <span>{chosenYield?.unit}</span>}
        </label>
        {kind === 'yield' && yields.length > 1 && (
          <select
            className="scale-unit"
            aria-label="Yield unit"
            value={yieldIndex}
            onChange={(event) => input.chooseYield(Number(event.target.value))}
          >
            {yields.map((option, index) => (
              <option key={index} value={index}>
                {option.unit}
              </option>
            ))}
          </select>
        )}
        {kind === 'weight' && (
          <select
            className="scale-unit"
            aria-label="Weight unit"
            value={unit}
            onChange={(event) => input.chooseUnit(event.target.value as WeightUnit)}
          >
            {WEIGHT_UNITS.map((option) => (
              <option key={option} value={option}>
                {option}
              </option>
            ))}
          </select>
        )}
        {children}
      </div>
      {!valid && (
        <p id={hintId} className="field-error">
          {hint}
        </p>
      )}
    </>
  );
}
