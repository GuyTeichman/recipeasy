/**
 * A variant edited as a whole recipe, turned back into its patch (ADR-0003). The cook edits a copy
 * of the base (or of the variant resolved) in the variant editor; on save the draft is compared with the
 * base and each difference becomes an operation. Pure: no fetching, ids minted by the caller.
 *
 * What patch format v1 can express: replacing, adding and removing lines and steps, switching a
 * sub-recipe line's variant, adding and removing manual tags, and overriding the work time, total
 * time and complexity. Operations target ids, never positions, so an added line or step is placed
 * after the one before it, but the base's own lines and steps keep the base's order. Everything
 * else (title, description, yield, tin size, source, notes, the base's order) is reported as
 * inexpressible rather than dropped; the variant editor has no input for them.
 */
import type {
  LineReplace,
  RecipeOut,
  StepReplace,
  TagOut,
  ValidationError,
  VariantIn,
} from '../api/generated/recipeasy.schemas';
import {
  draftFromRecipe,
  type LineDraft,
  maybeTwoAmounts,
  portionedInputs,
  type RecipeDraft,
  type TagDraft,
  toRequest,
} from '../recipe-form/draft';
import { RECIPE_FIELDS, RECIPE_PATHS } from '../recipe-form/fields';
import { nameKey } from '../recipe-form/names';
import { type Follow, follows, stepState, usedPortions } from './rows';

/** One patch operation, as the variant API takes and returns it. */
export type Operation = NonNullable<VariantIn['operations']>[number];

/** A change the patch format cannot carry. */
export type Inexpressible =
  'title' | 'description' | 'yield' | 'tin_size' | 'source' | 'notes' | 'line_order' | 'step_order';

export interface DiffInput {
  /** The base recipe as stored. */
  base: RecipeOut;
  /** The draft the editor started from: the base's for a new variant, the variant resolved otherwise. */
  initial: RecipeDraft;
  /** The edited draft. */
  draft: RecipeDraft;
  /** The variant's stored operations; empty for a new one. */
  previous: readonly Operation[];
  /** The places in `previous` of its stale operations (target gone): never carried over. */
  stale: ReadonlySet<number>;
  /**
   * Stale operations the cook chose to keep (possibly retargeted), sent as they are: at the end (a
   * retargeted line operation before the step operations), but one kept unchanged goes back to its
   * stored place when the form is unedited.
   */
  keep: readonly Operation[];
  /** Each draft tag's stored id, by form key (see `tagsNeedingIds`). */
  tagIds: ReadonlyMap<string, string>;
  /** A new lowercase uuid, for each added line and step. */
  mintId: () => string;
  /**
   * Base lines and steps (by id) and details (by API name) whose stored change the cook undid, so it
   * is not sent again: the form alone may not say so, as when the base says the same by now or the
   * change only rescales a line (#377).
   */
  undone?: ReadonlySet<string>;
  /** The operations of `keep` pointed at another line or step: a rescale among them moves what steps take. */
  pointed?: readonly Operation[];
}

export interface Diff {
  operations: Operation[];
  /**
   * Where each operation came from, to put a server error back on the form: "lines.<key>",
   * "steps.<key>", "tags", "meta", or "kept.<i>" for the i-th kept operation.
   */
  origins: string[];
  inexpressible: Inexpressible[];
  /** The ids of the lines and steps the edits change (target of an operation not kept from before review). */
  touched: Set<string>;
  /** Of the steps touched, those with no edit of their own: they used a line or step now left out. */
  dependents: Set<string>;
  /**
   * Places in `keep` of retargeted kept operations aimed at a line or step the edits change: saving
   * both would show the cook one value and store another, so the page refuses until one goes.
   */
  conflicts: number[];
  /** The form key of each line and step id the operations use (a new item's id is minted). */
  keys: Map<string, string>;
}

const LINE_OPS: ReadonlySet<string> = new Set([
  'replace_line',
  'add_line',
  'remove_line',
  'rescale_line',
  'switch_sub_variant',
]);
const STEP_OPS: ReadonlySet<string> = new Set(['replace_step', 'add_step', 'remove_step']);

type LineRequest = LineReplace;
type StepRequest = StepReplace;

/** The fields a line body carries, without nulls and false (defaults), but a null quantity kept. */
function lineBody(request: LineRequest): Record<string, unknown> {
  const body: Record<string, unknown> = {};
  const fields = [
    'group_label',
    'quantity_text',
    'quantity',
    'unit',
    'item_size',
    'ingredient_id',
    'sub_recipe_id',
    'optional',
    'prep_note',
  ] as const;
  for (const field of fields) {
    if (!(field in request)) continue;
    const value = request[field];
    // A null quantity means "none" (to taste); absent means "read it from the text".
    if (field === 'quantity' ? value === undefined : value === null || value === false) continue;
    body[field] = value;
  }
  return body;
}

/**
 * A line as `base` would read it: when its amount text is the base line's own, it means the base's
 * quantity, so typing the base's text back is no change (the form only knows quantities it loaded).
 * But for text that may hold two amounts, typed again: the base may hold only the first (`typedAmount`),
 * so it is no change only once the server's `reading` of it is the base's number.
 */
function againstBase(
  request: LineRequest,
  base: LineRequest,
  reading: LineDraft['reading'],
): LineRequest {
  const text = request.quantity_text;
  if (text === null || text !== base.quantity_text || !('quantity' in base)) return request;
  const readAsBase =
    reading?.quantityText.trim() === text &&
    reading.unit === request.unit &&
    reading.quantity === base.quantity;
  if (!('quantity' in request) && maybeTwoAmounts(text) && !readAsBase) return request;
  return { ...request, quantity: base.quantity };
}

/** Whether two lines have the same body, amount included (the variant is compared apart). */
const sameBody = (a: LineRequest, b: LineRequest) =>
  JSON.stringify(lineBody(a)) === JSON.stringify(lineBody(b));

/** The line or step an operation targets (an added one's own id), or null for tags and metadata. */
export function targetOf(op: Operation): string | null {
  if ('line_id' in op) return op.line_id;
  if ('step_id' in op) return op.step_id;
  if (op.op === 'add_line') return op.line.id;
  if (op.op === 'add_step') return op.step.id;
  return null;
}

/** The variant id a line ends up with, or null for the sub-recipe itself. */
const variantOf = (request: LineRequest) => request.sub_recipe_variant_id ?? null;

/** Whether the cook typed in a line's amount since `before`, if only to have it read again. */
const amountTyped = (before: LineDraft, line: LineDraft) =>
  before.quantityText !== line.quantityText ||
  (before.known !== undefined && line.known === undefined && maybeTwoAmounts(line.quantityText));

/** A draft line's fields that the form edits, for "did the cook touch it?". */
const lineState = (line: LineDraft) =>
  JSON.stringify([
    line.groupLabel,
    line.quantityText,
    line.known,
    line.unit,
    line.itemSize,
    line.item && [line.item.kind, line.item.id, line.item.variantId ?? null],
    line.optional,
    line.prepNote,
  ]);

/** A step's fields with inputs as sorted ids, to compare steps whatever order inputs were ticked in. */
function stepComparable(step: StepFields): string {
  return JSON.stringify([
    step.text,
    step.duration_s,
    step.temperature,
    step.temperature_unit,
    [...step.input_line_ids].sort(),
    [...step.input_step_ids].sort(),
    Object.entries(step.portions).sort(),
  ]);
}

interface StepFields {
  text: string;
  duration_s: number | null;
  temperature: number | null;
  temperature_unit: 'C' | 'F' | null;
  input_line_ids: string[];
  input_step_ids: string[];
  /** Typed portion text by input id, of used inputs only. */
  portions: Record<string, string>;
}

/** A step body without nulls and empty input lists. */
function stepBody(step: StepFields): Record<string, unknown> {
  const body: Record<string, unknown> = { text: step.text };
  if (step.duration_s !== null) body.duration_s = step.duration_s;
  if (step.temperature !== null) {
    body.temperature = step.temperature;
    body.temperature_unit = step.temperature_unit;
  }
  if (step.input_line_ids.length > 0) body.input_line_ids = step.input_line_ids;
  if (step.input_step_ids.length > 0) body.input_step_ids = step.input_step_ids;
  // Each portion as typed text ({text}), which the variant API reads and stores as {kind, value, unit}.
  const portions = Object.entries(step.portions);
  if (portions.length > 0) {
    body.portions = Object.fromEntries(portions.map(([id, text]) => [id, { text }]));
  }
  return body;
}

const byKey = <T extends { key: string }>(items: readonly T[]) =>
  new Map(items.map((item) => [item.key, item]));

/** Whether the base items left in the draft are still in the base's order. */
function baseOrderKept(baseIds: readonly string[], draftKeys: readonly string[]): boolean {
  const present = new Set(draftKeys);
  const expected = baseIds.filter((id) => present.has(id));
  const actual = draftKeys.filter((key) => baseIds.includes(key));
  return expected.every((id, index) => actual[index] === id);
}

/** Whether two patches have the same operations, in whatever order. */
export const sameOps = (a: readonly Operation[], b: readonly Operation[]) =>
  JSON.stringify(a.map((op) => JSON.stringify(op)).sort()) ===
  JSON.stringify(b.map((op) => JSON.stringify(op)).sort());

/** What a base step's text and amounts follow, from the operations that apply (`live`) and what was undone. */
export function followOf({
  live,
  pointed = [],
  ...from
}: Pick<Follow, 'base' | 'baseDraft' | 'initial' | 'undone'> & {
  live: readonly Operation[];
  /** The operations under "Needs review" pointed at another line or step. */
  pointed?: readonly Operation[];
}): Follow {
  return {
    ...from,
    hasStored: (id) => live.some((op) => targetOf(op) === id),
    rescales: factorsOf(live),
    pointed: factorsOf(pointed),
  };
}

/** The factors of each line's rescales, in order. */
function factorsOf(operations: readonly Operation[]): Map<string, number[]> {
  const factors = new Map<string, number[]>();
  for (const op of operations) {
    if (op.op !== 'rescale_line') continue;
    factors.set(op.line_id, [...(factors.get(op.line_id) ?? []), op.factor]);
  }
  return factors;
}

/** The patch that turns `base` into `draft`; see the module comment for what it can express. */
export function diffToOperations(input: DiffInput): Diff {
  const { base, initial, draft, previous, stale, keep, tagIds, mintId } = input;
  const undone = input.undone ?? new Set<string>();
  const baseDraft = draftFromRecipe(base);
  const baseRequest = toRequest(baseDraft);
  const draftRequest = toRequest(draft);
  const initialRequest = toRequest(initial);
  const out: [Operation, string][] = [];
  const add = (op: Operation, origin: string) => out.push([op, origin]);

  const inexpressible: Inexpressible[] = [];
  const differs = (...fields: (keyof typeof draftRequest)[]) =>
    fields.some((f) => JSON.stringify(draftRequest[f]) !== JSON.stringify(initialRequest[f]));
  if (differs('title')) inexpressible.push('title');
  if (differs('description')) inexpressible.push('description');
  if (differs('yield_quantity', 'yield_unit', 'yield_label')) inexpressible.push('yield');
  if (differs('tin_size')) inexpressible.push('tin_size');
  if (differs('source')) inexpressible.push('source');
  if (differs('notes')) inexpressible.push('notes');

  // A kept operation exactly as stored and stale stays broken: the server leaves it unapplied.
  const staleStored = previous
    .filter((_, index) => stale.has(index))
    .map((op) => JSON.stringify(op));
  const asStored = (op: Operation) => staleStored.includes(JSON.stringify(op));

  // Operations stored before, by target, in their order; stale ones are the page's to keep or drop.
  const live = previous.filter((_, index) => !stale.has(index));
  const previousFor = (id: string) =>
    undone.has(id) ? [] : live.filter((op) => targetOf(op) === id);
  const storedRemoval = (kind: 'remove_line' | 'remove_step', id: string) =>
    live.some((op) => op.op === kind && targetOf(op) === id);

  // Ids: a stored line or step keeps its id (a base one, or one an earlier save added); new ones get one.
  const lineIds = new Map(draft.lines.map((line) => [line.key, line.id ?? mintId()]));
  const stepIds = new Map(draft.steps.map((step) => [step.key, step.id ?? mintId()]));

  // ---- lines ----
  const baseLineIds = base.lines.map((line) => line.id);
  const baseLines = new Map(base.lines.map((line, index) => [line.id, baseRequest.lines[index]]));
  const initialLines = byKey(initial.lines);
  const draftKeys = new Set(draft.lines.map((line) => line.key));
  // A base line is removed only if the cook took it out of the form, or the variant already removes it
  // (one brought back is in the draft again). One the form never showed (the base gained it after the form
  // opened) is the base's to keep: the variant holds no operation for it (#281).
  const initialLineKeys = new Set(initial.lines.map((line) => line.key));
  const removedLines = new Set(
    baseLineIds.filter(
      (id) => !draftKeys.has(id) && (initialLineKeys.has(id) || storedRemoval('remove_line', id)),
    ),
  );
  for (const id of removedLines) add({ op: 'remove_line', line_id: id }, `lines.${id}`);
  if (!baseOrderKept(baseLineIds, [...draftKeys])) inexpressible.push('line_order');

  let anchor: string | null = null;
  draft.lines.forEach((line, index) => {
    const origin = `lines.${line.key}`;
    const id = lineIds.get(line.key)!;
    const request = draftRequest.lines[index]!; // toRequest keeps one line per draft line
    const before = initialLines.get(line.key);
    const untouched = before !== undefined && lineState(before) === lineState(line);
    const baseLine = baseLines.get(line.key);
    if (baseLine !== undefined) {
      if (untouched && previousFor(id).length > 0) {
        // Not edited: sent back exactly as stored, so the server sees nothing new.
        previousFor(id).forEach((op) => add(op, origin));
      } else {
        const asBase = againstBase(request, baseLine, line.reading);
        const replaced = !sameBody(asBase, baseLine);
        if (replaced) {
          add({ op: 'replace_line', line_id: id, line: lineBody(asBase) }, origin);
        }
        // replace_line keeps the variant while the sub-recipe is the same, and drops it otherwise.
        const variantNow =
          replaced && request.sub_recipe_id !== baseLine.sub_recipe_id ? null : variantOf(baseLine);
        if (variantOf(request) !== variantNow) {
          add({ op: 'switch_sub_variant', line_id: id, variant_id: variantOf(request) }, origin);
        }
        // A rescale applies to the amount as typed; once the cook retypes the amount, it goes.
        if (before !== undefined && !amountTyped(before, line)) {
          previousFor(id)
            .filter((op) => op.op === 'rescale_line')
            .forEach((op) => add(op, origin));
        }
      }
    } else {
      const stored = previousFor(id);
      if (untouched && stored[0]?.op === 'add_line') {
        // Not edited: its add (re-anchored, as the line before it may have changed) and every
        // later operation on it, as stored.
        add({ ...stored[0], after_line_id: anchor }, origin);
        stored.slice(1).forEach((op) => add(op, origin));
      } else {
        // Edited (or new): one fresh add from the form, folding in whatever was stored for it.
        add(
          { op: 'add_line', after_line_id: anchor, line: { id, ...lineBody(request) } as never },
          origin,
        );
        if (variantOf(request) !== null) {
          add({ op: 'switch_sub_variant', line_id: id, variant_id: variantOf(request) }, origin);
        }
        if (before !== undefined && !amountTyped(before, line)) {
          stored.filter((op) => op.op === 'rescale_line').forEach((op) => add(op, origin));
        }
      }
    }
    anchor = id;
  });

  // ---- steps ----
  const baseStepIds = base.steps.map((step) => step.id);
  const draftStepKeys = new Set(draft.steps.map((step) => step.key));
  const initialStepKeys = new Set(initial.steps.map((step) => step.key));
  const removedSteps = new Set(
    baseStepIds.filter(
      (id) =>
        !draftStepKeys.has(id) && (initialStepKeys.has(id) || storedRemoval('remove_step', id)),
    ),
  );
  for (const id of removedSteps) add({ op: 'remove_step', step_id: id }, `steps.${id}`);
  if (!baseOrderKept(baseStepIds, [...draftStepKeys])) inexpressible.push('step_order');

  const initialSteps = byKey(initial.steps);
  const follow = followOf({ base, baseDraft, initial, live, undone, pointed: input.pointed });
  // A base step as it is once this patch's removals have dropped their inputs from it.
  // Read as the form would send it (trimmed text, minutes back to seconds), so only edits differ.
  const baseSteps = new Map<string, StepFields>(
    base.steps.map((step, index) => {
      const sent = baseRequest.steps[index]!;
      const kept = (id: string) => !removedLines.has(id) && !removedSteps.has(id);
      return [
        step.id,
        {
          text: sent.text,
          duration_s: sent.duration_s,
          temperature: sent.temperature,
          temperature_unit: sent.temperature_unit,
          input_line_ids: step.input_line_ids.filter(kept),
          input_step_ids: step.input_step_ids.filter(kept),
          // A removal drops its input's portion too; the rest as the form shows the base's.
          portions: usedPortions(baseDraft.steps[index]!, (key) => (kept(key) ? key : undefined)),
        },
      ];
    }),
  );
  // Lines this patch rescales: its own operations so far, and retargeted kept ones (which go before
  // the steps). One kept as it is stays broken, so it rescales nothing.
  const rescaled = new Set(
    [...out.map(([op]) => op), ...keep.filter((op) => !asStored(op))].flatMap((op) =>
      op.op === 'rescale_line' ? [op.line_id] : [],
    ),
  );
  // Each base step's amount portions, by step id: a rescale moves those, never a fraction.
  const baseAmounts = new Map(
    base.steps.map((step) => [
      step.id,
      new Set(
        Object.entries(step.portions ?? {}).flatMap(([input, portion]) =>
          portion.kind === 'amount' ? [input] : [],
        ),
      ),
    ]),
  );
  const dependents = new Set<string>();
  let stepAnchor: string | null = null;
  draft.steps.forEach((step, index) => {
    const origin = `steps.${step.key}`;
    const id = stepIds.get(step.key)!;
    const request: StepRequest = draftRequest.steps[index]!;
    const fields: StepFields = {
      text: request.text,
      duration_s: request.duration_s,
      temperature: request.temperature,
      temperature_unit: request.temperature_unit,
      input_line_ids: step.inputLineKeys.flatMap((key) => lineIds.get(key) ?? []),
      input_step_ids: step.inputStepKeys.flatMap((key) => stepIds.get(key) ?? []),
      portions: usedPortions(step, (key) => lineIds.get(key) ?? stepIds.get(key)),
    };
    const stored = previousFor(id);
    const baseStep = baseSteps.get(id);
    const before = initialSteps.get(step.key);
    // Leaving out a line or step takes it from the steps that used it, and so changes them: one left
    // as it was is compared with the base (where its rescaled amounts read otherwise), unless undone.
    const lostInput =
      before !== undefined &&
      !undone.has(id) &&
      [...before.inputLineKeys, ...before.inputStepKeys].some(
        (key) => !(lineIds.has(key) || stepIds.has(key)),
      );
    const following = baseStep !== undefined && follows(step, draft, follow);
    if (following && lostInput) dependents.add(id);
    const untouched = following
      ? !lostInput
      : before !== undefined && stored.length > 0 && stepState(before) === stepState(step);
    if (baseStep !== undefined) {
      // Untouched, a base step keeps what it was: a rescale may have moved its portion's amount from
      // the base's text, which it moves again itself, so comparing with the base would pin it.
      if (untouched) stored.forEach((op) => add(op, origin));
      else if (
        stepComparable(fields) !== stepComparable(baseStep) ||
        // A portion as the base's text is the base's amount only unrescaled: sent, it is read after
        // the rescale and so means what was typed; left out, the rescale would move it again.
        Object.keys(fields.portions).some(
          (input) => rescaled.has(input) && baseAmounts.get(id)?.has(input),
        )
      ) {
        add({ op: 'replace_step', step_id: id, step: stepBody(fields) as never }, origin);
      }
    } else if (untouched && stored[0]?.op === 'add_step') {
      add({ ...stored[0], after_step_id: stepAnchor }, origin);
      stored.slice(1).forEach((op) => add(op, origin));
    } else {
      const body = { id, ...stepBody(fields) };
      add({ op: 'add_step', after_step_id: stepAnchor, step: body as never }, origin);
    }
    stepAnchor = id;
  });

  // ---- tags ----
  const baseTags = base.tags.map((tag) => tag.id);
  const draftTags = [
    ...new Set(draft.tags.flatMap((tag) => (tagIds.has(tag.key) ? [tagIds.get(tag.key)!] : []))),
  ];
  for (const id of baseTags) {
    if (!draftTags.includes(id)) add({ op: 'remove_tag', tag_id: id }, 'tags');
  }
  for (const id of draftTags) {
    if (!baseTags.includes(id)) add({ op: 'add_tag', tag_id: id }, 'tags');
  }

  // ---- times, complexity, servings, measured weight (and the details the form does not edit yet) ----
  const metaFields = RECIPE_PATHS.filter((path) => RECIPE_FIELDS[path].inVariant);
  const storedMeta = live.filter((op) => op.op === 'set_meta');
  const metaUntouched = metaFields.every(
    (f) =>
      draftRequest[f] === initialRequest[f] && !(undone.has(f) && storedMeta.some((op) => f in op)),
  );
  if (metaUntouched && storedMeta.length > 0) storedMeta.forEach((op) => add(op, 'meta'));
  else {
    const differsFromBase = (f: (typeof metaFields)[number]) => draftRequest[f] !== baseRequest[f];
    // set_meta takes the servings as a pair (high null for one number): either end changed sends both.
    const servingsChanged = differsFromBase('servings_low') || differsFromBase('servings_high');
    const changed = metaFields.filter((f) =>
      f === 'servings_low' || f === 'servings_high' ? servingsChanged : differsFromBase(f),
    );
    // What the stored set_metas set that the form does not edit (a variant's own description, notes or
    // tin size, patch format v2) is carried as it is, the later one winning, so a rebuild never drops it.
    const editable = new Set<string>(metaFields);
    const carried = Object.fromEntries(
      storedMeta.flatMap((op) =>
        Object.entries(op).filter(([field]) => field !== 'op' && !editable.has(field)),
      ),
    );
    if (changed.length > 0 || Object.keys(carried).length > 0) {
      add(
        {
          op: 'set_meta',
          ...carried,
          ...Object.fromEntries(changed.map((f) => [f, draftRequest[f]])),
        } as Operation,
        'meta',
      );
    }
  }

  // Nothing edited: send back the stored operations in their stored order. Otherwise the patch is
  // rebuilt in the form's order; where several stored adds shared an anchor, that is an equivalent
  // re-encoding (the same lines in the same places), not a change.
  // An undone change changes the patch though the form may be as it opened.
  const unedited = undone.size === 0 && JSON.stringify(draft) === JSON.stringify(initial);
  const originOf = (op: Operation) => {
    const target = targetOf(op);
    const found = out.find(([o]) => JSON.stringify(o) === JSON.stringify(op));
    if (found) return found[1];
    if (target === null) return op.op === 'set_meta' ? 'meta' : 'tags';
    return draft.lines.some((l) => l.key === target) || baseLineIds.includes(target)
      ? `lines.${target}`
      : `steps.${target}`;
  };
  const ordered: [Operation, string][] =
    live.length > 0 &&
    (unedited ||
      sameOps(
        live,
        out.map(([op]) => op),
      ))
      ? live.map((op) => [op, originOf(op)])
      : out;

  const touched = new Set(
    ordered.flatMap(([op]) => {
      const target = targetOf(op);
      return target === null ? [] : [target];
    }),
  );
  // A broken operation kept as it is stays unapplied by the server, so it cannot hide an edit;
  // only one retargeted (no longer the stored stale one) would be applied over it.
  const conflicts = keep.flatMap((op, index) => {
    const target = targetOf(op);
    return target !== null && touched.has(target) && !asStored(op) ? [index] : [];
  });
  // Unedited, a broken operation kept as it is goes back to its stored place; the rest go last.
  const placed = new Set<number>();
  if (ordered !== out) {
    const inPlace: [Operation, string][] = [];
    let next = 0;
    previous.forEach((op, index) => {
      if (!stale.has(index)) {
        inPlace.push(ordered[next++]!);
        return;
      }
      const kept = keep.findIndex(
        (k, at) => !placed.has(at) && JSON.stringify(k) === JSON.stringify(op),
      );
      if (kept === -1) return;
      placed.add(kept);
      inPlace.push([keep[kept]!, `kept.${kept}`]);
    });
    ordered.splice(0, ordered.length, ...inPlace);
  }
  // The other kept operations go last, but a retargeted line one before the step operations: a
  // step's portion text is read against its line as the patch leaves it there. One kept as it is
  // stays last: since #76 whether it applies can depend on its place, and moved it might start to.
  keep.forEach((op, index) => {
    if (placed.has(index)) return;
    const firstStep = ordered.findIndex(([o]) => STEP_OPS.has(o.op));
    const before = LINE_OPS.has(op.op) && !asStored(op) && firstStep !== -1;
    const at = before ? firstStep : ordered.length;
    ordered.splice(at, 0, [op, `kept.${index}`]);
  });
  const keys = new Map<string, string>();
  for (const [key, id] of [...lineIds, ...stepIds]) keys.set(id, key);
  return {
    operations: ordered.map(([op]) => op),
    origins: ordered.map(([, origin]) => origin),
    inexpressible,
    touched,
    dependents,
    conflicts,
    keys,
  };
}

/** Where a resolved variant came from, to read its lines' quantities without float noise. */
export interface ResolvedSource {
  base: RecipeOut;
  operations: readonly Operation[];
  stale: ReadonlySet<number>;
}

/**
 * The draft for a variant resolved (GET …/resolved). A rescaled line keeps its typed text with the
 * quantity moved (`scaled_by`); its known quantity is the one its text was stored with (the last
 * live body for it, else the base line's), so a save that leaves the text alone sends the text's
 * own quantity and keeps the rescale apart. A body stored without a quantity (the server read its
 * text) leaves none known, so the save sends none and the server reads the text again: the
 * resolved, already rescaled amount must never be sent, or the rescale would apply twice.
 * Dividing back by `scaled_by` would add float noise.
 */
export function draftFromResolved(
  resolved: RecipeOut,
  recipeTitles: ReadonlyMap<string, string>,
  source: ResolvedSource,
): RecipeDraft {
  const draft = draftFromRecipe(resolved, recipeTitles);
  const scaled = new Map(resolved.lines.map((line) => [line.id, line.scaled_by]));
  // The quantity the line's text was stored with; undefined when the last body stored none.
  const unscaled = (id: string): number | null | undefined => {
    const baseLine = source.base.lines.find((l) => l.id === id);
    let quantity: number | null | undefined = baseLine?.quantity;
    source.operations.forEach((op, index) => {
      if (source.stale.has(index)) return;
      const body =
        (op.op === 'replace_line' && op.line_id === id) ||
        (op.op === 'add_line' && op.line.id === id)
          ? op.line
          : undefined;
      if (body !== undefined) quantity = 'quantity' in body ? body.quantity : undefined;
    });
    return quantity;
  };
  return {
    ...draft,
    lines: draft.lines.map((line) => {
      if ((scaled.get(line.key) ?? 1) === 1 || line.known === undefined) return line;
      const quantity = unscaled(line.key);
      if (quantity === undefined) {
        const { known: _scaled, ...rest } = line;
        return rest;
      }
      return { ...line, known: { ...line.known, quantity } };
    }),
  };
}

/** How far each line is rescaled by the live (not stale) operations: the product of their factors. */
export function rescaledLines(
  operations: readonly Operation[],
  stale: ReadonlySet<number>,
): Map<string, number> {
  const factors = new Map<string, number>();
  operations.forEach((op, index) => {
    if (op.op !== 'rescale_line' || stale.has(index)) return;
    factors.set(op.line_id, (factors.get(op.line_id) ?? 1) * op.factor);
  });
  return factors;
}

/**
 * Which draft tags already have a stored id (kept under their key, or typed again), and
 * which must be found or stored by name first (POST /api/tags) before a patch can add them.
 */
export function tagsNeedingIds(
  tags: readonly TagDraft[],
  known: readonly TagOut[],
): { ids: Map<string, string>; missing: TagDraft[] } {
  const stored = new Map(known.map((tag) => [tag.id, tag]));
  const ids = new Map<string, string>();
  const missing: TagDraft[] = [];
  for (const tag of tags) {
    const kept = stored.get(tag.key);
    const same = (other: TagOut) => other.name === tag.name.trim() && other.kind === tag.kind;
    // One typed that is a known one, by the name key the server finds a tag by (accents count), is that one.
    const match =
      kept !== undefined && same(kept)
        ? kept
        : known.find(
            (other) => nameKey(other.name) === nameKey(tag.name) && other.kind === tag.kind,
          );
    if (match !== undefined) {
      ids.set(tag.key, match.id);
    } else missing.push(tag);
  }
  return { ids, missing };
}

/**
 * A variant save's 422 as the recipe form's 422: an error at `operations.<i>…` is moved to the line
 * or step that operation came from ("body.lines.<index>.<field>"), so the form shows it there.
 * Errors on kept stale operations, tags or anything else stay as they are (shown above the form).
 */
export function variantErrorsToForm(
  detail: readonly ValidationError[],
  origins: readonly string[],
  draft: RecipeDraft,
  keys: ReadonlyMap<string, string> = new Map(),
): ValidationError[] {
  return detail.map((error) => {
    const [where, section, index, ...rest] = error.loc;
    if (where !== 'body' || section !== 'operations' || typeof index !== 'number') return error;
    const origin = origins[index];
    if (origin === undefined) return error;
    const [kind, key] = origin.split('.');
    if (kind === 'tags') return { ...error, loc: ['body', 'tags'] };
    if (kind === 'meta') return { ...error, loc: ['body', ...rest.slice(0, 1)] };
    if (kind !== 'lines' && kind !== 'steps') return error;
    const items: { key: string }[] = draft[kind];
    const at = items.findIndex((item) => item.key === key);
    if (at === -1) return error;
    // Inside a body ("line"/"step") the field is the next part; a target field names the item itself.
    const [first, second] = rest;
    // A typed portion's error, by input id: the form numbers a step's portions as it sends them.
    if (kind === 'steps' && first === 'step' && second === 'portions') {
      const inputs = portionedInputs(draft.steps[at]!);
      // The server names the input by id; a line or step added in this session has another form key.
      const key = typeof rest[2] === 'string' ? (keys.get(rest[2]) ?? rest[2]) : null;
      const place = inputs.findIndex((input) => input.key === key);
      return {
        ...error,
        loc: place === -1 ? ['body', kind, at] : ['body', kind, at, 'portions', place],
      };
    }
    const field =
      (first === 'line' || first === 'step') && typeof second === 'string' ? second : null;
    return {
      ...error,
      // The form maps the body's field names (input_line_ids, ingredient_id) onto its inputs.
      loc: field === null ? ['body', kind, at] : ['body', kind, at, field],
    };
  });
}
