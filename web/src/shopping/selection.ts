import { useMemo, useSyncExternalStore } from 'react';
import type { CombinedShoppingListIn, DisplayPreference } from '../api/generated/recipeasy.schemas';
import { isValidScale, isWeightUnit, parseAmount, type Scale, scaleToQuery } from '../recipe/scale';

/**
 * The recipes chosen for one shopping list, each with its own variant and scale. Nothing is stored
 * on the server: the list lives in the page URL (`?r=…&r=…`, so it can be bookmarked or shared),
 * and the last one is remembered in this browser, so the header link opens it, with its count, and a
 * recipe's "Add to list" adds to it.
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

/** The list of this visit, while the browser keeps nothing (storage is off or full). */
let unsaved: Chosen[] | null = null;
/** Whether the list was changed off its page (`changedOffPage`). */
let offPage = false;
const listeners = new Set<() => void>();

function emit() {
  for (const listener of listeners) listener();
}

window.addEventListener('storage', ({ key }) => {
  if (key !== CHOSEN_KEY && key !== null) return;
  offPage = true;
  emit();
});

/** The list remembered in this browser; empty when none is, or it cannot be read. */
export function loadChosen(): Chosen[] {
  if (unsaved !== null) return unsaved;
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
    unsaved = null;
  } catch {
    unsaved = chosen;
  }
  offPage = false;
  emit();
}

/** Forget the list on this device: another account, or nobody, uses it now (#47). */
export function forgetChosen(): void {
  unsaved = null;
  try {
    localStorage.removeItem(CHOSEN_KEY);
  } catch {
    // Nothing stored.
  }
  emit();
}

/**
 * Whether the remembered list was changed off the list's page since that last showed it: from a
 * recipe's page, or in another tab. The list in that page's address is then out of date (#390).
 */
export const changedOffPage = (): boolean => offPage;

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
};
const rememberedKey = () => JSON.stringify(loadChosen().map(encodeChosen));

/** The remembered list, kept current as it changes here or in another tab. */
export function useChosen(): Chosen[] {
  const key = useSyncExternalStore(subscribe, rememberedKey);
  return useMemo(() => read(JSON.parse(key) as unknown[]), [key]);
}

/** A recipe added to the list from its own page, and how many copies like it were there before. */
export interface AddedCopy {
  one: Chosen;
  before: number;
}

const copiesOf = (one: Chosen, chosen: Chosen[]) =>
  chosen.filter((other) => encodeChosen(other) === encodeChosen(one)).length;

/** Whether an added copy is on this list still, at the scale it was added at. */
export const isStillOn = ({ one, before }: AddedCopy, chosen: Chosen[]): boolean =>
  copiesOf(one, chosen) > before;

/** Add a recipe to the remembered list; null when it is full. */
export function addToList(one: Chosen): AddedCopy | null {
  const chosen = loadChosen();
  const next = addChosen(chosen, one);
  if (next === chosen) return null;
  saveChosen(next);
  offPage = true;
  return { one, before: copiesOf(one, chosen) };
}

/** Take an added copy off the remembered list, unless it has gone, or was rescaled there, since. */
export function undoAdd(added: AddedCopy): void {
  const chosen = loadChosen();
  if (!isStillOn(added, chosen)) return;
  const at = chosen.findLastIndex((other) => encodeChosen(other) === encodeChosen(added.one));
  saveChosen(chosen.filter((_, index) => index !== at));
  offPage = true;
}

/** The page path for a list: /shopping-list?r=…&r=… */
export function listPath(chosen: Chosen[]): string {
  const params = chosenToParams(chosen, new URLSearchParams()).toString();
  return params ? `/shopping-list?${params}` : '/shopping-list';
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
