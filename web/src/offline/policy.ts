import { DisplayPreference } from '../api/generated/recipeasy.schemas';
import { isValidScale, isWeightUnit, type Scale } from '../recipe/scale';

/**
 * What the offline copy keeps, decided on the device. Every recipe's default view (unscaled, in the
 * cook's units) is always kept; the pages the cook pinned or viewed recently also keep their photos
 * and the scale they were last viewed at. Pure: no storage, no network.
 */

/** A page of the offline copy: a recipe's id, or "recipeId/variantId" for a variant. */
export type PageKey = string;

/** Recently viewed pages kept beyond the default view; the least recently viewed goes first. */
export const RECENT_LIMIT = 10;
/** Pins are never evicted, so they are capped: with the recent pages, this bounds the photos kept. */
export const PIN_LIMIT = 20;
/** Recipes whose default view is kept; past it, the most recently changed (and every kept page's). */
export const RECIPE_LIMIT = 500;

export interface OfflineState {
  /** Pinned pages, in the order pinned. */
  pinned: PageKey[];
  /** Recently viewed pages, most recent first, at most RECENT_LIMIT. */
  recent: PageKey[];
  /** The last scale each kept page was viewed at; a page viewed only unscaled has none. */
  scales: Record<PageKey, Scale>;
  /** When the whole copy was last refreshed from the server (ms since the epoch), or never. */
  syncedAt: number | null;
  /** The units that refresh used: the default views are cached in them. */
  units: DisplayPreference | null;
  /** The last refresh ran out of storage, so the copy is incomplete. */
  storageFull: boolean;
}

export const EMPTY_STATE: OfflineState = {
  pinned: [],
  recent: [],
  scales: {},
  syncedAt: null,
  units: null,
  storageFull: false,
};

export function pageKey(recipeId: string, variantId?: string): PageKey {
  return variantId === undefined ? recipeId : `${recipeId}/${variantId}`;
}

/** The recipe a page belongs to, and its variant if it is one. */
export function splitKey(key: PageKey): { recipeId: string; variantId?: string } {
  const [recipeId = '', variantId] = key.split('/');
  return variantId === undefined ? { recipeId } : { recipeId, variantId };
}

/** Pinned pages, then recent ones, each once. */
export function keptPages(state: OfflineState): PageKey[] {
  return [...new Set([...state.pinned, ...state.recent])];
}

export function isKept(state: OfflineState, key: PageKey): boolean {
  return state.pinned.includes(key) || state.recent.includes(key);
}

/** Only kept pages keep a scale: an evicted page's goes with it. */
function withKeptScales(state: OfflineState): OfflineState {
  const scales = Object.fromEntries(
    Object.entries(state.scales).filter(([key]) => isKept(state, key)),
  );
  return { ...state, scales };
}

/**
 * The cook viewed a page (at `scale`, or unscaled): it becomes the most recent, evicting the least
 * recent past the limit. Its last scale is remembered; viewing it unscaled keeps the one it had,
 * since the unscaled view is always kept anyway.
 */
export function recordView(state: OfflineState, key: PageKey, scale: Scale | null): OfflineState {
  const recent = [key, ...state.recent.filter((k) => k !== key)].slice(0, RECENT_LIMIT);
  const scales = scale === null ? state.scales : { ...state.scales, [key]: scale };
  return withKeptScales({ ...state, recent, scales });
}

/** Pin or unpin a page. Past PIN_LIMIT a pin is refused: the same state comes back. */
export function togglePin(state: OfflineState, key: PageKey): OfflineState {
  if (state.pinned.includes(key)) {
    return withKeptScales({ ...state, pinned: state.pinned.filter((k) => k !== key) });
  }
  if (state.pinned.length >= PIN_LIMIT) return state;
  return { ...state, pinned: [...state.pinned, key] };
}

/**
 * Forget pages whose recipe or variant no longer exists. `variants` holds each recipe's variant ids
 * where its list was read; a recipe missing from it keeps its variant pages until a refresh reads it.
 */
export function pruneDeleted(
  state: OfflineState,
  recipes: ReadonlySet<string>,
  variants: ReadonlyMap<string, ReadonlySet<string>>,
): OfflineState {
  const exists = (key: PageKey) => {
    const { recipeId, variantId } = splitKey(key);
    if (!recipes.has(recipeId)) return false;
    if (variantId === undefined) return true;
    return variants.get(recipeId)?.has(variantId) ?? true;
  };
  return withKeptScales({
    ...state,
    pinned: state.pinned.filter(exists),
    recent: state.recent.filter(exists),
  });
}

/**
 * The recipes whose default view the copy keeps, in the order to fetch them: those with a kept page
 * first, then the most recently changed, up to `limit` (kept ones always, even past it).
 */
export function pickRecipes<T extends { id: string; updated_at: string }>(
  recipes: readonly T[],
  kept: readonly PageKey[],
  limit = RECIPE_LIMIT,
): T[] {
  const keptIds = new Set(kept.map((key) => splitKey(key).recipeId));
  const byRecency = [...recipes].sort((a, b) => b.updated_at.localeCompare(a.updated_at));
  const first = byRecency.filter((r) => keptIds.has(r.id));
  const rest = byRecency
    .filter((r) => !keptIds.has(r.id))
    .slice(0, Math.max(0, limit - first.length));
  return [...first, ...rest];
}

/** "just now", "5 min ago", "3 h ago", "2 days ago": how old the offline copy is. */
export function savedAgo(savedAt: number, now: number): string {
  const minutes = Math.floor((now - savedAt) / 60_000);
  if (minutes < 1) return 'just now';
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.floor(hours / 24);
  return days === 1 ? '1 day ago' : `${days} days ago`;
}

const isStringArray = (value: unknown): value is string[] =>
  Array.isArray(value) && value.every((item) => typeof item === 'string');

function parseScale(value: unknown): Scale | null {
  const {
    kind,
    value: amount,
    unit,
  } = (value ?? {}) as { kind?: unknown; value?: unknown; unit?: unknown };
  if (typeof amount !== 'number') return null;
  if (kind === 'weight') {
    return isWeightUnit(unit) && isValidScale(kind, amount) ? { kind, value: amount, unit } : null;
  }
  if (kind !== 'factor' && kind !== 'yield') return null;
  if (!isValidScale(kind, amount)) return null;
  // A target in an extra yield (#257) keeps its unit; one that is not a short text is dropped, never
  // read as a target in the main yield.
  if (kind === 'yield' && unit !== undefined) {
    return typeof unit === 'string' && unit.trim() !== '' && unit.length <= 200
      ? { kind, value: amount, unit }
      : null;
  }
  return { kind, value: amount };
}

/** A stored state, checked field by field; anything unreadable is the empty state. */
export function parseState(raw: string | null): OfflineState {
  if (raw === null) return EMPTY_STATE;
  let data: unknown;
  try {
    data = JSON.parse(raw);
  } catch {
    return EMPTY_STATE;
  }
  const d = (data ?? {}) as Record<string, unknown>;
  if (!isStringArray(d.pinned) || !isStringArray(d.recent)) return EMPTY_STATE;
  const scales: Record<PageKey, Scale> = {};
  for (const [key, value] of Object.entries((d.scales ?? {}) as Record<string, unknown>)) {
    const scale = parseScale(value);
    if (scale !== null) scales[key] = scale;
  }
  const units = Object.values(DisplayPreference).includes(d.units as DisplayPreference)
    ? (d.units as DisplayPreference)
    : null;
  return {
    pinned: d.pinned.slice(0, PIN_LIMIT),
    recent: d.recent.slice(0, RECENT_LIMIT),
    scales,
    syncedAt: typeof d.syncedAt === 'number' ? d.syncedAt : null,
    units,
    storageFull: d.storageFull === true,
  };
}
