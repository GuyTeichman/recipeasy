import { describe, expect, it, vi } from 'vitest';
import type { OfflinePhotoOut, OfflinePhotosOut } from '../api/generated/recipeasy.schemas';
import { FakeCache } from '../test/fakeCache';
import {
  fillOrder,
  PHOTO_BATCH,
  PHOTO_LIST_URL,
  type PhotoCount,
  type PhotoSyncDeps,
  syncPhotos,
  type WaitReason,
} from './photos';
import { SYNC_HEADER } from './swFetch';

// An invented library. r2 changed last; r1 is listed first here so the client's own sort is what is tested.
const A = '/api/recipes/r1/photo?v=a.jpg';
const B = '/api/recipes/r1/steps/s1/photos/p1?v=b.jpg';
const C = '/api/recipes/r2/photo?v=c.jpg';
const D = '/api/recipes/r2/variants/v1/photo?v=d.jpg';
const E = '/api/recipes/r2/steps/s2/photos/p2?v=e.jpg';
const R1 = '2026-03-01T10:00:00Z';
const R2 = '2026-05-01T10:00:00Z';
const photo = (url: string, bytes: number, kind: 'dish' | 'step', id: string, at: string) =>
  ({ url, bytes, kind, recipe_id: id, recipe_updated_at: at }) satisfies OfflinePhotoOut;
const LIBRARY: OfflinePhotoOut[] = [
  photo(A, 100, 'dish', 'r1', R1),
  photo(B, 200, 'step', 'r1', R1),
  photo(C, 300, 'dish', 'r2', R2),
  photo(D, 50, 'dish', 'r2', R2),
  photo(E, 400, 'step', 'r2', R2),
];
// 100 + 200 + 300 + 50 + 400
const TOTAL = 1050;
// Dish photos first, the recipe changed last first (r2: its own, then its variant's), then step photos likewise.
const FILL_ORDER = [C, D, A, E, B];

/** A photo as the server sends it. */
const image = (body: BodyInit = 'x') =>
  new Response(body, { headers: { 'content-type': 'image/jpeg' } });

const listOf = (photos: OfflinePhotoOut[]): OfflinePhotosOut => ({
  photos,
  total_bytes: photos.reduce((sum, p) => sum + p.bytes, 0),
});

interface Setup {
  list?: OfflinePhotosOut;
  etag?: string;
  /** How a photo's request is answered; by default a body of its listed size. */
  answer?: (url: string) => Promise<Response> | Response;
  listAnswer?: (init?: RequestInit) => Promise<Response> | Response;
}

function setup({ list = listOf(LIBRARY), etag = '"t1"', answer, listAnswer }: Setup = {}) {
  const cache = new FakeCache();
  const asked: string[] = [];
  const inits: Record<string, RequestInit | undefined> = {};
  const sizes = new Map(list.photos.map((p) => [p.url, p.bytes]));
  const fetch = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>(async (url, init) => {
    asked.push(url);
    inits[url] = init;
    if (url === PHOTO_LIST_URL) {
      if (listAnswer) return listAnswer(init);
      return new Response(JSON.stringify(list), { headers: { ETag: etag } });
    }
    if (answer) return answer(url);
    return image(new Uint8Array(sizes.get(url) ?? 1));
  });
  const counts: PhotoCount[] = [];
  const deps = (more: Partial<PhotoSyncDeps> = {}): PhotoSyncDeps => ({
    fetch,
    cache: cache.asCache(),
    signal: new AbortController().signal,
    paused: () => false,
    mayDownload: () => null,
    fullAtBytes: null,
    progress: (count) => counts.push(count),
    ...more,
  });
  const photosAsked = () => asked.filter((url) => url !== PHOTO_LIST_URL);
  return { cache, asked, inits, fetch, counts, deps, photosAsked };
}

const keep = (cache: FakeCache, ...urls: string[]) => {
  for (const url of urls) cache.entries.set(url, new Response('kept'));
};

describe('fillOrder', () => {
  it('puts dish photos first, then step photos, each from the recipe changed last', () => {
    expect(fillOrder(LIBRARY).map((p) => p.url)).toEqual(FILL_ORDER);
  });
});

describe('syncPhotos', () => {
  it('downloads every listed photo into an empty store, in fill order, and keeps the list', async () => {
    const { cache, deps, photosAsked } = setup();
    const result = await syncPhotos(deps());
    expect(result.outcome).toEqual({ status: 'done' });
    expect(photosAsked()).toEqual(FILL_ORDER);
    expect(cache.paths()).toEqual([...LIBRARY.map((p) => p.url), PHOTO_LIST_URL].sort());
    expect(result.count).toEqual({ kept: 5, total: 5, keptBytes: TOTAL, totalBytes: TOTAL });
  });

  it('asks for photos past the offline copy, and keeps them out of the HTTP cache', async () => {
    const { deps, inits } = setup();
    await syncPhotos(deps());
    expect(new Headers(inits[C]?.headers).get(SYNC_HEADER)).toBe('1');
    expect(inits[C]?.cache).toBe('no-store');
    // The first list is asked for unconditionally.
    expect(new Headers(inits[PHOTO_LIST_URL]?.headers).has('If-None-Match')).toBe(false);
  });

  it('deletes kept photos the list no longer has, and fetches only the missing ones', async () => {
    const { cache, deps, photosAsked } = setup();
    const gone = '/api/recipes/r9/photo?v=z.jpg';
    keep(cache, A, gone);
    const result = await syncPhotos(deps());
    expect(photosAsked()).toEqual([C, D, E, B]);
    expect(cache.paths()).not.toContain(gone);
    expect(cache.paths()).toContain(A);
    expect(result.count).toEqual({ kept: 5, total: 5, keptBytes: TOTAL, totalBytes: TOTAL });
  });

  it("asks with the kept list's tag, and on a 304 works from the kept list", async () => {
    const { cache, deps, inits, photosAsked } = setup({
      listAnswer: () => new Response(null, { status: 304 }),
    });
    cache.entries.set(
      PHOTO_LIST_URL,
      new Response(JSON.stringify(listOf(LIBRARY)), { headers: { ETag: '"t1"' } }),
    );
    // Every photo kept but one, which the browser evicted.
    keep(cache, A, B, C, D);
    const result = await syncPhotos(deps());
    expect(new Headers(inits[PHOTO_LIST_URL]?.headers).get('If-None-Match')).toBe('"t1"');
    expect(photosAsked()).toEqual([E]);
    expect(result.outcome).toEqual({ status: 'done' });
    expect(result.count).toEqual({ kept: 5, total: 5, keptBytes: TOTAL, totalBytes: TOTAL });
  });

  it.each([
    ['the network fails', () => Promise.reject(new TypeError('Failed to fetch'))],
    ['nobody is signed in', () => new Response('{}', { status: 401 })],
    ['a proxy says the server is down', () => new Response('down', { status: 502 })],
    ['a 304 comes with no list kept', () => new Response(null, { status: 304 })],
  ])('stops, deleting nothing, when the list cannot be read: %s', async (_, listAnswer) => {
    const { cache, deps, photosAsked } = setup({ listAnswer });
    const gone = '/api/recipes/r9/photo?v=z.jpg';
    keep(cache, gone);
    const result = await syncPhotos(deps());
    expect(result.outcome).toEqual({ status: 'failed' });
    expect(photosAsked()).toEqual([]);
    expect(cache.paths()).toEqual([gone]);
  });

  it.each([
    ['deleted since the list was read', 404],
    ['gone', 410],
    // One photo the server cannot read must not block all the rest.
    ['failing on the server', 500],
  ])('skips a photo %s (%i), and keeps the rest', async (_, status) => {
    const { cache, deps } = setup({
      answer: (url) => (url === C ? new Response('{}', { status }) : image()),
    });
    const result = await syncPhotos(deps());
    expect(result.outcome).toEqual({ status: 'done' });
    expect(cache.paths()).not.toContain(C);
    // Every listed photo but C's 300 bytes.
    expect(result.count).toEqual({ kept: 4, total: 5, keptBytes: 750, totalBytes: TOTAL });
  });

  it.each([
    ['nobody is signed in', 401, 'application/json'],
    ['refused', 403, 'application/json'],
    ['asked to slow down', 429, 'application/json'],
    ['a proxy says the server is down', 502, 'text/plain'],
    ['a proxy times out', 504, 'text/html'],
  ])('stops when %s (%i), keeping what it had', async (_, status, type) => {
    const { cache, deps, photosAsked } = setup({
      answer: (url) =>
        url === A ? new Response('no', { status, headers: { 'content-type': type } }) : image(),
    });
    const result = await syncPhotos(deps({ parallel: 1 }));
    expect(result.outcome).toEqual({ status: 'failed' });
    expect(photosAsked()).toEqual([C, D, A]);
    expect(cache.paths()).toEqual([C, D, PHOTO_LIST_URL].sort());
  });

  it("never keeps an answer that is not a photo (a proxy's or a sign-in page), and stops", async () => {
    const { cache, deps, photosAsked } = setup({
      answer: (url) =>
        url === A
          ? new Response('<html>Sign in</html>', { headers: { 'content-type': 'text/html' } })
          : image(),
    });
    const result = await syncPhotos(deps({ parallel: 1 }));
    expect(result.outcome).toEqual({ status: 'failed' });
    expect(photosAsked()).toEqual([C, D, A]);
    expect(cache.paths()).toEqual([C, D, PHOTO_LIST_URL].sort());
  });

  it('stops when a photo breaks off mid-body, but settles only once those under way are in', async () => {
    const broken = new ReadableStream({
      start: (controller) => controller.error(new TypeError('Connection reset')),
    });
    let releaseD: () => void = () => undefined;
    const dHeld = new Promise<void>((resolve) => (releaseD = resolve));
    let aDone: () => void = () => undefined;
    const aFailed = new Promise<void>((resolve) => (aDone = resolve));
    const { cache, deps, photosAsked } = setup({
      answer: async (url) => {
        if (url === A) {
          // A's body fails as it is written, a moment after its answer.
          setTimeout(aDone, 5);
          return image(broken);
        }
        if (url === D) await dHeld;
        return image();
      },
    });
    // C, D and A go out side by side.
    let settled = false;
    const run = syncPhotos(deps()).then((result) => {
      settled = true;
      return result;
    });
    await aFailed;
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(photosAsked()).toEqual([C, D, A]);
    // A has failed; D is still under way, so the run has not ended.
    expect(settled).toBe(false);
    releaseD();
    const result = await run;
    expect(result.outcome).toEqual({ status: 'failed' });
    expect(photosAsked()).toEqual([C, D, A]);
    expect(cache.paths()).toEqual([C, D, PHOTO_LIST_URL].sort());
    expect(result.count).toEqual({ kept: 2, total: 5, keptBytes: 350, totalBytes: TOTAL });
  });

  it('stops when the server goes out of reach mid-way, keeping what it had', async () => {
    const { cache, deps, photosAsked } = setup({
      answer: (url) => (url === A ? Promise.reject(new TypeError('Failed to fetch')) : image()),
    });
    const result = await syncPhotos(deps({ parallel: 1 }));
    expect(result.outcome).toEqual({ status: 'failed' });
    expect(photosAsked()).toEqual([C, D, A]);
    expect(cache.paths()).toEqual([C, D, PHOTO_LIST_URL].sort());
    expect(result.count).toEqual({ kept: 2, total: 5, keptBytes: 350, totalBytes: TOTAL });
  });

  it('stops when storage runs out, deletes nothing kept, and records the size it ran out at', async () => {
    const { cache, deps } = setup();
    // The list and two photos fit.
    cache.quota = 3;
    const result = await syncPhotos(deps({ parallel: 1 }));
    expect(result.outcome).toEqual({ status: 'full' });
    expect(result.fullAtBytes).toBe(TOTAL);
    expect(cache.paths()).toEqual([C, D, PHOTO_LIST_URL].sort());
    expect(result.count).toEqual({ kept: 2, total: 5, keptBytes: 350, totalBytes: TOTAL });
  });

  it('does not try again while full, until the library shrinks', async () => {
    const still = setup();
    const full = await syncPhotos(still.deps({ fullAtBytes: TOTAL }));
    expect(full.outcome).toEqual({ status: 'full' });
    expect(full.fullAtBytes).toBe(TOTAL);
    expect(still.photosAsked()).toEqual([]);

    const shrank = setup();
    const result = await syncPhotos(shrank.deps({ fullAtBytes: TOTAL + 1 }));
    expect(result.outcome).toEqual({ status: 'done' });
    expect(result.fullAtBytes).toBeNull();
    expect(shrank.photosAsked()).toEqual(FILL_ORDER);
  });

  it('downloads nothing while paused, but still reads the list, deletes and counts', async () => {
    const { cache, deps, photosAsked } = setup();
    const gone = '/api/recipes/r9/photo?v=z.jpg';
    keep(cache, A, gone);
    const result = await syncPhotos(deps({ paused: () => true }));
    expect(result.outcome).toEqual({ status: 'paused' });
    expect(photosAsked()).toEqual([]);
    expect(cache.paths()).toEqual([A, PHOTO_LIST_URL].sort());
    expect(result.count).toEqual({ kept: 1, total: 5, keptBytes: 100, totalBytes: TOTAL });
  });

  it('waits, saying why, when the caller says it may not download now', async () => {
    const { deps, photosAsked } = setup();
    const result = await syncPhotos(deps({ mayDownload: () => 'mobile-data' }));
    expect(result.outcome).toEqual({ status: 'waiting', reason: 'mobile-data' });
    expect(photosAsked()).toEqual([]);
    expect(result.count.kept).toBe(0);
  });

  it('asks again between batches, with what each weighs, and stops at the batch it is told to', async () => {
    // One more step photo than a batch holds, for r1.
    const many = Array.from({ length: PHOTO_BATCH + 1 }, (_, i) =>
      photo(`/api/recipes/r1/steps/s1/photos/p${i}?v=${i}.jpg`, 10, 'step', 'r1', R1),
    );
    const { deps, photosAsked } = setup({ list: listOf(many) });
    const answers: (WaitReason | null)[] = [null, 'low-storage'];
    const mayDownload = vi.fn<(batchBytes: number) => Promise<WaitReason | null>>(
      async () => answers.shift() ?? null,
    );
    const result = await syncPhotos(deps({ mayDownload }));
    expect(result.outcome).toEqual({ status: 'waiting', reason: 'low-storage' });
    // The first batch: 20 photos of 10 bytes; the second: the one left.
    expect(mayDownload.mock.calls).toEqual([[200], [10]]);
    expect(photosAsked()).toHaveLength(PHOTO_BATCH);
    expect(result.count).toEqual({
      kept: PHOTO_BATCH,
      total: PHOTO_BATCH + 1,
      keptBytes: PHOTO_BATCH * 10,
      totalBytes: (PHOTO_BATCH + 1) * 10,
    });
  });

  it('pauses between photos once asked to, finishing those under way', async () => {
    let pause = false;
    const answer = async () => {
      pause = true;
      return image();
    };
    const paused = setup({ answer });
    const result = await syncPhotos(paused.deps({ paused: () => pause, parallel: 1 }));
    expect(result.outcome).toEqual({ status: 'paused' });
    expect(paused.photosAsked()).toEqual([C]);
    expect(result.count.kept).toBe(1);
  });

  it('stops at once when aborted, keeping what it had', async () => {
    const controller = new AbortController();
    const { cache, deps, photosAsked } = setup({
      answer: (url) => {
        if (url === D) controller.abort();
        return image();
      },
    });
    const result = await syncPhotos(deps({ signal: controller.signal, parallel: 1 }));
    expect(result.outcome).toEqual({ status: 'stopped' });
    expect(photosAsked()).toEqual([C, D]);
    expect(cache.paths()).toContain(C);
  });

  it('keeps at most three photo requests in flight', async () => {
    let inFlight = 0;
    let most = 0;
    const many = Array.from({ length: 10 }, (_, i) =>
      photo(`/api/recipes/r${i}/photo?v=${i}.jpg`, 10, 'dish', `r${i}`, R1),
    );
    const { deps, photosAsked } = setup({
      list: listOf(many),
      answer: async () => {
        inFlight += 1;
        most = Math.max(most, inFlight);
        await new Promise((resolve) => setTimeout(resolve, 2));
        inFlight -= 1;
        return image();
      },
    });
    await syncPhotos(deps());
    expect(photosAsked()).toHaveLength(10);
    expect(most).toBe(3);
  });

  it('reports its progress as each photo is kept', async () => {
    const { counts, deps } = setup();
    await syncPhotos(deps({ parallel: 1 }));
    // First the count from the list (nothing kept), then C, D, A, E, B: 300, 350, 450, 850, 1050 bytes.
    expect(counts.map((c) => [c.kept, c.keptBytes])).toEqual([
      [0, 0],
      [1, 300],
      [2, 350],
      [3, 450],
      [4, 850],
      [5, 1050],
    ]);
  });
});
