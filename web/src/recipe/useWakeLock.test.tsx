import { renderHook, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { useWakeLock } from './useWakeLock';

function stubWakeLock() {
  const release = vi.fn<() => Promise<void>>(async () => {});
  const request = vi.fn<(type: 'screen') => Promise<WakeLockSentinel>>(
    async () => ({ release }) as unknown as WakeLockSentinel,
  );
  Object.defineProperty(navigator, 'wakeLock', { value: { request }, configurable: true });
  return { request, release };
}

afterEach(() => {
  // jsdom has no wakeLock; put it back that way for the other tests.
  Reflect.deleteProperty(navigator, 'wakeLock');
});

describe('useWakeLock', () => {
  it('keeps the screen awake while mounted and lets go on unmount', async () => {
    const { request, release } = stubWakeLock();
    const { unmount } = renderHook(() => useWakeLock());

    await waitFor(() => expect(request).toHaveBeenCalledWith('screen'));
    // Let the request resolve before unmounting, so the lock is held.
    await Promise.resolve();
    unmount();
    expect(release).toHaveBeenCalledTimes(1);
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
