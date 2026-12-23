/**
 * How the service worker answers the API while the server may be out of reach. Shared by the worker
 * (src/sw.ts) and the page; uses only Request, Response and Cache, which both have.
 */

/** The one cache the offline copy lives in. A new name drops the old copy on the next activation. */
export const OFFLINE_CACHE = 'recipeasy-offline-v1';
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
 * (#285), and the ingredient and unit lists a draft's form picks from offline (#106). Never imports
 * (their originals stay on the server), an ingredient's own page, other settings or search.
 */
const OFFLINE_PATHS =
  /^\/api\/(recipes(\/|$)|variants$|tags$|settings\/shelves$|ingredients$|units$)/;

export function isOfflinePath(pathname: string): boolean {
  return OFFLINE_PATHS.test(pathname);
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
