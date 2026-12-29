import { afterEach, describe, expect, it, vi } from 'vitest';
import type { OfflinePhotosOut } from '../api/generated/recipeasy.schemas';
import { FakeCache } from '../test/fakeCache';
import {
  followPhotoSettingInOtherTabs,
  getPhotoSetting,
  PHOTO_SETTING_KEY,
  reloadPhotoSetting,
  updatePhotoSetting,
} from './photoSetting';
import { PHOTO_LIST_URL, type WaitReason } from './photos';
import {
  createPhotoStore,
  getPhotoProgress,
  type PhotoStore,
  type PhotoStoreEnv,
  resumeWhenAble,
} from './photoStore';

// An invented library of two dish photos, 300 + 200 bytes.
const R = '/api/recipes/r1/photo?v=a.jpg';
const S = '/api/recipes/r2/photo?v=b.jpg';
const LIST: OfflinePhotosOut = {
  photos: [
    {
      url: R,
      bytes: 300,
      kind: 'dish',
      recipe_id: 'r1',
      recipe_updated_at: '2026-02-01T00:00:00Z',
    },
    {
      url: S,
      bytes: 200,
      kind: 'dish',
      recipe_id: 'r2',
      recipe_updated_at: '2026-01-01T00:00:00Z',
    },
  ],
  total_bytes: 500,
};

function setup(more: Partial<PhotoStoreEnv> = {}) {
  let cache: FakeCache | null = null;
  const asked: string[] = [];
  const fetch = vi.fn<(url: string) => Promise<Response>>(async (url) => {
    asked.push(url);
    if (url === PHOTO_LIST_URL) return new Response(JSON.stringify(LIST));
    return new Response('x', { headers: { 'content-type': 'image/jpeg' } });
  });
  const env: PhotoStoreEnv = {
    fetch,
    openCache: async () => (cache ??= new FakeCache()).asCache(),
    deleteCache: async () => {
      const had = cache !== null;
      cache = null;
      return had;
    },
    mayFill: () => true,
    mayDownload: () => null,
    ...more,
  };
  const store = createPhotoStore(env);
  return { store, asked, cache: () => cache, env };
}

const turnOn = () => updatePhotoSetting((s) => ({ ...s, on: true }));

afterEach(() => {
  localStorage.clear();
  reloadPhotoSetting();
});

describe('the photo store', () => {
  it('does nothing while the setting is off, and makes no cache', async () => {
    const { store, asked, cache } = setup();
    await store.sync();
    expect(asked).toEqual([]);
    expect(cache()).toBeNull();
    expect(getPhotoProgress().status).toBe('off');
  });

  it('fills the store once turned on, and says it is done', async () => {
    const { store, cache } = setup();
    await store.turnOn();
    expect(getPhotoSetting().on).toBe(true);
    expect(cache()!.paths()).toEqual([PHOTO_LIST_URL, R, S].sort());
    expect(getPhotoProgress()).toEqual({
      status: 'done',
      waiting: null,
      kept: 2,
      total: 2,
      keptBytes: 500,
      totalBytes: 500,
    });
  });

  it('resumes after a reload: a new store on the same cache fetches only what is missing', async () => {
    turnOn();
    // A run before the reload kept R only.
    const cache = new FakeCache();
    cache.entries.set(R, new Response('x'));
    const { store, asked } = setup({ openCache: async () => cache.asCache() });
    await store.sync();
    expect(asked).toEqual([PHOTO_LIST_URL, S]);
    expect(getPhotoProgress()).toMatchObject({ status: 'done', kept: 2 });
  });

  it('turned off, stops, deletes every kept photo and says how many bytes that freed', async () => {
    const { store, cache } = setup();
    await store.turnOn();
    expect(await store.turnOff()).toBe(500);
    expect(cache()).toBeNull();
    expect(getPhotoSetting()).toMatchObject({ on: false, paused: false, fullAtBytes: null });
    expect(getPhotoProgress().status).toBe('off');
  });

  it('turned off mid-way, aborts the download under way', async () => {
    let release: () => void = () => undefined;
    const held = new Promise<void>((resolve) => (release = resolve));
    const { store, asked, cache } = setup({
      fetch: async (url: string, init?: RequestInit) => {
        asked.push(url);
        if (url === PHOTO_LIST_URL) return new Response(JSON.stringify(LIST));
        await Promise.race([
          held,
          new Promise((_, reject) =>
            init?.signal?.addEventListener('abort', () =>
              reject(new DOMException('', 'AbortError')),
            ),
          ),
        ]);
        return new Response('x', { headers: { 'content-type': 'image/jpeg' } });
      },
    });
    const filling = store.turnOn();
    await vi.waitFor(() => expect(asked).toContain(R));
    await store.turnOff();
    release();
    await filling;
    expect(cache()).toBeNull();
    expect(getPhotoProgress().status).toBe('off');
  });

  it('on sign-out deletes the photos but stays on, to fill again after the next sign-in', async () => {
    const { store, cache, asked } = setup();
    await store.turnOn();
    await store.clear();
    expect(cache()).toBeNull();
    expect(getPhotoSetting().on).toBe(true);
    asked.length = 0;
    await store.sync();
    expect(asked).toEqual([PHOTO_LIST_URL, R, S]);
  });

  it('does not fill while it may not (offline, or nobody signed in)', async () => {
    turnOn();
    const { store, asked } = setup({ mayFill: () => false });
    await store.sync();
    expect(asked).toEqual([]);
  });

  it('pausing is remembered on the device, and resuming fills the rest', async () => {
    turnOn();
    const { store, asked } = setup();
    store.pause();
    expect(getPhotoSetting().paused).toBe(true);
    await store.sync();
    expect(asked).toEqual([PHOTO_LIST_URL]);
    expect(getPhotoProgress()).toMatchObject({ status: 'paused', kept: 0, total: 2 });
    await store.resume();
    expect(getPhotoSetting().paused).toBe(false);
    expect(getPhotoProgress()).toMatchObject({ status: 'done', kept: 2 });
  });

  it("waits, with the caller's reason, while it may not download now", async () => {
    turnOn();
    let reason: WaitReason | null = 'mobile-data';
    const { store } = setup({ mayDownload: () => reason });
    await store.sync();
    expect(getPhotoProgress()).toMatchObject({
      status: 'waiting',
      waiting: 'mobile-data',
      kept: 0,
    });
    reason = null;
    await store.sync();
    expect(getPhotoProgress()).toMatchObject({ status: 'done', waiting: null, kept: 2 });
  });

  it('remembers running out of storage, and tries again only when asked', async () => {
    turnOn();
    const cache = new FakeCache();
    // The list and one photo fit.
    cache.quota = 2;
    const { store, asked } = setup({ openCache: async () => cache.asCache() });
    await store.sync();
    expect(getPhotoProgress()).toMatchObject({ status: 'full', kept: 1, total: 2 });
    expect(getPhotoSetting().fullAtBytes).toBe(500);

    asked.length = 0;
    await store.sync();
    expect(asked).toEqual([PHOTO_LIST_URL]);

    cache.quota = Infinity;
    await store.retry();
    expect(getPhotoSetting().fullAtBytes).toBeNull();
    expect(getPhotoProgress()).toMatchObject({ status: 'done', kept: 2 });
  });

  it('says it failed when the server goes out of reach', async () => {
    turnOn();
    const { store } = setup({
      fetch: async () => {
        throw new TypeError('Failed to fetch');
      },
    });
    await store.sync();
    expect(getPhotoProgress().status).toBe('failed');
  });

  it('runs one fill at a time, and once more if asked meanwhile', async () => {
    turnOn();
    const { store, asked } = setup();
    await Promise.all([store.sync(), store.sync(), store.sync()]);
    // The first run, then one more for the calls made while it ran.
    expect(asked.filter((url) => url === PHOTO_LIST_URL)).toHaveLength(2);
  });

  /** A fetch whose photo `held` waits until released (or the request is aborted). */
  function holding(held: string, asked: string[]) {
    let release: () => void = () => undefined;
    const gate = new Promise<void>((resolve) => (release = resolve));
    const fetch = async (url: string, init?: RequestInit) => {
      asked.push(url);
      if (url === PHOTO_LIST_URL) return new Response(JSON.stringify(LIST));
      if (url === held) {
        await Promise.race([
          gate,
          new Promise((_, reject) =>
            init?.signal?.addEventListener('abort', () =>
              reject(new DOMException('', 'AbortError')),
            ),
          ),
        ]);
      }
      return new Response('x', { headers: { 'content-type': 'image/jpeg' } });
    };
    return { fetch, release: () => release() };
  }

  it('turned off in another tab, stops and deletes here too, so nothing it was writing comes back', async () => {
    const asked: string[] = [];
    const { fetch, release } = holding(S, asked);
    const { store, cache } = setup({ fetch });
    const unfollow = followPhotoSettingInOtherTabs(() => void store.changedElsewhere());
    const filling = store.turnOn();
    await vi.waitFor(() => expect(asked).toContain(S));
    // The other tab turns it off (and deletes the store there).
    const off = JSON.stringify({ format: 1, on: false, paused: false, fullAtBytes: null });
    localStorage.setItem(PHOTO_SETTING_KEY, off);
    window.dispatchEvent(new StorageEvent('storage', { key: PHOTO_SETTING_KEY, newValue: off }));
    await vi.waitFor(() => expect(getPhotoProgress().status).toBe('off'));
    release();
    await filling;
    expect(cache()).toBeNull();
    expect(getPhotoSetting().on).toBe(false);
    unfollow();
  });

  it('gives way when the offline copy runs out of storage, and says why it waits', async () => {
    const asked: string[] = [];
    const { fetch } = holding(S, asked);
    const { store } = setup({ fetch });
    const filling = store.turnOn();
    await vi.waitFor(() => expect(asked).toContain(S));
    await store.yieldToCopy();
    await filling;
    expect(getPhotoProgress()).toMatchObject({ status: 'waiting', waiting: 'copy-full', kept: 1 });
    // Kept on, to fill again once the copy fits.
    expect(getPhotoSetting().on).toBe(true);
  });

  it('a Try again during a fill is not undone by what that fill found', async () => {
    turnOn();
    const cache = new FakeCache();
    // The list and R fit; S does not, until the second run reads the list.
    cache.quota = 2;
    const asked: string[] = [];
    const { fetch: held, release } = holding(S, asked);
    let lists = 0;
    const fetch = async (url: string, init?: RequestInit) => {
      if (url === PHOTO_LIST_URL && ++lists === 2) cache.quota = Infinity;
      return held(url, init);
    };
    const { store } = setup({ fetch, openCache: async () => cache.asCache() });
    const filling = store.sync();
    await vi.waitFor(() => expect(asked).toContain(S));
    // The cook presses Try again while the first run is still under way; S then runs out.
    const retried = store.retry();
    release();
    await Promise.all([filling, retried]);
    expect(getPhotoSetting().fullAtBytes).toBeNull();
    expect(getPhotoProgress()).toMatchObject({ status: 'done', kept: 2 });
  });

  it('turned on and off at once, ends off with no store', async () => {
    const { store, cache } = setup();
    const on = store.turnOn();
    const off = store.turnOff();
    await Promise.all([on, off]);
    expect(cache()).toBeNull();
    expect(getPhotoSetting().on).toBe(false);
    expect(getPhotoProgress().status).toBe('off');
  });

  it('turned off, deletes the photos even when what they weigh cannot be read', async () => {
    turnOn();
    const broken = new FakeCache();
    broken.entries.set(PHOTO_LIST_URL, new Response('not the list'));
    const { store, cache } = setup({
      openCache: async () => broken.asCache(),
      deleteCache: async () => {
        broken.entries.clear();
        return true;
      },
    });
    await expect(store.turnOff()).rejects.toBeInstanceOf(SyntaxError);
    expect(broken.paths()).toEqual([]);
    expect(cache()).toBeNull();
    expect(getPhotoProgress().status).toBe('off');
  });

  it('deletes a store left behind while the setting is off (a tab closed mid-way through turning off)', async () => {
    const { store, env, cache } = setup();
    const left = await env.openCache();
    await left.put(R, new Response('x', { headers: { 'content-type': 'image/jpeg' } }));
    await store.sync();
    expect(cache()).toBeNull();
    expect(getPhotoProgress().status).toBe('off');
  });

  it('reads the setting again before filling: a tab back from the back/forward cache may hold an old one', async () => {
    const { store, asked, cache } = setup();
    await store.turnOn();
    asked.length = 0;
    // Another tab turned it off and deleted the store while this one was frozen; no event reached it.
    localStorage.setItem(
      PHOTO_SETTING_KEY,
      JSON.stringify({ format: 1, on: false, paused: false, fullAtBytes: null }),
    );
    await store.sync();
    expect(asked).toEqual([]);
    expect(cache()).toBeNull();
    expect(getPhotoSetting().on).toBe(false);
  });

  it('turned off and at once on again in another tab, keeps its photos', async () => {
    const { store, cache } = setup();
    await store.turnOn();
    // The "off" event arrives late: this tab's copy says off, but by now the other tab stored on again.
    updatePhotoSetting((now) => ({ ...now, on: false }));
    localStorage.setItem(
      PHOTO_SETTING_KEY,
      JSON.stringify({ format: 1, on: true, paused: false, fullAtBytes: null }),
    );
    await store.changedElsewhere();
    expect(cache()!.paths()).toEqual([PHOTO_LIST_URL, R, S].sort());
    expect(getPhotoSetting().on).toBe(true);
  });

  it.each([
    ['done', async (store: PhotoStore) => store.sync()],
    [
      'paused',
      async (store: PhotoStore) => {
        store.pause();
        await store.sync();
      },
    ],
  ])('leaves a store that is %s as it is when the copy runs out', async (status, before) => {
    turnOn();
    const { store } = setup();
    await before(store);
    expect(getPhotoProgress().status).toBe(status);
    await store.yieldToCopy();
    expect(getPhotoProgress().status).toBe(status);
  });
});

describe('Wi-Fi only (#412)', () => {
  it('is a choice of its own: turning the photos on and off keeps it', async () => {
    const { store } = setup();
    await store.setWifiOnly(true);
    await store.turnOn();
    expect(getPhotoSetting()).toMatchObject({ on: true, wifiOnly: true });
    await store.turnOff();
    expect(getPhotoSetting()).toMatchObject({ on: false, wifiOnly: true });
  });

  it('turned off while the photos wait for Wi-Fi, downloads them at once', async () => {
    turnOn();
    const { store } = setup({
      mayDownload: () => (getPhotoSetting().wifiOnly ? 'mobile-data' : null),
    });
    await store.setWifiOnly(true);
    await store.sync();
    expect(getPhotoProgress()).toMatchObject({ status: 'waiting', waiting: 'mobile-data' });
    await store.setWifiOnly(false);
    expect(getPhotoProgress()).toMatchObject({ status: 'done', kept: 2, total: 2 });
  });
});

describe('carrying on by itself (#412)', () => {
  /** A stand-in for the connection's events: `fire` is a change of network, or the server back. */
  function events() {
    let listener: (() => void) | null = null;
    return {
      watch: (changed: () => void) => {
        listener = changed;
        return () => (listener = null);
      },
      fire: () => listener?.(),
      watching: () => listener !== null,
    };
  }

  it('carries on when the connection changes, after waiting for Wi-Fi', async () => {
    turnOn();
    let reason: WaitReason | null = 'mobile-data';
    const { store } = setup({ mayDownload: () => reason });
    const connection = events();
    const stop = resumeWhenAble(store, connection.watch, () => true);
    await store.sync();
    expect(getPhotoProgress().status).toBe('waiting');
    // On Wi-Fi now.
    reason = null;
    connection.fire();
    await vi.waitFor(() => expect(getPhotoProgress()).toMatchObject({ status: 'done', kept: 2 }));
    stop();
    expect(connection.watching()).toBe(false);
  });

  it('carries on when the server is back, after failing to reach it', async () => {
    turnOn();
    let down = true;
    const { store, asked } = setup({
      fetch: async (url: string) => {
        asked.push(url);
        if (down) throw new TypeError('Failed to fetch');
        if (url === PHOTO_LIST_URL) return new Response(JSON.stringify(LIST));
        return new Response('x', { headers: { 'content-type': 'image/jpeg' } });
      },
    });
    const connection = events();
    resumeWhenAble(store, connection.watch, () => true);
    await store.sync();
    expect(getPhotoProgress().status).toBe('failed');
    down = false;
    connection.fire();
    await vi.waitFor(() => expect(getPhotoProgress()).toMatchObject({ status: 'done', kept: 2 }));
  });

  it('does not start a fill for a change of connection when nothing waits', async () => {
    turnOn();
    const { store, asked } = setup();
    const connection = events();
    resumeWhenAble(store, connection.watch, () => true);
    await store.sync();
    asked.length = 0;
    connection.fire();
    await store.sync().then(() => undefined);
    // Only the sync asked here: the change of connection asked for nothing.
    expect(asked).toEqual([PHOTO_LIST_URL]);
  });

  it('does not start a fill for a change that leaves the wait as it was (only the speed changed)', async () => {
    turnOn();
    const { store, asked } = setup({ mayDownload: () => 'mobile-data' });
    const connection = events();
    const reasons: WaitReason[] = [];
    resumeWhenAble(store, connection.watch, (reason) => {
      reasons.push(reason);
      return false;
    });
    await store.sync();
    asked.length = 0;
    connection.fire();
    await vi.waitFor(() => expect(reasons).toEqual(['mobile-data']));
    await Promise.resolve();
    expect(asked).toEqual([]);
    expect(getPhotoProgress()).toMatchObject({ status: 'waiting', waiting: 'mobile-data' });
  });

  it('leaves a store that gave way to a full offline copy for the copy to restart', async () => {
    let mayFill = false;
    const { store, asked } = setup({ mayFill: () => mayFill });
    const connection = events();
    resumeWhenAble(store, connection.watch, () => true);
    // On, and not filled yet (offline when turned on): then the copy runs out of storage.
    await store.turnOn();
    await store.yieldToCopy();
    mayFill = true;
    expect(getPhotoProgress()).toMatchObject({ status: 'waiting', waiting: 'copy-full' });
    connection.fire();
    expect(asked).toEqual([]);
  });
});
