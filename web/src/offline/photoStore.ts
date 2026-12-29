import { useSyncExternalStore } from 'react';
import {
  getPhotoSetting,
  type PhotoSetting,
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
  /** Whether it may download now, asked before each batch (PR 3: Wi-Fi only, Data Saver, free space). */
  mayDownload: () => Promise<WaitReason | null> | WaitReason | null;
}

export interface PhotoStore {
  /** Bring the store in line with the server's list, if the setting is on. Settles once done. */
  sync: () => Promise<void>;
  turnOn: () => Promise<void>;
  /** Stop, delete every kept photo; the bytes that freed. */
  turnOff: () => Promise<number>;
  pause: () => void;
  resume: () => Promise<void>;
  /** Try again after storage ran out. */
  retry: () => Promise<void>;
  /** Signing out (#47): stop and delete the photos; the setting stays, to fill again after sign-in. */
  clear: () => Promise<void>;
}

export function createPhotoStore(env: PhotoStoreEnv): PhotoStore {
  let running: Promise<void> | null = null;
  let again = false;
  let abort = new AbortController();

  const fillOnce = async () => {
    const setting = getPhotoSetting();
    if (!setting.on) {
      setProgress(OFF);
      return;
    }
    if (!env.mayFill()) return;
    const { signal } = abort;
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
    // Turned off or signed out meanwhile: they set the state.
    if (signal.aborted) return;
    const { outcome, count, fullAtBytes } = result;
    updatePhotoSetting((now) => (now.fullAtBytes === fullAtBytes ? now : { ...now, fullAtBytes }));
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

  return {
    sync,
    turnOn() {
      updatePhotoSetting(() => ({ on: true, paused: false, fullAtBytes: null }));
      setProgress({ ...OFF, status: 'idle' });
      return sync();
    },
    async turnOff() {
      updatePhotoSetting(() => ({ on: false, paused: false, fullAtBytes: null }));
      await stop();
      const { keptBytes } = await keptCount(await env.openCache());
      await env.deleteCache();
      setProgress(OFF);
      return keptBytes;
    },
    pause() {
      updatePhotoSetting((now) => ({ ...now, paused: true }));
    },
    resume() {
      updatePhotoSetting((now) => ({ ...now, paused: false }));
      return sync();
    },
    retry() {
      updatePhotoSetting((now) => ({ ...now, fullAtBytes: null }));
      return sync();
    },
    async clear() {
      await stop();
      await env.deleteCache();
      updatePhotoSetting((now) => (now.fullAtBytes === null ? now : { ...now, fullAtBytes: null }));
      setProgress(firstProgress());
    },
  };
}

let active: PhotoStore | null = null;

/** Start the photo store for this page (main.tsx); without a service worker there is none. */
export function startPhotoStore(env: PhotoStoreEnv): PhotoStore {
  active = createPhotoStore(env);
  return active;
}

/**
 * The Settings row's actions (PR 3). Without a store on this page (no service worker) only the
 * choice is recorded; nothing is downloaded, since nothing could answer from it.
 */
export function keepPhotosOffline(on: boolean): Promise<number | void> {
  if (active !== null) return on ? active.turnOn() : active.turnOff();
  updatePhotoSetting(() => ({ on, paused: false, fullAtBytes: null }));
  return Promise.resolve();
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
