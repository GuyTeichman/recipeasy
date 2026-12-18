import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { reportReachable, resetConnection } from './connection';
import {
  CHANGE_DELAY_MS,
  createOfflineController,
  type OfflineController,
  PROBE_INTERVAL_MS,
  SYNC_INTERVAL_MS,
} from './controller';
import { FakeCache } from './fakeCache';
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

function start(stored = EMPTY_STATE) {
  localStorage.setItem(OFFLINE_STATE_KEY, JSON.stringify(stored));
  reloadOfflineState();
  const cache = new FakeCache();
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

  it('skips the start refresh when the last one is recent and in the same units', async () => {
    const { asked, controller } = start({
      ...EMPTY_STATE,
      syncedAt: clock - SYNC_INTERVAL_MS + 1,
      units: 'metric_weight',
    });
    await controller.idle();
    expect(asked).toEqual([]);
  });

  it('refreshes anyway when the units changed since', async () => {
    const { asked, controller } = start({ ...EMPTY_STATE, syncedAt: clock, units: 'as_entered' });
    await controller.idle();
    expect(asked).toContain('/api/recipes/r1/view?units=metric_weight');
  });

  it('forgets pins of recipes deleted on the server', async () => {
    const { controller } = start({ ...EMPTY_STATE, pinned: ['r1', 'deleted'] });
    await controller.idle();
    expect(getOfflineState().pinned).toEqual(['r1']);
  });

  it('refreshes once, shortly after a burst of saved changes, even if recently refreshed', async () => {
    vi.useFakeTimers();
    const { asked, controller } = start({
      ...EMPTY_STATE,
      syncedAt: clock,
      units: 'metric_weight',
    });
    controller.changed();
    controller.changed();
    await vi.advanceTimersByTimeAsync(CHANGE_DELAY_MS);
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

  it('pins a page and saves it; unpinning drops its extras', async () => {
    const { cache, controller } = start({
      ...EMPTY_STATE,
      syncedAt: clock,
      units: 'metric_weight',
      scales: {},
    });
    controller.pinToggled('r1');
    await controller.idle();
    expect(getOfflineState().pinned).toEqual(['r1']);
    expect(cache.paths()).toContain('/api/recipes/r1/view?units=metric_weight');
    cache.entries.set('/api/recipes/r1/photo?v=1', new Response('jpeg'));
    controller.pinToggled('r1');
    await controller.idle();
    expect(getOfflineState().pinned).toEqual([]);
    expect(cache.paths()).not.toContain('/api/recipes/r1/photo?v=1');
  });

  it('while the server is out of reach, checks for it, and refreshes when it is back', async () => {
    vi.useFakeTimers();
    const { asked, controller } = start({
      ...EMPTY_STATE,
      syncedAt: clock - SYNC_INTERVAL_MS,
      units: 'metric_weight',
    });
    reportReachable(false);
    await controller.idle();
    asked.length = 0;
    await vi.advanceTimersByTimeAsync(PROBE_INTERVAL_MS);
    expect(asked).toContain('/api/health');
    // The probe's answer marks the server reachable (the fetch observer does that in the app),
    // long enough after the start's refresh for another.
    clock += SYNC_INTERVAL_MS;
    reportReachable(true);
    await controller.idle();
    expect(asked).toContain('/api/recipes');
  });
});
