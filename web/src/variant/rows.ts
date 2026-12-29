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

/** A draft step's fields that the form edits, for "did the cook touch it?". */
export const stepState = (step: StepDraft) =>
  JSON.stringify([
    step.text,
    step.duration,
    step.temperature,
    step.temperatureUnit,
    [...step.inputLineKeys].sort(),
    [...step.inputStepKeys].sort(),
    Object.entries(usedPortions(step, (key) => key)).sort(),
  ]);

/**
 * The portions a step sends, by input id (`idOf` maps a form key to it): only of inputs it uses, typed
 * (trimmed, not blank). Text, not a reading: the server reads it against the line (domain/portions.py).
 */
export function usedPortions(step: StepDraft, idOf: (key: string) => string | undefined) {
  const used = new Set([...step.inputLineKeys, ...step.inputStepKeys]);
  return Object.fromEntries(
    Object.entries(step.portions).flatMap(([key, text]) => {
      const id = idOf(key);
      return used.has(key) && id !== undefined && text.trim() !== '' ? [[id, text.trim()]] : [];
    }),
  );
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

/** What decides how a base step reads while the variant does not change it (`followOf`, patch.ts). */
export interface Follow {
  base: RecipeOut;
  baseDraft: RecipeDraft;
  /** The draft the editor opened on. */
  initial: RecipeDraft;
  /** Whether the stored patch has an operation for this line or step. */
  hasStored: (id: string) => boolean;
  /** The factors the stored patch rescales a line by, in order. */
  rescales: ReadonlyMap<string, readonly number[]>;
  /** The same, of rescales under "Needs review" pointed at a line: applied, whatever is typed there. */
  pointed: ReadonlyMap<string, readonly number[]>;
  /** The lines and steps whose change was undone or that were restored: the base's again. */
  undone: ReadonlySet<string>;
}

/**
 * A base step as it reads in `draft` while it follows the base: the base's, using what is still there.
 * An amount it takes of a line the patch rescales reads as the server will resolve it ("50 g" of the
 * base's 100): the rescale moves it, not an edit. Undefined for a step that does not follow the base:
 * an added one, or one with a stored change of its own.
 */
export function followed(key: string, draft: RecipeDraft, follow: Follow): StepDraft | undefined {
  const { base, baseDraft, hasStored, undone } = follow;
  const index = baseDraft.steps.findIndex((step) => step.key === key);
  if (index === -1 || (hasStored(key) && !undone.has(key))) return undefined;
  const step = withInputsOf(baseDraft.steps[index]!, draft);
  const stored = base.steps[index]?.portions ?? {};
  return {
    ...step,
    portions: Object.fromEntries(
      Object.entries(step.portions).map(([input, text]) => [
        input,
        stored[input]?.kind === 'amount' ? amountTaken(key, input, draft, follow) : text,
      ]),
    ),
  };
}

/** The amount a base step takes of a line, as text, where the patch may rescale that line. */
function amountTaken(stepKey: string, lineKey: string, draft: RecipeDraft, follow: Follow): string {
  const { base, initial, hasStored, rescales, pointed, undone } = follow;
  const line = draft.lines.find((l) => l.key === lineKey);
  const openedLine = initial.lines.find((l) => l.key === lineKey);
  // A rescale goes once the line is undone or its amount retyped, as in the patch (diffToOperations).
  const asOpened = !undone.has(lineKey) && line?.quantityText === openedLine?.quantityText;
  const inForce = asOpened ? (rescales.get(lineKey) ?? []) : [];
  const added = pointed.get(lineKey) ?? [];
  // How the server wrote it, wherever it still holds: worked out here it could differ in its last digit.
  const opened = hasStored(stepKey)
    ? undefined
    : initial.steps.find((s) => s.key === stepKey)?.portions[lineKey];
  if (opened !== undefined && added.length === 0 && !undone.has(lineKey)) {
    if (asOpened || !rescales.has(lineKey)) return opened;
  }
  const { text, value } = base.steps.find((s) => s.id === stepKey)!.portions![lineKey]!;
  const factors = [...inForce, ...added];
  if (factors.length === 0) return text;
  const taken = factors.reduce((amount, factor) => amount * factor, value);
  // The unit is the base's word for it; a bare count's is written for its number.
  const bare = !base.lines.find((l) => l.id === lineKey)?.unit?.trim();
  const unit = bare ? (taken === 1 ? 'piece' : 'pieces') : text.slice(text.indexOf(' ') + 1);
  return `${amountText(taken)} ${unit}`;
}

const VULGAR: readonly [number, string][] = [
  [1 / 8, '⅛'],
  [1 / 4, '¼'],
  [1 / 3, '⅓'],
  [1 / 2, '½'],
  [2 / 3, '⅔'],
  [3 / 4, '¾'],
];

/**
 * An amount as the server writes one for an editor (`_exact_text`, domain/portions.py): a kitchen
 * fraction where it is exactly one, else every digit, never an exponent. Three decimals after a whole
 * number get a zero, as "1.125" would be read with a thousands separator.
 */
export function amountText(value: number): string {
  const whole = Math.floor(value);
  const fraction = VULGAR.find(([part]) => whole + part === value);
  if (fraction) return `${whole || ''}${fraction[1]}`;
  const digits = String(value);
  // Past these JavaScript writes an exponent; twenty decimals are more than any kitchen's.
  const number = !digits.includes('e')
    ? digits
    : value < 1
      ? value.toFixed(20).replace(/0+$/, '')
      : BigInt(value).toString();
  return whole !== 0 && /\.\d{3}$/.test(number) ? `${number}0` : number;
}

/** Whether a step of the draft follows the base: it reads as `followed` says, edited in nothing. */
export function follows(step: StepDraft, draft: RecipeDraft, follow: Follow): boolean {
  const base = followed(step.key, draft, follow);
  return base !== undefined && stepState(base) === stepState(step);
}

/**
 * The steps of the draft after a line changed (retyped, undone, restored, rescaled under "Needs
 * review"). A step that followed the base still does. One edited here has the amount it takes of that
 * line moved too, unless the cook typed it: an amount a rescale made comes and goes with the rescale.
 */
export function refollow(
  before: { draft: RecipeDraft; follow: Follow },
  after: { draft: RecipeDraft; follow: Follow },
): RecipeDraft {
  const steps = after.draft.steps.map((step) => {
    const was = before.draft.steps.find((s) => s.key === step.key);
    const now = followed(step.key, after.draft, after.follow);
    const read = followed(step.key, before.draft, before.follow);
    if (was === undefined || now === undefined || read === undefined) return step;
    return stepState(read) === stepState(was) ? now : moveAmounts(step, read, now);
  });
  return { ...after.draft, steps };
}

/** `step` with each portion that is as `read` has it as `now` has it instead. */
function moveAmounts(step: StepDraft, read: StepDraft, now: StepDraft): StepDraft {
  const portions = Object.entries(step.portions).map(([key, text]) => [
    key,
    text === read.portions[key] ? (now.portions[key] ?? text) : text,
  ]);
  return { ...step, portions: Object.fromEntries(portions) };
}

const alsoUndone = (follow: Follow, key: string): Follow => ({
  ...follow,
  undone: new Set(follow.undone).add(key),
});

/** The draft with the variant's change to one of the base's lines or steps undone: it follows the base. */
export function undoChange(
  section: RowSection,
  key: string,
  draft: RecipeDraft,
  follow: Follow,
): RecipeDraft {
  const after = alsoUndone(follow, key);
  if (section === 'steps') {
    const step = followed(key, draft, after);
    return { ...draft, steps: draft.steps.map((s) => (s.key === key && step ? step : s)) };
  }
  const line = follow.baseDraft.lines.find((l) => l.key === key);
  const next = { ...draft, lines: draft.lines.map((l) => (l.key === key && line ? line : l)) };
  return refollow({ draft, follow }, { draft: next, follow: after });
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
    follow,
    order,
    leftFrom,
  }: {
    draft: RecipeDraft;
    follow: Follow;
    /** The rows of the section as shown (`rowOrder`). */
    order: readonly string[];
    leftFrom?: RecipeDraft;
  },
): RecipeDraft {
  const { baseDraft, initial, hasStored, undone } = follow;
  const after = alsoUndone(follow, key);
  const items: { key: string }[] = draft[section];
  const above = order.slice(0, order.indexOf(key));
  const at = items.filter((item) => above.includes(item.key)).length;
  const insert = <T>(list: readonly T[], item: T | undefined) =>
    item === undefined ? [...list] : [...list.slice(0, at), item, ...list.slice(at)];
  const find = (from: RecipeDraft, stepKey: string) => from.steps.find((s) => s.key === stepKey);

  const back = new Set([key]);
  /** The step a restored item comes back into, as it used it; an amount a rescale made then is not kept. */
  const source = (stepKey: string) => {
    if (leftFrom === undefined) return find(baseDraft, stepKey);
    const left = find(leftFrom, stepKey);
    const read = followed(stepKey, leftFrom, follow);
    const base = find(baseDraft, stepKey);
    return left && read && base ? moveAmounts(left, read, base) : left;
  };
  const steps = draft.steps.map((step) => {
    const opened = find(initial, step.key);
    const asStored =
      leftFrom === undefined &&
      hasStored(step.key) &&
      !undone.has(step.key) &&
      opened !== undefined &&
      stepState(step) === stepState(opened);
    return asStored ? step : takeBack(step, source(step.key), back);
  });
  const next =
    section === 'lines'
      ? {
          ...draft,
          lines: insert(
            draft.lines,
            baseDraft.lines.find((l) => l.key === key),
          ),
          steps,
        }
      : { ...draft, steps: insert(steps, followed(key, draft, after)) };
  return refollow({ draft, follow }, { draft: next, follow: after });
}

/** The set_meta fields counted as part of another: the servings pair, and the main and extra yields (v2). */
const ONE_DETAIL: Readonly<Record<string, RecipePath>> = {
  servings_high: 'servings_low',
  yield_unit: 'yield_quantity',
  yield_label: 'yield_quantity',
  extra_yields: 'yield_quantity',
};

/**
 * The details the operations set; the servings, set as a pair, are one, by their low end, and the main and extra
 * yields one, by the yield's quantity (patch format v2, as the backend's `count_changes` counts them).
 */
export function metaChanges(operations: readonly Operation[]): Set<RecipePath> {
  return new Set(
    operations
      .filter((op) => op.op === 'set_meta')
      // base_was is what the base said when the variant set its own (#287), written by the server: no detail.
      .flatMap((op) => Object.keys(op).filter((field) => field !== 'op' && field !== 'base_was'))
      .map((field) => ONE_DETAIL[field] ?? (field as RecipePath)),
  );
}

/**
 * How many things the variant changes: rows changed, left out and added, and details. `tagIds` has the
 * stored id of each draft tag known to have one: a base tag taken off and typed again is no change.
 * The backend's `count_changes` counts a stored variant the same way, for its row on the recipe page:
 * a table of cases, `backend/tests/fixtures/variant/change-counts.json`, holds both to it.
 * `pointed` has the lines and steps a change under "Needs review" was pointed at.
 */
export function countChanges(
  { touched, operations }: Pick<Diff, 'touched' | 'operations'>,
  base: RecipeOut,
  draft: RecipeDraft,
  tagIds: ReadonlyMap<string, string>,
  pointed: Iterable<string> = [],
): number {
  // A new tag has no stored id, so no operation, until the variant is saved: it goes by its form key.
  const had = new Set(base.tags.map((tag) => tag.id));
  const has = new Set(draft.tags.map((tag) => tagIds.get(tag.key) ?? tag.key));
  const tags =
    [...had].filter((id) => !has.has(id)).length + [...has].filter((key) => !had.has(key)).length;
  return new Set([...touched, ...pointed]).size + tags + metaChanges(operations).size;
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
