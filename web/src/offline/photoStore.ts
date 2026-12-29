import { useSyncExternalStore } from 'react';
import {
  getPhotoSetting,
  type PhotoSetting,
  reloadPhotoSetting,
  updatePhotoSetting,
  usePhotoSetting,
} from './photoSetting';
import { keptCount, type PhotoCount, syncPhotos, type WaitReason } from './photos';

/**
 * The photo store's job on this page (#412): one fill at a time, started after each refresh of the
 * offline copy and by the cook's own actions, with the state the Settings row reads. The setting
 * (on, paused, out of storage) is kept on the device (photoSetting.ts); the progress lives in memory
 * and is worked out again from the store by the next fill.
 */

export type PhotoStatus =
  | 'off'
  /** On, and no fill has run on this page yet. */
  | 'idle'
  | 'filling'
  | 'done'
  | 'paused'
  | 'waiting'
  | 'full'
  /** The server was out of reach: it carries on at the next refresh. */
  | 'failed';

export interface PhotoProgress extends PhotoCount {
  status: PhotoStatus;
  /** Why it waits, while `status` is 'waiting'. */
  waiting: WaitReason | null;
}

const NONE: PhotoCount = { kept: 0, total: 0, keptBytes: 0, totalBytes: 0 };
const OFF: PhotoProgress = { status: 'off', waiting: null, ...NONE };
const firstProgress = (): PhotoProgress =>
  getPhotoSetting().on ? { ...OFF, status: 'idle' } : OFF;

let progress = firstProgress();
const listeners = new Set<() => void>();

function setProgress(next: PhotoProgress) {
  progress = next;
  for (const listener of listeners) listener();
}

export function getPhotoProgress(): PhotoProgress {
  return progress;
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function usePhotoProgress(): PhotoProgress {
  return useSyncExternalStore(subscribe, getPhotoProgress);
}

/** What the Settings row reads: the device's choice and how far the store has got. */
export function useKeptPhotos(): { setting: PhotoSetting; progress: PhotoProgress } {
  return { setting: usePhotoSetting(), progress: usePhotoProgress() };
}

export interface PhotoStoreEnv {
  fetch: (url: string, init?: RequestInit) => Promise<Response>;
  /** Open the photo store's cache (`PHOTO_CACHE`). */
  openCache: () => Promise<Cache>;
  deleteCache: () => Promise<boolean>;
  /** Whether a fill may start at all: online, and someone signed in where sign-in is needed. */
  mayFill: () => boolean;
  /** Whether it may download now, asked before each batch (Wi-Fi only, Data Saver, free space: deviceChecks.ts). */
  mayDownload: (batchBytes: number) => Promise<WaitReason | null> | WaitReason | null;
}

export interface PhotoStore {
  /** Bring the store in line with the server's list, if the setting is on. Settles once done. */
  sync: () => Promise<void>;
  /** Turn the setting on and start filling; settles once that fill is done. */
  turnOn: () => Promise<void>;
  /** Stop, delete every kept photo; the bytes that freed. */
  turnOff: () => Promise<number>;
  pause: () => void;
  resume: () => Promise<void>;
  /** Try again after storage ran out, or the server was out of reach. */
  retry: () => Promise<void>;
  /** Download on Wi-Fi only, or on any connection: turned off while waiting for Wi-Fi, it carries on. */
  setWifiOnly: (on: boolean) => Promise<void>;
  /** Signing out (#47): stop and delete the photos; the setting stays, to fill again after sign-in. */
  clear: () => Promise<void>;
  /**
   * The offline copy ran out of storage: recipes come before photos, so the fill stops and waits
   * ('copy-full') until a refresh of the copy fits again.
   */
  yieldToCopy: () => Promise<void>;
  /** Another tab changed the setting (photoSetting.ts already holds it): turned off there, stop and delete here too. */
  changedElsewhere: () => Promise<void>;
}

export function createPhotoStore(env: PhotoStoreEnv): PhotoStore {
  let running: Promise<void> | null = null;
  let again = false;
  let abort = new AbortController();
  /**
   * Raised by every choice that resets `fullAtBytes` (turning on or off, Try again, sign-out), so a
   * fill that started before one never writes its own finding over it.
   */
  let generation = 0;
  /** Turning on and off, one after the other, so a quick off-on-off never ends on a half-deleted store. */
  let switching: Promise<unknown> = Promise.resolve();
  const serially = <T>(job: () => Promise<T>): Promise<T> => {
    const done = switching.then(job);
    switching = done.catch(() => undefined);
    return done;
  };

  const fillOnce = async () => {
    // Another tab may have turned it off unseen, while this one sat in the back/forward cache.
    reloadPhotoSetting();
    const setting = getPhotoSetting();
    if (!setting.on) {
      // Off, nothing may stay: a tab closed between storing off and deleting, or a delete that
      // failed, would otherwise leave photos served for good.
      try {
        await env.deleteCache();
      } catch (error) {
        console.error('Offline photos:', error);
      }
      setProgress(OFF);
      return;
    }
    if (!env.mayFill()) return;
    const { signal } = abort;
    const started = generation;
    setProgress({ ...progress, status: 'filling', waiting: null });
    let result;
    try {
      result = await syncPhotos({
        fetch: env.fetch,
        cache: await env.openCache(),
        signal,
        paused: () => getPhotoSetting().paused,
        mayDownload: env.mayDownload,
        fullAtBytes: setting.fullAtBytes,
        progress: (count) => {
          if (!signal.aborted) setProgress({ ...count, status: 'filling', waiting: null });
        },
      });
    } catch (error) {
      if (signal.aborted) return;
      console.error('Offline photos:', error);
      setProgress({ ...progress, status: 'failed' });
      return;
    }
    // Turned off, signed out or yielded to the copy meanwhile: they set the state.
    if (signal.aborted) return;
    const { outcome, count, fullAtBytes } = result;
    if (generation === started && fullAtBytes !== setting.fullAtBytes) {
      updatePhotoSetting((now) => ({ ...now, fullAtBytes }));
    }
    setProgress({
      ...count,
      status: outcome.status === 'stopped' ? 'idle' : outcome.status,
      waiting: outcome.status === 'waiting' ? outcome.reason : null,
    });
  };

  const sync = () => {
    if (running !== null) {
      // Asked again while filling: the list may have changed since it was read, so once more after.
      again = true;
      return running;
    }
    running = (async () => {
      do {
        again = false;
        await fillOnce();
      } while (again && !abort.signal.aborted);
    })().finally(() => {
      running = null;
    });
    return running;
  };

  /** Abort the fill under way and wait for it to end. */
  const stop = async () => {
    abort.abort();
    await running?.catch(() => undefined);
    abort = new AbortController();
  };

  /** Stop and delete the whole store, whatever fails on the way; the bytes it held. */
  const deleteAll = async () => {
    generation += 1;
    try {
      await stop();
      return (await keptCount(await env.openCache())).keptBytes;
    } finally {
      await env.deleteCache();
      setProgress(OFF);
    }
  };

  return {
    sync,
    async turnOn() {
      // Wrapped, so the switch settles once on: the fill it starts may take minutes.
      const { filled } = await serially(async () => {
        generation += 1;
        updatePhotoSetting((now) => ({ ...now, on: true, paused: false, fullAtBytes: null }));
        setProgress({ ...OFF, status: 'idle' });
        return { filled: sync() };
      });
      await filled;
    },
    turnOff() {
      return serially(() => {
        updatePhotoSetting((now) => ({ ...now, on: false, paused: false, fullAtBytes: null }));
        return deleteAll();
      });
    },
    pause() {
      updatePhotoSetting((now) => ({ ...now, paused: true }));
    },
    resume() {
      updatePhotoSetting((now) => ({ ...now, paused: false }));
      return sync();
    },
    retry() {
      generation += 1;
      updatePhotoSetting((now) => ({ ...now, fullAtBytes: null }));
      return sync();
    },
    setWifiOnly(on) {
      updatePhotoSetting((now) => ({ ...now, wifiOnly: on }));
      const { status, waiting } = progress;
      return !on && status === 'waiting' && waiting === 'mobile-data' ? sync() : Promise.resolve();
    },
    async clear() {
      generation += 1;
      try {
        await stop();
      } finally {
        await env.deleteCache();
        updatePhotoSetting((now) =>
          now.fullAtBytes === null ? now : { ...now, fullAtBytes: null },
        );
        setProgress(firstProgress());
      }
    },
    async yieldToCopy() {
      // A store that is done, paused or full is not filling; it stays as it says.
      if (!getPhotoSetting().on || !['filling', 'idle', 'waiting'].includes(progress.status))
        return;
      await stop();
      setProgress({ ...progress, status: 'waiting', waiting: 'copy-full' });
    },
    async changedElsewhere() {
      if (getPhotoSetting().on) {
        if (progress.status === 'off') setProgress({ ...OFF, status: 'idle' });
        return;
      }
      // That tab deletes the store; this one stops and deletes too, so nothing it was writing comes back.
      await serially(async () => {
        await stop();
        // Unless it was turned on again there meanwhile.
        reloadPhotoSetting();
        if (getPhotoSetting().on) {
          setProgress({ ...OFF, status: 'idle' });
          return;
        }
        await deleteAll();
      });
    },
  };
}

/**
 * Carry on by itself after waiting or failing (#412): `watch` calls back on a change of network
 * (`navigator.connection`'s change) or of reachability (back online, the server answering again).
 * A failed fill tries again; a waiting one only when `mayHaveCleared` says its reason may be over
 * (off mobile data, Data Saver off, room again), so a change of speed alone fetches nothing. A full
 * offline copy is left to the copy's own refresh. Returns a function that stops watching.
 */
export function resumeWhenAble(
  store: Pick<PhotoStore, 'sync'>,
  watch: (changed: () => void) => () => void,
  mayHaveCleared: (reason: WaitReason) => Promise<boolean> | boolean,
): () => void {
  return watch(() => {
    const { status, waiting } = progress;
    if (status === 'failed') void store.sync();
    else if (status === 'waiting' && waiting !== null && waiting !== 'copy-full') {
      void Promise.resolve(mayHaveCleared(waiting)).then((cleared) => {
        // Still waiting for the same reason: a fill may have started meanwhile.
        const now = progress;
        if (cleared && now.status === 'waiting' && now.waiting === waiting) void store.sync();
      });
    }
  });
}

let active: PhotoStore | null = null;

/** Start the photo store for this page (main.tsx); without a service worker there is none. */
export function startPhotoStore(env: PhotoStoreEnv): PhotoStore {
  // A new store knows only the setting until its first fill.
  setProgress(firstProgress());
  active = createPhotoStore(env);
  return active;
}

/**
 * The Settings row's actions. Without a store on this page (no service worker) only the
 * choice is recorded; nothing is downloaded, since nothing could answer from it.
 */
export function keepPhotosOffline(on: boolean): Promise<number | void> {
  if (active !== null) return on ? active.turnOn() : active.turnOff();
  updatePhotoSetting((now) => ({ ...now, on, paused: false, fullAtBytes: null }));
  return Promise.resolve();
}

/** Whether this page has a photo store: not without a service worker (plain http), nor in tests. */
export function photoStoreStarted(): boolean {
  return active !== null;
}

/** Forget this page's photo store, for tests. */
export function stopPhotoStore() {
  active = null;
}

export async function photosOnWifiOnly(on: boolean) {
  if (active !== null) await active.setWifiOnly(on);
  else updatePhotoSetting((now) => ({ ...now, wifiOnly: on }));
}

export function pausePhotos() {
  active?.pause();
}

export async function resumePhotos() {
  await active?.resume();
}

export async function retryPhotos() {
  await active?.retry();
}
