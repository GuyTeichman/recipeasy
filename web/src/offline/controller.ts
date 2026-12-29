import { getListRecipesUrl } from '../api/generated/recipeasy';
import type { DisplayPreference } from '../api/generated/recipeasy.schemas';
import type { Scale } from '../recipe/scale';
import { getSession } from '../auth/session';
import { isOffline, onConnectionChange } from './connection';
import { EMPTY_STATE, type PageKey, pruneDeleted, recordView } from './policy';
import { getOfflineState, updateOfflineState } from './store';
import type { PhotoStore } from './photoStore';
import { savePage, syncAll, Unreachable } from './sync';

/**
 * When the offline copy is refreshed: on start, on getting the server back and on coming back to
 * the app (at most every SYNC_INTERVAL_MS), shortly after changes saved to the server, and when the
 * units change. A page the cook views is saved at once. One job runs at a time, so a
 * refresh never prunes what a page save is writing.
 */

export const SYNC_INTERVAL_MS = 15 * 60_000;
/**
 * A session of saves (a recipe, its photos, another recipe) refreshes the copy once, after a pause:
 * each refresh re-reads every recipe from the server.
 */
export const CHANGE_DELAY_MS = 30_000;

export interface OfflineEnv {
  fetch: (url: string, init?: RequestInit) => Promise<Response>;
  openCache: () => Promise<Cache>;
  units: () => DisplayPreference;
  now: () => number;
  /** The photo store, filled after each refresh of the copy, when this device keeps every photo (#412). */
  photos?: Pick<PhotoStore, 'sync' | 'clear' | 'yieldToCopy'>;
}

export interface OfflineController {
  viewed: (key: PageKey, scale: Scale | null) => void;
  /** Delete the whole copy, after any job under way: signing out (#47). */
  clear: () => Promise<void>;
  /** Refill the copy now: someone just signed in, or the cook asked (#388). Settles once done. */
  refreshNow: () => Promise<void>;
  changed: () => void;
  /** Wait for the queued jobs, for tests. */
  idle: () => Promise<void>;
  stop: () => void;
}

/** Nobody is signed in where sign-in is needed: the copy is neither filled nor kept (#47). */
function signedOut(): boolean {
  const session = getSession();
  return session.authRequired && session.user === null;
}

/** Whether the copy (or the photo store) may be filled now: online, and someone signed in. */
export function mayFill(): boolean {
  return !isOffline() && !signedOut();
}

/** Empty the copy: its recent pages and stamps, and every saved response. */
async function wipe(openCache: () => Promise<Cache>): Promise<void> {
  updateOfflineState(() => EMPTY_STATE);
  const cache = await openCache();
  await Promise.all((await cache.keys()).map((request) => cache.delete(request)));
}

export function createOfflineController(env: OfflineEnv): OfflineController {
  let queue: Promise<void> = Promise.resolve();
  const run = (job: () => Promise<void>) => {
    queue = queue.then(job).catch((error: unknown) => {
      // The server going away mid-job is expected; anything else is a bug worth seeing.
      if (!(error instanceof Unreachable)) console.error('Offline copy:', error);
    });
    return queue;
  };
  const deps = async () => ({
    fetch: env.fetch,
    cache: await env.openCache(),
    units: env.units(),
    state: getOfflineState(),
  });

  // The photo store takes up where it was once on start, whether or not the copy is fresh enough to skip.
  let photosStarted = false;
  /**
   * The photo store's fill, after the copy: recipes come before photos, so while the copy ran out
   * of storage the store stops and says so ('copy-full'). Not queued: it touches only its own cache, and a page save must not wait behind
   * hundreds of photos.
   */
  const fillPhotos = (copyFull: boolean) => {
    photosStarted = true;
    void (copyFull ? env.photos?.yieldToCopy() : env.photos?.sync());
  };

  const refresh = (force: boolean) =>
    run(async () => {
      if (isOffline() || signedOut()) return;
      const state = getOfflineState();
      const input = await deps();
      // Recent by the clock is not enough: the browser may have cleared the cache, or a new
      // version dropped it, while the stamp in localStorage stayed.
      const fresh =
        state.syncedAt !== null &&
        env.now() - state.syncedAt < SYNC_INTERVAL_MS &&
        state.units === env.units() &&
        (await input.cache.match(getListRecipesUrl())) !== undefined;
      if (fresh && !force) {
        if (!photosStarted) fillPhotos(state.storageFull);
        return;
      }
      const result = await syncAll(input);
      const { recipeIds, variantIds, storageFull } = result;
      // Folded into the state as it is now: the cook may have viewed something meanwhile.
      updateOfflineState((now) =>
        recipeIds === null
          ? { ...now, storageFull }
          : {
              ...pruneDeleted(now, recipeIds, variantIds),
              syncedAt: env.now(),
              units: input.units,
              storageFull,
            },
      );
      fillPhotos(storageFull);
    });

  const save = (key: PageKey) =>
    run(async () => {
      if (isOffline() || signedOut()) return;
      const { storageFull } = await savePage(await deps(), key);
      if (storageFull) {
        updateOfflineState((now) => ({ ...now, storageFull: true }));
        void env.photos?.yieldToCopy();
      }
    });

  let changeTimer: ReturnType<typeof setTimeout> | undefined;
  let wasOffline = isOffline();

  const connectionChanged = () => {
    const offline = isOffline();
    if (wasOffline && !offline) refresh(false);
    wasOffline = offline;
  };
  // A phone often resumes the app from the background without reloading it.
  const visibilityChanged = () => {
    if (document.visibilityState === 'visible') refresh(false);
  };
  const unsubscribe = onConnectionChange(connectionChanged);
  document.addEventListener('visibilitychange', visibilityChanged);
  refresh(false);

  return {
    viewed(key, scale) {
      // Offline, the page came from the copy: reordering the recent pages could evict one that
      // cannot be fetched again until the server is back.
      if (isOffline()) return;
      updateOfflineState((state) => recordView(state, key, scale));
      save(key);
      if (getOfflineState().units !== env.units()) refresh(true);
    },
    clear() {
      clearTimeout(changeTimer);
      run(async () => {
        // The photos go even if emptying the copy fails: no library data on a signed-out device (#47).
        try {
          await wipe(env.openCache);
        } finally {
          await env.photos?.clear();
        }
      });
      return queue;
    },
    refreshNow() {
      return refresh(true);
    },
    changed() {
      clearTimeout(changeTimer);
      changeTimer = setTimeout(() => refresh(true), CHANGE_DELAY_MS);
    },
    idle: async () => {
      // A job may queue another; wait until the queue stops growing.
      let seen: Promise<void>;
      do {
        seen = queue;
        await seen;
      } while (seen !== queue);
    },
    stop() {
      unsubscribe();
      document.removeEventListener('visibilitychange', visibilityChanged);
      clearTimeout(changeTimer);
    },
  };
}

let active: OfflineController | null = null;

/** Start the offline copy for this page (main.tsx). Tests leave it off. */
export function startOffline(env: OfflineEnv): OfflineController {
  active?.stop();
  active = createOfflineController(env);
  return active;
}

export function stopOffline() {
  active?.stop();
  active = null;
}

/** The cook opened a page, at a scale or unscaled. */
export function noteViewed(key: PageKey, scale: Scale | null) {
  active?.viewed(key, scale);
}

/**
 * Delete the offline copy (#47). Without a running controller (tests, or no service worker) only
 * the bookkeeping is reset, since there is no copy.
 */
export async function clearOfflineCopy(): Promise<void> {
  if (active) await active.clear();
  else updateOfflineState(() => EMPTY_STATE);
}

/** Refill the offline copy now, for whoever just signed in. */
export function refreshOfflineNow() {
  void active?.refreshNow();
}

/** Whether this device keeps an offline copy: not without service workers (plain http), nor in tests. */
export function offlineCopyKept(): boolean {
  return active !== null;
}

/**
 * The header menu's Save for offline (#388): refresh the copy now, whatever its age. 'saved' once it
 * is refreshed; 'full' when storage ran out, so some recipes or photos are missing (refreshed or
 * not); 'failed' when it could not be (offline, the server gone mid-way, or no copy kept here).
 */
export async function saveForOfflineNow(): Promise<'saved' | 'full' | 'failed'> {
  if (active === null) return 'failed';
  const before = getOfflineState().syncedAt;
  await active.refreshNow();
  const { syncedAt, storageFull } = getOfflineState();
  if (storageFull) return 'full';
  return syncedAt !== null && syncedAt !== before ? 'saved' : 'failed';
}

/** A change was saved to the server. */
export function noteChanged() {
  active?.changed();
}
