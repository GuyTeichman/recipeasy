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

const listeners = new Set<() => void>();

const textOrNull = (value: unknown) => value === null || typeof value === 'string';

function isPair(value: unknown): value is StoredPair {
  const pair = value as Partial<StoredPair> | null;
  return (
    (pair?.kind === 'line' || pair?.kind === 'step') &&
    typeof pair.draft === 'string' &&
    textOrNull(pair.base)
  );
}

function isChoices(value: unknown): value is Choices {
  const choices = value as Partial<Choices> | null;
  return (
    typeof choices?.ticked === 'boolean' &&
    textOrNull(choices.name) &&
    textOrNull(choices.base) &&
    textOrNull(choices.accepted) &&
    Array.isArray(choices.pairs) &&
    choices.pairs.every(isPair)
  );
}

/** What the tab has kept, less any entry that is not of this shape (another version's, say). */
function read(): AllChoices {
  try {
    const stored: unknown = JSON.parse(sessionStorage.getItem(CHOICES_KEY) ?? '{}');
    const entries = Object.entries(stored ?? {}) as [string, unknown][];
    return Object.fromEntries(
      entries.filter((entry): entry is [string, Choices] => isChoices(entry[1])),
    );
  } catch {
    return {};
  }
}

let all: AllChoices = read();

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

export const storedChoices = (): AllChoices => all;

/** The choices of each import that has any; `FRESH` for the rest. */
export const useChoices = (): AllChoices => useSyncExternalStore(subscribe, storedChoices);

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
