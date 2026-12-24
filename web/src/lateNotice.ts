import { useSyncExternalStore } from 'react';

/**
 * How something ended that the cook did not wait for (a slow delete, #340): said on whichever page
 * they are on by then, instead of taking them from it. Gone once they open another page.
 */
let current: string | null = null;
const listeners = new Set<() => void>();

export function sayLate(message: string | null) {
  current = message;
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export const useLateNotice = (): string | null => useSyncExternalStore(subscribe, () => current);
