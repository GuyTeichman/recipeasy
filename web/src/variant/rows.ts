/**
 * The variant editor's rows (#377): the base's lines and steps with the variant's changes marked in
 * place. What a row is (the base's, changed, left out, added) is read from the patch the edits make
 * (`diffToOperations`), so what is marked and counted is what is saved. Pure.
 */
import type { RecipeOut, UnitOut } from '../api/generated/recipeasy.schemas';
import type { LineDraft, RecipeDraft, StepDraft } from '../recipe-form/draft';
import type { RecipePath } from '../recipe-form/fields';
import { lineParts, SIZE_LABELS } from '../recipe-form/lineLabel';
import type { Diff, Operation } from './patch';

export type RowSection = 'lines' | 'steps';

/**
 * Every row's key, in the order shown: the draft's own, with each base item it leaves out where it
 * stood. `before` is the order shown when it was left out, so it does not jump over an added row.
 * Without one (left out by a stored patch) it goes below the rows added since the base item before it,
 * which is where the patch puts it once its removal is gone: an added row follows the item it names.
 */
export function rowOrder(
  draftKeys: readonly string[],
  baseIds: readonly string[],
  before: readonly string[] = [],
): string[] {
  const result = [...draftKeys];
  baseIds.forEach((id, baseIndex) => {
    if (result.includes(id)) return;
    const places = (ids: readonly string[]) =>
      ids.map((other) => result.indexOf(other)).filter((at) => at !== -1);
    // Never out of the base's order, whatever was moved since.
    const first = Math.max(-1, ...places(baseIds.slice(0, baseIndex))) + 1;
    const last = Math.min(result.length, ...places(baseIds.slice(baseIndex + 1)));
    const above = before.slice(0, Math.max(0, before.indexOf(id))).reverse();
    const stood = before.includes(id)
      ? result.indexOf(above.find((key) => result.includes(key)) ?? '') + 1
      : last;
    result.splice(Math.min(Math.max(first, stood), last), 0, id);
  });
  return result;
}

/** A base step with only the inputs, and their portions, that `draft` still has. */
function withInputsOf(step: StepDraft, draft: RecipeDraft): StepDraft {
  const has = new Set([...draft.lines, ...draft.steps].map((item) => item.key));
  return {
    ...step,
    inputLineKeys: step.inputLineKeys.filter((key) => has.has(key)),
    inputStepKeys: step.inputStepKeys.filter((key) => has.has(key)),
    portions: Object.fromEntries(Object.entries(step.portions).filter(([key]) => has.has(key))),
  };
}

/** `step` using again those of `keys` that `source` used, each with the portion it had there. */
export function takeBack(
  step: StepDraft,
  source: StepDraft | undefined,
  keys: ReadonlySet<string>,
): StepDraft {
  if (source === undefined) return step;
  const lines = source.inputLineKeys.filter((k) => keys.has(k) && !step.inputLineKeys.includes(k));
  const steps = source.inputStepKeys.filter((k) => keys.has(k) && !step.inputStepKeys.includes(k));
  if (lines.length + steps.length === 0) return step;
  const portions = [...lines, ...steps].flatMap((key) =>
    key in source.portions ? [[key, source.portions[key]!]] : [],
  );
  return {
    ...step,
    inputLineKeys: [...step.inputLineKeys, ...lines],
    inputStepKeys: [...step.inputStepKeys, ...steps],
    portions: { ...step.portions, ...Object.fromEntries(portions) },
  };
}

/** The draft with one of the base's lines or steps as the base has it: the variant changes it no more. */
export function followBase(
  draft: RecipeDraft,
  baseDraft: RecipeDraft,
  section: RowSection,
  key: string,
): RecipeDraft {
  return section === 'lines'
    ? {
        ...draft,
        lines: draft.lines.map(
          (line) => (line.key === key && baseDraft.lines.find((l) => l.key === key)) || line,
        ),
      }
    : {
        ...draft,
        steps: draft.steps.map((step) => {
          const found = step.key === key && baseDraft.steps.find((s) => s.key === key);
          return found ? withInputsOf(found, draft) : step;
        }),
      };
}

/**
 * The draft with a left-out line or step of the base back in its row, as the base has it. The steps
 * use it again: one that follows the base as the base's does, one the variant changes as it did when
 * the item was left out (`leftFrom`, the draft then). An item left out by the stored patch has no
 * such moment: a step edited since takes it back as the base's does, and one whose stored change was
 * not touched stays as stored.
 */
export function bringBack(
  section: RowSection,
  key: string,
  {
    draft,
    baseDraft,
    initial,
    order,
    changedSteps,
    hasStored,
    leftFrom,
  }: {
    draft: RecipeDraft;
    baseDraft: RecipeDraft;
    /** The draft the editor opened on. */
    initial: RecipeDraft;
    /** The rows of the section as shown (`rowOrder`). */
    order: readonly string[];
    /** The base's steps the variant changes now. */
    changedSteps: ReadonlySet<string>;
    /** Whether the stored patch has an operation for this step. */
    hasStored: (stepKey: string) => boolean;
    leftFrom?: RecipeDraft;
  },
): RecipeDraft {
  const items: { key: string }[] = draft[section];
  const above = order.slice(0, order.indexOf(key));
  const at = items.filter((item) => above.includes(item.key)).length;
  const insert = <T>(list: readonly T[], item: T | undefined) =>
    item === undefined ? [...list] : [...list.slice(0, at), item, ...list.slice(at)];
  const find = (from: RecipeDraft, stepKey: string) => from.steps.find((s) => s.key === stepKey);

  const back = new Set([key]);
  const steps = draft.steps.map((step) => {
    if (!changedSteps.has(step.key) && find(baseDraft, step.key)) {
      return takeBack(step, find(baseDraft, step.key), back);
    }
    if (leftFrom !== undefined) return takeBack(step, find(leftFrom, step.key), back);
    const untouched = JSON.stringify(step) === JSON.stringify(find(initial, step.key));
    return untouched && hasStored(step.key)
      ? step
      : takeBack(step, find(baseDraft, step.key), back);
  });
  if (section === 'lines') {
    const line = baseDraft.lines.find((l) => l.key === key);
    return { ...draft, lines: insert(draft.lines, line), steps };
  }
  const step = find(baseDraft, key);
  return { ...draft, steps: insert(steps, step && withInputsOf(step, draft)) };
}

/** The details the operations set; the servings, set as a pair, are one, by their low end. */
export function metaChanges(operations: readonly Operation[]): Set<RecipePath> {
  return new Set(
    operations
      .filter((op) => op.op === 'set_meta')
      .flatMap((op) => Object.keys(op).filter((field) => field !== 'op') as RecipePath[])
      .map((field) => (field === 'servings_high' ? 'servings_low' : field)),
  );
}

/** How many things the variant changes: rows changed, left out and added, and details. */
export function countChanges(
  { touched, operations }: Pick<Diff, 'touched' | 'operations'>,
  base: RecipeOut,
  draft: RecipeDraft,
): number {
  // Tags by form key: a new one has no stored id, so no operation, until the variant is saved.
  const had = new Set(base.tags.map((tag) => tag.id));
  const has = new Set(draft.tags.map((tag) => tag.key));
  const tags =
    [...had].filter((id) => !has.has(id)).length + [...has].filter((key) => !had.has(key)).length;
  return touched.size + tags + metaChanges(operations).size;
}

/** A line as a row says it: its amount, what it uses, and the rest (size, prep note, optional). */
export function lineWords(
  line: LineDraft,
  units: readonly UnitOut[],
  variantNames: ReadonlyMap<string, string>,
): { amount: string; name: string; note: string } {
  const { variantId } = line.item ?? {};
  return {
    ...lineParts(line, units),
    note: [
      variantId !== undefined && (variantNames.get(variantId) ?? 'one of its variants'),
      line.itemSize !== null && line.item?.kind !== 'recipe' && SIZE_LABELS[line.itemSize],
      line.prepNote.trim(),
      line.optional && 'optional',
    ]
      .filter(Boolean)
      .join(', '),
  };
}

/** A step as a row says it: its text, and its time and temperature. */
export function stepWords(step: StepDraft): { text: string; facts: string } {
  return {
    text: step.text.trim(),
    facts: [
      step.duration.trim() && `${step.duration.trim()} min`,
      step.temperature.trim() && `${step.temperature.trim()} °${step.temperatureUnit}`,
    ]
      .filter(Boolean)
      .join(' · '),
  };
}
