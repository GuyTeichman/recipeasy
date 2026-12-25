import { useSyncExternalStore } from 'react';

/**
 * How things ended that the cook did not wait for (a slow delete, #340): said on whichever page they
 * are on by then, instead of taking them from it. Each is kept until it is dismissed or they open
 * another page, so that one never hides another (#457).
 */
export interface LateNotice {
  id: number;
  message: string;
}

let current: readonly LateNotice[] = [];
let lastId = 0;
const listeners = new Set<() => void>();

function change(next: readonly LateNotice[]) {
  current = next;
  for (const listener of listeners) listener();
}

export const sayLate = (message: string) => change([...current, { id: ++lastId, message }]);

export const dismissLate = (id: number) => change(current.filter((notice) => notice.id !== id));

export const forgetLate = () => change([]);

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export const useLateNotices = (): readonly LateNotice[] =>
  useSyncExternalStore(subscribe, () => current);
