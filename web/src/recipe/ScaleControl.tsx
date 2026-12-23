import { useId } from 'react';
import { formatFactor } from './format';
import { ScaleAmount } from './ScaleAmount';
import { PRESETS, type ScaleControlProps, useScaleInput } from './useScaleInput';

/** Every way to scale a recipe, open on the page: the shopping lists' control. */
export function ScaleControl(props: ScaleControlProps) {
  const input = useScaleInput(props);
  const { kind, canTargetYield, canTargetWeight, choose } = input;
  const id = useId();
  const weightNoteId = `${id}-weight-note`;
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
          {input.noWeightReason}
        </p>
      )}
      <ScaleAmount input={input}>
        {kind === 'factor' && (
          <div className="presets">
            {PRESETS.map((value) => (
              <button
                key={value}
                type="button"
                aria-pressed={props.factor === value}
                onClick={() => input.preset(value)}
              >
                {value === 0.5 ? '½×' : formatFactor(value)}
              </button>
            ))}
          </div>
        )}
      </ScaleAmount>
    </fieldset>
  );
}
