import { useSyncExternalStore } from 'react';
import { EMPTY_STATE, type OfflineState, parseState } from './policy';

/** The offline copy's bookkeeping (recent pages, last refresh), kept on this device only. */
export const OFFLINE_STATE_KEY = 'recipeasy.offline';

function save(state: OfflineState) {
  try {
    localStorage.setItem(OFFLINE_STATE_KEY, JSON.stringify(state));
  } catch {
    // Not remembered across visits, but still applied for this one.
  }
}

function load(): OfflineState {
  try {
    const raw = localStorage.getItem(OFFLINE_STATE_KEY);
    const state = parseState(raw);
    // Written back as read, so what an older version stored and this one ignores (its pins) goes.
    if (raw !== null) save(state);
    return state;
  } catch {
    // Storage can throw (disabled, private mode): start empty.
    return EMPTY_STATE;
  }
}

let current = load();
const listeners = new Set<() => void>();

export function getOfflineState(): OfflineState {
  return current;
}

/** Apply a change, store it and tell the subscribers; a change that returns the same state is none. */
export function updateOfflineState(change: (state: OfflineState) => OfflineState) {
  const next = change(current);
  if (next === current) return;
  current = next;
  save(next);
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useOfflineState(): OfflineState {
  return useSyncExternalStore(subscribe, getOfflineState);
}

/** Read the stored state again, for tests that set localStorage first. */
export function reloadOfflineState() {
  current = load();
  for (const listener of listeners) listener();
}
