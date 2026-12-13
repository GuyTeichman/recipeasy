/** How a recipe is scaled: by a factor, or to a target yield in the recipe's own yield unit. */
export type Scale = { kind: 'factor'; value: number } | { kind: 'yield'; value: number };

// The backend refuses factors outside 1/1000..1000; checking here too keeps a typo off the network.
export const MAX_FACTOR = 1000;

/** A positive, finite number typed by a user ("1.5", "1,5"), or null. */
export function parseAmount(text: string): number | null {
  const trimmed = text.trim().replace(',', '.');
  if (!/^\d*\.?\d+$|^\d+\.$/.test(trimmed)) return null;
  const value = Number(trimmed);
  return Number.isFinite(value) && value > 0 ? value : null;
}

/** Whether a typed value can be sent for this kind of scale. */
export function isValidScale(kind: Scale['kind'], value: number | null): value is number {
  if (value === null) return false;
  return kind === 'yield' || (value >= 1 / MAX_FACTOR && value <= MAX_FACTOR);
}

/** The scale in a page's search params (?factor=2 or ?yield=36); null for none or a bad value. */
export function scaleFromParams(params: URLSearchParams): Scale | null {
  const factor = parseAmount(params.get('factor') ?? '');
  if (isValidScale('factor', factor)) return { kind: 'factor', value: factor };
  const target = parseAmount(params.get('yield') ?? '');
  if (isValidScale('yield', target)) return { kind: 'yield', value: target };
  return null;
}

/** Search params for a scale, keeping any other params; none for null (unscaled). */
export function scaleToParams(scale: Scale | null, current: URLSearchParams): URLSearchParams {
  const next = new URLSearchParams(current);
  next.delete('factor');
  next.delete('yield');
  if (scale !== null) next.set(scale.kind, String(scale.value));
  return next;
}

/** The view endpoint's query parameters for a scale. */
export function scaleToQuery(scale: Scale | null): { factor?: number; yield_amount?: number } {
  if (scale === null) return {};
  return scale.kind === 'factor' ? { factor: scale.value } : { yield_amount: scale.value };
}
