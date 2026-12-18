import type { DisplayPreference } from '../api/generated/recipeasy.schemas';
import type { Scale } from '../recipe/scale';
import { isOffline, onConnectionChange } from './connection';
import { isKept, type PageKey, pruneDeleted, recordView, togglePin } from './policy';
import { getOfflineState, updateOfflineState } from './store';
import { pruneExtras, savePage, syncAll, Unreachable } from './sync';

/**
 * When the offline copy is refreshed: on start and on getting the server back (at most every
 * SYNC_INTERVAL_MS), after any change saved to the server, and when the units change. A page the
 * cook views or pins is saved at once. One job runs at a time, so a refresh never prunes what a
 * page save is writing.
 */

export const SYNC_INTERVAL_MS = 15 * 60_000;
/** How often, while the server is out of reach, to check whether it is back. */
export const PROBE_INTERVAL_MS = 30_000;
/** A burst of saves (a recipe and its photos) refreshes the copy once. */
export const CHANGE_DELAY_MS = 2_000;

export interface OfflineEnv {
  fetch: (url: string) => Promise<Response>;
  openCache: () => Promise<Cache>;
  units: () => DisplayPreference;
  now: () => number;
}

export interface OfflineController {
  viewed: (key: PageKey, scale: Scale | null) => void;
  pinToggled: (key: PageKey) => void;
  changed: () => void;
  /** Wait for the queued jobs, for tests. */
  idle: () => Promise<void>;
  stop: () => void;
}

export function createOfflineController(env: OfflineEnv): OfflineController {
  let queue: Promise<void> = Promise.resolve();
  const run = (job: () => Promise<void>) => {
    queue = queue.then(job).catch((error: unknown) => {
      // The server going away mid-job is expected; anything else is a bug worth seeing.
      if (!(error instanceof Unreachable)) console.error('Offline copy:', error);
    });
  };
  const deps = async () => ({
    fetch: env.fetch,
    cache: await env.openCache(),
    units: env.units(),
    state: getOfflineState(),
  });

  const refresh = (force: boolean) =>
    run(async () => {
      if (isOffline()) return;
      const state = getOfflineState();
      const fresh =
        state.syncedAt !== null &&
        env.now() - state.syncedAt < SYNC_INTERVAL_MS &&
        state.units === env.units();
      if (fresh && !force) return;
      const input = await deps();
      const result = await syncAll(input);
      const { recipeIds, variantIds, storageFull } = result;
      // Folded into the state as it is now: the cook may have pinned something meanwhile.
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
    });

  const save = (key: PageKey) =>
    run(async () => {
      if (isOffline()) return;
      const { storageFull } = await savePage(await deps(), key);
      if (storageFull) updateOfflineState((now) => ({ ...now, storageFull: true }));
    });

  let changeTimer: ReturnType<typeof setTimeout> | undefined;
  let probeTimer: ReturnType<typeof setInterval> | undefined;
  let wasOffline = isOffline();

  const probe = () => {
    // Any answer counts: the fetch observer marks the server reachable or not.
    if (navigator.onLine !== false) void env.fetch('/api/health').catch(() => undefined);
  };
  const connectionChanged = () => {
    const offline = isOffline();
    if (offline && probeTimer === undefined) probeTimer = setInterval(probe, PROBE_INTERVAL_MS);
    if (!offline && probeTimer !== undefined) {
      clearInterval(probeTimer);
      probeTimer = undefined;
    }
    // The browser is back online, but is the server? Ask now rather than at the next tick.
    if (offline && navigator.onLine !== false) probe();
    if (wasOffline && !offline) refresh(false);
    wasOffline = offline;
  };
  const unsubscribe = onConnectionChange(connectionChanged);
  connectionChanged();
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
    pinToggled(key) {
      updateOfflineState((state) => togglePin(state, key));
      if (isKept(getOfflineState(), key)) save(key);
      else run(async () => pruneExtras(await env.openCache(), getOfflineState(), env.units()));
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
      clearTimeout(changeTimer);
      clearInterval(probeTimer);
    },
  };
}

let active: OfflineController | null = null;

/** Start the offline copy for this page (main.tsx). Tests leave it off; pins then only change state. */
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

/** Pin or unpin a page for offline use. */
export function togglePinned(key: PageKey) {
  if (active) active.pinToggled(key);
  else updateOfflineState((state) => togglePin(state, key));
}

/** A change was saved to the server. */
export function noteChanged() {
  active?.changed();
}
