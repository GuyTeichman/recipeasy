import type { ReactNode } from 'react';
import { REGION_LABELS } from '../recipe/format';
import { type RecipeDraft, type RegionChoice, regionChoice } from './draft';

const REGION_CHOICES: [RegionChoice, string][] = [
  ['unknown', 'Unknown'],
  ['us', REGION_LABELS.us],
  ['eu', REGION_LABELS.eu],
];

/**
 * Where the recipe comes from, which says what its egg sizes weigh. Left unknown, saving infers it
 * from the recipe (the server does); an inferred region is kept as it is, and says so.
 */
export function RegionPicker({
  draft,
  disabled,
  onChange,
  note,
  describedBy,
}: {
  draft: RecipeDraft;
  disabled: boolean;
  onChange: (choice: RegionChoice) => void;
  note: ReactNode;
  describedBy?: string;
}) {
  const choice = regionChoice(draft);
  const hint = disabled
    ? 'The base recipe’s region: set it there.'
    : draft.region === null
      ? 'Saving works it out from the units and oven temperatures (cups or °F: US; grams or °C: EU/UK), and leaves it unknown when they disagree.'
      : draft.regionInferred
        ? 'Inferred from the recipe; saving keeps it. Pick a region to set it yourself, or Unknown to have it worked out again.'
        : 'Egg sizes weigh differently in US and EU/UK recipes.';
  return (
    <fieldset
      id="f-region"
      className="region-picker"
      aria-describedby={['region-hint', describedBy].filter(Boolean).join(' ')}
    >
      <legend>Region (what egg sizes mean)</legend>
      <div className="segmented">
        {REGION_CHOICES.map(([value, label]) => (
          <label key={value}>
            <input
              type="radio"
              name="region"
              value={value}
              checked={choice === value}
              disabled={disabled}
              onChange={() => onChange(value)}
            />
            {label}
          </label>
        ))}
      </div>
      <p id="region-hint" className="field-hint">
        {hint}
      </p>
      {note}
    </fieldset>
  );
}
