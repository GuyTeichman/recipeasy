import { type FormEvent, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { apiError, describeError } from '../api/errors';
import {
  type FieldErrors,
  FORM_ERROR,
  insertStep,
  mapServerErrors,
  moveItem,
  type RecipeDraft,
  textLengthProblems,
  titleProblem,
  toRequest,
  validateDraft,
} from './draft';
import { RECIPE_PATHS } from './fields';
import { type FieldNote, fieldTools, type FormTools, inputId } from './formTools';
import type { RecipeFormProps } from './RecipeForm';
import { withTagKinds } from './tagChoices';

/** Each item's first control, which takes focus when the item before it is removed. */
const FIRST_FIELD: Record<'lines' | 'steps' | 'tags', string> = {
  lines: 'quantity_text',
  steps: 'text',
  tags: 'name',
};

/** Recipe fields that have an input of their own; an error on any other top-level path is shown above the form. */
const TOP_FIELDS = new Set<string>([...RECIPE_PATHS, 'extra_yields', 'aliases', 'step_photos']);

const NO_NOTES: Readonly<Record<string, FieldNote>> = {};

/**
 * What a form over a recipe's draft does, whatever it looks like (the recipe form, the variant
 * editor): the draft and its errors, the checks before saving, a refused save's errors on the inputs
 * they concern, and where focus goes after each change.
 */
export function useRecipeForm({
  initial,
  onSubmit,
  onDirtyChange,
  onDraftChange,
  fieldNotes = NO_NOTES,
  validate,
  unchecked = false,
  initialErrors,
  takenNames,
  knownTags,
  topFields,
}: Pick<
  RecipeFormProps,
  | 'initial'
  | 'onSubmit'
  | 'onDirtyChange'
  | 'onDraftChange'
  | 'fieldNotes'
  | 'validate'
  | 'unchecked'
  | 'initialErrors'
  | 'takenNames'
  | 'knownTags'
> & {
  /**
   * The recipe's own fields the form has inputs for, all by default. With fewer, the checks leave the
   * others alone (a variant is not held up by its base's title); a server's error on one shows above the form.
   */
  topFields?: ReadonlySet<string>;
}) {
  const [draft, storeDraft] = useState(initial);
  // Set with each change, not once it is rendered: focus moved by a change can itself bring one (an
  // amount tidied as it is left), before the change is through.
  const latest = useRef(initial);
  const setDraft = (next: RecipeDraft) => {
    latest.current = next;
    storeDraft(next);
  };
  const [errors, setErrors] = useState<FieldErrors>(() => initialErrors ?? {});
  const [saving, setSaving] = useState(false);
  // What to focus after the next render: ids, of which the first on the page is taken (a moved item's
  // button), or 'first-error'.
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

  // After a move the moved item's button keeps focus; after a failed save the first error gets it. A layout
  // effect, so it runs with the render that shows the target: a plain effect left over from the render before
  // could run after `focusNext` and clear it while the target is not there yet.
  useLayoutEffect(() => {
    if (focusTarget.current === null) return;
    const target =
      focusTarget.current === 'first-error'
        ? formRef.current?.querySelector<HTMLElement>(
            ':is(input, select, textarea)[aria-invalid="true"], fieldset[aria-invalid="true"] input, .item-error, .form-errors',
          )
        : (focusTarget.current
            .split(' ')
            .map((id) => document.getElementById(id))
            .find((element) => element !== null) ?? null);
    // A field in a closed fold ("More details", #388) cannot take focus: open the fold first.
    const fold = target?.closest('details');
    if (fold && !fold.open) fold.open = true;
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
        : // Or the item itself, where the page shows it without its inputs (`lineRow`).
          `${inputId(`${section}.${neighbour.key}.${FIRST_FIELD[section]}`)} ${inputId(`${section}.${neighbour.key}`)} add-${section}`;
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

  /** Insert an empty step at `index` (the step count adds it last) and focus its text; returns its key. */
  const insertStepAt = (index: number) => {
    const next = insertStep(draft, index);
    setDraft(next);
    clearStepInputErrors();
    const { key } = next.steps[index]!;
    focusTarget.current = inputId(`steps.${key}.text`);
    return key;
  };

  /** The checks' errors, but for those about a field this form has no input for. */
  const own = (found: FieldErrors): FieldErrors =>
    topFields === undefined
      ? found
      : Object.fromEntries(
          Object.entries(found).filter(
            ([path]) => topFields.has(path) || /^(lines|steps|tags)\./.test(path),
          ),
        );

  /** What the form always checks, even of a draft kept unfinished: text in a tag box is not in the draft (#383). */
  const tagErrors = (): FieldErrors =>
    Object.fromEntries(
      Object.entries(validateDraft(draft)).filter(([path]) => path.startsWith('tags.')),
    );

  /** Before leaving a form that is kept as it stands: whether a tag box holds no tag, now shown and focused. */
  const stopAtTags = (): boolean => {
    const found = tagErrors();
    if (Object.keys(found).length === 0) return false;
    setErrors((current) => ({ ...current, ...found }));
    focusTarget.current = inputId(Object.keys(found)[0]!);
    return true;
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const title = titleProblem(draft.title, initial.title);
    // The form's own message wins on an input both check.
    const found = unchecked
      ? tagErrors()
      : {
          ...validate?.(draft),
          ...own({
            ...(title !== null && { title }),
            ...textLengthProblems(draft, initial),
            ...validateDraft(draft, takenNames),
          }),
        };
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
    if ((topFields ?? TOP_FIELDS).has(path)) return false;
    const [section, key] = path.split('.');
    if (section === 'extra_yields') return !draft.extraYields?.some((extra) => extra.key === key);
    if (section === 'aliases') return !draft.aliases?.some((alias) => alias.key === key);
    const items =
      section === 'lines' || section === 'steps' || section === 'tags' ? draft[section] : null;
    return !items?.some((item) => item.key === key);
  });

  const fields = fieldTools(errors, fieldNotes);
  const form: FormTools = {
    ...fields,
    draft,
    update,
    latest: () => latest.current,
    focusNext: (id) => {
      focusTarget.current = id;
    },
    removeItem,
    move,
  };

  return { form, formRef, submit, saving, dirty, unplaced, insertStepAt, stopAtTags };
}

/** What a failed save means for the form: a 422 on its inputs, anything else at the top. */
function saveErrors(error: unknown, submitted: RecipeDraft): FieldErrors {
  const { status, problems } = apiError(error);
  if (status === 422 && problems !== null) return mapServerErrors(problems, submitted);
  return { [FORM_ERROR]: describeError(error, { action: 'save the recipe', refused: 'save' }) };
}
