import type { UnitOut } from '../api/generated/recipeasy.schemas';
import { GRAMS_PER } from '../recipe/scale';
import { plainNumber } from './amountText';
import { findUnit, isMultiple, MULTIPLE, unitKey } from './units';

/*
 * How much of a sub-recipe a line takes (#388): counted in batches, in the sub-recipe's own counted
 * yield ("4 biscuits" of 16), or by weight. The switch only rewrites the line's amount and unit, as the
 * cook could type them; the server still reads and checks what is saved (domain/scaling).
 */

/** What a recipe's (or variant's) view says of its size, unscaled. */
export interface SizeFacts {
  yield_quantity: number | null;
  yield_unit: string | null;
  yield_text: string | null;
  measured_weight_g: number | null;
  measured_weight_text: string | null;
  /** The backend's word on whether a weight amount goes through the measured weight. */
  targets_measured_weight: boolean;
  extra_yields: readonly { quantity: number; unit: string }[];
}

/** A yield counted in items or in a word of its own: "16 biscuits", "2 layers", "2 batches". */
export interface CountedYield {
  quantity: number;
  unit: string;
}

/** A sub-recipe as the switch needs it: what it makes, in words, and what one batch weighs and counts. */
export interface SubRecipeSize {
  /** "makes 1 loaf · weighs 900 g"; null when it says nothing of either. */
  makes: string | null;
  /** Grams in one batch; null when nothing says (never guessed, rule 7). */
  batchGrams: number | null;
  /** The yield a line can count in by its own word; null when it has none. */
  counted: CountedYield | null;
}

/** A sub-recipe's size, or why it is not known yet. */
export type SizeState = SubRecipeSize | 'loading' | 'unavailable';

/** What a page gives a sub-recipe line: its sub-recipe's view, or why there is none yet. */
export type SizeSource = SizeFacts | 'loading' | 'unavailable';

/**
 * How a line counts its sub-recipe: batches (no unit, a multiple), the counted yield's word, a weight,
 * or any other unit ("3 cups"), which only the unit picker sets.
 */
export type AmountMode = 'batches' | 'counted' | 'weight' | 'other';

const gramsPer = (unit: string | null, units: readonly UnitOut[]): number | null => {
  if (unit === null) return null;
  const name = findUnit(units, unit)?.name;
  return name !== undefined && name in GRAMS_PER ? GRAMS_PER[name as keyof typeof GRAMS_PER] : null;
};

const IRREGULAR_SINGULARS: Record<string, string> = {
  leaves: 'leaf',
  loaves: 'loaf',
  halves: 'half',
  knives: 'knife',
  potatoes: 'potato',
  tomatoes: 'tomato',
  mangoes: 'mango',
};

/** A free-text unit folded to its singular, as the server folds one (domain/inflection.py `fold_unit`). */
function foldUnit(unit: string): string {
  const word = unit.toLowerCase().split(/\s+/).filter(Boolean).join(' ');
  const at = word.lastIndexOf(' ');
  const last = word.slice(at + 1);
  const irregular = IRREGULAR_SINGULARS[last];
  if (irregular !== undefined) return word.slice(0, at + 1) + irregular;
  if (/(ches|shes|sses|xes)$/.test(word)) return word.slice(0, -2);
  if (word.endsWith('s') && !word.endsWith('ss')) return word.slice(0, -1);
  return word;
}

/** Whether two units are one word, singular or plural ("biscuit" and "Biscuits", "batch" and "batches"). */
export const sameWord = (a: string, b: string) =>
  unitKey(a) === unitKey(b) || foldUnit(a) === foldUnit(b);

/** A yield a line can count in by its word: free text or a counted unit, not a weight or a volume. */
function countable(
  quantity: number | null,
  unit: string | null,
  units: readonly UnitOut[],
): CountedYield | null {
  if (quantity === null || !(quantity > 0) || unit === null || unit.trim() === '') return null;
  const known = findUnit(units, unit);
  return known === null || known.dimension === 'count' ? { quantity, unit: unit.trim() } : null;
}

/**
 * What one batch weighs, in the backend's order (design 04, *Extra yields*): a yield in a weight unit;
 * else the measured weight, where the backend says a weight goes through it; else an extra yield in
 * a weight unit. And the yield it counts in by its word: the main yield, else the first extra one.
 */
export function subRecipeSize(view: SizeFacts, units: readonly UnitOut[]): SubRecipeSize {
  const grams = (quantity: number | null, unit: string | null) => {
    const per = gramsPer(unit, units);
    return quantity === null || per === null ? null : quantity * per;
  };
  const byYield = grams(view.yield_quantity, view.yield_unit);
  const measured = view.targets_measured_weight ? view.measured_weight_g : null;
  const byExtra =
    view.extra_yields.map((extra) => grams(extra.quantity, extra.unit)).find((g) => g !== null) ??
    null;
  const words = [
    view.yield_text,
    byYield === null && measured !== null && view.measured_weight_text !== null
      ? `weighs ${view.measured_weight_text}`
      : null,
  ].filter((part) => part !== null);
  const counted =
    [
      countable(view.yield_quantity, view.yield_unit, units),
      ...view.extra_yields.map((extra) => countable(extra.quantity, extra.unit, units)),
    ].find((one) => one !== null) ?? null;
  return {
    makes: words.length === 0 ? null : `makes ${words.join(' · ')}`,
    batchGrams: byYield ?? measured ?? byExtra,
    counted,
  };
}

/** A sub-recipe's size as the switch reads it, from what the page gave. */
export const sizeState = (source: SizeSource, units: readonly UnitOut[]): SizeState =>
  typeof source === 'object' ? subRecipeSize(source, units) : source;

/**
 * How the line counts its sub-recipe. A word that is also the counted yield's is that yield, even a
 * multiple's word: "1 batch" of a recipe making 2 batches is half of it, as the server reads it
 * (`names_yield_unit`), not one whole recipe.
 */
export function amountMode(
  unit: string | null,
  size: SizeState,
  units: readonly UnitOut[],
): AmountMode {
  if (unit === null || unit.trim() === '') return 'batches';
  const counted = typeof size === 'object' ? size.counted : null;
  if (counted !== null && sameWord(unit, counted.unit)) return 'counted';
  if (isMultiple(unit)) return 'batches';
  return gramsPer(unit, units) === null ? 'other' : 'weight';
}

/** Whether a word typed after the number is the line's own unit ("200 g" in g, "4 biscuit" in biscuits). */
function namesUnit(word: string, unit: string | null, units: readonly UnitOut[]): boolean {
  if (unit === null) return false;
  const known = findUnit(units, word);
  if (known !== null) return known.name === findUnit(units, unit)?.name;
  return sameWord(word, unit) || (isMultiple(word) && isMultiple(unit));
}

/**
 * The number an amount says in the line's unit, read as the form reads numbers (`plainNumber`):
 * "300", "1 1/2", "1½", ".5", or "200 g" in g. Null for a range, words, a comma or a blank.
 */
function amountNumber(text: string, unit: string | null, units: readonly UnitOut[]): number | null {
  const [, number = '', word] = /^(.*?)\s*(\p{L}[\p{L}\s.]*)?$/u.exec(text.trim()) ?? [];
  if (word !== undefined && !namesUnit(word.trim(), unit, units)) return null;
  if (number.trim() === '') return null;
  const value = plainNumber(number.trim().replace(/^\./, '0.'));
  return value !== null && Number.isFinite(value) && value > 0 ? value : null;
}

const VULGAR: Record<string, string> = {
  '1/2': '½',
  '1/3': '⅓',
  '2/3': '⅔',
  '1/4': '¼',
  '3/4': '¾',
  '1/8': '⅛',
  '3/8': '⅜',
  '5/8': '⅝',
  '7/8': '⅞',
};

/**
 * A number rounded once, for typing and for reading back alike: a plain fraction where one fits (to
 * twelfths), else three significant digits, so even a tiny amount is never 0. `typed` goes in the box
 * ("1 1/2"); `shown` reads the same number back ("1 ½"); `value` is the rounded number.
 */
function rounded(value: number): { typed: string; shown: string; value: number } {
  const whole = Math.floor(value + 1e-9);
  const part = value - whole;
  if (part < 1e-9) return { typed: String(whole), shown: String(whole), value: whole };
  for (let bottom = 2; bottom <= 12; bottom++) {
    const top = Math.round(part * bottom);
    if (top > 0 && top < bottom && Math.abs(top / bottom - part) < 1e-9) {
      const fraction = `${top}/${bottom}`;
      const lead = whole > 0 ? `${whole} ` : '';
      return {
        typed: lead + fraction,
        shown: lead + (VULGAR[fraction] ?? fraction),
        value: whole + top / bottom,
      };
    }
  }
  const digits = Number(value.toPrecision(3));
  return { typed: String(digits), shown: String(digits), value: digits };
}

/** Grams, rounded once: whole from 10 g up, else two significant digits (never 0). */
const gramsText = (grams: number) =>
  String(grams >= 10 ? Math.round(grams) : Number(grams.toPrecision(2)));

/** The fixed word after a number of batches: "1 batch", "½ batch", "2 batches"; plural if unknown. */
export const batchWord = (batches: number | null) =>
  batches !== null && batches <= 1 + 1e-9 ? 'batch' : 'batches';

/** The line's amount as a number of batches; null where it cannot be worked out. */
export function batchesOf(
  text: string,
  unit: string | null,
  size: SizeState,
  units: readonly UnitOut[],
): number | null {
  const number = amountNumber(text, unit, units);
  if (number === null) return null;
  const mode = amountMode(unit, size, units);
  if (mode === 'batches') return number;
  if (typeof size !== 'object' || mode === 'other') return null;
  if (mode === 'counted') return size.counted === null ? null : number / size.counted.quantity;
  const per = gramsPer(unit, units);
  return size.batchGrams === null || per === null ? null : (number * per) / size.batchGrams;
}

/** The counted yield's button name: its word ("Biscuits"); a yield in batches is shares of them. */
const countedName = ({ quantity, unit }: CountedYield) =>
  isMultiple(unit)
    ? `Of ${rounded(quantity).shown} ${unit}`
    : unit.charAt(0).toUpperCase() + unit.slice(1);

/** The ways a line may count this sub-recipe now, in order, each with its button's name. */
export function amountChoices(
  text: string,
  unit: string | null,
  size: SizeState,
  units: readonly UnitOut[],
): [AmountMode, string][] {
  const known = typeof size === 'object' ? size : null;
  const choices: [AmountMode, string][] = [['batches', 'Batches']];
  if (known !== null && known.counted !== null)
    choices.push(['counted', countedName(known.counted)]);
  // By weight only where it can be: a known weight, an empty amount (to say what is missing), or a
  // line already in a weight.
  if (
    (known !== null && known.batchGrams !== null) ||
    text.trim() === '' ||
    amountMode(unit, size, units) === 'weight'
  )
    choices.push(['weight', 'Weight']);
  return choices;
}

const noWeight = (name: string, then: string) =>
  `${name} has no weight yet: give it one in its own recipe (More details, Weighs) to ${then}.`;

/**
 * The line's amount and unit once switched to `to`, converted through the batch; or a sentence saying
 * what is missing for that. An empty amount switches as it is.
 */
export function switchAmount(
  text: string,
  unit: string | null,
  to: AmountMode,
  size: SizeState,
  name: string,
  units: readonly UnitOut[],
): { quantityText: string; unit: string } | { problem: string } {
  const known = typeof size === 'object' ? size : null;
  // A weight of a recipe that has none would be refused on save: say so before, not after.
  if (to === 'weight' && known?.batchGrams === null)
    return { problem: noWeight(name, 'count it by weight') };
  const target =
    to === 'weight'
      ? 'g'
      : to === 'counted'
        ? known?.counted?.unit
        : to === 'batches'
          ? MULTIPLE
          : undefined;
  if (target === undefined) return { problem: 'That way of counting is not offered here.' };
  if (text.trim() === '') return { quantityText: '', unit: target };
  if (size === 'loading')
    return { problem: `Still loading what ${name} makes: try again in a moment.` };
  if (size === 'unavailable')
    return { problem: `Couldn’t load what ${name} makes, so the amount can’t be converted.` };
  if (amountMode(unit, size, units) === 'other') {
    const label = findUnit(units, unit ?? '')?.label ?? unit;
    return { problem: `An amount in ${label} can’t be worked out here: clear it to switch.` };
  }
  if (amountNumber(text, unit, units) === null)
    return { problem: 'Type a single number to convert it, or clear the amount.' };
  const batches = batchesOf(text, unit, size, units);
  if (batches === null) return { problem: noWeight(name, 'work it out, or clear the amount') };
  if (to === 'weight') return { quantityText: gramsText(batches * size.batchGrams!), unit: 'g' };
  if (to === 'counted')
    return { quantityText: rounded(batches * size.counted!.quantity).typed, unit: target };
  return { quantityText: rounded(batches).typed, unit: MULTIPLE };
}

/**
 * The line's amount the other ways, read-only beside the switch, rounded as a switch would write it:
 * "= ½ batch · 8 biscuits · 300 g". Null where nothing can be worked out (no weight or count, a
 * volume, a range, still loading).
 */
export function otherWay(
  text: string,
  unit: string | null,
  size: SizeState,
  units: readonly UnitOut[],
): string | null {
  if (typeof size !== 'object') return null;
  const batches = batchesOf(text, unit, size, units);
  if (batches === null) return null;
  const mode = amountMode(unit, size, units);
  const parts: string[] = [];
  if (mode !== 'batches') {
    const shown = rounded(batches);
    parts.push(`${shown.shown} ${batchWord(shown.value)}`);
  }
  if (mode !== 'counted' && size.counted !== null)
    parts.push(`${rounded(batches * size.counted.quantity).shown} ${size.counted.unit}`);
  if (mode !== 'weight' && size.batchGrams !== null)
    parts.push(`${gramsText(batches * size.batchGrams)} g`);
  return parts.length === 0 ? null : `= ${parts.join(' · ')}`;
}
