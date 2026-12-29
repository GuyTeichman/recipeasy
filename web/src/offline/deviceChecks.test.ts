import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  type DeviceInfo,
  ESTIMATE_TIMEOUT_MS,
  FREE_MARGIN_BYTES,
  freeSpace,
  knowsConnectionType,
  mayDownloadPhotos,
  questionBeforeKeeping,
  waitMayHaveCleared,
} from './deviceChecks';

const MB = 1_000_000;
const GB = 1_000 * MB;

/** A device with plenty of room, on a connection the browser says nothing about. */
function device(more: Partial<DeviceInfo> = {}): DeviceInfo {
  return {
    connection: () => undefined,
    estimate: async () => ({ quota: 20 * GB, usage: 2 * GB }),
    wifiOnly: () => false,
    ...more,
  };
}

afterEach(() => {
  vi.useRealTimers();
});

describe('mayDownloadPhotos (#412)', () => {
  it('goes ahead on a device with room, the connection unknown', async () => {
    expect(await mayDownloadPhotos(device())).toBeNull();
  });

  it('waits on mobile data when the cook chose Wi-Fi only', async () => {
    const on = device({ connection: () => ({ type: 'cellular' }), wifiOnly: () => true });
    expect(await mayDownloadPhotos(on)).toBe('mobile-data');
  });

  it('goes ahead on mobile data when the cook did not choose Wi-Fi only', async () => {
    expect(
      await mayDownloadPhotos(device({ connection: () => ({ type: 'cellular' }) })),
    ).toBeNull();
  });

  it.each([
    ['on Wi-Fi', { type: 'wifi' }],
    ['wired', { type: 'ethernet' }],
    ['on a connection the browser calls unknown', { type: 'unknown' }],
    ['where the browser tells only the speed (desktop Chrome)', { effectiveType: '4g' }],
    ['where the browser tells nothing (Safari, Firefox)', undefined],
  ])('goes ahead with Wi-Fi only %s', async (_, connection) => {
    const on = device({ connection: () => connection, wifiOnly: () => true });
    expect(await mayDownloadPhotos(on)).toBeNull();
  });

  it('waits while the browser asks to save data (Data Saver)', async () => {
    const saving = device({ connection: () => ({ type: 'wifi', saveData: true }) });
    expect(await mayDownloadPhotos(saving)).toBe('data-saver');
  });

  it('keeps 50 MB free, for drafts: waits with less than that left', async () => {
    expect(FREE_MARGIN_BYTES).toBe(50 * MB);
    // 49.9 MB left.
    const tight = device({ estimate: async () => ({ quota: 1 * GB, usage: 950.1 * MB }) });
    expect(await mayDownloadPhotos(tight)).toBe('low-storage');
    // Exactly 50 MB left is still enough.
    const enough = device({ estimate: async () => ({ quota: 1 * GB, usage: 950 * MB }) });
    expect(await mayDownloadPhotos(enough)).toBeNull();
  });

  it('leaves the margin after the batch about to download', async () => {
    // 100 MB free: a 50 MB batch leaves exactly the margin; a 50.1 MB one would not.
    const free100 = device({ estimate: async () => ({ quota: 1 * GB, usage: 900 * MB }) });
    expect(await mayDownloadPhotos(free100, 50 * MB)).toBeNull();
    expect(await mayDownloadPhotos(free100, 50.1 * MB)).toBe('low-storage');
  });

  it('goes ahead when the free space cannot be told', async () => {
    expect(await mayDownloadPhotos(device({ estimate: undefined }))).toBeNull();
    expect(await mayDownloadPhotos(device({ estimate: async () => ({}) }))).toBeNull();
    const failing = device({ estimate: () => Promise.reject(new Error('no estimate')) });
    expect(await mayDownloadPhotos(failing)).toBeNull();
  });

  it('does not wait for ever on a browser whose estimate never answers', async () => {
    vi.useFakeTimers();
    const hanging = device({ estimate: () => new Promise(() => undefined) });
    const answer = mayDownloadPhotos(hanging);
    await vi.advanceTimersByTimeAsync(ESTIMATE_TIMEOUT_MS);
    expect(await answer).toBeNull();
  });

  it('names mobile data first when more than one holds', async () => {
    const all = device({
      connection: () => ({ type: 'cellular', saveData: true }),
      wifiOnly: () => true,
      estimate: async () => ({ quota: 100 * MB, usage: 99 * MB }),
    });
    expect(await mayDownloadPhotos(all)).toBe('mobile-data');
  });
});

describe('freeSpace', () => {
  it('is the quota less what the app uses, or null when the browser does not say', async () => {
    expect(await freeSpace(device())).toBe(18 * GB);
    expect(await freeSpace(device({ estimate: undefined }))).toBeNull();
    expect(await freeSpace(device({ estimate: async () => ({ quota: 5 * GB }) }))).toBeNull();
  });
});

describe('knowsConnectionType', () => {
  it('is true only where the browser names the connection', () => {
    expect(knowsConnectionType({ type: 'wifi' })).toBe(true);
    expect(knowsConnectionType({ type: 'cellular' })).toBe(true);
    expect(knowsConnectionType({ effectiveType: '4g' })).toBe(false);
    expect(knowsConnectionType(undefined)).toBe(false);
  });
});

describe('questionBeforeKeeping (#412)', () => {
  const photos = { count: 342, bytes: 214 * MB };

  it('asks nothing when the photos fit easily and the connection is not mobile data', () => {
    expect(questionBeforeKeeping(photos, { free: 18 * GB, mobileData: false })).toBeNull();
    // Free space unknown: nothing to warn of.
    expect(questionBeforeKeeping(photos, { free: null, mobileData: false })).toBeNull();
  });

  it('asks when they take more than 80% of the free space', () => {
    // 214 MB is 80.75% of 265 MB, and 79.9% of 268 MB; with that much free, 80% leaves more
    // than the 50 MB margin.
    expect(questionBeforeKeeping(photos, { free: 268 * MB, mobileData: false })).toBeNull();
    expect(questionBeforeKeeping(photos, { free: 265 * MB, mobileData: false })).toBe(
      'Keep 342 photos (214 MB) on this device? They would take most of the space free for ' +
        'this app (265 MB), which drafts need too.',
    );
  });

  it('asks when they would leave less than the 50 MB margin, where that is tighter than 80%', () => {
    // 100 MB free: 80% is 80 MB, the margin allows 50 MB, so 50 MB is the limit.
    const at = (bytes: number) =>
      questionBeforeKeeping({ count: 10, bytes }, { free: 100 * MB, mobileData: false });
    expect(at(50 * MB)).toBeNull();
    expect(at(51 * MB)).toMatch(/^Keep 10 photos \(51 MB\) on this device\? They would take/);
  });

  it('on mobile data with the size unknown, asks about mobile data alone', () => {
    expect(questionBeforeKeeping(null, { free: 18 * GB, mobileData: true })).toBe(
      'Keep every photo on this device? This device is on mobile data, and downloading them ' +
        'uses it.',
    );
  });

  it('with the size unknown and not on mobile data, asks nothing: the download checks for itself', () => {
    expect(questionBeforeKeeping(null, { free: 1 * MB, mobileData: false })).toBeNull();
  });

  it('asks on mobile data', () => {
    expect(questionBeforeKeeping(photos, { free: 18 * GB, mobileData: true })).toBe(
      'Keep 342 photos (214 MB) on this device? This device is on mobile data, and ' +
        'downloading them uses it.',
    );
  });

  it('says both when both hold', () => {
    expect(questionBeforeKeeping(photos, { free: 200 * MB, mobileData: true })).toBe(
      'Keep 342 photos (214 MB) on this device? They would take most of the space free for ' +
        'this app (200 MB), which drafts need too. This device is on mobile data, and ' +
        'downloading them uses it.',
    );
  });

  it('says one photo in the singular', () => {
    expect(
      questionBeforeKeeping({ count: 1, bytes: 3 * MB }, { free: 1 * MB, mobileData: false }),
    ).toMatch(/^Keep 1 photo \(3 MB\) on this device\?/);
  });
});

describe('waitMayHaveCleared (#412)', () => {
  it('waiting for Wi-Fi: only once the connection is no longer mobile data, or Wi-Fi only is off', async () => {
    const cellular = { type: 'cellular', effectiveType: '3g' };
    // Only the speed changed: still on mobile data.
    const slower = device({ connection: () => cellular, wifiOnly: () => true });
    expect(await waitMayHaveCleared(slower, 'mobile-data')).toBe(false);
    const wifi = device({ connection: () => ({ type: 'wifi' }), wifiOnly: () => true });
    expect(await waitMayHaveCleared(wifi, 'mobile-data')).toBe(true);
    const anyConnection = device({ connection: () => cellular, wifiOnly: () => false });
    expect(await waitMayHaveCleared(anyConnection, 'mobile-data')).toBe(true);
  });

  it('under Data Saver: only once the browser stops asking to save data', async () => {
    const saving = device({ connection: () => ({ type: 'wifi', saveData: true }) });
    expect(await waitMayHaveCleared(saving, 'data-saver')).toBe(false);
    const notSaving = device({ connection: () => ({ type: 'wifi', saveData: false }) });
    expect(await waitMayHaveCleared(notSaving, 'data-saver')).toBe(true);
  });

  it('short of space: only once a fresh look finds the margin free', async () => {
    const tight = device({ estimate: async () => ({ quota: 1 * GB, usage: 960 * MB }) });
    expect(await waitMayHaveCleared(tight, 'low-storage')).toBe(false);
    const roomy = device({ estimate: async () => ({ quota: 1 * GB, usage: 900 * MB }) });
    expect(await waitMayHaveCleared(roomy, 'low-storage')).toBe(true);
  });

  it('for a full offline copy: never, the copy restarts it', async () => {
    expect(await waitMayHaveCleared(device(), 'copy-full')).toBe(false);
  });
});
