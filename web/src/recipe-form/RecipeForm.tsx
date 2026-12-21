import { type FormEvent, type ReactNode, useEffect, useMemo, useRef, useState } from 'react';
import {
  ItemSize,
  type RecipeReplace,
  TagInKind,
  type UnitOut,
  type ValidationError,
} from '../api/generated/recipeasy.schemas';
import { REGION_LABELS } from '../recipe/format';
import {
  chooseRegion,
  emptyAlias,
  emptyExtraYield,
  emptyLine,
  insertStep,
  emptyTag,
  type ExtraYieldDraft,
  type FieldErrors,
  MAX_EXTRA_YIELDS,
  FORM_ERROR,
  type LineDraft,
  type LineItem,
  mapServerErrors,
  moveItem,
  pickedItem,
  type RecipeDraft,
  type RegionChoice,
  regionChoice,
  removeLine,
  removeStep,
  type StepDraft,
  type TagDraft,
  toRequest,
  textUnchanged,
  validateDraft,
  wantsMeasuredWeight,
} from './draft';
import { type Catalogue, IngredientPicker } from './IngredientPicker';
import { UnitPicker } from './UnitPicker';
import { findUnit, isMultiple } from './units';
import { AliasField } from './AliasField';
import { AmountNote, type ReadQuantity } from './AmountNote';
import type { TakenNames } from './names';

export interface RecipeFormProps {
  /** The draft to start from: blank, a stored recipe, or an import to review. */
  initial: RecipeDraft;
  units: readonly UnitOut[];
  catalogue: Catalogue;
  /** Asks the server what typed amount text will store, to warn about text it can't read. */
  readQuantity?: ReadQuantity;
  /**
   * Save the request body. Reject with the API's error (`status`, `info`) to have a 422 placed on
   * the inputs it names; any other failure is shown at the top of the form.
   */
  onSubmit: (body: RecipeReplace, draft: RecipeDraft) => Promise<void>;
  submitLabel: string;
  /** Told whenever the form starts or stops differing from `initial`. */
  onDirtyChange?: (dirty: boolean) => void;
  /** Told the draft after every change, for a page that shows something derived from it. */
  onDraftChange?: (draft: RecipeDraft) => void;
  /** Where "Cancel" goes; omitted, there is no Cancel. */
  cancel?: ReactNode;
  /**
   * What to show under each step for its photos, which are saved on their own, not with the form;
   * omitted, nothing (an import draft has no saved steps to attach photos to).
   */
  stepPhotos?: (step: StepDraft, stepNumber: number) => ReactNode;
  /** Asked before a step is removed; false keeps it. Omitted, steps are removed without asking. */
  confirmRemoveStep?: (step: StepDraft, stepNumber: number) => boolean;
  /** Top-level fields shown but not editable (a variant cannot change its base's title or yield). */
  readOnlyFields?: ReadonlySet<string>;
  /** A note under a section's heading, saying what can and cannot change there. */
  sectionNotes?: Partial<Record<'details' | 'lines' | 'steps' | 'tags' | 'source', ReactNode>>;
  /** Whether a line or step can be moved; omitted, every one can. */
  canMove?: (section: 'lines' | 'steps', key: string) => boolean;
  /**
   * A control to choose which variant of its sub-recipe a sub-recipe line uses; omitted, none is
   * shown and a stored line's variant is kept as it is.
   */
  subRecipeVariant?: (
    line: LineDraft,
    label: string,
    onChange: (variantId: string | undefined) => void,
  ) => ReactNode;
  /**
   * Extra words under a line, such as "scaled ×1.5 in this variant"; `choose` picks what the line
   * uses, as its ingredient picker would (an import's review offers its candidates this way).
   */
  lineHint?: (line: LineDraft, choose: (item: LineItem) => void) => ReactNode;
  /**
   * Extra content under a step, before its photos (an import's review shows its suggested inputs
   * this way). `change` replaces the step's own fields, as its controls would; `lineLabel` names a
   * line by its key as the step's "Uses" list does.
   */
  stepHint?: (
    step: StepDraft,
    stepNumber: number,
    tools: {
      change: (patch: Partial<StepDraft>) => void;
      lineLabel: (lineKey: string) => string;
    },
  ) => ReactNode;
  /**
   * A note on an input, by error path ("title", "lines.<key>.unit", "lines.<key>" for the whole
   * line, "region"): shown under it and read with it, such as how sure an import is of the value.
   */
  fieldNotes?: Readonly<Record<string, FieldNote>>;
  /** Checks of the page's own, run with the form's on submit; their errors also stop the save. */
  validate?: (draft: RecipeDraft) => FieldErrors;
  /**
   * Submit without the form's checks: a draft kept on the device may be unfinished (#106). The
   * server checks it when it is uploaded.
   */
  unchecked?: boolean;
  /** Errors to show from the start: the server's refusal of an uploaded draft. */
  initialErrors?: FieldErrors;
  /**
   * The names other recipes have (#268), so an other name or a title one of them has is refused
   * as it is typed, not only when the server refuses the save. Omitted, only the server checks.
   */
  takenNames?: TakenNames;
  /** Other names an import read, offered under "Also known as" for the cook to add (#270). */
  aliasSuggestions?: readonly string[];
}

/** A note on an input: words that describe it, and a control to act on the note. */
export interface FieldNote {
  text: ReactNode;
  action?: ReactNode;
  /**
   * The path of another input whose note says the same: this input is described by that note,
   * and no copy of it is shown here.
   */
  shownWith?: string;
}

const SIZE_LABELS: Record<ItemSize, string> = {
  each: 'each',
  s: 'small',
  m: 'medium',
  l: 'large',
  xl: 'extra large',
};
const REGION_CHOICES: [RegionChoice, string][] = [
  ['unknown', 'Unknown'],
  ['us', REGION_LABELS.us],
  ['eu', REGION_LABELS.eu],
];

const TAG_KIND_LABELS: Record<TagInKind, string> = {
  type: 'Type',
  cuisine: 'Cuisine',
  occasion: 'Occasion',
  other: 'Other',
};

/** An input's id for an error path: "lines.new-3.quantity_text" -> "f-lines-new-3-quantity_text". */
const inputId = (path: string) => `f-${path.replace(/\./g, '-')}`;

/** Each item's first control, which takes focus when the item before it is removed. */
const FIRST_FIELD: Record<'lines' | 'steps' | 'tags', string> = {
  lines: 'quantity_text',
  steps: 'text',
  tags: 'name',
};

const escape = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

/** Recipe fields that have an input of their own; an error on any other top-level path is shown above the form. */
const TOP_FIELDS = new Set([
  'title',
  'description',
  'yield_quantity',
  'yield_unit',
  'yield_label',
  'extra_yields',
  'aliases',
  'work_time_s',
  'total_time_s',
  'complexity',
  'tin_size',
  'servings_low',
  'servings_high',
  'measured_weight_g',
  'source',
  'notes',
]);
/** Item fields shown beside their input; any other error on an item is shown at the foot of the item. */
type ItemSection = 'lines' | 'steps' | 'tags' | 'extra_yields';
const SHOWN_FIELDS: Record<ItemSection, string[]> = {
  lines: ['quantity_text', 'unit', 'item', 'item_size', 'group_label', 'prep_note'],
  steps: ['text', 'duration_s', 'temperature', 'input_lines', 'input_steps'],
  tags: ['name'],
  extra_yields: ['quantity', 'unit', 'note', 'tin'],
};

/** Whether an item's field has an input of its own; a step's portions do ("portion.<input key>"). */
function shownField(section: ItemSection, field: string): boolean {
  return (
    SHOWN_FIELDS[section].includes(field) || (section === 'steps' && field.startsWith('portion.'))
  );
}

/**
 * The recipe editor: every field, ingredient lines and steps that can be added, removed and moved,
 * and errors shown on the inputs they concern. It fetches nothing; the page passes in the starting
 * draft, the units, the catalogue and what saving does, so the import review screen can reuse it.
 */
export function RecipeForm({
  initial,
  units,
  catalogue,
  readQuantity,
  onSubmit,
  submitLabel,
  onDirtyChange,
  onDraftChange,
  cancel,
  stepPhotos,
  confirmRemoveStep,
  readOnlyFields,
  sectionNotes = {},
  canMove,
  subRecipeVariant,
  lineHint,
  stepHint,
  fieldNotes = {},
  validate,
  unchecked = false,
  initialErrors,
  takenNames,
  aliasSuggestions,
}: RecipeFormProps) {
  const [draft, setDraft] = useState(initial);
  const [errors, setErrors] = useState<FieldErrors>(() => initialErrors ?? {});
  const [saving, setSaving] = useState(false);
  // An element to focus after the next render: a moved item's button, or 'first-error'.
  const focusTarget = useRef<string | null>(null);
  const formRef = useRef<HTMLFormElement>(null);
  const initialJson = useMemo(() => JSON.stringify(initial), [initial]);
  const dirty = JSON.stringify(draft) !== initialJson;

  useEffect(() => onDirtyChange?.(dirty), [dirty, onDirtyChange]);
  useEffect(() => onDraftChange?.(draft), [draft, onDraftChange]);

  // An error about a noted input goes with its note: a page's check ("not read: fill it in, or
  // mark it checked") is answered once the note is gone, so it no longer stands until the next save.
  const noteKeys = Object.keys(fieldNotes).join('\n');
  const shownNotes = useRef(noteKeys);
  useEffect(() => {
    const now = new Set(noteKeys.split('\n'));
    const gone = shownNotes.current.split('\n').filter((path) => path !== '' && !now.has(path));
    shownNotes.current = noteKeys;
    if (gone.length === 0) return;
    setErrors((current) =>
      gone.some((path) => path in current)
        ? Object.fromEntries(Object.entries(current).filter(([path]) => !gone.includes(path)))
        : current,
    );
  }, [noteKeys]);

  // After a move the moved item's button keeps focus; after a failed save the first error gets it.
  useEffect(() => {
    if (focusTarget.current === null) return;
    const target =
      focusTarget.current === 'first-error'
        ? formRef.current?.querySelector<HTMLElement>(
            ':is(input, select, textarea)[aria-invalid="true"], fieldset[aria-invalid="true"] input, .item-error, .form-errors',
          )
        : document.getElementById(focusTarget.current);
    target?.focus();
    focusTarget.current = null;
  });

  /**
   * Change the draft and clear the errors of the paths it touches: a path clears its own error and
   * those below it by whole segments ("lines.k" clears "lines.k.unit", never "lines.k2").
   */
  const update = (next: RecipeDraft, ...paths: string[]) => {
    setDraft(next);
    const touched = (key: string) => paths.some((p) => key === p || key.startsWith(`${p}.`));
    if (Object.keys(errors).some(touched)) {
      setErrors((current) =>
        Object.fromEntries(Object.entries(current).filter(([key]) => !touched(key))),
      );
    }
  };

  /** Remove an item and send focus to the next one, else the previous one, else the Add button. */
  const removeItem = (section: 'lines' | 'steps' | 'tags', index: number, next: RecipeDraft) => {
    const items: { key: string }[] = draft[section];
    const key = items[index]?.key ?? '';
    update(next, `${section}.${key}`);
    // Step-input errors may be about the removed line or step ("uses a later step", a server's
    // "no line at index 2"); its references are gone from the draft, so those errors go too.
    const stale =
      section === 'lines' ? '.input_lines' : section === 'steps' ? '.input_steps' : null;
    if (stale !== null) {
      setErrors((current) =>
        Object.fromEntries(
          Object.entries(current).filter(
            ([path]) => !(path.startsWith('steps.') && path.endsWith(stale)),
          ),
        ),
      );
    }
    const neighbour = items[index + 1] ?? items[index - 1];
    focusTarget.current =
      neighbour === undefined
        ? `add-${section}`
        : inputId(`${section}.${neighbour.key}.${FIRST_FIELD[section]}`);
  };

  /** The ids that describe an input: its error, then its note. */
  const describedBy = (path: string) =>
    [
      path in errors && `${inputId(path)}-error`,
      path in fieldNotes && `${inputId(fieldNotes[path]?.shownWith ?? path)}-note`,
    ]
      .filter(Boolean)
      .join(' ') || undefined;
  const field = (path: string) => ({
    id: inputId(path),
    ...(readOnlyFields?.has(path) && { readOnly: true }),
    'aria-invalid': path in errors || undefined,
    'aria-describedby': describedBy(path),
  });
  const noteFor = (path: string) => {
    const note = fieldNotes[path];
    return note === undefined || note.shownWith !== undefined ? null : (
      <div className="review-note">
        <span id={`${inputId(path)}-note`}>{note.text}</span>
        {note.action}
      </div>
    );
  };
  /** Under an input: its error, then its note. */
  const errorFor = (path: string) => (
    <>
      {errors[path] && (
        <span id={`${inputId(path)}-error`} className="field-error">
          {errors[path]}
        </span>
      )}
      {noteFor(path)}
    </>
  );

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
  const updateExtraYield = (key: string, patch: Partial<ExtraYieldDraft>, field: string) =>
    update(
      {
        ...draft,
        extraYields: draft.extraYields?.map((extra) =>
          extra.key === key ? { ...extra, ...patch } : extra,
        ),
      },
      `extra_yields.${key}.${field}`,
    );
  const updateTag = (key: string, patch: Partial<TagDraft>) =>
    update(
      { ...draft, tags: draft.tags.map((tag) => (tag.key === key ? { ...tag, ...patch } : tag)) },
      `tags.${key}`,
    );

  /** Pick what a line uses, from its picker or from the page (`lineHint`). */
  const chooseItem = (line: LineDraft, item: LineItem) =>
    updateLine(
      line.key,
      {
        item: pickedItem(line.item, item),
        itemSize: item.kind === 'ingredient' ? line.itemSize : null,
        // A known quantity was read for the other kind of line (a sub-recipe line refuses ranges),
        // so the server reads the text afresh.
        known: item.kind === line.item?.kind ? line.known : undefined,
        // "× the recipe" means nothing for an ingredient. A recipe picked with no unit keeps none:
        // the server stores a bare number as a multiple, and refuses text naming a unit ("400 g")
        // rather than guess, which a "×" set here would hide.
        unit:
          item.kind === 'ingredient' && line.unit !== null && isMultiple(line.unit)
            ? null
            : line.unit,
      },
      'item',
      'item_size',
      'unit',
      'quantity_text', // a range may be fine on an ingredient line, not on a recipe one
    );

  /** Drop every step's "Uses" errors: they name steps by number, which a move or insert shifts. */
  const clearStepInputErrors = () =>
    setErrors((current) =>
      Object.fromEntries(
        Object.entries(current).filter(([path]) => !path.endsWith('.input_steps')),
      ),
    );

  const move = (section: 'lines' | 'steps', index: number, delta: number, key: string) => {
    const items = draft[section] as { key: string }[];
    // Errors follow their item by key; only "uses a later step", which a move may fix, is cleared.
    setDraft({ ...draft, [section]: moveItem(items, index, delta) });
    if (section === 'steps') clearStepInputErrors();
    // Stay on the same button unless it is now disabled at the end of the list.
    const atEnd = index + delta === 0 || index + delta === items.length - 1;
    const direction = delta < 0 ? 'up' : 'down';
    const other = delta < 0 ? 'down' : 'up';
    focusTarget.current = `${inputId(`${section}.${key}`)}-${atEnd ? other : direction}`;
  };

  /** Insert an empty step at `index` (the step count adds it last) and focus its text. */
  const insertStepAt = (index: number) => {
    const next = insertStep(draft, index);
    setDraft(next);
    clearStepInputErrors();
    focusTarget.current = inputId(`steps.${next.steps[index]!.key}.text`);
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    // The form's own message wins on an input both check.
    const found = unchecked ? {} : { ...validate?.(draft), ...validateDraft(draft, takenNames) };
    setErrors(found);
    if (Object.keys(found).length > 0) {
      focusTarget.current = 'first-error';
      return;
    }
    const submitted = draft;
    setSaving(true);
    try {
      await onSubmit(toRequest(submitted), submitted);
    } catch (error) {
      setErrors(saveErrors(error, submitted));
      focusTarget.current = 'first-error';
    } finally {
      setSaving(false);
    }
  };

  /** How the amount note names a line's unit: its label ("cup (US)"), a multiple, or as typed. */
  const amountUnitLabel = (unit: string | null) =>
    unit === null || !unit.trim()
      ? null
      : isMultiple(unit)
        ? '× the recipe'
        : (findUnit(units, unit)?.label ?? unit.trim());

  const lineLabel = (line: LineDraft, index: number) => {
    const amount = line.quantityText.trim();
    const known = line.unit === null ? null : findUnit(units, line.unit);
    const name = line.item?.name ?? '';
    // The unit is left out when the typed text already names it ("1 1/2 cups") or the item's name
    // does ("2-3" egg of Egg), so labels read "2-3 Egg", not "2-3 egg Egg".
    const named = (word: string) =>
      new RegExp(`(^|\\P{L})${escape(word)}(\\P{L}|$)`, 'iu').test(name);
    const unit =
      line.unit === null || /\p{L}/u.test(amount) || isMultiple(line.unit)
        ? null
        : known !== null && [known.name, ...known.aliases].some(named)
          ? null
          : (known?.label ?? line.unit);
    const multiple = line.unit !== null && isMultiple(line.unit) && amount ? '×' : null;
    const words = [amount, multiple, unit, name].filter(Boolean);
    return words.length > 0 ? words.join(' ') : `Line ${index + 1}`;
  };

  /** The "how much" field beside an input the step uses; blank is the whole. */
  const portionField = (step: StepDraft, inputKey: string, name: string) => {
    const path = `steps.${step.key}.portion.${inputKey}`;
    return (
      <span className="portion">
        <input
          type="text"
          {...field(path)}
          aria-label={`How much of ${name}`}
          placeholder="how much?"
          value={step.portions[inputKey] ?? ''}
          onChange={(event) =>
            updateStep(
              step.key,
              { portions: { ...step.portions, [inputKey]: event.target.value } },
              `portion.${inputKey}`,
            )
          }
        />
        {errorFor(path)}
      </span>
    );
  };
  const weighNudge = wantsMeasuredWeight(draft, units);

  const unplaced = Object.entries(errors).filter(([path]) => {
    if (TOP_FIELDS.has(path)) return false;
    const [section, key] = path.split('.');
    if (section === 'extra_yields') return !draft.extraYields?.some((extra) => extra.key === key);
    if (section === 'aliases') return !draft.aliases?.some((alias) => alias.key === key);
    const items =
      section === 'lines' || section === 'steps' || section === 'tags' ? draft[section] : null;
    return !items?.some((item) => item.key === key);
  });
  /** An item's errors that have no input of their own: on the item itself, or on a field not shown. */
  const itemErrors = (section: ItemSection, key: string) => {
    const path = `${section}.${key}`;
    const messages = Object.entries(errors)
      .filter(
        ([p]) =>
          p === path ||
          (p.startsWith(`${path}.`) && !shownField(section, p.slice(path.length + 1))),
      )
      .map(([, message]) => message);
    return messages.length > 0 ? (
      <span id={`${inputId(path)}-item-error`} className="field-error item-error" tabIndex={-1}>
        {messages.join(' ')}
      </span>
    ) : null;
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
        {sectionNotes.details}
        {text('title', 'title', 'Title', { required: true, className: 'title-input' })}
        {draft.aliases !== undefined && !readOnlyFields?.has('aliases') && (
          <AliasField
            aliases={draft.aliases}
            title={draft.title}
            taken={takenNames}
            errors={errors}
            suggestions={aliasSuggestions}
            onAdd={(name) =>
              update({ ...draft, aliases: [...(draft.aliases ?? []), emptyAlias(name)] }, 'aliases')
            }
            onRemove={(key) => {
              update(
                { ...draft, aliases: (draft.aliases ?? []).filter((alias) => alias.key !== key) },
                `aliases.${key}`,
                'aliases',
              );
              focusTarget.current = 'f-aliases-new';
            }}
          />
        )}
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
        {draft.extraYields !== undefined && (
          <ExtraYieldRows
            extraYields={draft.extraYields}
            readOnly={readOnlyFields?.has('extra_yields') ?? false}
            field={field}
            errorFor={errorFor}
            itemErrors={(key) => itemErrors('extra_yields', key)}
            onChange={updateExtraYield}
            onAdd={() =>
              update({ ...draft, extraYields: [...(draft.extraYields ?? []), emptyExtraYield()] })
            }
            onRemove={(key) => {
              const extras = draft.extraYields ?? [];
              const index = extras.findIndex((extra) => extra.key === key);
              const neighbour = extras[index + 1] ?? extras[index - 1];
              update(
                { ...draft, extraYields: extras.filter((extra) => extra.key !== key) },
                `extra_yields.${key}`,
              );
              focusTarget.current =
                neighbour === undefined
                  ? 'add-extra-yield'
                  : inputId(`extra_yields.${neighbour.key}.quantity`);
            }}
          />
        )}
        {'extra_yields' in errors && (
          // On the whole list ("at most 5", "needs a main yield"): focused after a failed save, as an item's.
          <span
            id={`${inputId('extra_yields')}-error`}
            className="field-error item-error"
            tabIndex={-1}
          >
            {errors.extra_yields}
          </span>
        )}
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
        <div className="field-row">
          {text('servings_low', 'servingsLow', 'Serves', {
            inputMode: 'numeric',
            className: 'narrow',
          })}
          {text('servings_high', 'servingsHigh', 'to (optional)', {
            // Read alone (a screen reader jumping to it), "to" needs what it belongs to; the visible text stays in it.
            'aria-label': 'Serves up to (optional)',
            inputMode: 'numeric',
            className: 'narrow',
          })}
          <div className="field">
            <label htmlFor={inputId('measured_weight_g')}>Weighs (g)</label>
            <input
              type="text"
              {...field('measured_weight_g')}
              aria-describedby={
                [describedBy('measured_weight_g'), weighNudge && 'weigh-nudge']
                  .filter(Boolean)
                  .join(' ') || undefined
              }
              inputMode="decimal"
              className="narrow"
              value={draft.measuredWeight}
              onChange={(event) =>
                update({ ...draft, measuredWeight: event.target.value }, 'measured_weight_g')
              }
            />
            {errorFor('measured_weight_g')}
          </div>
        </div>
        <RegionPicker
          draft={draft}
          disabled={readOnlyFields?.has('region') ?? false}
          onChange={(choice) => update(chooseRegion(draft, initial, choice), 'region')}
          note={noteFor('region')}
          describedBy={describedBy('region')}
        />
        {weighNudge && (
          // A weight lets other recipes take this one by amount ("400 g"), which a counted yield cannot give.
          <p id="weigh-nudge" className="field-hint">
            Weigh what it makes, so it can be used by amount in other recipes.
          </p>
        )}
      </section>

      <section className="form-section" aria-labelledby="ingredients-heading">
        <h2 id="ingredients-heading">Ingredients</h2>
        {sectionNotes.lines}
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
                        updateLine(line.key, { quantityText: event.target.value }, 'quantity_text')
                      }
                    />
                  </div>
                  <div className="field unit">
                    <label htmlFor={inputId(`${path}.unit`)}>Unit</label>
                    <UnitPicker
                      id={inputId(`${path}.unit`)}
                      lineLabel={label}
                      units={units}
                      value={line.unit}
                      allowMultiple={line.item?.kind === 'recipe'}
                      invalid={`${path}.unit` in errors}
                      describedBy={describedBy(`${path}.unit`)}
                      onChange={(unit) => updateLine(line.key, { unit }, 'unit')}
                    />
                  </div>
                  <div className="field item">
                    <span className="field-label" id={`${inputId(`${path}.item`)}-label`}>
                      Ingredient
                    </span>
                    <IngredientPicker
                      id={inputId(`${path}.item`)}
                      labelledBy={`${inputId(`${path}.item`)}-label`}
                      lineLabel={label}
                      value={line.item}
                      catalogue={catalogue}
                      invalid={`${path}.item` in errors}
                      describedBy={describedBy(`${path}.item`)}
                      onChange={(item) => chooseItem(line, item)}
                    />
                  </div>
                </div>
                {errorFor(`${path}.quantity_text`)}
                {readQuantity && (
                  <AmountNote
                    // The amount's own error says it already; the note keeps only its unit fix.
                    quiet={`${path}.quantity_text` in errors}
                    text={line.quantityText}
                    subRecipe={line.item?.kind === 'recipe'}
                    unit={line.unit}
                    labelFor={amountUnitLabel}
                    known={textUnchanged(line) ? line.known?.quantity : undefined}
                    readQuantity={readQuantity}
                    chooseUnit={(unit) => updateLine(line.key, { unit }, 'unit', 'quantity_text')}
                  />
                )}
                {errorFor(`${path}.unit`)}
                {errorFor(`${path}.item`)}
                {line.item?.kind === 'recipe' && (
                  <p className="field-hint">
                    How much: a number alone, or with “× the recipe”, makes it that many times (2,
                    ½); a unit takes an amount of what it makes (400 g). Leave the amount empty for
                    “as needed”.
                  </p>
                )}
                {line.item?.kind === 'recipe' &&
                  subRecipeVariant?.(line, label, (variantId) => {
                    const { variantId: _dropped, ...item } = line.item as LineItem;
                    updateLine(
                      line.key,
                      { item: variantId === undefined ? item : { ...item, variantId } },
                      'item',
                    );
                  })}
                {lineHint?.(line, (item) => chooseItem(line, item))}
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
                  movable={canMove?.('lines', line.key) ?? true}
                  onMove={(delta) => move('lines', index, delta, line.key)}
                  onRemove={() => removeItem('lines', index, removeLine(draft, line.key))}
                />
              </li>
            );
          })}
        </ol>
        <button
          type="button"
          id="add-lines"
          className="add"
          onClick={() => update({ ...draft, lines: [...draft.lines, emptyLine()] })}
        >
          Add ingredient
        </button>
      </section>

      <section className="form-section" aria-labelledby="method-heading">
        <h2 id="method-heading">Method</h2>
        {sectionNotes.steps}
        {draft.steps.length === 0 && <p className="muted">No steps yet.</p>}
        <ol className="edit-list step-list">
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
                {/* Sits in the gap above the step; first in the item, so it is tabbed to first. */}
                <button
                  type="button"
                  className="insert-step"
                  aria-label={`Insert step before step ${index + 1}`}
                  onClick={() => insertStepAt(index)}
                >
                  <span aria-hidden="true">+</span> Insert step
                </button>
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
                  <StepInputs
                    count={step.inputLineKeys.length + step.inputStepKeys.length}
                    hasError={Object.keys(errors).some(
                      (p) =>
                        p === `${path}.input_lines` ||
                        p === `${path}.input_steps` ||
                        p.startsWith(`${path}.portion.`),
                    )}
                  >
                    <fieldset
                      id={inputId(`${path}.input_lines`)}
                      aria-invalid={`${path}.input_lines` in errors || undefined}
                      aria-describedby={describedBy(`${path}.input_lines`)}
                    >
                      <legend className="sr-only">Ingredients {label} uses</legend>
                      {draft.lines.map((line, lineIndex) => {
                        const used = step.inputLineKeys.includes(line.key);
                        const name = lineLabel(line, lineIndex);
                        return (
                          <div key={line.key} className="input-choice">
                            <label className="check">
                              <input
                                type="checkbox"
                                checked={used}
                                onChange={(event) =>
                                  updateStep(
                                    step.key,
                                    {
                                      inputLineKeys: event.target.checked
                                        ? [...step.inputLineKeys, line.key]
                                        : step.inputLineKeys.filter((k) => k !== line.key),
                                    },
                                    'input_lines',
                                    `portion.${line.key}`,
                                  )
                                }
                              />
                              {name}
                            </label>
                            {used && portionField(step, line.key, name)}
                          </div>
                        );
                      })}
                    </fieldset>
                    {errorFor(`${path}.input_lines`)}
                    {stepChoices.length > 0 && (
                      <fieldset
                        id={inputId(`${path}.input_steps`)}
                        aria-invalid={`${path}.input_steps` in errors || undefined}
                        aria-describedby={describedBy(`${path}.input_steps`)}
                      >
                        <legend className="sr-only">Earlier steps {label} uses</legend>
                        {stepChoices.map((choice) => {
                          const number = draft.steps.indexOf(choice) + 1;
                          const used = step.inputStepKeys.includes(choice.key);
                          return (
                            <div key={choice.key} className="input-choice">
                              <label className="check">
                                <input
                                  type="checkbox"
                                  checked={used}
                                  onChange={(event) =>
                                    updateStep(
                                      step.key,
                                      {
                                        inputStepKeys: event.target.checked
                                          ? [...step.inputStepKeys, choice.key]
                                          : step.inputStepKeys.filter((k) => k !== choice.key),
                                      },
                                      'input_steps',
                                      `portion.${choice.key}`,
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
                              {used && portionField(step, choice.key, `step ${number}`)}
                            </div>
                          );
                        })}
                      </fieldset>
                    )}
                    {errorFor(`${path}.input_steps`)}
                  </StepInputs>
                )}
                {stepHint?.(step, index + 1, {
                  change: (patch) => updateStep(step.key, patch, 'input_lines', 'input_steps'),
                  lineLabel: (lineKey) => {
                    const lineIndex = draft.lines.findIndex((l) => l.key === lineKey);
                    const line = draft.lines[lineIndex];
                    return line === undefined ? '' : lineLabel(line, lineIndex);
                  },
                })}
                {stepPhotos?.(step, index + 1)}
                {itemErrors('steps', step.key)}
                <ItemActions
                  idBase={inputId(path)}
                  label={label}
                  index={index}
                  count={draft.steps.length}
                  movable={canMove?.('steps', step.key) ?? true}
                  onMove={(delta) => move('steps', index, delta, step.key)}
                  onRemove={() => {
                    if (confirmRemoveStep?.(step, index + 1) === false) return;
                    removeItem('steps', index, removeStep(draft, step.key));
                  }}
                />
              </li>
            );
          })}
        </ol>
        <button
          type="button"
          id="add-steps"
          className="add"
          onClick={() => insertStepAt(draft.steps.length)}
        >
          Add step
        </button>
      </section>

      <section className="form-section" aria-labelledby="tags-heading">
        <h2 id="tags-heading">Tags</h2>
        {sectionNotes.tags}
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
                      removeItem('tags', index, {
                        ...draft,
                        tags: draft.tags.filter((t) => t.key !== tag.key),
                      })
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
          id="add-tags"
          className="add"
          onClick={() => update({ ...draft, tags: [...draft.tags, emptyTag()] })}
        >
          Add tag
        </button>
      </section>

      <section className="form-section" aria-labelledby="source-heading">
        <h2 id="source-heading">Source and notes</h2>
        {sectionNotes.source}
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

/**
 * Where the recipe comes from, which says what its egg sizes weigh. Left unknown, saving infers it
 * from the recipe (the server does); an inferred region is kept as it is, and says so.
 */
function RegionPicker({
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

/**
 * A step's "Uses" disclosure. It opens on its own when the step uses something or has an error, and
 * otherwise stays as the user left it: unticking the last item does not snap it shut.
 */
function StepInputs({
  count,
  hasError,
  children,
}: {
  count: number;
  hasError: boolean;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(count > 0);
  return (
    <details
      className="step-inputs"
      open={open || hasError}
      onToggle={(event) => setOpen(event.currentTarget.open)}
    >
      <summary>
        Uses
        {count > 0 && ` (${count})`}
      </summary>
      {children}
    </details>
  );
}

function ItemActions({
  idBase,
  label,
  index,
  count,
  movable,
  onMove,
  onRemove,
}: {
  idBase: string;
  label: string;
  index: number;
  count: number;
  movable: boolean;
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
        disabled={!movable || index === 0}
        onClick={() => onMove(-1)}
      >
        ↑
      </button>
      <button
        type="button"
        id={`${idBase}-down`}
        className="icon-button"
        aria-label={`Move ${label} down`}
        disabled={!movable || index === count - 1}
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

/**
 * The recipe's extra yields (#257), each a row under the main yield: the same batch in other terms
 * ("18 cupcakes", in a muffin tin). Read-only on a variant, which has its base's.
 */
function ExtraYieldRows({
  extraYields,
  readOnly,
  field,
  errorFor,
  itemErrors,
  onChange,
  onAdd,
  onRemove,
}: {
  extraYields: ExtraYieldDraft[];
  readOnly: boolean;
  field: (path: string) => object;
  errorFor: (path: string) => ReactNode;
  itemErrors: (key: string) => ReactNode;
  onChange: (key: string, patch: Partial<ExtraYieldDraft>, field: string) => void;
  onAdd: () => void;
  onRemove: (key: string) => void;
}) {
  if (readOnly && extraYields.length === 0) return null;
  return (
    <div className="extra-yields">
      {extraYields.length > 0 && (
        <ol className="edit-list" aria-label="Other yields">
          {extraYields.map((extra, index) => {
            const path = `extra_yields.${extra.key}`;
            const input = (
              name: 'quantity' | 'unit' | 'note' | 'tin',
              label: string,
              props = {},
            ) => (
              <div className="field">
                <label htmlFor={inputId(`${path}.${name}`)}>{label}</label>
                <input
                  type="text"
                  {...field(`${path}.${name}`)}
                  {...props}
                  readOnly={readOnly || undefined}
                  value={extra[name]}
                  onChange={(event) => onChange(extra.key, { [name]: event.target.value }, name)}
                />
                {errorFor(`${path}.${name}`)}
              </div>
            );
            return (
              <li key={extra.key} className="edit-item">
                <div className="field-row" role="group" aria-label={`Other yield ${index + 1}`}>
                  {input('quantity', 'Or makes', { inputMode: 'decimal', className: 'narrow' })}
                  {input('unit', 'Unit', { placeholder: 'cups, cupcakes' })}
                  {input('note', 'Note (optional)', { placeholder: 'to frost' })}
                  {input('tin', 'Tin (optional)', { placeholder: 'muffin tin' })}
                  {!readOnly && (
                    <button
                      type="button"
                      className="icon-button"
                      aria-label={`Remove other yield ${index + 1}`}
                      onClick={() => onRemove(extra.key)}
                    >
                      ✕
                    </button>
                  )}
                </div>
                {itemErrors(extra.key)}
              </li>
            );
          })}
        </ol>
      )}
      {!readOnly && extraYields.length < MAX_EXTRA_YIELDS && (
        <button type="button" id="add-extra-yield" className="add" onClick={onAdd}>
          + another yield
        </button>
      )}
    </div>
  );
}
