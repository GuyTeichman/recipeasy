import { useState } from 'react';

/**
 * Whether the form for `key` has opened: once `ready` (what it starts from has loaded), it stays
 * open. A later reload of the same data that fails, or a list that failed and is asked for again
 * ("pending" once more), must not put an error or "Loading…" in its place: the form holds the only
 * copy of what was typed.
 */
export function useOpenedOnce(key: string, ready: boolean): boolean {
  const [openedFor, setOpenedFor] = useState<string | null>(null);
  // Set while rendering, as React allows for state derived from props: no frame shows the old form.
  if (ready && openedFor !== key) setOpenedFor(key);
  return openedFor === key || ready;
}
