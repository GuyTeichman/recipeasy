import { getListOfflinePhotosUrl } from '../api/generated/recipeasy';
import type { OfflinePhotoOut, OfflinePhotosOut } from '../api/generated/recipeasy.schemas';
import { isGatewayError, OFFLINE_HEADER, SYNC_HEADER } from './swFetch';

/**
 * Filling the photo store (#412): every photo of the library kept on this device, in its own cache
 * (`PHOTO_CACHE`), when the cook chose to keep them all. The server's list (`GET /api/photos`) says
 * what there is; the store's own keys say what is kept, so a cache the browser emptied is simply
 * filled again and nothing is remembered as "done" apart from it. The list itself is kept in the
 * store too, with its ETag, so an unchanged library costs an empty 304.
 */

export const PHOTO_LIST_URL = getListOfflinePhotosUrl();
/** Between batches the job asks again whether it may download (the caller's checks may change). */
export const PHOTO_BATCH = 20;
/** Photo requests in flight at once: enough to hide latency, few enough to leave the server room. */
export const PHOTO_PARALLEL = 3;

/**
 * Why the store waits. The caller's checks say the first three (PR 3: Wi-Fi only, Data Saver, free
 * space); 'copy-full': the offline copy ran out of storage, and recipes come before photos.
 */
export type WaitReason = 'mobile-data' | 'data-saver' | 'low-storage' | 'copy-full';

export interface PhotoCount {
  kept: number;
  total: number;
  /** The listed sizes of the photos kept, not what the browser reports for the whole origin. */
  keptBytes: number;
  totalBytes: number;
}

export type PhotoOutcome =
  | { status: 'done' }
  | { status: 'paused' }
  | { status: 'waiting'; reason: WaitReason }
  | { status: 'full' }
  | { status: 'failed' }
  | { status: 'stopped' };

export interface PhotoSyncDeps {
  fetch: (url: string, init?: RequestInit) => Promise<Response>;
  cache: Cache;
  /** Aborted when the cook turns the setting off, or signs out. */
  signal: AbortSignal;
  paused: () => boolean;
  /**
   * Null: downloading may go ahead now; else why it waits. Asked before each batch, with the bytes
   * that batch will add, so a free-space check can leave its margin after it.
   */
  mayDownload: (batchBytes: number) => Promise<WaitReason | null> | WaitReason | null;
  /** The library's size when storage last ran out (`PhotoSetting.fullAtBytes`). */
  fullAtBytes: number | null;
  progress: (count: PhotoCount) => void;
  parallel?: number;
}

export interface PhotoSyncResult {
  outcome: PhotoOutcome;
  count: PhotoCount;
  /** What `PhotoSetting.fullAtBytes` is now. */
  fullAtBytes: number | null;
}

const isQuotaError = (error: unknown) =>
  error instanceof DOMException && error.name === 'QuotaExceededError';

/** Path and query, as a cache key and a listed URL are compared. */
const pathOf = (url: string) => {
  const parsed = new URL(url, 'http://app.invalid');
  return parsed.pathname + parsed.search;
};

const dishFirst = (photo: OfflinePhotoOut) => (photo.kind === 'dish' ? 0 : 1);

/**
 * The order to download in, so a partial fill is the most useful one: dish photos first (the list
 * and shelves show them), then step photos, each from the recipe changed last. Stable within a
 * recipe, keeping the server's order (its own photo, its variants', its steps' in order).
 */
export function fillOrder(photos: readonly OfflinePhotoOut[]): OfflinePhotoOut[] {
  return [...photos].sort(
    (a, b) =>
      dishFirst(a) - dishFirst(b) ||
      Date.parse(b.recipe_updated_at) - Date.parse(a.recipe_updated_at),
  );
}

/**
 * The server's list, asked with the kept list's ETag: a 304 answers from the kept one. Null when it
 * cannot be read (out of reach, signed out, a proxy's word that the server is down). A plain fetch,
 * not the generated client, which takes a 304 for an error.
 */
async function readList(deps: PhotoSyncDeps): Promise<OfflinePhotosOut | null> {
  const kept = await deps.cache.match(PHOTO_LIST_URL);
  const etag = kept?.headers.get('ETag');
  let response: Response;
  try {
    response = await deps.fetch(PHOTO_LIST_URL, {
      headers: etag ? { 'If-None-Match': etag } : {},
      signal: deps.signal,
    });
  } catch {
    return null;
  }
  try {
    if (response.status === 304) return kept ? ((await kept.json()) as OfflinePhotosOut) : null;
    if (!response.ok || response.headers.has(OFFLINE_HEADER) || isGatewayError(response)) {
      return null;
    }
    const list = (await response.clone().json()) as OfflinePhotosOut;
    try {
      await deps.cache.put(PHOTO_LIST_URL, response);
    } catch (error) {
      // Not kept, so the next refresh asks for the whole list; the photos meet the full storage.
      if (!isQuotaError(error)) throw error;
    }
    return list;
  } catch {
    // An answer that is not the list.
    return null;
  }
}

type Kept = 'kept' | 'skipped' | 'full' | 'failed' | 'stopped' | 'paused';

/** Answers to a photo that stop the fill rather than skip the photo. */
const STOP_STATUSES = new Set([401, 403, 429]);

/** Fetch one photo into the store. */
async function keepPhoto(deps: PhotoSyncDeps, photo: OfflinePhotoOut): Promise<Kept> {
  let response: Response;
  try {
    response = await deps.fetch(photo.url, {
      // Past the offline copy, to the server; and not into the HTTP cache too, which would hold it twice.
      headers: { [SYNC_HEADER]: '1' },
      cache: 'no-store',
      signal: deps.signal,
    });
  } catch {
    return deps.signal.aborted ? 'stopped' : 'failed';
  }
  // An answer not kept is not read either: its connection is let go at once.
  const drop = (kept: Kept): Kept => {
    void response.body?.cancel().catch(() => undefined);
    return kept;
  };
  if (deps.signal.aborted) return drop('stopped');
  // Signed out, refused, asked to slow down, or the server out of reach: stop, and let the next
  // refresh try again.
  if (
    STOP_STATUSES.has(response.status) ||
    isGatewayError(response) ||
    response.headers.has(OFFLINE_HEADER)
  ) {
    return drop('failed');
  }
  // Deleted or gone since the list was read, or this one photo failing on the server: skipped, so
  // it cannot block all the rest. The next list says again.
  if (!response.ok) return drop('skipped');
  // Anything but a photo (a proxy's page, a sign-in page) would be answered for good in its place.
  const type = response.headers.get('content-type') ?? '';
  if (!type.toLowerCase().startsWith('image/')) return drop('failed');
  try {
    await deps.cache.put(photo.url, response);
  } catch (error) {
    if (isQuotaError(error)) return 'full';
    // The body broke off as it was written, or the run was aborted under it.
    return deps.signal.aborted ? 'stopped' : 'failed';
  }
  return 'kept';
}

/**
 * Download one batch, `parallel` at a time. The first reason to stop keeps every worker from taking
 * another photo; the batch settles only once those under way are done, so nothing writes after it.
 */
async function fillBatch(
  deps: PhotoSyncDeps,
  batch: readonly OfflinePhotoOut[],
  count: PhotoCount,
): Promise<Exclude<Kept, 'kept' | 'skipped'> | null> {
  let next = 0;
  let stop: Exclude<Kept, 'kept' | 'skipped'> | null = null;
  const worker = async () => {
    while (stop === null && next < batch.length) {
      if (deps.signal.aborted) stop = 'stopped';
      else if (deps.paused()) stop = 'paused';
      if (stop !== null) return;
      const photo = batch[next++]!;
      let kept: Kept;
      try {
        kept = await keepPhoto(deps, photo);
      } catch (error) {
        // keepPhoto answers every failure it knows; anything else stops the batch, not the others mid-write.
        console.error('Offline photos:', error);
        kept = 'failed';
      }
      if (kept === 'kept') {
        count.kept += 1;
        count.keptBytes += photo.bytes;
        deps.progress({ ...count });
      } else if (kept !== 'skipped') stop ??= kept;
    }
  };
  await Promise.allSettled(Array.from({ length: deps.parallel ?? PHOTO_PARALLEL }, worker));
  return stop;
}

/**
 * Bring the store in line with the server's list: delete kept photos it no longer lists, then
 * download the missing ones in fill order, unless paused, told to wait, or out of storage since
 * (and the library has not shrunk). Stops, deleting nothing more, if the server goes out of reach,
 * storage runs out, or the signal aborts; whatever is kept stays, and the next run takes up from
 * there.
 */
export async function syncPhotos(deps: PhotoSyncDeps): Promise<PhotoSyncResult> {
  const count: PhotoCount = { kept: 0, total: 0, keptBytes: 0, totalBytes: 0 };
  let fullAtBytes = deps.fullAtBytes;
  const result = (outcome: PhotoOutcome): PhotoSyncResult => ({
    outcome,
    count: { ...count },
    fullAtBytes,
  });

  const list = await readList(deps);
  if (list === null) return result({ status: deps.signal.aborted ? 'stopped' : 'failed' });

  const listed = new Map(list.photos.map((photo) => [pathOf(photo.url), photo]));
  const kept = new Set<string>();
  for (const request of await deps.cache.keys()) {
    const path = pathOf(request.url);
    if (path === PHOTO_LIST_URL) continue;
    if (listed.has(path)) kept.add(path);
    else await deps.cache.delete(request);
  }
  count.total = listed.size;
  count.totalBytes = list.total_bytes;
  for (const path of kept) {
    count.kept += 1;
    count.keptBytes += listed.get(path)!.bytes;
  }
  deps.progress({ ...count });

  const missing = fillOrder([...listed.values()]).filter((photo) => !kept.has(pathOf(photo.url)));
  if (missing.length === 0) {
    fullAtBytes = null;
    return result({ status: 'done' });
  }
  if (fullAtBytes !== null) {
    if (list.total_bytes >= fullAtBytes) return result({ status: 'full' });
    fullAtBytes = null;
  }
  for (let start = 0; start < missing.length; start += PHOTO_BATCH) {
    if (deps.signal.aborted) return result({ status: 'stopped' });
    if (deps.paused()) return result({ status: 'paused' });
    const batch = missing.slice(start, start + PHOTO_BATCH);
    const reason = await deps.mayDownload(batch.reduce((sum, photo) => sum + photo.bytes, 0));
    if (reason !== null) return result({ status: 'waiting', reason });
    const stop = await fillBatch(deps, batch, count);
    if (stop === 'full') fullAtBytes = list.total_bytes;
    if (stop !== null) return result({ status: stop });
  }
  return result({ status: 'done' });
}

/** What the store holds now, by the kept list's sizes; nothing without a kept list. */
export async function keptCount(cache: Cache): Promise<PhotoCount> {
  const count: PhotoCount = { kept: 0, total: 0, keptBytes: 0, totalBytes: 0 };
  const saved = await cache.match(PHOTO_LIST_URL);
  if (saved === undefined) return count;
  const list = (await saved.json()) as OfflinePhotosOut;
  const sizes = new Map(list.photos.map((photo) => [pathOf(photo.url), photo.bytes]));
  count.total = sizes.size;
  count.totalBytes = list.total_bytes;
  for (const request of await cache.keys()) {
    const bytes = sizes.get(pathOf(request.url));
    if (bytes === undefined) continue;
    count.kept += 1;
    count.keptBytes += bytes;
  }
  return count;
}
