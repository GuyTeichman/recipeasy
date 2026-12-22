import { useSyncExternalStore } from 'react';
import type { StoredPair } from './variantProposal';

/**
 * What the cook chose for each variation in review (#323): kept for the browser tab, by import id, so
 * that "Save progress" and going between the base's page and the variation's lose none of it.
 */
export interface Choices {
  /** On the base's page: saved with the base. */
  ticked: boolean;
  /** The variant's name; null for the draft's title. */
  name: string | null;
  /** A saved recipe picked as its base, '' while picking one; null for the base it was read beside. */
  base: string | null;
  /** Pairings against that base. */
  pairs: readonly StoredPair[];
  /** The proposal the cook has checked (`proposalSignature`); any other is asked about again. */
  accepted: string | null;
}

export const FRESH: Choices = { ticked: true, name: null, base: null, pairs: [], accepted: null };
export const CHOICES_KEY = 'recipeasy.variantChoices';

type AllChoices = Readonly<Record<string, Choices>>;

let all: AllChoices = read();
const listeners = new Set<() => void>();

function read(): AllChoices {
  try {
    return JSON.parse(sessionStorage.getItem(CHOICES_KEY) ?? '{}') as AllChoices;
  } catch {
    return {};
  }
}

function write(next: AllChoices) {
  all = next;
  try {
    sessionStorage.setItem(CHOICES_KEY, JSON.stringify(next));
  } catch {
    // No storage, or full: the choices last until the page is reloaded.
  }
  for (const listener of listeners) listener();
}

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => void listeners.delete(listener);
};

/** The choices of each import that has any; `FRESH` for the rest. */
export const useChoices = (): AllChoices => useSyncExternalStore(subscribe, () => all);

export function updateChoices(importId: string, change: Partial<Choices>) {
  write({ ...all, [importId]: { ...(all[importId] ?? FRESH), ...change } });
}

/** Drop these imports' choices, once saved or discarded; with none named, everyone's (signing out). */
export function forgetChoices(importIds?: readonly string[]) {
  write(
    importIds === undefined
      ? {}
      : Object.fromEntries(Object.entries(all).filter(([id]) => !importIds.includes(id))),
  );
}
