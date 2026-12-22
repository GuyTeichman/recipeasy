import { type FormEvent, type ReactNode, useEffect, useMemo, useRef, useState } from 'react';
import type { RecipeReplace, UnitOut, ValidationError } from '../api/generated/recipeasy.schemas';
import { DetailsSection } from './DetailsSection';
import {
  type FieldErrors,
  FORM_ERROR,
  insertStep,
  type LineDraft,
  type LineItem,
  mapServerErrors,
  moveItem,
  type RecipeDraft,
  type StepDraft,
  toRequest,
  validateDraft,
} from './draft';
import { RECIPE_PATHS } from './fields';
import { type FieldNote, fieldTools, type FormTools, inputId } from './formTools';
import type { Catalogue } from './IngredientPicker';
import { LinesSection } from './LinesSection';
import type { ReadQuantity } from './AmountNote';
import type { TakenNames } from './names';
import { StepsSection } from './StepsSection';
import { withTagKinds } from './tagChoices';
import { TagsSection } from './TagsSection';
import { TextField } from './TextField';
import type { KnownTags } from './useKnownTags';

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
  /** The page's main action is another button (an import saved with its variations): style this as lesser. */
  submitSecondary?: boolean;
  /** Shown above the buttons, at the end of the form. */
  beforeActions?: ReactNode;
  /** Shown with the buttons, which stay in view as the form scrolls: one line. */
  actionsNote?: ReactNode;
  /** Told whenever the form starts or stops differing from `initial`. */
  onDirtyChange?: (dirty: boolean) => void;
  /** Told the draft after every change, for a page that shows something derived from it. */
  onDraftChange?: (draft: RecipeDraft) => void;
  /** Where "Cancel" goes; omitted, there is no Cancel. */
  cancel?: ReactNode;
  /**
   * What to show under each step for its photos, which are kept apart from the form's draft: a stored
   * recipe's own, or those an import suggests; omitted, nothing.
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
  /** The stored tags, suggested as one is typed (#316); omitted, tags are plainly typed. */
  knownTags?: KnownTags;
}

/** Each item's first control, which takes focus when the item before it is removed. */
const FIRST_FIELD: Record<'lines' | 'steps' | 'tags', string> = {
  lines: 'quantity_text',
  steps: 'text',
  tags: 'name',
};

/** Recipe fields that have an input of their own; an error on any other top-level path is shown above the form. */
const TOP_FIELDS = new Set<string>([...RECIPE_PATHS, 'extra_yields', 'aliases', 'step_photos']);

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
  submitSecondary = false,
  beforeActions,
  actionsNote,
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
  knownTags,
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

  const update: FormTools['update'] = (next, ...paths) => {
    setDraft(next);
    const touched = (key: string) => paths.some((p) => key === p || key.startsWith(`${p}.`));
    if (Object.keys(errors).some(touched)) {
      setErrors((current) =>
        Object.fromEntries(Object.entries(current).filter(([key]) => !touched(key))),
      );
    }
  };

  const removeItem: FormTools['removeItem'] = (section, index, next) => {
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

  /** Drop every step's "Uses" errors: they name steps by number, which a move or insert shifts. */
  const clearStepInputErrors = () =>
    setErrors((current) =>
      Object.fromEntries(
        Object.entries(current).filter(([path]) => !path.endsWith('.input_steps')),
      ),
    );

  const move: FormTools['move'] = (section, index, delta, key) => {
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
    const submitted = withTagKinds(draft, knownTags?.tags ?? []);
    setDraft(submitted); // so what the page is told of the draft is what is saved
    setSaving(true);
    try {
      await onSubmit(toRequest(submitted), submitted);
    } catch (error) {
      setErrors(saveErrors(error, submitted));
      // A tag's kind may have changed elsewhere, or a variant's new tag been stored before the refusal.
      knownTags?.refresh();
      focusTarget.current = 'first-error';
    } finally {
      setSaving(false);
    }
  };

  const unplaced = Object.entries(errors).filter(([path]) => {
    if (TOP_FIELDS.has(path)) return false;
    const [section, key] = path.split('.');
    if (section === 'extra_yields') return !draft.extraYields?.some((extra) => extra.key === key);
    if (section === 'aliases') return !draft.aliases?.some((alias) => alias.key === key);
    const items =
      section === 'lines' || section === 'steps' || section === 'tags' ? draft[section] : null;
    return !items?.some((item) => item.key === key);
  });

  const fields = fieldTools(errors, fieldNotes, readOnlyFields);
  const form: FormTools = {
    ...fields,
    draft,
    update,
    focusNext: (id) => {
      focusTarget.current = id;
    },
    removeItem,
    move,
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

      <DetailsSection
        form={form}
        initial={initial}
        units={units}
        note={sectionNotes.details}
        readOnlyFields={readOnlyFields}
        takenNames={takenNames}
        aliasSuggestions={aliasSuggestions}
      />
      <LinesSection
        form={form}
        note={sectionNotes.lines}
        canMove={canMove}
        units={units}
        catalogue={catalogue}
        readQuantity={readQuantity}
        subRecipeVariant={subRecipeVariant}
        lineHint={lineHint}
      />
      <StepsSection
        form={form}
        note={sectionNotes.steps}
        canMove={canMove}
        units={units}
        stepPhotos={stepPhotos}
        confirmRemoveStep={confirmRemoveStep}
        stepHint={stepHint}
        onInsert={insertStepAt}
      />
      <TagsSection form={form} note={sectionNotes.tags} knownTags={knownTags} />

      <section className="form-section" aria-labelledby="source-heading">
        <h2 id="source-heading">Source and notes</h2>
        {sectionNotes.source}
        <TextField
          form={form}
          path="source"
          label="Source"
          placeholder="A book, a person or a web address"
        />
        <div className="field">
          <label htmlFor={inputId('notes')}>Notes</label>
          <textarea
            {...fields.field('notes')}
            rows={4}
            value={draft.notes}
            onChange={(event) => update({ ...draft, notes: event.target.value }, 'notes')}
          />
          {fields.errorFor('notes')}
        </div>
      </section>

      {beforeActions && <div className="field-hint">{beforeActions}</div>}
      <div className="form-actions">
        {actionsNote && <div className="actions-note">{actionsNote}</div>}
        <button type="submit" className={submitSecondary ? undefined : 'primary'} disabled={saving}>
          {saving ? 'Saving…' : submitLabel}
        </button>
        {cancel}
      </div>
    </form>
  );
}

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
