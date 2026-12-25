import { useSyncExternalStore } from 'react';
import type { StoredPair } from './variantProposal';

/**
 * What the cook chose for each import with variants in review (#323): kept on this device, by import
 * id, so that saving progress, going between its pages and coming back another day lose none of it
 * (#378). What is typed is in the import's draft, on the server; signing out forgets these.
 */
export interface KeptAlias {
  /** The ingredient's id and name. */
  id: string;
  name: string;
  alias: string;
}

export interface Choices {
  /** Saved with its base. */
  ticked: boolean;
  /** The variant's name; null for the draft's title. */
  name: string | null;
  /** A saved recipe picked as its base, '' while picking one; null for the base it was read beside. */
  base: string | null;
  /** Pairings against that base. */
  pairs: readonly StoredPair[];
  /** The proposal the cook has checked (`proposalSignature`); any other is asked about again. */
  accepted: string | null;
  /** Names ticked to be remembered as aliases (#177), once the recipe is saved. */
  aliases: readonly KeptAlias[];
  /** New tags the cook pressed "Create tag" for (#448): created when it is saved as a variant. */
  tags: readonly string[];
}

export const FRESH: Choices = {
  ticked: true,
  name: null,
  base: null,
  pairs: [],
  accepted: null,
  aliases: [],
  tags: [],
};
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

function isAlias(value: unknown): value is KeptAlias {
  const kept = value as Partial<KeptAlias> | null;
  return [kept?.id, kept?.name, kept?.alias].every((part) => typeof part === 'string');
}

function isChoices(value: unknown): value is Choices {
  const choices = value as Partial<Choices> | null;
  return (
    typeof choices?.ticked === 'boolean' &&
    textOrNull(choices.name) &&
    textOrNull(choices.base) &&
    textOrNull(choices.accepted) &&
    Array.isArray(choices.pairs) &&
    choices.pairs.every(isPair) &&
    Array.isArray(choices.aliases) &&
    choices.aliases.every(isAlias) &&
    Array.isArray(choices.tags) &&
    choices.tags.every((name) => typeof name === 'string')
  );
}

/** What the device has kept, less any entry that is not of this shape (another version's, say). */
function read(): AllChoices {
  try {
    const stored: unknown = JSON.parse(localStorage.getItem(CHOICES_KEY) ?? '{}');
    // One kept before tags were (#448) has none: the rest of it still stands.
    const entries = Object.entries(stored ?? {}).map(([id, kept]): [string, unknown] => [
      id,
      kept !== null && typeof kept === 'object' ? { tags: FRESH.tags, ...kept } : kept,
    ]);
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
    localStorage.setItem(CHOICES_KEY, JSON.stringify(next));
  } catch {
    // No storage, or full: the choices last until the page is reloaded.
  }
  for (const listener of listeners) listener();
}

/** Choices made in another tab: taken over here, so neither writes over the other's. */
window.addEventListener('storage', (event) => {
  if (event.key !== CHOICES_KEY && event.key !== null) return;
  all = read();
  for (const listener of listeners) listener();
});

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

/** Drop the choices of any import not in review now: discarded or saved elsewhere. `listed` is the server's list. */
export function pruneChoices(listed: readonly string[]) {
  const gone = Object.keys(all).filter((id) => !listed.includes(id));
  if (gone.length > 0) forgetChoices(gone);
}
