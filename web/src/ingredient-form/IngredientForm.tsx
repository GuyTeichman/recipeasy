import {
  type FormEvent,
  type ReactNode,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import type {
  CategoryOut,
  FlagOut,
  IngredientReplace,
  ItemSize,
  MeasuredAs,
} from '../api/generated/recipeasy.schemas';
import { newKey } from '../recipe-form/draft';
import { pluralByRule } from './plural';
import {
  animalDerivedOnSave,
  emptyWeight,
  FORM_ERROR,
  flagValue,
  ingredientRequest,
  ingredientSaveErrors,
  ITEM_SIZES,
  prefillFromCategory,
  MEASURED_AS_LABELS,
  MEASURED_AS_OPTIONS,
  recipeEffects,
  REGION_LABELS,
  SIZE_LABELS,
  validateIngredient,
  WEIGHT_REGIONS,
  withFlag,
  type FieldErrors,
  type FlagValue,
  type IngredientDraft,
  type WeightDraft,
  type WeightRegion,
} from './draft';
import { listed } from '../text';

const FLAG_CHOICES: { value: FlagValue; label: string }[] = [
  { value: 'yes', label: 'Yes' },
  { value: 'no', label: 'No' },
  { value: 'unknown', label: 'Unknown' },
];

/** An element id for a field path ("weights.new-3.weight_g"). */
const inputId = (path: string) => `ingredient-${path.replaceAll('.', '-')}`;

export interface IngredientFormProps {
  initial: IngredientDraft;
  /** The flags to offer, in order (the derived-tag guide's); undefined while loading or if it failed. */
  flags: FlagOut[] | undefined;
  flagsFailed: boolean;
  categories: CategoryOut[] | undefined;
  submitLabel: string;
  /** Save the full body. Reject with the API's error (`status`, `info`) to have a 422 placed on its inputs. */
  onSubmit: (body: IngredientReplace) => Promise<void>;
  onDirtyChange?: (dirty: boolean) => void;
  /** Say what saving redoes in the recipes that use the ingredient: only a stored one has any. */
  showRecipeEffects: boolean;
  cancel: ReactNode;
}

/** Every field of a catalogue ingredient; submits the full replacement body. */
export function IngredientForm({
  initial,
  flags,
  flagsFailed,
  categories,
  submitLabel,
  onSubmit,
  onDirtyChange,
  showRecipeEffects,
  cancel,
}: IngredientFormProps) {
  const [draft, setDraft] = useState(initial);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [saving, setSaving] = useState(false);
  // The flags the last category pick filled in that the cook has not touched since (#233).
  const [prefilled, setPrefilled] = useState<string[]>([]);
  // The flags the cook has set by hand in this form, unknown included: a pick never fills them.
  const [chosen, setChosen] = useState<string[]>([]);
  const focusTarget = useRef<string | null>(null);
  const formRef = useRef<HTMLFormElement>(null);
  const initialJson = useMemo(() => JSON.stringify(initial), [initial]);
  const dirty = JSON.stringify(draft) !== initialJson;

  useEffect(() => onDirtyChange?.(dirty), [dirty, onDirtyChange]);

  // After a failed save the first error gets focus; after adding or removing a row, the right input.
  // A layout effect, as the recipe form's is (useRecipeForm).
  useLayoutEffect(() => {
    if (focusTarget.current === null) return;
    const target =
      focusTarget.current === 'first-error'
        ? formRef.current?.querySelector<HTMLElement>(
            ':is(input, select)[aria-invalid="true"], fieldset[aria-invalid="true"] input:checked, .form-errors',
          )
        : document.getElementById(focusTarget.current);
    target?.focus();
    focusTarget.current = null;
  });

  /** Change the draft and clear the errors of the paths it touches (and those below them). */
  const update = (next: IngredientDraft, ...paths: string[]) => {
    setDraft(next);
    const touched = (key: string) => paths.some((p) => key === p || key.startsWith(`${p}.`));
    if (Object.keys(errors).some(touched))
      setErrors((current) =>
        Object.fromEntries(Object.entries(current).filter(([key]) => !touched(key))),
      );
  };

  const field = (path: string, hint?: string) => {
    const describedBy = [path in errors && `${inputId(path)}-error`, hint].filter(Boolean);
    return {
      id: inputId(path),
      dir: 'auto', // a name typed in Hebrew is laid out from the right
      'aria-invalid': path in errors || undefined,
      'aria-describedby': describedBy.length > 0 ? describedBy.join(' ') : undefined,
    };
  };
  const errorFor = (path: string) =>
    errors[path] ? (
      <span id={`${inputId(path)}-error`} className="field-error">
        {errors[path]}
      </span>
    ) : null;

  const updateWeight = (key: string, patch: Partial<WeightDraft>, ...fields: string[]) =>
    update(
      { ...draft, weights: draft.weights.map((w) => (w.key === key ? { ...w, ...patch } : w)) },
      ...fields.map((f) => `weights.${key}.${f}`),
      // A duplicate is reported on the later row only; changing either row may settle it.
      ...(fields.includes('size') ? draft.weights.map((w) => `weights.${w.key}.size`) : []),
    );

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const found = validateIngredient(draft);
    if (Object.keys(found).length > 0) {
      setErrors(found);
      focusTarget.current = 'first-error';
      return;
    }
    setSaving(true);
    try {
      await onSubmit(ingredientRequest(draft));
    } catch (error) {
      setErrors(ingredientSaveErrors(error, draft));
      focusTarget.current = 'first-error';
    } finally {
      setSaving(false);
    }
  };

  // Flags the guide doesn't list still show, so nothing stored is out of sight.
  const flagRows = [
    ...(flags ?? []),
    ...Object.keys(draft.flags)
      .filter((key) => !flags?.some((flag) => flag.key === key))
      .map((key) => ({ key, label: key })),
  ];
  const flagLabel = (key: string) => flagRows.find((flag) => flag.key === key)?.label ?? key;
  const animal = animalDerivedOnSave(draft.flags);
  const effects = showRecipeEffects ? recipeEffects(initial, draft) : [];
  const unplaced = errors[FORM_ERROR];
  const categoryKnown =
    draft.categoryId === null || (categories ?? []).some((c) => c.id === draft.categoryId);

  return (
    <form ref={formRef} className="recipe-form ingredient-form" noValidate onSubmit={submit}>
      {unplaced && (
        <div className="form-errors" role="alert" tabIndex={-1}>
          <p>{unplaced}</p>
        </div>
      )}

      {/* Locked while saving: the form restarts from what the server stored, so anything typed
          meanwhile would be lost. */}
      <fieldset className="form-body" disabled={saving}>
        <section className="form-section" aria-labelledby="names-heading">
          <h2 id="names-heading">Names</h2>
          <div className="field">
            <label htmlFor={inputId('name')}>Name</label>
            <input
              type="text"
              {...field('name')}
              required
              className="title-input"
              value={draft.name}
              onChange={(event) => update({ ...draft, name: event.target.value }, 'name')}
            />
            {errorFor('name')}
          </div>
          <div className="field">
            <label htmlFor={inputId('plural_name')}>Plural (optional)</label>
            <p id="plural-hint" className="field-hint">
              How a count of more than one reads, as in “3 eggs”. Leave it empty for the usual
              English plural, shown greyed out.
            </p>
            <input
              type="text"
              {...field('plural_name', 'plural-hint')}
              placeholder={pluralByRule(draft.name)}
              value={draft.pluralName}
              onChange={(event) =>
                update({ ...draft, pluralName: event.target.value }, 'plural_name')
              }
            />
            {errorFor('plural_name')}
          </div>
          <fieldset className="plain-fieldset">
            <legend className="field-label">Other names</legend>
            <p id="aliases-hint" className="field-hint">
              Found by any of them when you add it to a recipe.
            </p>
            <ul className="tag-edit-list">
              {draft.aliases.map((alias, index) => (
                <li key={alias.key} className="field">
                  <div className="inline-inputs">
                    <label htmlFor={inputId(`aliases.${alias.key}`)} className="sr-only">
                      Other name {index + 1}
                    </label>
                    <input
                      type="text"
                      {...field(`aliases.${alias.key}`, 'aliases-hint')}
                      value={alias.text}
                      onChange={(event) =>
                        update(
                          {
                            ...draft,
                            aliases: draft.aliases.map((a) =>
                              a.key === alias.key ? { ...a, text: event.target.value } : a,
                            ),
                          },
                          `aliases.${alias.key}`,
                        )
                      }
                    />
                    <button
                      type="button"
                      className="icon-button remove"
                      aria-label={`Remove other name ${index + 1}`}
                      onClick={() => {
                        update(
                          { ...draft, aliases: draft.aliases.filter((a) => a.key !== alias.key) },
                          `aliases.${alias.key}`,
                        );
                        focusTarget.current = 'add-alias';
                      }}
                    >
                      ✕
                    </button>
                  </div>
                  {errorFor(`aliases.${alias.key}`)}
                </li>
              ))}
            </ul>
            <button
              type="button"
              id="add-alias"
              onClick={() => {
                const key = newKey();
                update({ ...draft, aliases: [...draft.aliases, { key, text: '' }] });
                focusTarget.current = inputId(`aliases.${key}`);
              }}
            >
              Add another name
            </button>
          </fieldset>
          <div className="field">
            <label htmlFor={inputId('category_id')}>Category</label>
            <select
              {...field('category_id')}
              value={draft.categoryId ?? ''}
              onChange={(event) => {
                const categoryId = event.target.value || null;
                // Fill in what the category implies where still unknown: form help only, for the
                // cook to check; the server infers nothing on save (rule 7).
                const implied = categories?.find((c) => c.id === categoryId)?.implied_flags ?? {};
                const picked = prefillFromCategory(draft.flags, prefilled, implied, chosen);
                setPrefilled(picked.prefilled);
                update(
                  { ...draft, categoryId, flags: picked.flags },
                  'category_id',
                  ...Object.keys(implied).map((key) => `flags.${key}`),
                  'flags.animal_derived',
                );
              }}
            >
              <option value="">No category</option>
              {/* A category the list doesn't have (it failed to load) stays chosen rather than lost. */}
              {!categoryKnown && <option value={draft.categoryId ?? ''}>Current category</option>}
              {(categories ?? []).map((category) => (
                <option key={category.id} value={category.id}>
                  {category.name}
                </option>
              ))}
            </select>
            {errorFor('category_id')}
          </div>
        </section>

        <section className="form-section" aria-labelledby="weights-heading">
          <h2 id="weights-heading">Weights and density</h2>
          <div className="field-row">
            <div className="field">
              <label htmlFor={inputId('density_g_per_ml')}>Density (g/ml)</label>
              <input
                type="text"
                {...field('density_g_per_ml', 'density-hint')}
                inputMode="decimal"
                className="narrow"
                value={draft.density}
                onChange={(event) =>
                  update({ ...draft, density: event.target.value }, 'density_g_per_ml')
                }
              />
              {errorFor('density_g_per_ml')}
            </div>
            <div className="field">
              <label htmlFor={inputId('density_source')}>Density source</label>
              <input
                type="text"
                {...field('density_source')}
                value={draft.densitySource ?? ''}
                onChange={(event) =>
                  update({ ...draft, densitySource: event.target.value || null }, 'density_source')
                }
              />
              {errorFor('density_source')}
            </div>
          </div>
          <p id="density-hint" className="field-hint">
            Converts cups and spoons to grams. Blank is unknown: those lines then have no grams.
          </p>

          <h3 id="item-weights-heading">Weight per item</h3>
          <p id="item-weights-hint" className="field-hint">
            Grams for one item, for lines that count (“3 eggs”). A recipe uses its region’s weight,
            else the one for every region; a size with neither has no grams.
          </p>
          <ul className="edit-list" aria-labelledby="item-weights-heading">
            {draft.weights.map((weight) => (
              <WeightRow
                key={weight.key}
                weight={weight}
                field={field}
                errorFor={errorFor}
                onChange={(patch, ...fields) => updateWeight(weight.key, patch, ...fields)}
                onRemove={() => {
                  update(
                    { ...draft, weights: draft.weights.filter((w) => w.key !== weight.key) },
                    `weights.${weight.key}`,
                  );
                  focusTarget.current = 'add-weight';
                }}
              />
            ))}
          </ul>
          <p>
            <button
              type="button"
              id="add-weight"
              onClick={() => {
                const added = emptyWeight();
                update({ ...draft, weights: [...draft.weights, added] });
                focusTarget.current = inputId(`weights.${added.key}.region`);
              }}
            >
              Add a weight
            </button>
          </p>
          <div className="field">
            <label htmlFor={inputId('default_item_size')}>Size a line with no size means</label>
            <select
              {...field('default_item_size')}
              className="narrow-select"
              value={draft.defaultItemSize ?? ''}
              onChange={(event) =>
                update(
                  { ...draft, defaultItemSize: (event.target.value || null) as ItemSize | null },
                  'default_item_size',
                )
              }
            >
              <option value="">Not set (each)</option>
              {ITEM_SIZES.map((size) => (
                <option key={size} value={size}>
                  {SIZE_LABELS[size]}
                </option>
              ))}
            </select>
            {errorFor('default_item_size')}
          </div>
          <div className="field">
            <label htmlFor={inputId('measured_as')}>Measured as</label>
            <p id="measured-as-hint" className="field-hint">
              How the recipe view shows it in Metric and Imperial. Under a tablespoon, any of them
              shows the nearest spoon, “¾ tsp (3 g)” (Imperial: the spoon alone), when its density
              is known.
            </p>
            <select
              {...field('measured_as', 'measured-as-hint')}
              className="narrow-select"
              value={draft.measuredAs}
              onChange={(event) =>
                update({ ...draft, measuredAs: event.target.value as MeasuredAs }, 'measured_as')
              }
            >
              {MEASURED_AS_OPTIONS.map((how) => (
                <option key={how} value={how}>
                  {MEASURED_AS_LABELS[how]}
                </option>
              ))}
            </select>
            {errorFor('measured_as')}
          </div>
          <label className="check">
            <input
              type="checkbox"
              checked={draft.leavening}
              onChange={(event) => update({ ...draft, leavening: event.target.checked })}
            />
            Leavening: flag it when a recipe is scaled
          </label>
        </section>

        <section className="form-section" aria-labelledby="flags-heading">
          <h2 id="flags-heading">Diet and allergen flags</h2>
          <p className="field-hint">
            Unknown until you record it. Record the best case, what a suitable product is (dark
            chocolate can be dairy free), and check the brand you buy. A recipe’s diet tags read
            unknown while any of its ingredients has an unknown flag they need.
          </p>
          {prefilled.length > 0 && (
            <p role="status" className="field-hint prefill-note">
              Filled in from the category: check and change if needed.
            </p>
          )}
          {flags === undefined &&
            (flagsFailed ? (
              <p role="alert" className="inline-error">
                Could not load the list of flags; the recorded ones are kept as they are. Reload to
                try again.
              </p>
            ) : (
              <p role="status">Loading flags…</p>
            ))}
          <div className="flag-edit-list">
            {flagRows.map((flag) => {
              const path = `flags.${flag.key}`;
              const value = flagValue(draft.flags, flag.key);
              const note =
                flag.key === 'animal_derived' && animal !== null
                  ? animal.outcome === 'filled'
                    ? `Saved as yes, because ${listed(animal.because.map(flagLabel))} is yes.`
                    : `Saving will be refused: it cannot be no while ${listed(animal.because.map(flagLabel))} is yes.`
                  : null;
              const hintId = note === null ? undefined : `${inputId(path)}-hint`;
              const described = [hintId, path in errors && `${inputId(path)}-error`].filter(
                Boolean,
              );
              return (
                <fieldset
                  key={flag.key}
                  className="flag-choice"
                  aria-invalid={path in errors || undefined}
                  aria-describedby={described.length > 0 ? described.join(' ') : undefined}
                >
                  <legend>{flag.label}</legend>
                  <div className="segmented">
                    {FLAG_CHOICES.map((choice) => (
                      <label key={choice.value}>
                        <input
                          type="radio"
                          name={inputId(path)}
                          value={choice.value}
                          checked={value === choice.value}
                          onChange={() => {
                            // The cook's choice now: a later category pick leaves it alone.
                            setPrefilled((keys) => keys.filter((key) => key !== flag.key));
                            setChosen((keys) => [...keys, flag.key]);
                            update(
                              { ...draft, flags: withFlag(draft.flags, flag.key, choice.value) },
                              path,
                              // The animal flags decide whether animal_derived's error still holds.
                              'flags.animal_derived',
                            );
                          }}
                        />
                        {choice.label}
                      </label>
                    ))}
                  </div>
                  {note !== null && (
                    <p
                      id={hintId}
                      className={animal?.outcome === 'refused' ? 'field-note' : 'field-hint'}
                    >
                      {note}
                    </p>
                  )}
                  {errorFor(path)}
                </fieldset>
              );
            })}
          </div>
        </section>

        {effects.length > 0 && (
          <p className="field-hint" id="recipe-effects">
            Saving also updates every recipe that uses this ingredient: {listed(effects)}.
          </p>
        )}
        <div className="form-actions">
          <button
            type="submit"
            className="primary"
            disabled={saving}
            aria-describedby={effects.length > 0 ? 'recipe-effects' : undefined}
          >
            {saving ? 'Saving…' : submitLabel}
          </button>
          {cancel}
        </div>
      </fieldset>
    </form>
  );
}

function WeightRow({
  weight,
  field,
  errorFor,
  onChange,
  onRemove,
}: {
  weight: WeightDraft;
  field: (path: string, hint?: string) => object;
  errorFor: (path: string) => ReactNode;
  onChange: (patch: Partial<WeightDraft>, ...fields: string[]) => void;
  onRemove: () => void;
}) {
  const path = `weights.${weight.key}`;
  const name = `${SIZE_LABELS[weight.size]}, ${REGION_LABELS[weight.region]}`;
  return (
    <li className="edit-item">
      <div className="weight-row" role="group" aria-label={`Weight: ${name}`}>
        <div className="field">
          <label htmlFor={inputId(`${path}.region`)}>Region</label>
          <select
            {...field(`${path}.region`)}
            value={weight.region}
            onChange={(event) =>
              // A duplicate is reported on the size; changing either clears it.
              onChange({ region: event.target.value as WeightRegion }, 'region', 'size')
            }
          >
            {WEIGHT_REGIONS.map((region) => (
              <option key={region} value={region}>
                {REGION_LABELS[region]}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor={inputId(`${path}.size`)}>Size</label>
          <select
            {...field(`${path}.size`)}
            value={weight.size}
            onChange={(event) => onChange({ size: event.target.value as ItemSize }, 'size')}
          >
            {ITEM_SIZES.map((size) => (
              <option key={size} value={size}>
                {SIZE_LABELS[size]}
              </option>
            ))}
          </select>
          {errorFor(`${path}.size`)}
        </div>
        <div className="field">
          <label htmlFor={inputId(`${path}.weight_g`)}>Grams</label>
          <input
            type="text"
            {...field(`${path}.weight_g`)}
            inputMode="decimal"
            className="narrow"
            value={weight.grams}
            onChange={(event) => onChange({ grams: event.target.value }, 'weight_g')}
          />
          {errorFor(`${path}.weight_g`)}
        </div>
        <div className="field">
          <label htmlFor={inputId(`${path}.source`)}>Source</label>
          <input
            type="text"
            {...field(`${path}.source`)}
            value={weight.source ?? ''}
            onChange={(event) => onChange({ source: event.target.value || null }, 'source')}
          />
          {errorFor(`${path}.source`)}
        </div>
        <div className="item-actions">
          <button
            type="button"
            className="icon-button remove"
            aria-label={`Remove weight: ${name}`}
            onClick={onRemove}
          >
            ✕
          </button>
        </div>
      </div>
    </li>
  );
}
