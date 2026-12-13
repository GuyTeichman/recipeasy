import { act, renderHook, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { useWakeLock } from './useWakeLock';

interface FakeSentinel {
  released: boolean;
  release: ReturnType<typeof vi.fn<() => Promise<void>>>;
}

function fakeSentinel(): FakeSentinel {
  const sentinel: FakeSentinel = {
    released: false,
    release: vi.fn<() => Promise<void>>(async () => {
      sentinel.released = true;
    }),
  };
  return sentinel;
}

/** A wakeLock whose requests resolve only when the test says so, one sentinel per request. */
function stubWakeLock() {
  const sentinels: FakeSentinel[] = [];
  const resolvers: (() => void)[] = [];
  const request = vi.fn<(type: 'screen') => Promise<WakeLockSentinel>>(
    () =>
      new Promise((resolve) => {
        const sentinel = fakeSentinel();
        sentinels.push(sentinel);
        resolvers.push(() => resolve(sentinel as unknown as WakeLockSentinel));
      }),
  );
  Object.defineProperty(navigator, 'wakeLock', { value: { request }, configurable: true });
  const grant = async () => {
    await act(async () => {
      resolvers.shift()?.();
    });
  };
  return { request, sentinels, grant };
}

function becomeVisible() {
  act(() => {
    document.dispatchEvent(new Event('visibilitychange'));
  });
}

afterEach(() => {
  // jsdom has no wakeLock; put it back that way for the other tests.
  Reflect.deleteProperty(navigator, 'wakeLock');
});

describe('useWakeLock', () => {
  it('keeps the screen awake while mounted and lets go on unmount', async () => {
    const { request, sentinels, grant } = stubWakeLock();
    const { unmount } = renderHook(() => useWakeLock());

    expect(request).toHaveBeenCalledWith('screen');
    await grant();
    unmount();
    expect(sentinels[0]!.release).toHaveBeenCalledTimes(1);
  });

  it('asks once while a request is pending or a lock is held, however often the page shows', async () => {
    const { request, grant } = stubWakeLock();
    renderHook(() => useWakeLock());

    becomeVisible();
    becomeVisible();
    expect(request).toHaveBeenCalledTimes(1); // still pending
    await grant();
    becomeVisible();
    expect(request).toHaveBeenCalledTimes(1); // held
  });

  it('takes the lock again after the browser dropped it, and releases the new one on unmount', async () => {
    const { request, sentinels, grant } = stubWakeLock();
    const { unmount } = renderHook(() => useWakeLock());
    await grant();

    sentinels[0]!.released = true; // the page was hidden
    becomeVisible();
    expect(request).toHaveBeenCalledTimes(2);
    await grant();
    unmount();
    expect(sentinels[1]!.release).toHaveBeenCalledTimes(1);
  });

  it('releases a lock granted after unmount', async () => {
    const { sentinels, grant } = stubWakeLock();
    const { unmount } = renderHook(() => useWakeLock());

    unmount();
    await grant();
    expect(sentinels[0]!.release).toHaveBeenCalledTimes(1);
  });

  it('does nothing where the browser has no Wake Lock API', () => {
    expect('wakeLock' in navigator).toBe(false);
    const { unmount } = renderHook(() => useWakeLock());
    unmount();
  });

  it('survives the browser refusing the lock', async () => {
    const request = vi.fn<() => Promise<WakeLockSentinel>>(async () => {
      throw new DOMException('denied', 'NotAllowedError');
    });
    Object.defineProperty(navigator, 'wakeLock', { value: { request }, configurable: true });
    const { unmount } = renderHook(() => useWakeLock());
    await waitFor(() => expect(request).toHaveBeenCalled());
    unmount();
  });
});
