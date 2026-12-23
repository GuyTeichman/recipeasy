import { useEffect, useEffectEvent, useRef } from 'react';
import { useBlocker } from 'react-router';

export const DISCARD_QUESTION = 'Leave without saving? Your changes will be lost.';

/**
 * Ask before leaving a form with unsaved changes: in-app navigation asks with a confirm dialog,
 * closing or reloading the tab with the browser's own prompt. Call the returned function just
 * before navigating away after a save, so that navigation is not questioned. With `store`, in-app
 * navigation first stores the changes, and asks only if that fails.
 */
export function useUnsavedChangesWarning(
  dirty: boolean,
  store?: () => Promise<boolean>,
): () => void {
  const allowed = useRef(false);
  const blocker = useBlocker(
    ({ currentLocation, nextLocation }) =>
      dirty && !allowed.current && currentLocation.pathname !== nextLocation.pathname,
  );

  const leave = useEffectEvent(async (blocked: Extract<typeof blocker, { state: 'blocked' }>) => {
    const stored = store !== undefined && (await store());
    if (stored || window.confirm(DISCARD_QUESTION)) blocked.proceed();
    else blocked.reset();
  });
  useEffect(() => {
    if (blocker.state !== 'blocked') return;
    void leave(blocker);
  }, [blocker]);

  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty]);

  return () => {
    allowed.current = true;
  };
}
