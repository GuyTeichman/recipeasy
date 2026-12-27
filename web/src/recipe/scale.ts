import type { DisplayPreference } from '../api/generated/recipeasy.schemas';

/** The units a target weight can be given in. */
export const WEIGHT_UNITS = ['g', 'kg', 'oz', 'lb'] as const;
export type WeightUnit = (typeof WEIGHT_UNITS)[number];

/**
 * Grams in one of each weight unit: the backend's own (an international pound is 453.59237 g). Milligrams
 * too, which a sub-recipe line may be in, though no target weight is offered in them.
 */
export const GRAMS_PER: Record<WeightUnit | 'mg', number> = {
  mg: 0.001,
  g: 1,
  kg: 1000,
  oz: 453.59237 / 16,
  lb: 453.59237,
};

/**
 * How a recipe is scaled: by a factor, to a target yield in the recipe's own yield unit, or to a
 * target weight, which the backend takes through the recipe's measured weight (#175).
 */
export type Scale =
  | { kind: 'factor'; value: number }
  /** `unit`: one of the recipe's extra yields' units (#257); none for its main yield. */
  | { kind: 'yield'; value: number; unit?: string }
  | { kind: 'weight'; value: number; unit: WeightUnit };

/** Whether a value is one of the weight units a target weight can be given in. */
export const isWeightUnit = (text: unknown): text is WeightUnit =>
  typeof text === 'string' && (WEIGHT_UNITS as readonly string[]).includes(text);

/**
 * What a target weight is measured against, in grams: the unscaled measured weight, when the backend
 * says a target weight goes through it (`targets_measured_weight`: weighed, and its yield is not a
 * weight by the backend's unit table, aliases and all). Null when it cannot be scaled to a weight.
 */
export function weightBase(
  measuredWeightG: number | null,
  targetsMeasuredWeight: boolean,
  factor: number,
): number | null {
  if (!targetsMeasuredWeight || measuredWeightG === null) return null;
  if (!(measuredWeightG > 0) || !(factor > 0)) return null;
  return measuredWeightG / factor;
}

/**
 * The scale a variant page reads its base at, to show the lines and steps the variant removed: the
 * variant's own factor (#190). A target yield or weight is the variant's; where the variant sets its
 * own yield or measured weight, the same target is another factor for the base. A factor, or no
 * scale, is kept as it is (one factor for both, and the URL the offline copy saved). Undefined while
 * the variant's factor is not known yet.
 */
export function baseScale(
  scale: Scale | null,
  variantFactor: number | undefined,
): Scale | null | undefined {
  if (scale === null || scale.kind === 'factor') return scale;
  return variantFactor === undefined ? undefined : { kind: 'factor', value: variantFactor };
}

// The backend refuses factors outside 1/1000..1000; checking here too keeps a typo off the network.
export const MAX_FACTOR = 1000;

/** A positive, finite number typed by a user ("1.5", "1,5"), or null. */
export function parseAmount(text: string): number | null {
  const trimmed = text.trim().replace(',', '.');
  if (!/^\d*\.?\d+$|^\d+\.$/.test(trimmed)) return null;
  const value = Number(trimmed);
  return Number.isFinite(value) && value > 0 ? value : null;
}

/** Whether a factor is within what the backend accepts. */
export function isFactorInRange(factor: number): boolean {
  return factor >= 1 / MAX_FACTOR && factor <= MAX_FACTOR;
}

/**
 * Whether a typed value can be sent for this kind of scale. A target yield is checked through the
 * factor it implies (target / unscaled yield, both in the recipe's yield unit) when that yield is
 * known; a target weight the same way, in grams against the unscaled measured weight (`base`).
 */
export function isValidScale(
  kind: Scale['kind'],
  value: number | null,
  base: number | null = null,
  unit: WeightUnit = 'g',
): value is number {
  if (value === null) return false;
  if (kind === 'factor') return isFactorInRange(value);
  const target = kind === 'weight' ? value * GRAMS_PER[unit] : value;
  return base === null || (base > 0 && isFactorInRange(target / base));
}

/** The scale in a page's search params (?factor=2, ?yield=36 or ?weight=1.5&weight_unit=kg); null for none or a bad value. */
export function scaleFromParams(params: URLSearchParams): Scale | null {
  const factor = parseAmount(params.get('factor') ?? '');
  if (isValidScale('factor', factor)) return { kind: 'factor', value: factor };
  // The unscaled yield is not known yet; the backend refuses a target too far off, shown inline.
  const target = parseAmount(params.get('yield') ?? '');
  const yieldUnit = params.get('yield_unit')?.trim();
  if (isValidScale('yield', target))
    return yieldUnit
      ? { kind: 'yield', value: target, unit: yieldUnit }
      : { kind: 'yield', value: target };
  const weight = parseAmount(params.get('weight') ?? '');
  const unit = params.get('weight_unit');
  if (isWeightUnit(unit) && isValidScale('weight', weight))
    return { kind: 'weight', value: weight, unit };
  return null;
}

/** Search params for a scale, keeping any other params; none for null (unscaled). */
export function scaleToParams(scale: Scale | null, current: URLSearchParams): URLSearchParams {
  const next = new URLSearchParams(current);
  next.delete('factor');
  next.delete('yield');
  next.delete('yield_unit');
  next.delete('weight');
  next.delete('weight_unit');
  if (scale !== null) next.set(scale.kind, String(scale.value));
  if (scale?.kind === 'weight') next.set('weight_unit', scale.unit);
  if (scale?.kind === 'yield' && scale.unit !== undefined) next.set('yield_unit', scale.unit);
  return next;
}

/** The view endpoint's query parameters for a scale. */
export type ScaleQuery = { factor?: number; yield_amount?: number; yield_unit?: string };

/** The view endpoint's query parameters for a scale: a target weight is a yield in a weight unit. */
export function scaleToQuery(scale: Scale | null): ScaleQuery {
  if (scale === null) return {};
  if (scale.kind === 'factor') return { factor: scale.value };
  if (scale.kind === 'weight') return { yield_amount: scale.value, yield_unit: scale.unit };
  return scale.unit === undefined
    ? { yield_amount: scale.value }
    : { yield_amount: scale.value, yield_unit: scale.unit };
}

/**
 * The view endpoint's full query, as the recipe page asks for it. The offline copy builds its URLs
 * with this too, so a saved view's URL is exactly the one the page will request.
 */
export function viewParams(
  scale: Scale | null,
  units: DisplayPreference,
): ScaleQuery & { units: DisplayPreference } {
  return { ...scaleToQuery(scale), units };
}
