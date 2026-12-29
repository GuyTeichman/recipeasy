/**
 * The ingredient form's category and flag inputs, shared by the ingredient page and the import
 * review's "New ingredients" step (#532), so both follow the same rules: picking a category fills
 * in the flags it implies (#233), a flag the cook chose is never refilled, and what saving does to
 * animal-derived is said beside it before the server applies or refuses it.
 */
import type { CategoryOut, FlagOut } from '../api/generated/recipeasy.schemas';
import { listed } from '../text';
import { animalDerivedOnSave, flagValue, type FlagValue } from './draft';

const FLAG_CHOICES: { value: FlagValue; label: string }[] = [
  { value: 'yes', label: 'Yes' },
  { value: 'no', label: 'No' },
  // No only with a suitable product (#234): the recipes using it name it, to check the label.
  { value: 'depends', label: 'Depends' },
  { value: 'unknown', label: 'Unknown' },
];

/** What Depends does, said beside a flag chosen as it. */
export const DEPENDS_HINT = 'Counts as no; recipes using it may say to check the label.';

/** The category select's options: none, the categories, and a chosen one the list lacks. */
export function CategoryOptions({
  value,
  categories,
}: {
  value: string | null;
  categories: CategoryOut[] | undefined;
}) {
  const known = value === null || (categories ?? []).some((c) => c.id === value);
  return (
    <>
      <option value="">No category</option>
      {/* A category the list doesn't have (it failed to load) stays chosen rather than lost. */}
      {!known && <option value={value ?? ''}>Current category</option>}
      {(categories ?? []).map((category) => (
        <option key={category.id} value={category.id}>
          {category.name}
        </option>
      ))}
    </>
  );
}

/**
 * One flag's Yes / No / Depends / Unknown, with the note on animal-derived saying what saving will do. `id`
 * names its inputs and their notes; `error` is the server's word on it, if any.
 */
export function FlagChoice({
  id,
  flag,
  flags,
  depends,
  rows,
  error,
  onChoose,
}: {
  id: string;
  flag: FlagOut;
  /** The draft's flags. */
  flags: Record<string, boolean>;
  /** The draft's flags recorded Depends. */
  depends: readonly string[];
  /** Every flag shown, for the labels the note names. */
  rows: readonly FlagOut[];
  error?: string;
  onChoose: (value: FlagValue) => void;
}) {
  const value = flagValue(flags, flag.key, depends);
  const animal = flag.key === 'animal_derived' ? animalDerivedOnSave(flags) : null;
  const label = (key: string) => rows.find((row) => row.key === key)?.label ?? key;
  const because = animal && listed(animal.because.map(label));
  const note: string | null =
    animal === null
      ? null
      : animal.outcome === 'filled'
        ? `Saved as yes, because ${because} is yes.`
        : `Saving will be refused: it cannot be no while ${because} is yes.`;
  const hintId = note === null ? undefined : `${id}-hint`;
  const dependsId = value === 'depends' ? `${id}-depends` : undefined;
  const described = [hintId, dependsId, error && `${id}-error`].filter(Boolean);
  return (
    <fieldset
      className="flag-choice"
      aria-invalid={error ? true : undefined}
      aria-describedby={described.length > 0 ? described.join(' ') : undefined}
    >
      <legend>{flag.label}</legend>
      <div className="segmented">
        {FLAG_CHOICES.map((choice) => (
          <label key={choice.value}>
            <input
              type="radio"
              name={id}
              value={choice.value}
              checked={value === choice.value}
              onChange={() => onChoose(choice.value)}
            />
            {choice.label}
          </label>
        ))}
      </div>
      {dependsId !== undefined && (
        <p id={dependsId} className="field-hint">
          {DEPENDS_HINT}
        </p>
      )}
      {note !== null && (
        <p id={hintId} className={animal?.outcome === 'refused' ? 'field-note' : 'field-hint'}>
          {note}
        </p>
      )}
      {error && (
        <span id={`${id}-error`} className="field-error">
          {error}
        </span>
      )}
    </fieldset>
  );
}
