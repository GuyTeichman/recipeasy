import { type FormEvent, type ReactNode, useEffect, useMemo, useRef, useState } from 'react';
import {
  ItemSize,
  type RecipeReplace,
  TagInKind,
  type UnitOut,
  type ValidationError,
} from '../api/generated/recipeasy.schemas';
import {
  emptyLine,
  emptyStep,
  emptyTag,
  type FieldErrors,
  FORM_ERROR,
  type LineDraft,
  mapServerErrors,
  moveItem,
  type RecipeDraft,
  removeLine,
  removeStep,
  type StepDraft,
  type TagDraft,
  toRequest,
  validateDraft,
  withQuantityText,
} from './draft';
import { type Catalogue, IngredientPicker } from './IngredientPicker';
import { UnitPicker } from './UnitPicker';
import { findUnit } from './units';

export interface RecipeFormProps {
  /** The draft to start from: blank, a stored recipe, or an import to review. */
  initial: RecipeDraft;
  units: readonly UnitOut[];
  catalogue: Catalogue;
  /**
   * Save the request body. Reject with the API's error (`status`, `info`) to have a 422 placed on
   * the inputs it names; any other failure is shown at the top of the form.
   */
  onSubmit: (body: RecipeReplace) => Promise<void>;
  submitLabel: string;
  /** Told whenever the form starts or stops differing from `initial`. */
  onDirtyChange?: (dirty: boolean) => void;
  /** Where "Cancel" goes; omitted, there is no Cancel. */
  cancel?: ReactNode;
}

const SIZE_LABELS: Record<ItemSize, string> = {
  each: 'each',
  s: 'small',
  m: 'medium',
  l: 'large',
  xl: 'extra large',
};
const TAG_KIND_LABELS: Record<TagInKind, string> = {
  type: 'Type',
  cuisine: 'Cuisine',
  occasion: 'Occasion',
  other: 'Other',
};

/** An input's id for an error path: "lines.new-3.quantity_text" -> "f-lines-new-3-quantity_text". */
const inputId = (path: string) => `f-${path.replace(/\./g, '-')}`;

/** Recipe fields that have an input of their own; an error on any other top-level path is shown above the form. */
const TOP_FIELDS = new Set([
  'title',
  'description',
  'yield_quantity',
  'yield_unit',
  'yield_label',
  'work_time_s',
  'total_time_s',
  'complexity',
  'tin_size',
  'source',
  'notes',
]);
/** Item fields shown beside their input; any other error on an item is shown at the foot of the item. */
const SHOWN_FIELDS: Record<'lines' | 'steps' | 'tags', string[]> = {
  lines: ['quantity_text', 'unit', 'item', 'item_size', 'group_label', 'prep_note'],
  steps: ['text', 'duration_s', 'temperature', 'input_lines', 'input_steps'],
  tags: ['name'],
};

/**
 * The recipe editor: every field, ingredient lines and steps that can be added, removed and moved,
 * and errors shown on the inputs they concern. It fetches nothing; the page passes in the starting
 * draft, the units, the catalogue and what saving does, so the import review screen can reuse it.
 */
export function RecipeForm({
  initial,
  units,
  catalogue,
  onSubmit,
  submitLabel,
  onDirtyChange,
  cancel,
}: RecipeFormProps) {
  const [draft, setDraft] = useState(initial);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [saving, setSaving] = useState(false);
  // An element to focus after the next render: a moved item's button, or 'first-error'.
  const focusTarget = useRef<string | null>(null);
  const formRef = useRef<HTMLFormElement>(null);
  const initialJson = useMemo(() => JSON.stringify(initial), [initial]);
  const dirty = JSON.stringify(draft) !== initialJson;

  useEffect(() => onDirtyChange?.(dirty), [dirty, onDirtyChange]);

  // After a move the moved item's button keeps focus; after a failed save the first error gets it.
  useEffect(() => {
    if (focusTarget.current === null) return;
    const target =
      focusTarget.current === 'first-error'
        ? formRef.current?.querySelector<HTMLElement>(
            ':is(input, select, textarea)[aria-invalid="true"], fieldset[aria-invalid="true"] input, .form-errors',
          )
        : document.getElementById(focusTarget.current);
    target?.focus();
    focusTarget.current = null;
  });

  /** Change the draft and clear the errors of the paths it touches. */
  const update = (next: RecipeDraft, ...paths: string[]) => {
    setDraft(next);
    if (paths.some((path) => Object.keys(errors).some((key) => key.startsWith(path)))) {
      setErrors((current) =>
        Object.fromEntries(
          Object.entries(current).filter(([key]) => !paths.some((p) => key.startsWith(p))),
        ),
      );
    }
  };

  const field = (path: string) => ({
    id: inputId(path),
    'aria-invalid': path in errors || undefined,
    'aria-describedby': path in errors ? `${inputId(path)}-error` : undefined,
  });
  const errorFor = (path: string) =>
    errors[path] ? (
      <span id={`${inputId(path)}-error`} className="field-error">
        {errors[path]}
      </span>
    ) : null;

  const text = (path: string, name: keyof RecipeDraft, label: string, props: object = {}) => (
    <div className="field">
      <label htmlFor={inputId(path)}>{label}</label>
      <input
        type="text"
        {...field(path)}
        {...props}
        value={draft[name] as string}
        onChange={(event) => update({ ...draft, [name]: event.target.value }, path)}
      />
      {errorFor(path)}
    </div>
  );

  const updateLine = (key: string, patch: Partial<LineDraft>, ...fields: string[]) =>
    update(
      {
        ...draft,
        lines: draft.lines.map((line) => (line.key === key ? { ...line, ...patch } : line)),
      },
      ...fields.map((f) => `lines.${key}.${f}`),
    );
  const updateStep = (key: string, patch: Partial<StepDraft>, ...fields: string[]) =>
    update(
      {
        ...draft,
        steps: draft.steps.map((step) => (step.key === key ? { ...step, ...patch } : step)),
      },
      ...fields.map((f) => `steps.${key}.${f}`),
    );
  const updateTag = (key: string, patch: Partial<TagDraft>) =>
    update(
      { ...draft, tags: draft.tags.map((tag) => (tag.key === key ? { ...tag, ...patch } : tag)) },
      `tags.${key}`,
    );

  const move = (section: 'lines' | 'steps', index: number, delta: number, key: string) => {
    const items = draft[section] as { key: string }[];
    // Errors follow their item by key; only "uses a later step", which a move may fix, is cleared.
    setDraft({ ...draft, [section]: moveItem(items, index, delta) });
    if (section === 'steps') {
      setErrors((current) =>
        Object.fromEntries(
          Object.entries(current).filter(([path]) => !path.endsWith('.input_steps')),
        ),
      );
    }
    // Stay on the same button unless it is now disabled at the end of the list.
    const atEnd = index + delta === 0 || index + delta === items.length - 1;
    const direction = delta < 0 ? 'up' : 'down';
    const other = delta < 0 ? 'down' : 'up';
    focusTarget.current = `${inputId(`${section}.${key}`)}-${atEnd ? other : direction}`;
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const found = validateDraft(draft);
    setErrors(found);
    if (Object.keys(found).length > 0) {
      focusTarget.current = 'first-error';
      return;
    }
    const submitted = draft;
    setSaving(true);
    try {
      await onSubmit(toRequest(submitted));
    } catch (error) {
      setErrors(saveErrors(error, submitted));
      focusTarget.current = 'first-error';
    } finally {
      setSaving(false);
    }
  };

  const lineLabel = (line: LineDraft, index: number) => {
    const amount = line.quantityText.trim();
    // Typed text that already names its unit ("1 1/2 cups") is not followed by the unit again.
    const unit =
      line.unit === null || /\p{L}/u.test(amount)
        ? null
        : (findUnit(units, line.unit)?.label ?? line.unit);
    const words = [amount, unit, line.item?.name].filter(Boolean);
    return words.length > 0 ? words.join(' ') : `Line ${index + 1}`;
  };

  const unplaced = Object.entries(errors).filter(([path]) => {
    if (TOP_FIELDS.has(path)) return false;
    const [section, key] = path.split('.');
    const items =
      section === 'lines' || section === 'steps' || section === 'tags' ? draft[section] : null;
    return !items?.some((item) => item.key === key);
  });
  /** An item's errors that have no input of their own: on the item itself, or on a field not shown. */
  const itemErrors = (section: 'lines' | 'steps' | 'tags', key: string) => {
    const path = `${section}.${key}`;
    const messages = Object.entries(errors)
      .filter(
        ([p]) =>
          p === path ||
          (p.startsWith(`${path}.`) && !SHOWN_FIELDS[section].includes(p.slice(path.length + 1))),
      )
      .map(([, message]) => message);
    return messages.length > 0 ? <span className="field-error">{messages.join(' ')}</span> : null;
  };

  return (
    <form ref={formRef} className="recipe-form" noValidate onSubmit={submit}>
      {unplaced.length > 0 && (
        <div className="form-errors" role="alert" tabIndex={-1}>
          {unplaced.map(([path, message]) => (
            <p key={path}>{message}</p>
          ))}
        </div>
      )}

      <section className="form-section" aria-labelledby="details-heading">
        <h2 id="details-heading">Details</h2>
        {text('title', 'title', 'Title', { required: true, className: 'title-input' })}
        <div className="field">
          <label htmlFor={inputId('description')}>Description</label>
          <textarea
            {...field('description')}
            rows={2}
            value={draft.description}
            onChange={(event) =>
              update({ ...draft, description: event.target.value }, 'description')
            }
          />
          {errorFor('description')}
        </div>
        <div className="field-row">
          {text('yield_quantity', 'yieldQuantity', 'Makes', {
            inputMode: 'decimal',
            className: 'narrow',
          })}
          {text('yield_unit', 'yieldUnit', 'Yield unit', { placeholder: 'cookies, g, slices' })}
          {text('yield_label', 'yieldLabel', 'Or a yield label', { placeholder: 'one 23 cm cake' })}
        </div>
        <div className="field-row">
          {text('work_time_s', 'workTime', 'Work time (min)', {
            inputMode: 'decimal',
            className: 'narrow',
          })}
          {text('total_time_s', 'totalTime', 'Total time (min)', {
            inputMode: 'decimal',
            className: 'narrow',
          })}
          {text('complexity', 'complexity', 'Complexity (1–10)', {
            inputMode: 'numeric',
            className: 'narrow',
          })}
          {text('tin_size', 'tinSize', 'Tin size', { placeholder: '23 cm round' })}
        </div>
      </section>

      <section className="form-section" aria-labelledby="ingredients-heading">
        <h2 id="ingredients-heading">Ingredients</h2>
        {draft.lines.length === 0 && <p className="muted">No ingredients yet.</p>}
        <ol className="edit-list">
          {draft.lines.map((line, index) => {
            const path = `lines.${line.key}`;
            const label = `line ${index + 1}`;
            return (
              <li key={line.key} className="edit-item" aria-label={`Ingredient ${index + 1}`}>
                <div className="line-fields">
                  <div className="field qty">
                    <label htmlFor={inputId(`${path}.quantity_text`)}>Amount</label>
                    <input
                      type="text"
                      {...field(`${path}.quantity_text`)}
                      placeholder="e.g. 1 1/2"
                      value={line.quantityText}
                      onChange={(event) =>
                        update(
                          {
                            ...draft,
                            lines: draft.lines.map((l) =>
                              l.key === line.key ? withQuantityText(l, event.target.value) : l,
                            ),
                          },
                          `${path}.quantity_text`,
                        )
                      }
                    />
                  </div>
                  <div className="field unit">
                    <label htmlFor={inputId(`${path}.unit`)}>Unit</label>
                    <UnitPicker
                      id={inputId(`${path}.unit`)}
                      units={units}
                      value={line.unit}
                      allowMultiple={line.item?.kind === 'recipe'}
                      invalid={`${path}.unit` in errors}
                      describedBy={
                        `${path}.unit` in errors ? `${inputId(`${path}.unit`)}-error` : undefined
                      }
                      onChange={(unit) => updateLine(line.key, { unit }, 'unit')}
                    />
                  </div>
                  <div className="field item">
                    <label htmlFor={inputId(`${path}.item`)}>Ingredient</label>
                    <IngredientPicker
                      id={inputId(`${path}.item`)}
                      lineLabel={label}
                      value={line.item}
                      catalogue={catalogue}
                      invalid={`${path}.item` in errors}
                      describedBy={
                        `${path}.item` in errors ? `${inputId(`${path}.item`)}-error` : undefined
                      }
                      onChange={(item) =>
                        updateLine(
                          line.key,
                          { item, itemSize: item.kind === 'ingredient' ? line.itemSize : null },
                          'item',
                          'item_size',
                        )
                      }
                    />
                  </div>
                </div>
                {errorFor(`${path}.quantity_text`)}
                {errorFor(`${path}.unit`)}
                {errorFor(`${path}.item`)}
                <div className="line-extras">
                  <div className="field">
                    <label htmlFor={inputId(`${path}.prep_note`)}>Prep note</label>
                    <input
                      type="text"
                      {...field(`${path}.prep_note`)}
                      placeholder="e.g. chopped"
                      value={line.prepNote}
                      onChange={(event) =>
                        updateLine(line.key, { prepNote: event.target.value }, 'prep_note')
                      }
                    />
                  </div>
                  {line.item?.kind !== 'recipe' && (
                    <div className="field">
                      <label htmlFor={inputId(`${path}.item_size`)}>Size</label>
                      <select
                        {...field(`${path}.item_size`)}
                        value={line.itemSize ?? ''}
                        onChange={(event) =>
                          updateLine(
                            line.key,
                            {
                              itemSize:
                                event.target.value === '' ? null : (event.target.value as ItemSize),
                            },
                            'item_size',
                          )
                        }
                      >
                        <option value="">Usual</option>
                        {Object.values(ItemSize).map((size) => (
                          <option key={size} value={size}>
                            {SIZE_LABELS[size]}
                          </option>
                        ))}
                      </select>
                    </div>
                  )}
                  <div className="field">
                    <label htmlFor={inputId(`${path}.group_label`)}>Group</label>
                    <input
                      type="text"
                      {...field(`${path}.group_label`)}
                      placeholder="e.g. Icing"
                      value={line.groupLabel}
                      onChange={(event) =>
                        updateLine(line.key, { groupLabel: event.target.value }, 'group_label')
                      }
                    />
                  </div>
                  <label className="check">
                    <input
                      type="checkbox"
                      checked={line.optional}
                      onChange={(event) =>
                        updateLine(line.key, { optional: event.target.checked }, 'optional')
                      }
                    />
                    Optional
                  </label>
                </div>
                {errorFor(`${path}.item_size`)}
                {errorFor(`${path}.group_label`)}
                {errorFor(`${path}.prep_note`)}
                {itemErrors('lines', line.key)}
                <ItemActions
                  idBase={inputId(path)}
                  label={label}
                  index={index}
                  count={draft.lines.length}
                  onMove={(delta) => move('lines', index, delta, line.key)}
                  onRemove={() => update(removeLine(draft, line.key), path, 'steps.')}
                />
              </li>
            );
          })}
        </ol>
        <button
          type="button"
          className="add"
          onClick={() => update({ ...draft, lines: [...draft.lines, emptyLine()] })}
        >
          Add ingredient
        </button>
      </section>

      <section className="form-section" aria-labelledby="method-heading">
        <h2 id="method-heading">Method</h2>
        {draft.steps.length === 0 && <p className="muted">No steps yet.</p>}
        <ol className="edit-list">
          {draft.steps.map((step, index) => {
            const path = `steps.${step.key}`;
            const label = `step ${index + 1}`;
            const earlier = draft.steps.slice(0, index);
            // A chosen step that is no longer earlier stays listed, so it can be unticked.
            const stepChoices = [
              ...earlier,
              ...draft.steps.filter((s, i) => i >= index && step.inputStepKeys.includes(s.key)),
            ];
            return (
              <li key={step.key} className="edit-item" aria-label={`Step ${index + 1}`}>
                <div className="field">
                  <label htmlFor={inputId(`${path}.text`)}>Step {index + 1}</label>
                  <textarea
                    {...field(`${path}.text`)}
                    rows={3}
                    value={step.text}
                    onChange={(event) => updateStep(step.key, { text: event.target.value }, 'text')}
                  />
                  {errorFor(`${path}.text`)}
                </div>
                <div className="field-row">
                  <div className="field">
                    <label htmlFor={inputId(`${path}.duration_s`)}>Time (min)</label>
                    <input
                      type="text"
                      inputMode="decimal"
                      className="narrow"
                      {...field(`${path}.duration_s`)}
                      value={step.duration}
                      onChange={(event) =>
                        updateStep(step.key, { duration: event.target.value }, 'duration_s')
                      }
                    />
                    {errorFor(`${path}.duration_s`)}
                  </div>
                  <div className="field">
                    <label htmlFor={inputId(`${path}.temperature`)}>Temperature</label>
                    <span className="inline-inputs">
                      <input
                        type="text"
                        inputMode="decimal"
                        className="narrow"
                        {...field(`${path}.temperature`)}
                        value={step.temperature}
                        onChange={(event) =>
                          updateStep(step.key, { temperature: event.target.value }, 'temperature')
                        }
                      />
                      <select
                        aria-label={`Temperature unit of ${label}`}
                        value={step.temperatureUnit}
                        onChange={(event) =>
                          updateStep(
                            step.key,
                            { temperatureUnit: event.target.value as 'C' | 'F' },
                            'temperature',
                          )
                        }
                      >
                        <option value="C">°C</option>
                        <option value="F">°F</option>
                      </select>
                    </span>
                    {errorFor(`${path}.temperature`)}
                  </div>
                </div>
                {(draft.lines.length > 0 || stepChoices.length > 0) && (
                  <details
                    className="step-inputs"
                    open={
                      step.inputLineKeys.length + step.inputStepKeys.length > 0 ||
                      `${path}.input_lines` in errors ||
                      `${path}.input_steps` in errors ||
                      undefined
                    }
                  >
                    <summary>
                      Uses
                      {step.inputLineKeys.length + step.inputStepKeys.length > 0 &&
                        ` (${step.inputLineKeys.length + step.inputStepKeys.length})`}
                    </summary>
                    <fieldset
                      id={inputId(`${path}.input_lines`)}
                      aria-invalid={`${path}.input_lines` in errors || undefined}
                    >
                      <legend className="sr-only">Ingredients {label} uses</legend>
                      {draft.lines.map((line, lineIndex) => (
                        <label key={line.key} className="check">
                          <input
                            type="checkbox"
                            checked={step.inputLineKeys.includes(line.key)}
                            onChange={(event) =>
                              updateStep(
                                step.key,
                                {
                                  inputLineKeys: event.target.checked
                                    ? [...step.inputLineKeys, line.key]
                                    : step.inputLineKeys.filter((k) => k !== line.key),
                                },
                                'input_lines',
                              )
                            }
                          />
                          {lineLabel(line, lineIndex)}
                        </label>
                      ))}
                    </fieldset>
                    {errorFor(`${path}.input_lines`)}
                    {stepChoices.length > 0 && (
                      <fieldset
                        id={inputId(`${path}.input_steps`)}
                        aria-invalid={`${path}.input_steps` in errors || undefined}
                      >
                        <legend className="sr-only">Earlier steps {label} uses</legend>
                        {stepChoices.map((choice) => {
                          const number = draft.steps.indexOf(choice) + 1;
                          return (
                            <label key={choice.key} className="check">
                              <input
                                type="checkbox"
                                checked={step.inputStepKeys.includes(choice.key)}
                                onChange={(event) =>
                                  updateStep(
                                    step.key,
                                    {
                                      inputStepKeys: event.target.checked
                                        ? [...step.inputStepKeys, choice.key]
                                        : step.inputStepKeys.filter((k) => k !== choice.key),
                                    },
                                    'input_steps',
                                  )
                                }
                              />
                              {/* One flex item, so "Step 1: text" wraps as a sentence. */}
                              <span>
                                {`Step ${number}`}
                                {choice.text.trim() && (
                                  <span className="muted">: {truncate(choice.text)}</span>
                                )}
                              </span>
                            </label>
                          );
                        })}
                      </fieldset>
                    )}
                    {errorFor(`${path}.input_steps`)}
                  </details>
                )}
                {itemErrors('steps', step.key)}
                <ItemActions
                  idBase={inputId(path)}
                  label={label}
                  index={index}
                  count={draft.steps.length}
                  onMove={(delta) => move('steps', index, delta, step.key)}
                  onRemove={() => update(removeStep(draft, step.key), 'steps.')}
                />
              </li>
            );
          })}
        </ol>
        <button
          type="button"
          className="add"
          onClick={() => update({ ...draft, steps: [...draft.steps, emptyStep()] })}
        >
          Add step
        </button>
      </section>

      <section className="form-section" aria-labelledby="tags-heading">
        <h2 id="tags-heading">Tags</h2>
        <ul className="tag-edit-list">
          {draft.tags.map((tag, index) => {
            const path = `tags.${tag.key}`;
            return (
              <li key={tag.key}>
                <span className="inline-inputs">
                  <input
                    type="text"
                    aria-label={`Tag ${index + 1}`}
                    {...field(`${path}.name`)}
                    value={tag.name}
                    onChange={(event) => updateTag(tag.key, { name: event.target.value })}
                  />
                  <select
                    aria-label={`Kind of tag ${index + 1}`}
                    value={tag.kind}
                    onChange={(event) =>
                      updateTag(tag.key, { kind: event.target.value as TagInKind })
                    }
                  >
                    {Object.values(TagInKind).map((kind) => (
                      <option key={kind} value={kind}>
                        {TAG_KIND_LABELS[kind]}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    className="icon-button"
                    aria-label={`Remove tag ${index + 1}`}
                    onClick={() =>
                      update({ ...draft, tags: draft.tags.filter((t) => t.key !== tag.key) }, path)
                    }
                  >
                    ✕
                  </button>
                </span>
                {errorFor(`${path}.name`)}
                {itemErrors('tags', tag.key)}
              </li>
            );
          })}
        </ul>
        <button
          type="button"
          className="add"
          onClick={() => update({ ...draft, tags: [...draft.tags, emptyTag()] })}
        >
          Add tag
        </button>
      </section>

      <section className="form-section" aria-labelledby="source-heading">
        <h2 id="source-heading">Source and notes</h2>
        {text('source', 'source', 'Source', { placeholder: 'A book, a person or a web address' })}
        <div className="field">
          <label htmlFor={inputId('notes')}>Notes</label>
          <textarea
            {...field('notes')}
            rows={4}
            value={draft.notes}
            onChange={(event) => update({ ...draft, notes: event.target.value }, 'notes')}
          />
          {errorFor('notes')}
        </div>
      </section>

      <div className="form-actions">
        <button type="submit" className="primary" disabled={saving}>
          {saving ? 'Saving…' : submitLabel}
        </button>
        {cancel}
      </div>
    </form>
  );
}

function ItemActions({
  idBase,
  label,
  index,
  count,
  onMove,
  onRemove,
}: {
  idBase: string;
  label: string;
  index: number;
  count: number;
  onMove: (delta: number) => void;
  onRemove: () => void;
}) {
  return (
    <div className="item-actions">
      <button
        type="button"
        id={`${idBase}-up`}
        className="icon-button"
        aria-label={`Move ${label} up`}
        disabled={index === 0}
        onClick={() => onMove(-1)}
      >
        ↑
      </button>
      <button
        type="button"
        id={`${idBase}-down`}
        className="icon-button"
        aria-label={`Move ${label} down`}
        disabled={index === count - 1}
        onClick={() => onMove(1)}
      >
        ↓
      </button>
      <button
        type="button"
        className="icon-button remove"
        aria-label={`Remove ${label}`}
        onClick={onRemove}
      >
        ✕
      </button>
    </div>
  );
}

const truncate = (value: string) =>
  value.length > 40 ? `${value.slice(0, 40).trimEnd()}…` : value;

/** What a failed save means for the form: a 422 on its inputs, anything else at the top. */
function saveErrors(error: unknown, submitted: RecipeDraft): FieldErrors {
  const { status, info } = (error ?? {}) as { status?: number; info?: { detail?: unknown } };
  const detail = info?.detail;
  if (status === 422 && Array.isArray(detail))
    return mapServerErrors(detail as ValidationError[], submitted);
  if (typeof detail === 'string') return { [FORM_ERROR]: `Could not save: ${detail}` };
  return {
    [FORM_ERROR]: 'Could not save the recipe. Check that the server is running, then try again.',
  };
}
