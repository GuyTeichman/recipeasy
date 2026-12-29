import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { OfflinePhotosOut } from '../api/generated/recipeasy.schemas';
import { FakeCache } from '../test/fakeCache';
import { fakeApi } from '../test/fakeApi';
import { renderApp } from '../test/render';
import { settingsRow } from '../test/settings';
import { reportReachable } from './connection';
import { getPhotoSetting, reloadPhotoSetting, updatePhotoSetting } from './photoSetting';
import { PHOTO_LIST_URL, type WaitReason } from './photos';
import { type PhotoStoreEnv, startPhotoStore, stopPhotoStore } from './photoStore';

const MB = 1_000_000;
const GB = 1_000 * MB;

// An invented library of two dish photos, 3 MB + 2 MB.
const R = '/api/recipes/r1/photo?v=a.jpg';
const S = '/api/recipes/r2/photo?v=b.jpg';
const LIST: OfflinePhotosOut = {
  photos: [
    {
      url: R,
      bytes: 3 * MB,
      kind: 'dish',
      recipe_id: 'r1',
      recipe_updated_at: '2026-02-01T00:00:00Z',
    },
    {
      url: S,
      bytes: 2 * MB,
      kind: 'dish',
      recipe_id: 'r2',
      recipe_updated_at: '2026-01-01T00:00:00Z',
    },
  ],
  total_bytes: 5 * MB,
};

const photo = () => new Response('x', { headers: { 'content-type': 'image/jpeg' } });

/** The photo store this page would have with a service worker, on an in-memory cache. */
function store(more: Partial<PhotoStoreEnv> = {}) {
  let cache: FakeCache | null = null;
  const asked: string[] = [];
  const env: PhotoStoreEnv = {
    fetch: async (url) => {
      asked.push(url);
      return url === PHOTO_LIST_URL ? Response.json(LIST) : photo();
    },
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
  const started = startPhotoStore(env);
  return { store: started, asked, cache: () => cache };
}

/** The browser's storage: 18 GB free unless said otherwise; `persist` recorded. */
const persist = vi.fn<() => Promise<boolean>>(async () => true);
function storage(free = 18 * GB) {
  Object.defineProperty(navigator, 'storage', {
    configurable: true,
    value: { estimate: async () => ({ quota: free + 2 * GB, usage: 2 * GB }), persist },
  });
}
function connection(value: object | undefined) {
  Object.defineProperty(navigator, 'connection', { configurable: true, value });
}

async function openRow() {
  fakeApi({ 'GET /api/photos': () => [200, LIST] });
  renderApp('/settings');
  return settingsRow('Photos offline');
}
const keepBox = (row: HTMLElement) =>
  within(row).getByRole('checkbox', { name: 'Keep every photo on this device' });
const status = (row: HTMLElement) => within(row).getAllByRole('status')[0]!;

beforeEach(() => {
  storage();
  persist.mockClear();
});

afterEach(() => {
  stopPhotoStore();
  localStorage.clear();
  reloadPhotoSetting();
  Reflect.deleteProperty(navigator, 'storage');
  Reflect.deleteProperty(navigator, 'connection');
  vi.restoreAllMocks();
});

describe('This device (#412)', () => {
  it('without a service worker, has no photo row and says why there is no offline copy', async () => {
    fakeApi({});
    renderApp('/settings');
    const group = await screen.findByRole('region', { name: 'This device' });
    expect(within(group).queryByRole('heading', { name: 'Photos offline' })).toBeNull();
    const copy = await settingsRow('Offline copy');
    expect(copy).toHaveTextContent('Not kept on this device');
    expect(within(copy).queryByRole('button')).toBeNull();
  });

  it('off, shows how many photos there are, their size and the free space, before anything downloads', async () => {
    const { asked } = store();
    const row = await openRow();
    await waitFor(() =>
      expect(row).toHaveTextContent('2 photos (2 dish, 0 step), 5 MB; 18 GB free for this app.'),
    );
    expect(row).toHaveTextContent('photos show offline only for the 10 recipes opened last');
    expect(keepBox(row)).not.toBeChecked();
    expect(asked).toEqual([]);
  });

  it('turned on, asks the browser to keep the storage and downloads every photo', async () => {
    const confirm = vi.spyOn(window, 'confirm');
    const { asked } = store();
    const row = await openRow();
    await waitFor(() => expect(row).toHaveTextContent('2 photos (2 dish, 0 step), 5 MB'));
    fireEvent.click(keepBox(row));
    await waitFor(() =>
      expect(status(row)).toHaveTextContent('All 2 photos are on this device (5 MB).'),
    );
    expect(confirm).not.toHaveBeenCalled();
    expect(persist).toHaveBeenCalledTimes(1);
    expect(asked).toEqual([PHOTO_LIST_URL, R, S]);
    expect(keepBox(row)).toBeChecked();
    expect(row).toHaveTextContent('Turning this off deletes them and frees 5 MB.');
  });

  it('asks first when the photos would take most of the free space, and keeps it off on no', async () => {
    // 5 MB is more than 80% of 6 MB.
    storage(6 * MB);
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    const { asked } = store();
    const row = await openRow();
    await waitFor(() => expect(row).toHaveTextContent('6 MB free for this app'));
    fireEvent.click(keepBox(row));
    expect(confirm).toHaveBeenCalledWith(
      'Keep 2 photos (5 MB) on this device? They would take most of the space free for this ' +
        'app (6 MB), which drafts need too.',
    );
    expect(keepBox(row)).not.toBeChecked();
    expect(getPhotoSetting().on).toBe(false);
    expect(asked).toEqual([]);
  });

  it('asks first on mobile data, but not when it would wait for Wi-Fi', async () => {
    connection({ type: 'cellular' });
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true);
    store({ mayDownload: () => 'mobile-data' });
    updatePhotoSetting((now) => ({ ...now, wifiOnly: true }));
    const row = await openRow();
    await waitFor(() => expect(row).toHaveTextContent('2 photos (2 dish, 0 step), 5 MB'));
    fireEvent.click(keepBox(row));
    expect(confirm).not.toHaveBeenCalled();
    await waitFor(() => expect(status(row)).toHaveTextContent('Waiting for Wi-Fi (2 new photos).'));

    fireEvent.click(keepBox(row));
    await waitFor(() => expect(keepBox(row)).not.toBeChecked());
    fireEvent.click(within(row).getByRole('checkbox', { name: 'Download on Wi-Fi only' }));
    fireEvent.click(keepBox(row));
    expect(confirm).toHaveBeenCalledWith(
      'Keep 2 photos (5 MB) on this device? This device is on mobile data, and downloading ' +
        'them uses it.',
    );
  });

  it('shows the download under way with a bar, and pauses', async () => {
    let release: () => void = () => undefined;
    const held = new Promise<void>((resolve) => (release = resolve));
    store({
      fetch: async (url) => {
        if (url === PHOTO_LIST_URL) return Response.json(LIST);
        if (url === S) await held;
        return photo();
      },
    });
    const row = await openRow();
    await waitFor(() => expect(row).toHaveTextContent('2 photos (2 dish, 0 step), 5 MB'));
    fireEvent.click(keepBox(row));
    await waitFor(() =>
      expect(status(row)).toHaveTextContent('Downloading 1 of 2 photos (3 MB of 5 MB)…'),
    );
    const bar = within(row).getByRole('progressbar', { name: 'Photos downloaded' });
    expect(bar).toHaveAttribute('max', String(5 * MB));
    expect(bar).toHaveAttribute('value', String(3 * MB));

    fireEvent.click(within(row).getByRole('button', { name: 'Pause' }));
    // Remembered on the device; the fill stops before its next photo.
    expect(getPhotoSetting().paused).toBe(true);
    release();
  });

  it('paused, says how far it got, and resumes', async () => {
    updatePhotoSetting((now) => ({ ...now, on: true, paused: true }));
    const { store: started, asked } = store();
    const row = await openRow();
    await act(() => started.sync());
    expect(status(row)).toHaveTextContent('Paused at 0 of 2 photos (0 bytes of 5 MB).');
    expect(asked).toEqual([PHOTO_LIST_URL]);
    fireEvent.click(within(row).getByRole('button', { name: 'Resume' }));
    await waitFor(() =>
      expect(status(row)).toHaveTextContent('All 2 photos are on this device (5 MB).'),
    );
    expect(getPhotoSetting().paused).toBe(false);
  });

  it('on, before its first fill on this page, says it is checking the photos', async () => {
    updatePhotoSetting((now) => ({ ...now, on: true }));
    store();
    const row = await openRow();
    expect(keepBox(row)).toBeChecked();
    expect(status(row)).toHaveTextContent('Checking the photos…');
  });

  it('done with some missing, says how many are on the device', async () => {
    store({
      fetch: async (url) => {
        if (url === PHOTO_LIST_URL) return Response.json(LIST);
        // Deleted since the list was read.
        if (url === S) return new Response(null, { status: 404 });
        return photo();
      },
    });
    const row = await openRow();
    await waitFor(() => expect(row).toHaveTextContent('2 photos (2 dish, 0 step), 5 MB'));
    fireEvent.click(keepBox(row));
    await waitFor(() =>
      expect(status(row)).toHaveTextContent(
        '1 of 2 photos (3 MB of 5 MB) are on this device. The others could not be downloaded; ' +
          'the next refresh tries again.',
      ),
    );
  });

  it.each<[WaitReason, string]>([
    ['mobile-data', 'Waiting for Wi-Fi (2 new photos).'],
    ['data-saver', 'Waiting: Data Saver is on in this browser (2 new photos).'],
    [
      'low-storage',
      'Waiting: this device has less than 50 MB free, kept for drafts (2 new photos).',
    ],
  ])('waiting (%s), says why and how many photos are new', async (reason, text) => {
    store({ mayDownload: () => reason });
    const row = await openRow();
    await waitFor(() => expect(row).toHaveTextContent('2 photos (2 dish, 0 step), 5 MB'));
    fireEvent.click(keepBox(row));
    await waitFor(() => expect(status(row)).toHaveTextContent(text));
    expect(within(row).queryByRole('button')).toBeNull();
  });

  it('waiting for a full offline copy, says recipes come first', async () => {
    updatePhotoSetting((now) => ({ ...now, on: true }));
    const { store: started } = store();
    const row = await openRow();
    await act(() => started.yieldToCopy());
    expect(status(row)).toHaveTextContent(
      'Waiting: storage ran out for the recipes themselves, which come first.',
    );
  });

  it('out of room, says how far it got, and offers Try again and Turn off and free', async () => {
    const cache = new FakeCache();
    // The list and one photo fit.
    cache.quota = 2;
    store({ openCache: async () => cache.asCache(), deleteCache: async () => true });
    const row = await openRow();
    await waitFor(() => expect(row).toHaveTextContent('2 photos (2 dish, 0 step), 5 MB'));
    fireEvent.click(keepBox(row));
    await waitFor(() =>
      expect(status(row)).toHaveTextContent(
        'This device ran out of room after 1 of 2 photos (3 MB of 5 MB). Free some space and ' +
          'try again, or turn this off to free what it took.',
      ),
    );
    expect(status(row)).toHaveClass('notice-warning');
    cache.quota = Infinity;
    fireEvent.click(within(row).getByRole('button', { name: 'Try again' }));
    await waitFor(() =>
      expect(status(row)).toHaveTextContent('All 2 photos are on this device (5 MB).'),
    );
  });

  it('out of room, Turn off and free deletes them and says what it freed', async () => {
    const cache = new FakeCache();
    cache.quota = 2;
    store({
      openCache: async () => cache.asCache(),
      deleteCache: async () => {
        cache.entries.clear();
        return true;
      },
    });
    const row = await openRow();
    await waitFor(() => expect(row).toHaveTextContent('2 photos (2 dish, 0 step), 5 MB'));
    fireEvent.click(keepBox(row));
    const off = await within(row).findByRole('button', { name: 'Turn off and free 3 MB' });
    fireEvent.click(off);
    await waitFor(() =>
      expect(status(row)).toHaveTextContent('Turned off: deleted the photos, freeing 3 MB.'),
    );
    expect(keepBox(row)).not.toBeChecked();
    expect(cache.paths()).toEqual([]);
  });

  it('with the server out of reach, says it stopped and carries on, and tries again when asked', async () => {
    let down = true;
    store({
      fetch: async (url) => {
        if (down) throw new TypeError('Failed to fetch');
        return url === PHOTO_LIST_URL ? Response.json(LIST) : photo();
      },
    });
    const row = await openRow();
    await waitFor(() => expect(row).toHaveTextContent('2 photos (2 dish, 0 step), 5 MB'));
    fireEvent.click(keepBox(row));
    await waitFor(() =>
      expect(status(row)).toHaveTextContent(
        'Stopped: the photos could not be checked. Try again later.',
      ),
    );
    down = false;
    fireEvent.click(within(row).getByRole('button', { name: 'Try again' }));
    await waitFor(() =>
      expect(status(row)).toHaveTextContent('All 2 photos are on this device (5 MB).'),
    );
  });

  it('stopped part-way, says how far it got in neutral words', async () => {
    store({
      fetch: async (url) => {
        if (url === PHOTO_LIST_URL) return Response.json(LIST);
        throw new TypeError('Failed to fetch');
      },
    });
    const row = await openRow();
    await waitFor(() => expect(row).toHaveTextContent('2 photos (2 dish, 0 step), 5 MB'));
    fireEvent.click(keepBox(row));
    await waitFor(() =>
      expect(status(row)).toHaveTextContent(
        'Stopped at 0 of 2 photos (0 bytes of 5 MB): some photos could not be downloaded. ' +
          'Try again later.',
      ),
    );
  });

  it('turned off, deletes the photos and says how much that freed', async () => {
    const { cache } = store();
    const row = await openRow();
    await waitFor(() => expect(row).toHaveTextContent('2 photos (2 dish, 0 step), 5 MB'));
    fireEvent.click(keepBox(row));
    await waitFor(() => expect(status(row)).toHaveTextContent('All 2 photos'));
    fireEvent.click(keepBox(row));
    await waitFor(() =>
      expect(status(row)).toHaveTextContent('Turned off: deleted the photos, freeing 5 MB.'),
    );
    expect(cache()).toBeNull();
    expect(keepBox(row)).not.toBeChecked();
  });

  it('turned off when what they weighed cannot be read, says it is off', async () => {
    updatePhotoSetting((now) => ({ ...now, on: true }));
    const broken = new FakeCache();
    broken.entries.set(PHOTO_LIST_URL, new Response('not the list'));
    store({
      openCache: async () => broken.asCache(),
      deleteCache: async () => {
        broken.entries.clear();
        return true;
      },
      mayFill: () => false,
    });
    const row = await openRow();
    fireEvent.click(keepBox(row));
    await waitFor(() => expect(status(row)).toHaveTextContent(/^Turned off\.$/));
    expect(keepBox(row)).not.toBeChecked();
    expect(broken.paths()).toEqual([]);
  });

  it('offline and on, says the photos are checked once the server is back', async () => {
    updatePhotoSetting((now) => ({ ...now, on: true }));
    store({ mayFill: () => false });
    act(() => reportReachable(false));
    const row = await openRow();
    expect(status(row)).toHaveTextContent(
      'The photos kept here are checked again once the server can be reached.',
    );
  });

  it('says where the browser cannot tell Wi-Fi from mobile data, and where it can', async () => {
    store();
    const row = await openRow();
    expect(row).toHaveTextContent(
      'This browser can’t tell Wi-Fi from mobile data, so photos download on any connection.',
    );
    const wifiOnly = within(row).getByRole('checkbox', { name: 'Download on Wi-Fi only' });
    fireEvent.click(wifiOnly);
    expect(getPhotoSetting().wifiOnly).toBe(true);
    expect(wifiOnly).toBeChecked();
  });

  it('on a browser that names the connection, says photos wait on mobile data', async () => {
    connection({ type: 'wifi' });
    store();
    const row = await openRow();
    expect(row).toHaveTextContent('With this on, photos wait while this device is on mobile data.');
  });
  it('with the size unknown, on mobile data, asks about mobile data alone', async () => {
    connection({ type: 'cellular' });
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    const { asked } = store();
    fakeApi({ 'GET /api/photos': () => [500, { detail: 'invented failure' }] });
    renderApp('/settings');
    const row = await settingsRow('Photos offline');
    fireEvent.click(keepBox(row));
    expect(confirm).toHaveBeenCalledWith(
      'Keep every photo on this device? This device is on mobile data, and downloading them ' +
        'uses it.',
    );
    expect(keepBox(row)).not.toBeChecked();
    expect(asked).toEqual([]);
  });

  it('with the size unknown, not on mobile data, turns on without asking', async () => {
    // Little room: with the size known this would ask; unknown, the download checks for itself.
    storage(1 * MB);
    const confirm = vi.spyOn(window, 'confirm');
    store();
    fakeApi({ 'GET /api/photos': () => [500, { detail: 'invented failure' }] });
    renderApp('/settings');
    const row = await settingsRow('Photos offline');
    fireEvent.click(keepBox(row));
    expect(confirm).not.toHaveBeenCalled();
    await waitFor(() => expect(status(row)).toHaveTextContent('All 2 photos'));
    expect(keepBox(row)).toBeChecked();
  });

  it('keeps focus on one Pause button as it becomes Resume and back', async () => {
    let release: () => void = () => undefined;
    const held = new Promise<void>((resolve) => (release = resolve));
    updatePhotoSetting((now) => ({ ...now, on: true, paused: true }));
    const { store: started } = store({
      fetch: async (url) => {
        if (url === PHOTO_LIST_URL) return Response.json(LIST);
        await held;
        return photo();
      },
    });
    const row = await openRow();
    await act(() => started.sync());
    const button = within(row).getByRole('button', { name: 'Resume' });
    button.focus();
    fireEvent.click(button);
    await waitFor(() => expect(status(row)).toHaveTextContent('Downloading 0 of 2 photos'));
    expect(button).toHaveAccessibleName('Pause');
    expect(button).toHaveFocus();
    fireEvent.click(button);
    expect(button).toHaveAccessibleName('Resume');
    expect(button).toHaveFocus();
    release();
  });

  it('after Try again, puts focus on the status line, which says what happens next', async () => {
    let down = true;
    store({
      fetch: async (url) => {
        if (down) throw new TypeError('Failed to fetch');
        return url === PHOTO_LIST_URL ? Response.json(LIST) : photo();
      },
    });
    const row = await openRow();
    await waitFor(() => expect(row).toHaveTextContent('2 photos (2 dish, 0 step), 5 MB'));
    fireEvent.click(keepBox(row));
    const retry = await within(row).findByRole('button', { name: 'Try again' });
    down = false;
    fireEvent.click(retry);
    expect(status(row)).toHaveFocus();
    await waitFor(() => expect(status(row)).toHaveTextContent('All 2 photos'));
    expect(status(row)).toHaveFocus();
  });

  it('after Turn off and free, puts focus on the status line', async () => {
    const cache = new FakeCache();
    cache.quota = 2;
    store({
      openCache: async () => cache.asCache(),
      deleteCache: async () => {
        cache.entries.clear();
        return true;
      },
    });
    const row = await openRow();
    await waitFor(() => expect(row).toHaveTextContent('2 photos (2 dish, 0 step), 5 MB'));
    fireEvent.click(keepBox(row));
    fireEvent.click(await within(row).findByRole('button', { name: 'Turn off and free 3 MB' }));
    expect(status(row)).toHaveFocus();
    await waitFor(() => expect(status(row)).toHaveTextContent('freeing 3 MB'));
    expect(status(row)).toHaveFocus();
  });
});
