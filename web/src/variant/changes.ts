/**
 * What a variant changes, for showing it: which lines, steps, tags and times differ from the base
 * (to highlight them in the variant view), where the base's removed items stood, and each broken
 * (stale) operation in plain words. Pure: names are looked up through the functions passed in.
 */
import type { StaleOperationOut } from '../api/generated/recipeasy.schemas';
import { amountInWords } from '../recipe-form/amountText';
import type { Operation } from './patch';

/** How an item of the variant differs from the base. */
export type Mark = 'changed' | 'added' | 'removed';
/** A metadata fact a set_meta can override; the servings range is one fact (set as a pair). */
export type MetaField =
  'work_time_s' | 'total_time_s' | 'complexity' | 'servings' | 'measured_weight_g';

export interface VariantChanges {
  lines: Map<string, Mark>;
  steps: Map<string, Mark>;
  tagsAdded: Set<string>;
  tagsRemoved: Set<string>;
  meta: Set<MetaField>;
}

/**
 * A variant named together with its base: "Sponge · Oily". Only where it is named inside another
 * recipe (a sub-recipe that needs review), or beside another chosen recipe of the same name on a
 * shopping list; its own page and the lists name it by its own name alone (#283).
 */
export function variantTitle(baseTitle: string, variantName: string): string {
  return `${baseTitle} · ${variantName}`;
}

/** Mark an item: an added one stays "added" whatever later operations do to it; removing it forgets it. */
function mark(marks: Map<string, Mark>, id: string, next: Mark) {
  const current = marks.get(id);
  if (current === 'added') {
    if (next === 'removed') marks.delete(id);
    return;
  }
  marks.set(id, next);
}

/** The differences the applied operations make; stale ones (by place in `operations`) are skipped. */
export function variantChanges(
  operations: readonly Operation[],
  stale: ReadonlySet<number>,
): VariantChanges {
  const changes: VariantChanges = {
    lines: new Map(),
    steps: new Map(),
    tagsAdded: new Set(),
    tagsRemoved: new Set(),
    meta: new Set(),
  };
  operations.forEach((op, index) => {
    if (stale.has(index)) return;
    switch (op.op) {
      case 'replace_line':
      case 'rescale_line':
      case 'switch_sub_variant':
        mark(changes.lines, op.line_id, 'changed');
        break;
      case 'add_line':
        mark(changes.lines, op.line.id, 'added');
        break;
      case 'remove_line':
        mark(changes.lines, op.line_id, 'removed');
        break;
      case 'replace_step':
        mark(changes.steps, op.step_id, 'changed');
        break;
      case 'add_step':
        mark(changes.steps, op.step.id, 'added');
        break;
      case 'remove_step':
        mark(changes.steps, op.step_id, 'removed');
        break;
      case 'add_tag':
        changes.tagsAdded.add(op.tag_id);
        break;
      case 'remove_tag':
        changes.tagsRemoved.add(op.tag_id);
        break;
      case 'set_meta':
        (['work_time_s', 'total_time_s', 'complexity', 'measured_weight_g'] as const)
          .filter((field) => field in op)
          .forEach((field) => changes.meta.add(field));
        if ('servings_low' in op) changes.meta.add('servings');
        break;
    }
  });
  return changes;
}

/**
 * The variant's items with the base items it removed put back where they stood in the base: after
 * the nearest earlier base item still present, or first. Lets the view show them struck through.
 */
export function withRemoved<T extends { id: string }>(
  current: readonly T[],
  base: readonly T[],
  removed: ReadonlySet<string>,
): T[] {
  const result = [...current];
  base.forEach((item, baseIndex) => {
    if (!removed.has(item.id)) return;
    let at = 0;
    for (let i = baseIndex - 1; i >= 0; i--) {
      const found = result.findIndex((r) => r.id === base[i]!.id);
      if (found !== -1) {
        at = found + 1;
        break;
      }
    }
    result.splice(at, 0, item);
  });
  return result;
}

export interface Names {
  ingredient: (id: string) => string | null;
  recipe: (id: string) => string | null;
}

interface Body {
  quantity_text?: string | null;
  quantity?: number | null;
  unit?: string | null;
  ingredient_id?: string | null;
  sub_recipe_id?: string | null;
}

const shorten = (text: string) => (text.length > 40 ? `${text.slice(0, 40).trimEnd()}…` : text);

/** "“120 g margarine”": a line body's amount and unit, with its ingredient or sub-recipe named if known. */
function lineWords(body: Body, names: Names): string {
  const typed = body.quantity_text ?? (body.quantity != null ? String(body.quantity) : null);
  const amount = typed && amountInWords(typed, body.unit);
  const name =
    body.ingredient_id != null
      ? names.ingredient(body.ingredient_id)
      : body.sub_recipe_id != null
        ? names.recipe(body.sub_recipe_id)
        : null;
  return [amount, name].filter(Boolean).join(' ');
}

/** End a message with a full stop, unless it ends in a quote that already ends a sentence. */
const end = (text: string) => (/[.!?…]”$/.test(text) ? text : `${text}.`);

/** A broken operation in plain words: what it wanted, and why it cannot apply now. */
export function describeStale(stale: StaleOperationOut, names: Names): string {
  const { operation: op, missing_id: missing, reason } = stale;
  if (op.op === 'replace_line' || op.op === 'add_line') {
    const words = lineWords(op.line, names);
    const quoted = words ? `“${words}”` : 'a line';
    const where = op.op === 'add_line' ? 'an added line' : words ? `the line ${quoted}` : 'a line';
    if (missing === op.line.ingredient_id) {
      return end(`Uses an ingredient that has been deleted, in ${where}`);
    }
    if (missing === op.line.sub_recipe_id) {
      return end(`Uses a recipe that has been deleted, in ${where}`);
    }
    // A step's amount of the line must follow it to its new unit (#76), and stay an amount.
    if (op.op === 'replace_line' && reason === 'amount_not_convertible') {
      return end(
        `Changes the line ${quoted}, but a step takes an amount of it that cannot be put in its new unit`,
      );
    }
    if (op.op === 'replace_line' && reason === 'out_of_range') {
      return end(
        `Changes the line ${quoted}, but a step’s amount of it would then be too large or too small`,
      );
    }
    if (op.op === 'replace_line')
      return end(`Changes a line the original no longer has, to ${quoted}`);
    if (reason === 'already_present') {
      return end(`Adds ${quoted}, but the original already has a line with the same id`);
    }
    return end(`Adds ${quoted} after a line the original no longer has`);
  }
  switch (op.op) {
    case 'remove_line':
      return 'Removes a line the original no longer has.';
    case 'rescale_line':
      return reason === 'out_of_range'
        ? `Scales a line ×${op.factor}, beyond the largest amount Recipeasy can hold.`
        : `Scales a line the original no longer has (×${op.factor}).`;
    case 'switch_sub_variant':
      if (reason === 'not_a_sub_recipe_line') {
        return 'Picks a sub-recipe variant for a line that no longer uses a sub-recipe.';
      }
      if (reason === 'not_a_variant_of_the_sub_recipe') {
        return 'Picks a variant of another recipe than the one the line uses.';
      }
      return missing === op.line_id
        ? 'Picks a sub-recipe variant for a line the original no longer has.'
        : 'Picks a sub-recipe variant that has been deleted.';
    case 'replace_step':
    case 'add_step': {
      const quoted = `“${shorten(op.step.text)}”`;
      const target = op.op === 'replace_step' ? op.step_id : op.after_step_id;
      if (reason === 'already_present') {
        return end(`Adds the step ${quoted}, but the original already has a step with the same id`);
      }
      if (reason === 'amount_not_convertible' || reason === 'out_of_range') {
        const amount =
          reason === 'out_of_range'
            ? 'an amount of a line that would be too large or too small'
            : 'an amount of a line that cannot be put in the line’s unit';
        return op.op === 'replace_step'
          ? end(`Changes the step ${quoted} to take ${amount}`)
          : end(`Adds the step ${quoted}, taking ${amount}`);
      }
      if (reason === 'input_not_earlier') {
        return op.op === 'replace_step'
          ? end(`Changes the step ${quoted} to use a step that no longer comes before it`)
          : end(`Adds the step ${quoted}, using a step that no longer comes before it`);
      }
      if (missing === target) {
        return op.op === 'replace_step'
          ? end(`Changes a step the original no longer has, to ${quoted}`)
          : end(`Adds the step ${quoted} after a step the original no longer has`);
      }
      return op.op === 'replace_step'
        ? end(`Changes the step ${quoted} to use a line or step the original no longer has`)
        : end(`Adds the step ${quoted}, using a line or step the original no longer has`);
    }
    case 'remove_step':
      return 'Removes a step the original no longer has.';
    case 'add_tag':
      return 'Adds a tag that has been deleted.';
    default:
      return 'Cannot be applied to the original as it is now.';
  }
}

/**
 * What a broken operation could be pointed at instead: another line or step, when the target it
 * lost is its own (not a deleted ingredient, variant or step input); otherwise nothing.
 */
export function retargetKind(stale: StaleOperationOut): 'line' | 'step' | null {
  const op = stale.operation;
  if (stale.reason !== 'missing') return null;
  if (
    (op.op === 'replace_line' ||
      op.op === 'remove_line' ||
      op.op === 'rescale_line' ||
      op.op === 'switch_sub_variant') &&
    op.line_id === stale.missing_id
  ) {
    return 'line';
  }
  if ((op.op === 'replace_step' || op.op === 'remove_step') && op.step_id === stale.missing_id) {
    return 'step';
  }
  return null;
}

/** The operation pointed at another line or step; nothing else about it changes. */
export function retarget(op: Operation, id: string): Operation {
  if ('line_id' in op) return { ...op, line_id: id };
  if ('step_id' in op) return { ...op, step_id: id };
  return op;
}
