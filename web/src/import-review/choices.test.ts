import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { CHOICES_KEY } from './choices';

/** The choices as a reloaded page reads them from what the tab has stored. */
async function reloaded(stored: string) {
  sessionStorage.setItem(CHOICES_KEY, stored);
  const { storedChoices } = await import('./choices');
  return storedChoices();
}

beforeEach(() => vi.resetModules());
afterEach(() => sessionStorage.clear());

const LEMON = {
  ticked: false,
  name: 'Zesty',
  base: null,
  pairs: [
    { kind: 'line', draft: 'a', base: 'b' },
    { kind: 'step', draft: 'c', base: null },
  ],
  accepted: 'seen',
};

it('reads back what was kept, leaving out any entry of another shape', async () => {
  const { pairs: _, ...noPairs } = LEMON;
  const stored = {
    lemon: LEMON,
    none: null,
    text: 'x',
    noPairs,
    badPair: { ...LEMON, pairs: [null] },
    badName: { ...LEMON, name: 3 },
  };
  expect(await reloaded(JSON.stringify(stored))).toEqual({ lemon: LEMON });
});

it.each(['null', '3', '"x"', '[]', '{', ''])('reads %s as nothing kept', async (stored) => {
  expect(await reloaded(stored)).toEqual({});
});
