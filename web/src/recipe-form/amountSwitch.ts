import type { UnitOut } from '../api/generated/recipeasy.schemas';
import { GRAMS_PER, isWeightUnit } from '../recipe/scale';
import { findUnit, isMultiple, MULTIPLE, unitKey } from './units';
import { fractionText, portionFraction } from './usage';

/*
 * How much of a sub-recipe a line takes, counted in batches or by weight (#388): the "Batches | Weight"
 * switch on a sub-recipe line. It only rewrites the line's amount and unit, as the cook could type
 * them; the server still reads and checks what is saved (domain/scaling), so nothing here is stored.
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

/** A sub-recipe as the switch needs it: what it makes, in words, and what one batch weighs. */
export interface SubRecipeSize {
  /** "makes 1 loaf · weighs 900 g"; null when it says nothing of either. */
  makes: string | null;
  /** Grams in one batch; null when nothing says (never guessed, rule 7). */
  batchGrams: number | null;
  yieldUnit: string | null;
}

/** A sub-recipe's size, or why it is not known yet. */
export type SizeState = SubRecipeSize | 'loading' | 'unavailable';

/** What a page gives a sub-recipe line: its sub-recipe's view, or why there is none yet. */
export type SizeSource = SizeFacts | 'loading' | 'unavailable';

/** A sub-recipe's size as the switch reads it, from what the page gave. */
export const sizeState = (source: SizeSource, units: readonly UnitOut[]): SizeState =>
  typeof source === 'object' ? subRecipeSize(source, units) : source;

/** How a line counts its sub-recipe. */
export type AmountMode = 'batches' | 'weight';

const gramsOf = (quantity: number | null, unit: string | null, units: readonly UnitOut[]) => {
  if (quantity === null || unit === null) return null;
  const name = findUnit(units, unit)?.name;
  return isWeightUnit(name) ? quantity * GRAMS_PER[name] : null;
};

/**
 * What one batch weighs, in the backend's order (design 04, *Extra yields*): a yield in a weight unit;
 * else the measured weight, where the backend says a weight goes through it; else an extra yield in
 * a weight unit. Null otherwise: a volume or a count says nothing of weight.
 */
export function subRecipeSize(view: SizeFacts, units: readonly UnitOut[]): SubRecipeSize {
  const byYield = gramsOf(view.yield_quantity, view.yield_unit, units);
  const measured = view.targets_measured_weight ? view.measured_weight_g : null;
  const byExtra =
    view.extra_yields
      .map((extra) => gramsOf(extra.quantity, extra.unit, units))
      .find((grams) => grams !== null) ?? null;
  const words = [
    view.yield_text,
    byYield === null && measured !== null && view.measured_weight_text !== null
      ? `weighs ${view.measured_weight_text}`
      : null,
  ].filter((part) => part !== null);
  return {
    makes: words.length === 0 ? null : `makes ${words.join(' · ')}`,
    batchGrams: byYield ?? measured ?? byExtra,
    yieldUnit: view.yield_unit,
  };
}

/** Batches for no unit or a multiple ("x", "batch"), by weight (any other unit) otherwise. */
export function amountMode(unit: string | null): AmountMode {
  return unit === null || unit.trim() === '' || isMultiple(unit) ? 'batches' : 'weight';
}

/**
 * The number an amount says in the line's unit: "300", "1 1/2", "½", or "200 g" in g. Null for a
 * range, words or a blank, and for a multiple word that the sub-recipe's own yield is counted in
 * ("1 batch" of a recipe making 2 batches is half of it, not one whole recipe).
 */
function amountNumber(
  text: string,
  unit: string | null,
  size: SubRecipeSize | null,
  units: readonly UnitOut[],
): number | null {
  if (
    unit !== null &&
    isMultiple(unit) &&
    unitKey(unit) !== MULTIPLE &&
    unitKey(unit) !== '\u00d7' &&
    size !== null &&
    size.yieldUnit !== null &&
    isMultiple(size.yieldUnit)
  )
    return null;
  const [, number = '', word] = /^(.*?)\s*(\p{L}[\p{L}\s.]*)?$/u.exec(text.trim()) ?? [];
  if (word !== undefined) {
    const named = findUnit(units, word)?.name ?? (isMultiple(word) ? MULTIPLE : null);
    const own =
      unit === null ? null : (findUnit(units, unit)?.name ?? (isMultiple(unit) ? MULTIPLE : null));
    if (named === null || named !== own) return null;
  }
  if (number.trim() === '') return null;
  return portionFraction(number);
}

/** Grams to type: whole from 10 g up, else one decimal. */
const gramsText = (grams: number) =>
  String(grams >= 10 ? Math.round(grams) : Math.round(grams * 10) / 10);

/** Batches to type: a plain fraction where one fits ("1 1/2", "5/12"), else three decimals. */
function batchesText(batches: number): string {
  const whole = Math.floor(batches + 1e-9);
  const part = batches - whole;
  if (part < 1e-9) return String(whole);
  for (let bottom = 2; bottom <= 12; bottom++) {
    const top = Math.round(part * bottom);
    if (top > 0 && top < bottom && Math.abs(top / bottom - part) < 1e-9)
      return whole > 0 ? `${whole} ${top}/${bottom}` : `${top}/${bottom}`;
  }
  return String(Math.round(batches * 1000) / 1000);
}

const noWeight = (name: string, then: string) =>
  `${name} has no weight yet: give it one in its own recipe (More details, Weighs) to ${then}.`;

/**
 * The line's amount and unit once switched to `to`, converted through the batch's weight; or a
 * sentence saying what is missing for that. An empty amount switches as it is.
 */
export function switchAmount(
  text: string,
  unit: string | null,
  to: AmountMode,
  size: SizeState,
  name: string,
  units: readonly UnitOut[],
): { quantityText: string; unit: string } | { problem: string } {
  const target = to === 'weight' ? 'g' : MULTIPLE;
  const known = typeof size === 'object' ? size : null;
  // A weight of a recipe that has none would be refused on save: say so before, not after.
  if (to === 'weight' && known?.batchGrams === null)
    return { problem: noWeight(name, 'count it by weight') };
  if (text.trim() === '') return { quantityText: '', unit: target };
  if (to === 'batches' && unit !== null && !isWeightUnit(findUnit(units, unit)?.name)) {
    const label = findUnit(units, unit)?.label ?? unit;
    return {
      problem: `An amount in ${label} can’t be worked out in batches here: clear it to switch.`,
    };
  }
  const number = amountNumber(text, unit, known, units);
  if (number === null)
    return { problem: 'Type a single number to convert it, or clear the amount.' };
  if (size === 'loading')
    return { problem: `Still loading what ${name} makes: try again in a moment.` };
  if (size === 'unavailable')
    return { problem: `Couldn’t load what ${name} makes, so the amount can’t be converted.` };
  if (size.batchGrams === null)
    return { problem: noWeight(name, 'work out the batches, or clear the amount') };
  if (to === 'weight') return { quantityText: gramsText(number * size.batchGrams), unit: 'g' };
  const grams = number * GRAMS_PER[findUnit(units, unit ?? '')!.name as keyof typeof GRAMS_PER];
  return { quantityText: batchesText(grams / size.batchGrams), unit: MULTIPLE };
}

/** A weight to read: "300 g", "1.8 kg". */
const weightWords = (grams: number) =>
  grams >= 1000 ? `${Math.round(grams / 10) / 100} kg` : `${gramsText(grams)} g`;

/**
 * The line's amount the other way, read-only beside the switch: "= 300 g" for batches, "= ½ batch"
 * for a weight. Null where it cannot be worked out (no weight, a volume, a range, still loading).
 */
export function otherWay(
  text: string,
  unit: string | null,
  size: SizeState,
  units: readonly UnitOut[],
): string | null {
  if (typeof size !== 'object' || size.batchGrams === null || text.trim() === '') return null;
  const number = amountNumber(text, unit, size, units);
  if (number === null) return null;
  if (amountMode(unit) === 'batches') return `= ${weightWords(number * size.batchGrams)}`;
  const name = findUnit(units, unit ?? '')?.name;
  if (!isWeightUnit(name)) return null;
  const batches = (number * GRAMS_PER[name]) / size.batchGrams;
  return `= ${fractionText(batches)} ${batches > 1 + 1e-9 ? 'batches' : 'batch'}`;
}
