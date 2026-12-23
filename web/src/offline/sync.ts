import {
  getGetRecipeUrl,
  getGetVariantUrl,
  getGetShelfLayoutSettingUrl,
  getGetDerivedTagGuideUrl,
  getListAllVariantsUrl,
  getListIngredientsUrl,
  getListUnitsUrl,
  getListRecipesUrl,
  getListTagsUrl,
  getListVariantsUrl,
  getViewRecipeUrl,
  getViewVariantUrl,
} from '../api/generated/recipeasy';
import type {
  DisplayPreference,
  LineView,
  RecipeSummaryOut,
  RecipeView,
  StepView,
  VariantSummaryOut,
} from '../api/generated/recipeasy.schemas';
import { baseScale, type Scale, viewParams } from '../recipe/scale';
import { pageKey, pickRecipes, type OfflineState, type PageKey, splitKey } from './policy';
import { isGatewayError, OFFLINE_HEADER, SYNC_HEADER } from './swFetch';

/**
 * Filling the offline copy: fetching what the policy keeps into the cache the service worker
 * answers from, and deleting what it no longer keeps. Runs in the page, with the app's own URLs.
 */

export interface SyncDeps {
  fetch: (url: string, init?: RequestInit) => Promise<Response>;
  cache: Cache;
  units: DisplayPreference;
  state: OfflineState;
}

/** What a full refresh learned, for the caller to fold into the state it holds by then. */
export interface SyncResult {
  /** Every recipe on the server; null when the run stopped before the views were all in. */
  recipeIds: Set<string> | null;
  /** Each recipe's variant ids, where its list was read. */
  variantIds: Map<string, Set<string>>;
  storageFull: boolean;
}

/** The server could not be reached, or answered from the offline copy itself: stop, delete nothing. */
export class Unreachable extends Error {}

const isQuotaError = (error: unknown) =>
  error instanceof DOMException && error.name === 'QuotaExceededError';

/** The path and query a cache key stands for. */
const pathOf = (request: Request) => {
  const url = new URL(request.url);
  return url.pathname + url.search;
};

/** The recipe a saved path belongs to; null for the recipe list. */
const recipeIdOf = (path: string) => /^\/api\/recipes\/([^/?]+)/.exec(path)?.[1] ?? null;

/** A photo, or a view at a scale: kept only for recently viewed pages. */
const isExtra = (path: string) =>
  /\/photos?(\/|\?|$)/.test(path) || /[?&](factor|yield_amount)=/.test(path);

const defaultView = (recipeId: string, units: DisplayPreference) =>
  getViewRecipeUrl(recipeId, viewParams(null, units));

/**
 * The URLs a page asks for at a scale, as the page asks for them. A variant page reads its variant
 * first, then its base at the variant's factor (#190), which `read` gives from the variant's view
 * (fetched, or saved); with none, only the variant's URL.
 */
async function scaledUrls(
  key: PageKey,
  scale: Scale,
  units: DisplayPreference,
  read: (url: string) => Promise<Pick<RecipeView, 'factor'> | null | undefined>,
): Promise<string[]> {
  const { recipeId, variantId } = splitKey(key);
  if (variantId === undefined) return [getViewRecipeUrl(recipeId, viewParams(scale, units))];
  const variant = getViewVariantUrl(recipeId, variantId, viewParams(scale, units));
  const forBase = baseScale(scale, (await read(variant))?.factor);
  if (forBase === undefined) return [variant];
  return [variant, getViewRecipeUrl(recipeId, viewParams(forBase, units))];
}

/** The default view a page's photos are read from. */
function pageView(key: PageKey, units: DisplayPreference): string {
  const { recipeId, variantId } = splitKey(key);
  return variantId === undefined
    ? defaultView(recipeId, units)
    : getViewVariantUrl(recipeId, variantId, viewParams(null, units));
}

/** Every photo a view shows: the recipe's, its steps', and those of the sub-recipes it opens. */
export function photoUrls(view: Pick<RecipeView, 'photo_url' | 'lines' | 'steps'>): string[] {
  const urls = new Set<string>();
  if (view.photo_url) urls.add(view.photo_url);
  const walk = (lines: LineView[], steps: StepView[]) => {
    for (const step of steps) for (const photo of step.photos) urls.add(photo.url);
    for (const line of lines)
      if (line.sub_recipe) walk(line.sub_recipe.lines, line.sub_recipe.steps);
  };
  walk(view.lines, view.steps);
  return [...urls];
}

class Fetcher {
  /** Every path the copy should hold after this run. */
  readonly wanted = new Set<string>();
  private readonly deps: SyncDeps;

  constructor(deps: SyncDeps) {
    this.deps = deps;
  }

  /**
   * Fetch a URL and save it. Returns its JSON, or null for a refusal (4xx: gone, so not kept, and
   * deleted at once). A server error keeps whatever copy there was. A network failure stops the run.
   * The worker passes these straight to the network: a slow server is waited for, not answered from
   * the copy being refreshed.
   */
  async keep<T>(url: string, parse = true): Promise<T | null> {
    let response: Response;
    try {
      response = await this.deps.fetch(url, { headers: { [SYNC_HEADER]: '1' } });
    } catch {
      throw new Unreachable();
    }
    if (response.headers.has(OFFLINE_HEADER) || isGatewayError(response)) throw new Unreachable();
    // Signed out (#47): stop, never taking the refusal for "gone" and pruning the copy by it.
    if (response.status === 401) throw new Unreachable();
    if (response.status >= 500) {
      this.wanted.add(url);
      return null;
    }
    if (!response.ok) {
      await this.deps.cache.delete(url);
      return null;
    }
    this.wanted.add(url);
    const body = parse ? ((await response.clone().json()) as T) : null;
    await this.deps.cache.put(url, response);
    return body;
  }

  /** A photo: its URL names the stored file, so one already saved is not fetched again. */
  async keepPhoto(url: string): Promise<void> {
    this.wanted.add(url);
    if ((await this.deps.cache.match(url)) !== undefined) return;
    await this.keep(url, false);
  }

  /** A kept page's views at its scale; a variant's first, so its base is read at its factor. */
  async keepScaled(key: PageKey, scale: Scale, units: DisplayPreference) {
    const kept = new Set<string>();
    // A server error keeps the saved variant view, so its factor still names the base to keep.
    const read = async (url: string) => {
      kept.add(url);
      return (await this.keep<RecipeView>(url)) ?? (await savedJson(this.deps.cache, url));
    };
    for (const url of await scaledUrls(key, scale, units, read)) {
      if (!kept.has(url)) await this.keep(url);
    }
  }

  /** The variant page's own data, and its default view. */
  async keepVariant(recipeId: string, variantId: string) {
    await this.keep(getGetVariantUrl(recipeId, variantId));
    return this.keep<RecipeView>(
      getViewVariantUrl(recipeId, variantId, viewParams(null, this.deps.units)),
    );
  }
}

/** A saved view, if the copy has it: a variant's gives the factor its base was saved at (#190). */
async function savedJson(cache: Cache, url: string): Promise<RecipeView | undefined> {
  const saved = await cache.match(url);
  return saved ? ((await saved.json()) as RecipeView) : undefined;
}

/** The saved default view a kept page's photos are read from, if the copy has it. */
async function savedView(cache: Cache, key: PageKey, units: DisplayPreference) {
  const saved = await cache.match(pageView(key, units));
  return saved ? ((await saved.json()) as RecipeView) : undefined;
}

/**
 * Photos to keep for the kept pages, from the default views fetched this run; a page whose view
 * the server failed on this time keeps the photos of its saved one.
 */
async function keepPhotos(
  fetcher: Fetcher,
  cache: Cache,
  views: ReadonlyMap<string, RecipeView>,
  keys: readonly PageKey[],
  units: DisplayPreference,
): Promise<boolean> {
  const urls = new Set<string>();
  for (const key of keys) {
    const view = views.get(pageView(key, units)) ?? (await savedView(cache, key, units));
    if (view) for (const url of photoUrls(view)) urls.add(url);
  }
  // Every wanted photo is marked first, so storage running out deletes none already saved.
  for (const url of urls) fetcher.wanted.add(url);
  try {
    for (const url of urls) await fetcher.keepPhoto(url);
  } catch (error) {
    if (isQuotaError(error)) return true;
    throw error;
  }
  return false;
}

/** Delete every saved path `keep` refuses. */
async function prune(cache: Cache, keep: (path: string) => boolean) {
  for (const request of await cache.keys()) {
    if (!keep(pathOf(request))) await cache.delete(request);
  }
}

/**
 * Refresh the whole copy: the recipe list and its variants; every recipe's default view, variant list and variants
 * (up to the policy's limit); the kept pages' scaled views and photos. Then delete everything else,
 * which drops deleted recipes. Stops without deleting anything if the server goes out of reach, or
 * if storage runs out before the views are in; out of storage among the photos, it keeps the views.
 */
export async function syncAll(deps: SyncDeps): Promise<SyncResult> {
  const { units, state } = deps;
  const fetcher = new Fetcher(deps);
  const kept = state.recent;
  const views = new Map<string, RecipeView>();
  const variantIds = new Map<string, Set<string>>();
  let recipes: RecipeSummaryOut[] | null = null;
  try {
    const list = await fetcher.keep<RecipeSummaryOut[]>(getListRecipesUrl());
    if (list === null) throw new Unreachable();
    recipes = list;
    // The variants the recipe list shows beside the recipes (#283), and its shelves (#285).
    await fetcher.keep(getListAllVariantsUrl());
    await fetcher.keep(getListTagsUrl());
    await fetcher.keep(getGetShelfLayoutSettingUrl());
    for (const recipe of pickRecipes(recipes, kept)) {
      const url = defaultView(recipe.id, units);
      const view = await fetcher.keep<RecipeView>(url);
      if (view) views.set(url, view);
      // The recipe as stored, which an edit made offline starts its draft from (#106).
      await fetcher.keep(getGetRecipeUrl(recipe.id));
      const variants = await fetcher.keep<VariantSummaryOut[]>(getListVariantsUrl(recipe.id));
      if (variants !== null) {
        variantIds.set(recipe.id, new Set(variants.map((v) => v.id)));
        for (const variant of variants) {
          if (variant.status === 'unreadable') continue;
          const variantView = await fetcher.keepVariant(recipe.id, variant.id);
          if (variantView) views.set(pageView(pageKey(recipe.id, variant.id), units), variantView);
        }
      }
    }
    for (const key of kept) {
      const scale = state.scales[key];
      if (scale) await fetcher.keepScaled(key, scale, units);
    }
    // The names of the diet and allergen tags every view carries (#338).
    await fetcher.keep(getGetDerivedTagGuideUrl());
    // What the recipe form picks from while editing a draft offline (#106).
    await fetcher.keep(getListIngredientsUrl());
    await fetcher.keep(getListUnitsUrl());
  } catch (error) {
    if (isQuotaError(error)) {
      // The views are not all in, so only what is certainly unwanted goes: recipes the server no
      // longer has, and the photos and scaled views of pages no longer kept. That frees room for
      // the next refresh, which would otherwise hit the same wall.
      if (recipes !== null) {
        const ids = new Set(recipes.map((r) => r.id));
        await prune(deps.cache, (path) => {
          const id = recipeIdOf(path);
          return id === null || ids.has(id);
        });
      }
      await pruneExtras(deps.cache, state, units);
      return { recipeIds: null, variantIds, storageFull: true };
    }
    throw error;
  }
  const storageFull = await keepPhotos(fetcher, deps.cache, views, kept, units);
  await prune(deps.cache, (path) => fetcher.wanted.has(path));
  return { recipeIds: new Set(recipes.map((r) => r.id)), variantIds, storageFull };
}

/**
 * Save one page the cook just viewed: its default view, its scaled view and its photos.
 * Then drop the scaled views and photos of pages no longer kept, so recent pages stay bounded
 * between full refreshes. A network failure stops it; nothing is deleted then.
 */
export async function savePage(deps: SyncDeps, key: PageKey): Promise<{ storageFull: boolean }> {
  const { units, state } = deps;
  const fetcher = new Fetcher(deps);
  const { recipeId, variantId } = splitKey(key);
  const views = new Map<string, RecipeView>();
  try {
    const base = await fetcher.keep<RecipeView>(defaultView(recipeId, units));
    if (base) views.set(defaultView(recipeId, units), base);
    await fetcher.keep(getGetRecipeUrl(recipeId));
    if (variantId !== undefined) {
      await fetcher.keep(getListVariantsUrl(recipeId));
      const view = await fetcher.keepVariant(recipeId, variantId);
      if (view) views.set(pageView(key, units), view);
    }
    const scale = state.scales[key];
    if (scale) await fetcher.keepScaled(key, scale, units);
  } catch (error) {
    if (isQuotaError(error)) return { storageFull: true };
    throw error;
  }
  const storageFull = await keepPhotos(fetcher, deps.cache, views, [key], units);
  await pruneExtras(deps.cache, state, units);
  return { storageFull };
}

/**
 * Delete saved photos and scaled views no kept page uses. The kept pages' photos are read from
 * their saved default views, so this needs no network.
 */
export async function pruneExtras(cache: Cache, state: OfflineState, units: DisplayPreference) {
  const wanted = new Set<string>();
  for (const key of state.recent) {
    const scale = state.scales[key];
    if (scale)
      for (const url of await scaledUrls(key, scale, units, (url) => savedJson(cache, url)))
        wanted.add(url);
    const saved = await savedView(cache, key, units);
    if (saved) for (const url of photoUrls(saved)) wanted.add(url);
  }
  await prune(cache, (path) => !isExtra(path) || wanted.has(path));
}
