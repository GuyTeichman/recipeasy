import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { sessionEnded } from '../auth/session';
import { reportReachable, resetConnection } from './connection';
import {
  CHANGE_DELAY_MS,
  createOfflineController,
  type OfflineController,
  type OfflineEnv,
  SYNC_INTERVAL_MS,
} from './controller';
import { FakeCache } from '../test/fakeCache';
import { EMPTY_STATE } from './policy';
import { getOfflineState, OFFLINE_STATE_KEY, reloadOfflineState } from './store';

// Invented sample library: one recipe, no variants, no photos.
const LIBRARY: Record<string, unknown> = {
  '/api/recipes': [{ id: 'r1', updated_at: '2026-01-01T00:00:00Z' }],
  '/api/recipes/r1/view?units=metric_weight': { id: 'r1', photo_url: null, lines: [], steps: [] },
  '/api/recipes/r1/view?factor=2&units=metric_weight': {
    id: 'r1',
    photo_url: null,
    lines: [],
    steps: [],
  },
  '/api/recipes/r1/variants': [],
  '/api/health': { status: 'ok' },
};

let controller: OfflineController | undefined;
let clock = 1_000_000;

/** Start a controller on a stored state; `saved`: the cache already holds a copy (its list). */
function start(stored = EMPTY_STATE, saved = false, photos?: OfflineEnv['photos']) {
  localStorage.setItem(OFFLINE_STATE_KEY, JSON.stringify(stored));
  reloadOfflineState();
  const cache = new FakeCache();
  if (saved) cache.entries.set('/api/recipes', new Response('[]'));
  const asked: string[] = [];
  const fetch = vi.fn<(url: string) => Promise<Response>>(async (url) => {
    asked.push(url);
    return url in LIBRARY
      ? new Response(JSON.stringify(LIBRARY[url]))
      : new Response('{}', { status: 404 });
  });
  controller = createOfflineController({
    fetch,
    openCache: async () => cache.asCache(),
    units: () => 'metric_weight',
    now: () => clock,
    photos,
  });
  return { cache, asked, controller };
}

beforeEach(() => {
  clock = 1_000_000;
  resetConnection();
});

afterEach(() => {
  controller?.stop();
  controller = undefined;
  vi.useRealTimers();
  localStorage.clear();
  reloadOfflineState();
});

describe('the offline controller', () => {
  it('refreshes the copy on start and records when', async () => {
    const { cache, controller } = start();
    await controller.idle();
    expect(cache.paths()).toContain('/api/recipes/r1/view?units=metric_weight');
    expect(getOfflineState()).toMatchObject({ syncedAt: clock, units: 'metric_weight' });
  });

  it('skips the start refresh when the last one is recent, in the same units, and still saved', async () => {
    const { asked, controller } = start(
      { ...EMPTY_STATE, syncedAt: clock - SYNC_INTERVAL_MS + 1, units: 'metric_weight' },
      true,
    );
    await controller.idle();
    expect(asked).toEqual([]);
  });

  it('refreshes anyway when the units changed since', async () => {
    const { asked, controller } = start({ ...EMPTY_STATE, syncedAt: clock, units: 'as_entered' });
    await controller.idle();
    expect(asked).toContain('/api/recipes/r1/view?units=metric_weight');
  });

  it('forgets recent pages of recipes deleted on the server', async () => {
    const { controller } = start({ ...EMPTY_STATE, recent: ['r1', 'deleted'] });
    await controller.idle();
    expect(getOfflineState().recent).toEqual(['r1']);
  });

  it('refreshes once, shortly after a burst of saved changes, even if recently refreshed', async () => {
    vi.useFakeTimers();
    const { asked, controller } = start(
      { ...EMPTY_STATE, syncedAt: clock, units: 'metric_weight' },
      true,
    );
    controller.changed();
    await vi.advanceTimersByTimeAsync(CHANGE_DELAY_MS - 1);
    controller.changed();
    await vi.advanceTimersByTimeAsync(CHANGE_DELAY_MS - 1);
    expect(asked).toEqual([]);
    await vi.advanceTimersByTimeAsync(1);
    await controller.idle();
    expect(asked.filter((url) => url === '/api/recipes')).toHaveLength(1);
  });

  it('saves a viewed page at its scale and makes it the most recent', async () => {
    const { cache, controller } = start({
      ...EMPTY_STATE,
      syncedAt: clock,
      units: 'metric_weight',
    });
    controller.viewed('r1', { kind: 'factor', value: 2 });
    await controller.idle();
    expect(getOfflineState().recent).toEqual(['r1']);
    expect(cache.paths()).toContain('/api/recipes/r1/view?factor=2&units=metric_weight');
  });

  it('does nothing for a page viewed offline, from the copy', async () => {
    const { asked, controller } = start({
      ...EMPTY_STATE,
      syncedAt: clock,
      units: 'metric_weight',
    });
    reportReachable(false);
    controller.viewed('r1', null);
    await controller.idle();
    expect(getOfflineState().recent).toEqual([]);
    expect(asked.filter((url) => url !== '/api/health')).toEqual([]);
  });

  it('refreshes when the server is back, if the last refresh is old enough', async () => {
    const { asked, controller } = start();
    await controller.idle();
    reportReachable(false);
    asked.length = 0;
    clock += SYNC_INTERVAL_MS;
    reportReachable(true);
    await controller.idle();
    expect(asked).toContain('/api/recipes');
  });

  it('refreshes when the app comes back to the screen, if the last refresh is old enough', async () => {
    const { asked, controller } = start();
    await controller.idle();
    asked.length = 0;
    document.dispatchEvent(new Event('visibilitychange'));
    await controller.idle();
    expect(asked).toEqual([]);
    clock += SYNC_INTERVAL_MS;
    document.dispatchEvent(new Event('visibilitychange'));
    await controller.idle();
    expect(asked).toContain('/api/recipes');
  });

  it('refreshes a recent copy anyway when the cache was emptied under it', async () => {
    const { asked, cache, controller } = start();
    await controller.idle();
    // The browser (or a new version) cleared the cache; the stamp in localStorage stayed.
    cache.entries.clear();
    asked.length = 0;
    document.dispatchEvent(new Event('visibilitychange'));
    await controller.idle();
    expect(asked).toContain('/api/recipes');
    expect(cache.paths()).toContain('/api/recipes');
  });
});

describe('the photo store beside the copy (#412)', () => {
  const photoStore = () => ({
    sync: vi.fn<() => Promise<void>>(async () => undefined),
    clear: vi.fn<() => Promise<void>>(async () => undefined),
    yieldToCopy: vi.fn<() => Promise<void>>(async () => undefined),
  });

  it('is filled after each refresh of the copy', async () => {
    const photos = photoStore();
    const { controller } = start(EMPTY_STATE, false, photos);
    await controller.idle();
    expect(photos.sync).toHaveBeenCalledTimes(1);
    await controller.refreshNow();
    expect(photos.sync).toHaveBeenCalledTimes(2);
  });

  it('takes up where it was on start, even when the copy is fresh enough to skip', async () => {
    const photos = photoStore();
    const fresh = { ...EMPTY_STATE, syncedAt: clock, units: 'metric_weight' as const };
    const { asked, controller } = start(fresh, true, photos);
    await controller.idle();
    expect(asked).toEqual([]);
    expect(photos.sync).toHaveBeenCalledTimes(1);
    // Later skipped refreshes leave it be.
    document.dispatchEvent(new Event('visibilitychange'));
    await controller.idle();
    expect(photos.sync).toHaveBeenCalledTimes(1);
  });

  it('gives way while the copy itself ran out of storage: recipes come before photos', async () => {
    const photos = photoStore();
    localStorage.setItem(OFFLINE_STATE_KEY, JSON.stringify(EMPTY_STATE));
    reloadOfflineState();
    const cache = new FakeCache();
    cache.quota = 0;
    controller = createOfflineController({
      fetch: async (url) => new Response(JSON.stringify(LIBRARY[url] ?? {})),
      openCache: async () => cache.asCache(),
      units: () => 'metric_weight',
      now: () => clock,
      photos,
    });
    await controller.idle();
    expect(getOfflineState().storageFull).toBe(true);
    expect(photos.sync).not.toHaveBeenCalled();
    expect(photos.yieldToCopy).toHaveBeenCalledTimes(1);
  });

  it('is emptied on signing out', async () => {
    const photos = photoStore();
    const { controller } = start(EMPTY_STATE, false, photos);
    await controller.idle();
    await controller.clear();
    expect(photos.clear).toHaveBeenCalledTimes(1);
  });

  it('is emptied on signing out even when emptying the copy fails', async () => {
    const photos = photoStore();
    const { cache, controller } = start(EMPTY_STATE, false, photos);
    await controller.idle();
    cache.keys = async () => {
      throw new DOMException('The cache is gone', 'InvalidStateError');
    };
    const logged = vi.spyOn(console, 'error').mockImplementation(() => undefined);
    await controller.clear();
    expect(photos.clear).toHaveBeenCalledTimes(1);
    logged.mockRestore();
  });

  it('gives way when saving a viewed page runs out of storage', async () => {
    const photos = photoStore();
    const fresh = { ...EMPTY_STATE, syncedAt: clock, units: 'metric_weight' as const };
    const { cache, controller } = start(fresh, true, photos);
    await controller.idle();
    // Only the saved list fits.
    cache.quota = 1;
    controller.viewed('r1', null);
    await controller.idle();
    expect(getOfflineState().storageFull).toBe(true);
    expect(photos.yieldToCopy).toHaveBeenCalledTimes(1);
  });
});

describe('signing out (#47)', () => {
  it('clears the copy and its bookkeeping', async () => {
    const { cache, controller } = start({ ...EMPTY_STATE, recent: ['r1'] });
    await controller.idle();
    expect(cache.paths().length).toBeGreaterThan(0);
    await controller.clear();
    expect(cache.paths()).toEqual([]);
    expect(getOfflineState()).toEqual(EMPTY_STATE);
  });

  it('neither fills nor refreshes the copy while nobody is signed in', async () => {
    sessionEnded();
    const { asked, controller } = start();
    await controller.idle();
    controller.refreshNow();
    await controller.idle();
    expect(asked).toEqual([]);
  });

  it('stops a refresh the server answers 401, never taking it for recipes gone', async () => {
    const { cache } = start(EMPTY_STATE, true);
    controller?.stop();
    cache.entries.set('/api/recipes/r1/view?units=metric_weight', new Response('{}'));
    const signedOut = createOfflineController({
      fetch: async () => new Response('{"code":"signed_out"}', { status: 401 }),
      openCache: async () => cache.asCache(),
      units: () => 'metric_weight',
      now: () => clock,
    });
    controller = signedOut;
    await signedOut.idle();
    expect(cache.paths()).toEqual(['/api/recipes', '/api/recipes/r1/view?units=metric_weight']);
  });
});
