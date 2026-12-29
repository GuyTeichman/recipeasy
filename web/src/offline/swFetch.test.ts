import { describe, expect, it, vi } from 'vitest';
import { FakeCache } from '../test/fakeCache';
import {
  answerApi,
  deleteOldCaches,
  isGatewayError,
  isKeptPhotoUrl,
  isOfflinePath,
  networkThenCache,
  OFFLINE_CACHE,
  OFFLINE_HEADER,
  PHOTO_CACHE,
  SYNC_HEADER,
} from './swFetch';

const VIEW = '/api/recipes/r1/view?units=metric_weight';
const request = (path = VIEW) => new Request(new URL(path, 'http://app.test'));
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

function setup(saved?: unknown) {
  const cache = new FakeCache();
  if (saved !== undefined) cache.entries.set(VIEW, json(saved));
  return {
    cache,
    deps: (fetch: (r: Request) => Promise<Response>) => ({
      fetch,
      cache: async () => cache.asCache(),
      timeoutMs: 50,
    }),
  };
}

describe('isOfflinePath', () => {
  it('admits recipe paths and the ingredient and unit lists, never imports, settings or search', () => {
    expect(isOfflinePath('/api/recipes')).toBe(true);
    expect(isOfflinePath('/api/recipes/r1/view')).toBe(true);
    expect(isOfflinePath('/api/recipes/r1/photo')).toBe(true);
    expect(isOfflinePath('/api/imports/j1/original')).toBe(false);
    expect(isOfflinePath('/api/settings/kitchen-region')).toBe(false);
    // The lists a draft's form picks from offline (#106), but no ingredient's own page.
    expect(isOfflinePath('/api/ingredients')).toBe(true);
    expect(isOfflinePath('/api/units')).toBe(true);
    // The labels of the diet and allergen tags a recipe's page shows (#338).
    expect(isOfflinePath('/api/derived-tags')).toBe(true);
    expect(isOfflinePath('/api/ingredients/i1')).toBe(false);
    expect(isOfflinePath('/api/search')).toBe(false);
    expect(isOfflinePath('/api/recipesx')).toBe(false);
    // Every variant, which the recipe list shows beside the recipes (#283); nothing under it.
    expect(isOfflinePath('/api/variants')).toBe(true);
    expect(isOfflinePath('/api/variants/v1')).toBe(false);
    // The tags and the shelf layout the shelves are built from (#285); no other tag path or setting.
    expect(isOfflinePath('/api/tags')).toBe(true);
    expect(isOfflinePath('/api/tags/usage')).toBe(false);
    expect(isOfflinePath('/api/settings/shelves')).toBe(true);
    expect(isOfflinePath('/api/settings/kitchen-region')).toBe(false);
  });
});

describe('isKeptPhotoUrl', () => {
  it.each([
    ['/api/recipes/r1/photo?v=a.jpg', true],
    ['/api/recipes/r1/variants/v1/photo?v=a.jpg', true],
    ['/api/recipes/r1/steps/s1/photos/p1?v=a.jpg', true],
    // Unversioned: its bytes could change, so it is never answered from the store.
    ['/api/recipes/r1/photo', false],
    ['/api/recipes/r1/view?v=a', false],
    ['/api/photos', false],
    ['/api/imports/j1/photo?v=a.jpg', false],
  ])('%s: %s', (path, expected) => {
    expect(isKeptPhotoUrl(new URL(path, 'http://app.test'))).toBe(expected);
  });
});

describe('isGatewayError', () => {
  it.each([
    [502, 'text/plain', true],
    [503, 'text/html; charset=utf-8', true],
    [504, null, true],
    // The app's own answers, in JSON: a busy model, extraction off, a model that cannot be reached.
    [503, 'application/json', false],
    [502, 'application/json', false],
    [500, 'text/plain', false],
    [404, 'text/plain', false],
  ])('%i as %s: %s', (status, type, expected) => {
    const headers = type === null ? undefined : { 'content-type': type };
    expect(isGatewayError(new Response(null, { status, headers }))).toBe(expected);
  });
});

describe('deleteOldCaches', () => {
  it('drops the offline copies of other versions, and no other cache', async () => {
    // v2: a variant view's base changes gained their shown texts (#287); a v1 copy lacks them.
    expect(OFFLINE_CACHE).toBe('recipeasy-offline-v2');
    const names = new Set([
      'recipeasy-offline-v0',
      'recipeasy-offline-v1',
      OFFLINE_CACHE,
      'recipeasy-offline-v99',
      PHOTO_CACHE,
      'workbox-precache-v2-http://app.test/',
    ]);
    await deleteOldCaches({
      keys: async () => [...names],
      delete: async (name) => names.delete(name),
    });
    // The kept photos are not a version of the copy: they outlive a new one (#412).
    expect([...names]).toEqual([
      OFFLINE_CACHE,
      PHOTO_CACHE,
      'workbox-precache-v2-http://app.test/',
    ]);
  });
});

describe('networkThenCache', () => {
  it("answers from the network when it can, refreshing a kept URL's copy", async () => {
    const { cache, deps } = setup({ title: 'Old' });
    const response = await networkThenCache(
      request(),
      deps(async () => json({ title: 'New' })),
    );
    expect(await response.json()).toEqual({ title: 'New' });
    expect(response.headers.has(OFFLINE_HEADER)).toBe(false);
    expect(await cache.json(VIEW)).toEqual({ title: 'New' });
  });

  it('never adds a URL the page did not choose to keep', async () => {
    const { cache, deps } = setup();
    await networkThenCache(
      request('/api/recipes/r2/view'),
      deps(async () => json({})),
    );
    expect(cache.paths()).toEqual([]);
  });

  it('drops the copy of a recipe the server says is gone', async () => {
    const { cache, deps } = setup({ title: 'Deleted elsewhere' });
    const response = await networkThenCache(
      request(),
      deps(async () => json({}, 404)),
    );
    expect(response.status).toBe(404);
    expect(cache.paths()).toEqual([]);
  });

  it("passes the page's own refresh straight to the network, never answering from the copy", async () => {
    const { deps } = setup({ title: 'Kept' });
    const sync = new Request(new URL(VIEW, 'http://app.test'), { headers: { [SYNC_HEADER]: '1' } });
    const failing = networkThenCache(
      sync,
      deps(async () => {
        throw new TypeError('Failed to fetch');
      }),
    );
    await expect(failing).rejects.toThrow(TypeError);
  });

  it('keeps the worker alive until a late answer has refreshed the copy', async () => {
    const { deps } = setup({ title: 'Kept' });
    const waitUntil = vi.fn<(work: Promise<unknown>) => void>();
    await networkThenCache(request(), { ...deps(async () => json({ title: 'New' })), waitUntil });
    expect(waitUntil).toHaveBeenCalledTimes(1);
  });

  it('does not overwrite the copy with an error answer', async () => {
    const { cache, deps } = setup({ title: 'Kept' });
    const response = await networkThenCache(
      request(),
      deps(async () => json({}, 500)),
    );
    expect(response.status).toBe(500);
    expect(await cache.json(VIEW)).toEqual({ title: 'Kept' });
  });

  it('answers from the copy, marked offline, when the network fails', async () => {
    const { deps } = setup({ title: 'Kept' });
    const response = await networkThenCache(
      request(),
      deps(async () => {
        throw new TypeError('Failed to fetch');
      }),
    );
    expect(await response.json()).toEqual({ title: 'Kept' });
    expect(response.headers.get(OFFLINE_HEADER)).toBe('1');
  });

  it.each([502, 503, 504])(
    'answers from the copy, marked offline, when a proxy answers %i for a server that is down',
    async (status) => {
      const { cache, deps } = setup({ title: 'Kept' });
      const response = await networkThenCache(
        request(),
        deps(async () => new Response('', { status })),
      );
      expect(await response.json()).toEqual({ title: 'Kept' });
      expect(response.headers.get(OFFLINE_HEADER)).toBe('1');
      expect(await cache.json(VIEW)).toEqual({ title: 'Kept' });
    },
  );

  it("passes on a proxy's answer when nothing is saved", async () => {
    const { deps } = setup();
    const response = await networkThenCache(
      request(),
      deps(async () => new Response('', { status: 502 })),
    );
    expect(response.status).toBe(502);
  });

  it('gives a network error when the network fails and nothing is saved', async () => {
    const { deps } = setup();
    const response = await networkThenCache(
      request(),
      deps(async () => {
        throw new TypeError('Failed to fetch');
      }),
    );
    expect(response.type).toBe('error');
  });

  it('answers from the copy when the network is too slow, and refreshes it once it answers', async () => {
    const { cache, deps } = setup({ title: 'Kept' });
    let answer: (r: Response) => void = () => undefined;
    const slow = new Promise<Response>((resolve) => (answer = resolve));
    const response = await networkThenCache(
      request(),
      deps(() => slow),
    );
    expect(response.headers.get(OFFLINE_HEADER)).toBe('1');
    expect(await response.json()).toEqual({ title: 'Kept' });
    answer(json({ title: 'Late' }));
    await vi.waitFor(async () => expect(await cache.json(VIEW)).toEqual({ title: 'Late' }));
  });

  it('keeps waiting for a slow network when nothing is saved', async () => {
    const { deps } = setup();
    const slow = new Promise<Response>((resolve) =>
      setTimeout(() => resolve(json({ ok: 1 })), 100),
    );
    const response = await networkThenCache(
      request(),
      deps(() => slow),
    );
    expect(await response.json()).toEqual({ ok: 1 });
  });
});

describe('answerApi', () => {
  const PHOTO = '/api/recipes/r1/photo?v=a.jpg';

  function routes({ kept, saved }: { kept?: string; saved?: string } = {}) {
    const photos = new FakeCache();
    if (kept) photos.entries.set(PHOTO, new Response(kept));
    const copy = new FakeCache();
    if (saved) copy.entries.set(PHOTO, new Response(saved));
    const fetch = vi.fn<(r: Request) => Promise<Response>>(
      async () => new Response('from the server'),
    );
    return {
      fetch,
      deps: (withPhotos = true) => ({
        fetch,
        cache: async () => copy.asCache(),
        photos: async () => (withPhotos ? photos.asCache() : undefined),
        timeoutMs: 50,
      }),
    };
  }

  it('answers a kept photo from the device, even online, unmarked', async () => {
    const { fetch, deps } = routes({ kept: 'kept bytes', saved: 'copy bytes' });
    const response = await answerApi(request(PHOTO), deps());
    expect(await response.text()).toBe('kept bytes');
    expect(response.headers.has(OFFLINE_HEADER)).toBe(false);
    expect(fetch).not.toHaveBeenCalled();
  });

  it('asks the network first for a photo not kept, as before', async () => {
    const { fetch, deps } = routes({ saved: 'copy bytes' });
    const response = await answerApi(request(PHOTO), deps());
    expect(await response.text()).toBe('from the server');
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it('falls back to the offline copy when no photo store exists', async () => {
    const { deps } = routes({ saved: 'copy bytes' });
    const offline = vi.fn<(r: Request) => Promise<Response>>(async () => {
      throw new TypeError('Failed to fetch');
    });
    const response = await answerApi(request(PHOTO), { ...deps(false), fetch: offline });
    expect(await response.text()).toBe('copy bytes');
    expect(response.headers.get(OFFLINE_HEADER)).toBe('1');
  });

  it('never answers anything but a versioned photo from the photo store', async () => {
    const { fetch, deps } = routes();
    await answerApi(request(VIEW), deps());
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it("passes the page's own refresh to the network, even for a kept photo", async () => {
    const { fetch, deps } = routes({ kept: 'kept bytes' });
    const sync = new Request(new URL(PHOTO, 'http://app.test'), {
      headers: { [SYNC_HEADER]: '1' },
    });
    const response = await answerApi(sync, deps());
    expect(await response.text()).toBe('from the server');
    expect(fetch).toHaveBeenCalledTimes(1);
  });
});
