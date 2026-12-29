/**
 * How the service worker answers the API while the server may be out of reach. Shared by the worker
 * (src/sw.ts) and the page; uses only Request, Response and Cache, which both have.
 */

/**
 * The version of what the offline copy holds. Raise it by hand when an API answer the copy keeps
 * (`OFFLINE_PATHS`) changes so that a page would misread an old one: a field removed, renamed or of
 * another meaning, or a new one a page cannot do without. The old copy is then dropped when the new
 * worker takes over, and filled again from the server. (e2e/test_offline_draft.py names it too.)
 */
const OFFLINE_CACHE_VERSION = 2;
const OFFLINE_CACHE_PREFIX = 'recipeasy-offline-v';
/** The one cache the offline copy lives in. */
export const OFFLINE_CACHE = `${OFFLINE_CACHE_PREFIX}${OFFLINE_CACHE_VERSION}`;
/**
 * The photos kept on this device when the cook chose to keep them all (#412), apart from the copy:
 * its name does not start with the copy's prefix, so a new version of the copy never drops them
 * (their URLs name their stored files, so no change to the API's answers touches them).
 */
export const PHOTO_CACHE = 'recipeasy-photos-v1';
/** Set on a response answered from the offline copy, so the page knows the server was not reached. */
export const OFFLINE_HEADER = 'X-Recipeasy-Offline';
/** How long the network gets before a saved copy is shown instead; the network still finishes. */
export const NETWORK_TIMEOUT_MS = 6000;
/**
 * Sent by the page's own refresh of the copy, and by an editor that must start from what the server
 * has now: the worker passes it straight to the network, with no timeout and no fallback, so a slow
 * server is waited for instead of answered from the old copy.
 */
export const SYNC_HEADER = 'X-Recipeasy-Sync';

/**
 * The API paths the offline copy may hold: recipes, their views, variants and photos, the list of
 * every variant the recipe list shows (#283), the tags and shelf layout its shelves are built from
 * (#285), the names of the diet and allergen tags (#338), and the ingredient and unit lists a draft's form
 * picks from offline (#106). Never imports
 * (their originals stay on the server), an ingredient's own page, other settings or search.
 */
const OFFLINE_PATHS =
  /^\/api\/(recipes(\/|$)|variants$|tags$|derived-tags$|settings\/shelves$|ingredients$|units$)/;

export function isOfflinePath(pathname: string): boolean {
  return OFFLINE_PATHS.test(pathname);
}

/**
 * A recipe's, a variant's or a step's photo at a versioned URL (`?v=<stored name>`): the only
 * answers the photo store holds and answers from. A stored name is random and new with every upload,
 * so the views link a new URL once a photo is replaced.
 */
const KEPT_PHOTO_PATH =
  /^\/api\/recipes\/[^/]+\/(photo|variants\/[^/]+\/photo|steps\/[^/]+\/photos\/[^/]+)$/;

export function isKeptPhotoUrl(url: URL): boolean {
  return KEPT_PHOTO_PATH.test(url.pathname) && url.searchParams.has('v');
}

/**
 * Whether this answer says the server behind a proxy (`tailscale serve`) is down, rather than being
 * the app's own. The app has 502s and 503s of its own, for a model that is busy or out of reach, but
 * always in JSON, which a proxy's are not.
 */
export function isGatewayError(response: Response): boolean {
  const json = (response.headers.get('content-type') ?? '').toLowerCase().includes('json');
  return [502, 503, 504].includes(response.status) && !json;
}

/** Delete the offline copies other versions left; the app shell's caches are Workbox's to clean. */
export async function deleteOldCaches(
  storage: Pick<CacheStorage, 'keys' | 'delete'>,
): Promise<void> {
  const old = (await storage.keys()).filter(
    (name) => name.startsWith(OFFLINE_CACHE_PREFIX) && name !== OFFLINE_CACHE,
  );
  await Promise.all(old.map((name) => storage.delete(name)));
}

interface Deps {
  fetch: (request: Request) => Promise<Response>;
  cache: () => Promise<Cache>;
  timeoutMs?: number;
  /** Keeps the worker alive until a late refresh of the copy is written. */
  waitUntil?: (work: Promise<unknown>) => void;
}

/** A saved response, marked as answered offline. */
function markedOffline(saved: Response): Response {
  const headers = new Headers(saved.headers);
  headers.set(OFFLINE_HEADER, '1');
  return new Response(saved.body, { status: saved.status, statusText: saved.statusText, headers });
}

/**
 * Network first. A fresh answer also refreshes the saved copy, but only of a URL the page chose to
 * keep, so the copy never grows here. With no network (or none within the timeout, or a proxy's word
 * that the server is down), the saved copy answers, marked; with no saved copy either, a network
 * error or the proxy's answer, as if there were no worker. A recipe the server says is gone (404,
 * 410) leaves the copy at once.
 */
export async function networkThenCache(request: Request, deps: Deps): Promise<Response> {
  const keepFresh = async (response: Response) => {
    const cache = await deps.cache();
    if (response.status === 404 || response.status === 410) await cache.delete(request);
    else if (response.status === 200 && (await cache.match(request)) !== undefined) {
      await cache.put(request, response);
    }
  };
  const saved = async () => {
    const match = await (await deps.cache()).match(request);
    return match === undefined ? undefined : markedOffline(match);
  };

  if (request.headers.has(SYNC_HEADER)) return deps.fetch(request);
  const network = deps.fetch(request);
  // A late answer still refreshes the copy, whoever is waiting for it.
  const refreshed = network.then((response) => keepFresh(response.clone())).catch(() => undefined);
  deps.waitUntil?.(refreshed);
  let timer: ReturnType<typeof setTimeout> | undefined;
  const timeout = new Promise<'timeout'>((resolve) => {
    timer = setTimeout(() => resolve('timeout'), deps.timeoutMs ?? NETWORK_TIMEOUT_MS);
  });
  try {
    const first = await Promise.race([network, timeout]);
    if (first !== 'timeout') {
      await refreshed;
      return (isGatewayError(first) ? await saved() : undefined) ?? first;
    }
  } catch {
    return (await saved()) ?? Response.error();
  } finally {
    clearTimeout(timer);
  }
  // Slow: a saved copy now beats waiting; without one, keep waiting.
  const copy = await saved();
  if (copy !== undefined) return copy;
  try {
    return await network;
  } catch {
    return Response.error();
  }
}

interface ApiDeps extends Deps {
  /** The photo store, if this device keeps one: never created just to look in it. */
  photos: () => Promise<Cache | undefined>;
}

/**
 * The worker's answer to an API path the offline copy may hold. A photo kept in the photo store is
 * answered from it first, even online (#412), which saves the transfer: the views link a new URL
 * whenever a photo is replaced, and the next fill drops the old one. It is not marked offline, since nothing was asked of the server. Everything else, and a photo not
 * kept, is network first.
 */
export async function answerApi(request: Request, deps: ApiDeps): Promise<Response> {
  if (!request.headers.has(SYNC_HEADER) && isKeptPhotoUrl(new URL(request.url))) {
    const kept = await (await deps.photos())?.match(request);
    if (kept !== undefined) return kept;
  }
  return networkThenCache(request, deps);
}
