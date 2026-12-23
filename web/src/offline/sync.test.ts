import { describe, expect, it } from 'vitest';
import { FakeCache } from '../test/fakeCache';
import { EMPTY_STATE, type OfflineState } from './policy';
import { photoUrls, savePage, syncAll, Unreachable } from './sync';
import { OFFLINE_HEADER, SYNC_HEADER } from './swFetch';

// Invented sample data: two recipes, the first with a photo, a step photo and one variant.
const step = (id: string, photos: string[] = []) => ({
  id,
  photos: photos.map((url, i) => ({ id: `${id}-p${i}`, url })),
});
const view = (id: string, photo: string | null, steps = [step('s')]) => ({
  id,
  photo_url: photo,
  lines: [],
  steps,
});
const SERVER: Record<string, unknown> = {
  '/api/recipes': [
    { id: 'r1', updated_at: '2026-02-01T00:00:00Z' },
    { id: 'r2', updated_at: '2026-01-01T00:00:00Z' },
  ],
  // Every variant, for the recipe list (#283).
  '/api/variants': [{ id: 'v1', recipe_id: 'r1' }],
  // The tags and shelf layout its shelves are built from (#285).
  '/api/tags': [],
  '/api/settings/shelves': { order: [], hidden: [] },
  '/api/recipes/r1/view?units=metric_weight': view('r1', '/api/recipes/r1/photo?v=1', [
    step('s1', ['/api/recipes/r1/steps/s1/photos/p1?v=a']),
  ]),
  '/api/recipes/r1/view?factor=2&units=metric_weight': view('r1', '/api/recipes/r1/photo?v=1'),
  '/api/recipes/r1/variants': [{ id: 'v1', status: 'ok' }],
  '/api/recipes/r1/variants/v1': { id: 'v1', operations: [] },
  '/api/recipes/r1/variants/v1/view?units=metric_weight': view('r1', '/api/recipes/r1/photo?v=1'),
  // The variant weighs 1200 g, so 1.5 kg of it is x1.25; the base is read at that factor (#190).
  '/api/recipes/r1/variants/v1/view?yield_amount=1.5&yield_unit=kg&units=metric_weight': {
    ...view('r1', '/api/recipes/r1/photo?v=1'),
    factor: 1.25,
  },
  '/api/recipes/r1/view?factor=1.25&units=metric_weight': view('r1', '/api/recipes/r1/photo?v=1'),
  '/api/recipes/r2/view?units=metric_weight': view('r2', '/api/recipes/r2/photo?v=1'),
  // A second variant of r1 with its own photo (#176): its view gives that photo in place of the base's.
  '/api/recipes/r1/variants/v2': { id: 'v2', operations: [] },
  '/api/recipes/r1/variants/v2/view?units=metric_weight': view(
    'r1',
    '/api/recipes/r1/variants/v2/photo?v=2',
  ),
  '/api/recipes/r1/variants/v2/photo?v=2': 'jpeg-v2',
  '/api/recipes/r2/variants': [],
  '/api/recipes/r1/photo?v=1': 'jpeg-r1',
  '/api/recipes/r1/steps/s1/photos/p1?v=a': 'jpeg-p1',
  '/api/recipes/r2/photo?v=1': 'jpeg-r2',
  // What a draft's form needs offline (#106): each recipe as stored, the ingredients and units.
  '/api/recipes/r1': { id: 'r1', revision: 4 },
  '/api/recipes/r2': { id: 'r2', revision: 1 },
  // What the diet card names its tags by (#338).
  '/api/derived-tags': { tags: [], flags: [] },
  '/api/ingredients': [{ id: 'i1', name: 'Invented flour' }],
  '/api/units': [{ name: 'g' }],
};

function server(overrides: Record<string, number | 'down' | 'offline'> = {}) {
  const asked: string[] = [];
  const fetch = async (url: string) => {
    asked.push(url);
    const override = overrides[url];
    if (override === 'down') throw new TypeError('Failed to fetch');
    if (override === 'offline') {
      return new Response('{}', { headers: { [OFFLINE_HEADER]: '1' } });
    }
    if (typeof override === 'number') return new Response('{}', { status: override });
    if (!(url in SERVER)) return new Response('{}', { status: 404 });
    return new Response(JSON.stringify(SERVER[url]));
  };
  return { fetch, asked };
}

const keptR1: OfflineState = {
  ...EMPTY_STATE,
  recent: ['r1'],
  scales: { r1: { kind: 'factor', value: 2 } },
};

const deps = (
  cache: FakeCache,
  fetch: (url: string, init?: RequestInit) => Promise<Response>,
  state = keptR1,
) => ({
  fetch,
  cache: cache.asCache(),
  units: 'metric_weight' as const,
  state,
});

const EVERY_DEFAULT = [
  '/api/derived-tags',
  '/api/ingredients',
  '/api/recipes',
  '/api/recipes/r1',
  '/api/recipes/r2',
  '/api/units',
  '/api/recipes/r1/variants',
  '/api/recipes/r1/variants/v1',
  '/api/recipes/r1/variants/v1/view?units=metric_weight',
  '/api/recipes/r1/view?units=metric_weight',
  '/api/recipes/r2/variants',
  '/api/recipes/r2/view?units=metric_weight',
  '/api/variants',
  '/api/tags',
  '/api/settings/shelves',
];
const R1_EXTRAS = [
  '/api/recipes/r1/photo?v=1',
  '/api/recipes/r1/steps/s1/photos/p1?v=a',
  '/api/recipes/r1/view?factor=2&units=metric_weight',
];

describe('syncAll', () => {
  it("keeps every recipe's default view and variants, and only the kept page's photos and scale", async () => {
    const cache = new FakeCache();
    const result = await syncAll(deps(cache, server().fetch));
    expect(cache.paths()).toEqual([...EVERY_DEFAULT, ...R1_EXTRAS].sort());
    // r2 is not kept: its photo stays on the server.
    expect(cache.paths()).not.toContain('/api/recipes/r2/photo?v=1');
    expect(result.recipeIds).toEqual(new Set(['r1', 'r2']));
    expect(result.variantIds).toEqual(
      new Map([
        ['r1', new Set(['v1'])],
        ['r2', new Set()],
      ]),
    );
    expect(result.storageFull).toBe(false);
    expect(await cache.json('/api/recipes/r2/view?units=metric_weight')).toEqual(
      SERVER['/api/recipes/r2/view?units=metric_weight'],
    );
  });

  it('drops a deleted recipe and anything no longer kept', async () => {
    const cache = new FakeCache();
    for (const path of [
      '/api/recipes/gone/view?units=metric_weight',
      '/api/recipes/gone/photo?v=9',
      '/api/recipes/r2/photo?v=1',
      '/api/recipes/r1/view?units=as_entered',
    ]) {
      cache.entries.set(path, new Response('{}'));
    }
    await syncAll(deps(cache, server().fetch));
    expect(cache.paths()).toEqual([...EVERY_DEFAULT, ...R1_EXTRAS].sort());
  });

  it('does not fetch a photo it already has: its URL names the stored file', async () => {
    const cache = new FakeCache();
    cache.entries.set('/api/recipes/r1/photo?v=1', new Response('jpeg-r1'));
    const { fetch, asked } = server();
    await syncAll(deps(cache, fetch));
    expect(asked).not.toContain('/api/recipes/r1/photo?v=1');
  });

  // 502: a proxy's answer for a server that is down.
  it.each(['down', 'offline', 502] as const)(
    'stops and deletes nothing when the server is %s midway',
    async (failure) => {
      const cache = new FakeCache();
      cache.entries.set('/api/recipes/gone/view?units=metric_weight', new Response('{}'));
      const { fetch } = server({ '/api/recipes/r2/view?units=metric_weight': failure });
      await expect(syncAll(deps(cache, fetch))).rejects.toBeInstanceOf(Unreachable);
      expect(cache.paths()).toContain('/api/recipes/gone/view?units=metric_weight');
    },
  );

  it('keeps the saved copy of a view the server fails on (5xx) and drops one it refuses (4xx)', async () => {
    const cache = new FakeCache();
    const r2 = '/api/recipes/r2/view?units=metric_weight';
    const v1 = '/api/recipes/r1/variants/v1/view?units=metric_weight';
    cache.entries.set(r2, new Response('"old r2"'));
    cache.entries.set(v1, new Response('"old v1"'));
    await syncAll(deps(cache, server({ [r2]: 500, [v1]: 409 }).fetch));
    expect(await cache.json(r2)).toBe('old r2');
    expect(cache.paths()).not.toContain(v1);
  });

  it('out of storage among the photos, keeps the views and still drops what is unwanted', async () => {
    const cache = new FakeCache();
    cache.entries.set('/api/recipes/gone/view?units=metric_weight', new Response('{}'));
    // Room for the views, the scaled view and one stale entry (deleted last), not the photos.
    cache.quota = EVERY_DEFAULT.length + 2;
    const result = await syncAll(deps(cache, server().fetch));
    expect(result.storageFull).toBe(true);
    expect(result.recipeIds).toEqual(new Set(['r1', 'r2']));
    expect(cache.paths()).toEqual(
      [...EVERY_DEFAULT, '/api/recipes/r1/view?factor=2&units=metric_weight'].sort(),
    );
  });

  it('out of storage among the views, stops and deletes only what is certainly unwanted', async () => {
    const cache = new FakeCache();
    const gone = '/api/recipes/gone/view?units=metric_weight';
    const otherUnits = '/api/recipes/r2/view?units=as_entered';
    const unkeptPhoto = '/api/recipes/r2/photo?v=1';
    for (const path of [gone, otherUnits, unkeptPhoto]) cache.entries.set(path, new Response('{}'));
    cache.quota = 4;
    const result = await syncAll(deps(cache, server().fetch));
    expect(result).toMatchObject({ storageFull: true, recipeIds: null });
    // A deleted recipe and an unkept page's photo go; a view of a recipe that still exists stays
    // until a complete refresh says it is unwanted.
    expect(cache.paths()).toEqual(['/api/recipes', otherUnits]);
  });

  it('asks the worker to go straight to the network, so a slow server is waited for', async () => {
    const inits: (RequestInit | undefined)[] = [];
    const { fetch } = server();
    await syncAll(
      deps(new FakeCache(), (url, init) => {
        inits.push(init);
        return fetch(url);
      }),
    );
    expect(inits.length).toBeGreaterThan(0);
    for (const init of inits) expect(new Headers(init?.headers).get(SYNC_HEADER)).toBe('1');
  });

  it("keeps a kept page's photos when the server fails on its view this time", async () => {
    const cache = new FakeCache();
    const view = '/api/recipes/r1/view?units=metric_weight';
    cache.entries.set(view, new Response(JSON.stringify(SERVER[view])));
    cache.entries.set('/api/recipes/r1/photo?v=1', new Response('jpeg-r1'));
    await syncAll(deps(cache, server({ [view]: 500 }).fetch));
    expect(cache.paths()).toContain('/api/recipes/r1/photo?v=1');
    expect(cache.paths()).toContain('/api/recipes/r1/steps/s1/photos/p1?v=a');
  });

  it("puts a kept page's recipe first, so it is in even when storage runs out", async () => {
    const cache = new FakeCache();
    const state = { ...EMPTY_STATE, recent: ['r2'] };
    const { fetch, asked } = server();
    await syncAll(deps(cache, fetch, state));
    // What the start page shows, then the kept recipe before any other.
    expect(asked.slice(0, 5)).toEqual([
      '/api/recipes',
      '/api/variants',
      '/api/tags',
      '/api/settings/shelves',
      '/api/recipes/r2/view?units=metric_weight',
    ]);
  });
});

describe('savePage', () => {
  it("saves a variant page's views at its scale, its base's at the same scale, and its photos", async () => {
    const cache = new FakeCache();
    const state = {
      ...EMPTY_STATE,
      recent: ['r1/v1'],
      scales: { 'r1/v1': { kind: 'factor', value: 3 } as const },
    };
    const { fetch, asked } = server();
    await savePage(deps(cache, fetch, state), 'r1/v1');
    expect(asked).toEqual(
      expect.arrayContaining([
        '/api/recipes/r1/view?factor=3&units=metric_weight',
        '/api/recipes/r1/variants/v1/view?factor=3&units=metric_weight',
        '/api/recipes/r1/variants/v1',
        '/api/recipes/r1/photo?v=1',
      ]),
    );
  });

  it("keeps a kept variant page's own photo, as its view gives it (#176)", async () => {
    const cache = new FakeCache();
    const { fetch } = server();
    await savePage(deps(cache, fetch, { ...EMPTY_STATE, recent: ['r1/v2'] }), 'r1/v2');
    expect(cache.paths()).toContain('/api/recipes/r1/variants/v2/photo?v=2');
  });

  it("saves a variant page's base at the variant's own factor when it is scaled to a weight (#190)", async () => {
    const cache = new FakeCache();
    const scales = { 'r1/v1': { kind: 'weight', value: 1.5, unit: 'kg' } as const };
    const state = { ...EMPTY_STATE, recent: ['r1/v1'], scales };
    const { fetch, asked } = server();
    await savePage(deps(cache, fetch, state), 'r1/v1');
    const variantAt =
      '/api/recipes/r1/variants/v1/view?yield_amount=1.5&yield_unit=kg&units=metric_weight';
    const baseAt = '/api/recipes/r1/view?factor=1.25&units=metric_weight';
    expect(asked).toEqual(expect.arrayContaining([variantAt, baseAt]));
    expect(asked).not.toContain(
      '/api/recipes/r1/view?yield_amount=1.5&yield_unit=kg&units=metric_weight',
    );
    // Both stay through the clean-up that follows, which reads the factor from the saved variant view.
    expect(cache.paths()).toEqual(expect.arrayContaining([variantAt, baseAt]));
  });

  it("keeps a variant's base at its saved factor when the server fails on the scaled variant view", async () => {
    // A server error keeps the saved variant view (x1.25); its base at x1.25 must stay wanted, not be pruned.
    const variantAt =
      '/api/recipes/r1/variants/v1/view?yield_amount=1.5&yield_unit=kg&units=metric_weight';
    const baseAt = '/api/recipes/r1/view?factor=1.25&units=metric_weight';
    const cache = new FakeCache();
    cache.entries.set(variantAt, new Response(JSON.stringify({ factor: 1.25 })));
    cache.entries.set(baseAt, new Response('{}'));
    const scales = { 'r1/v1': { kind: 'weight', value: 1.5, unit: 'kg' } as const };
    const state = { ...EMPTY_STATE, recent: ['r1/v1'], scales };
    const { fetch } = server({ [variantAt]: 500 });
    await syncAll(deps(cache, fetch, state));
    expect(cache.paths()).toEqual(expect.arrayContaining([variantAt, baseAt]));
  });

  it('drops the photos and scaled views of pages no longer kept, but never a default view', async () => {
    const cache = new FakeCache();
    const evicted = [
      '/api/recipes/r2/photo?v=1',
      '/api/recipes/r2/view?factor=2&units=metric_weight',
    ];
    cache.entries.set('/api/recipes/r2/view?units=metric_weight', new Response('{}'));
    for (const path of evicted) cache.entries.set(path, new Response('{}'));
    await savePage(deps(cache, server().fetch), 'r1');
    for (const path of evicted) expect(cache.paths()).not.toContain(path);
    expect(cache.paths()).toEqual(
      expect.arrayContaining(['/api/recipes/r2/view?units=metric_weight', ...R1_EXTRAS]),
    );
  });

  it('deletes nothing when the server cannot be reached', async () => {
    const cache = new FakeCache();
    cache.entries.set('/api/recipes/r2/photo?v=1', new Response('{}'));
    const { fetch } = server({ '/api/recipes/r1/view?units=metric_weight': 'down' });
    await expect(savePage(deps(cache, fetch), 'r1')).rejects.toBeInstanceOf(Unreachable);
    expect(cache.paths()).toEqual(['/api/recipes/r2/photo?v=1']);
  });
});

describe('photoUrls', () => {
  it("lists the recipe's photo, its steps' and its sub-recipes', each once", () => {
    const sub = { lines: [], steps: [step('t', ['/sub.jpg', '/a.jpg'])] };
    expect(
      photoUrls({
        photo_url: '/a.jpg',
        steps: [step('s', ['/b.jpg'])],
        lines: [{ sub_recipe: sub }, { sub_recipe: null }] as never,
      } as never),
    ).toEqual(['/a.jpg', '/b.jpg', '/sub.jpg']);
  });

  it("lists a variant view's own photo, which it gives in place of the base's (#176)", () => {
    const own = '/api/recipes/r1/variants/v2/photo?v=2';
    expect(photoUrls({ photo_url: own, steps: [], lines: [] } as never)).toEqual([own]);
  });
});
