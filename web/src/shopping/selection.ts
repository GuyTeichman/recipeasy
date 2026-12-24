import type { CombinedShoppingListIn, DisplayPreference } from '../api/generated/recipeasy.schemas';
import { isValidScale, isWeightUnit, parseAmount, type Scale, scaleToQuery } from '../recipe/scale';

/**
 * The recipes chosen for one shopping list, each with its own variant and scale. Nothing is stored
 * on the server: the list lives in the page URL (`?r=…&r=…`, so it can be bookmarked or shared),
 * and the last one is remembered in this browser, so the header link and a recipe's "Add to
 * shopping list" carry on from it.
 */
export type Chosen = { recipeId: string; variantId: string | null; scale: Scale | null };

/** The most recipes one list takes; the backend refuses more. */
export const MAX_CHOSEN = 30;

export const CHOSEN_KEY = 'recipeasy.shopping';

const ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
// "_" separates the parts: search params keep it as it is ("~" would become %7E), and no id or number holds one.
// A yield's unit may, so it comes last.
const SEP = '_';

/**
 * One chosen recipe as a URL value: its id, then its variant's, then "x1.5" (a factor), "y36" (a
 * yield) or "w1.5kg" (a target weight, #175). A yield in one of the extra yields' units is followed
 * by that unit, last: "y36_ucupcakes" (#342).
 */
export function encodeChosen(chosen: Chosen): string {
  const parts = [chosen.recipeId];
  if (chosen.variantId !== null) parts.push(chosen.variantId);
  if (chosen.scale !== null) {
    const { scale } = chosen;
    parts.push(
      scale.kind === 'weight'
        ? `w${scale.value}${scale.unit}`
        : `${scale.kind === 'factor' ? 'x' : 'y'}${scale.value}`,
    );
    if (scale.kind === 'yield' && scale.unit !== undefined) parts.push(`u${scale.unit}`);
  }
  return parts.join(SEP);
}

/** One chosen recipe from its URL value; null for anything it cannot read, never a guess. */
export function decodeChosen(text: string): Chosen | null {
  // A yield's unit is the cook's own words, so it may hold anything: all that is left is the unit.
  const withUnit = /^(.*?_y[\d.]+)_u(.*)$/s.exec(text);
  const yieldUnit = withUnit?.[2]?.trim();
  if (yieldUnit === '') return null;
  const [recipeId, ...rest] = (withUnit?.[1] ?? text).split(SEP);
  if (recipeId === undefined || !ID.test(recipeId)) return null;
  let variantId: string | null = null;
  let scale: Scale | null = null;
  for (const part of rest) {
    if (ID.test(part) && variantId === null && scale === null) {
      variantId = part;
      continue;
    }
    const weight = /^w(.+?)(g|kg|oz|lb)$/.exec(part);
    if (weight !== null) {
      const amount = parseAmount(weight[1] ?? '');
      const unit = weight[2];
      if (scale !== null || !isWeightUnit(unit) || !isValidScale('weight', amount)) return null;
      scale = { kind: 'weight', value: amount, unit };
      continue;
    }
    const kind = part[0] === 'x' ? 'factor' : part[0] === 'y' ? 'yield' : null;
    const value = parseAmount(part.slice(1));
    if (kind === null || scale !== null || !isValidScale(kind, value)) return null;
    scale =
      kind === 'yield' && yieldUnit !== undefined
        ? { kind, value, unit: yieldUnit }
        : { kind, value };
  }
  return { recipeId, variantId, scale };
}

/** The chosen recipes in a page's search params, in order; unreadable ones are left out. */
export function chosenFromParams(params: URLSearchParams): Chosen[] {
  return read(params.getAll('r'));
}

/** Search params holding the chosen recipes, keeping any other params. */
export function chosenToParams(chosen: Chosen[], current: URLSearchParams): URLSearchParams {
  const next = new URLSearchParams(current);
  next.delete('r');
  for (const one of chosen) next.append('r', encodeChosen(one));
  return next;
}

function read(values: unknown[]): Chosen[] {
  return values
    .map((value) => (typeof value === 'string' ? decodeChosen(value) : null))
    .filter((chosen) => chosen !== null)
    .slice(0, MAX_CHOSEN);
}

/** The list with `added` at its end; the same list when it is full. A recipe may be on it twice. */
export function addChosen(chosen: Chosen[], added: Chosen): Chosen[] {
  return chosen.length >= MAX_CHOSEN ? chosen : [...chosen, added];
}

/** The list remembered in this browser; empty when none is, or it cannot be read. */
export function loadChosen(): Chosen[] {
  try {
    const stored: unknown = JSON.parse(localStorage.getItem(CHOSEN_KEY) ?? '[]');
    return Array.isArray(stored) ? read(stored) : [];
  } catch {
    // Unreadable, or storage is off: start from an empty list.
    return [];
  }
}

/** Remember the list in this browser. */
export function saveChosen(chosen: Chosen[]): void {
  try {
    localStorage.setItem(CHOSEN_KEY, JSON.stringify(chosen.map(encodeChosen)));
  } catch {
    // Not remembered; the URL still holds it.
  }
}

/** The page path for a list: /shopping-list?r=…&r=… */
export function listPath(chosen: Chosen[]): string {
  const params = chosenToParams(chosen, new URLSearchParams()).toString();
  return params ? `/shopping-list?${params}` : '/shopping-list';
}

/** The path that adds a recipe to the remembered (or current) list: the list page reads `add`. */
export function addPath(added: Chosen): string {
  return `/shopping-list?${new URLSearchParams({ add: encodeChosen(added) })}`;
}

/** The request for a list across the chosen recipes. */
export function toRequest(chosen: Chosen[], units: DisplayPreference): CombinedShoppingListIn {
  return {
    recipes: chosen.map((one) => ({
      recipe_id: one.recipeId,
      variant_id: one.variantId,
      ...scaleToQuery(one.scale),
    })),
    units,
  };
}
