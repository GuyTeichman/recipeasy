import { useEffect } from 'react';

/** Keep the screen awake while mounted, where the browser supports the Screen Wake Lock API. */
export function useWakeLock(): void {
  useEffect(() => {
    if (!('wakeLock' in navigator)) return;
    let sentinel: WakeLockSentinel | null = null;
    let requesting = false;
    let active = true;
    const acquire = async () => {
      // One request at a time, and none while a lock is still held: quick visibility changes must
      // not stack up sentinels that nothing would release.
      if (requesting || (sentinel !== null && !sentinel.released)) return;
      requesting = true;
      try {
        const next = await navigator.wakeLock.request('screen');
        if (!active) {
          void next.release();
          return;
        }
        if (sentinel !== null && sentinel !== next) void sentinel.release();
        sentinel = next;
      } catch {
        // Refused (low battery, not visible): the recipe still works, the screen just may dim.
      } finally {
        requesting = false;
      }
    };
    // The browser drops the lock whenever the page is hidden; take it again on return.
    const onVisible = () => {
      if (document.visibilityState === 'visible') void acquire();
    };
    void acquire();
    document.addEventListener('visibilitychange', onVisible);
    return () => {
      active = false;
      document.removeEventListener('visibilitychange', onVisible);
      void sentinel?.release();
    };
  }, []);
}
