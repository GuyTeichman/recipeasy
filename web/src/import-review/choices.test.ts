import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { CHOICES_KEY } from './choices';

/** The choices as a reloaded page reads them from what the device has stored. */
async function reloaded(stored: string) {
  localStorage.setItem(CHOICES_KEY, stored);
  const { storedChoices } = await import('./choices');
  return storedChoices();
}

beforeEach(() => vi.resetModules());
afterEach(() => localStorage.clear());

const LEMON = {
  ticked: false,
  name: 'Zesty',
  base: null,
  pairs: [
    { kind: 'line', draft: 'a', base: 'b' },
    { kind: 'step', draft: 'c', base: null },
  ],
  accepted: 'seen',
  aliases: [{ id: 'i-1', name: 'Plain flour', alias: 'farina' }],
  tags: ['Citrus thing'],
};

it('reads back what was kept, leaving out any entry of another shape', async () => {
  const { pairs: _, ...noPairs } = LEMON;
  const stored = {
    lemon: LEMON,
    none: null,
    text: 'x',
    noPairs,
    badPair: { ...LEMON, pairs: [null] },
    badAlias: { ...LEMON, aliases: [{ id: 'i-1' }] },
    badName: { ...LEMON, name: 3 },
    badTag: { ...LEMON, tags: [3] },
  };
  expect(await reloaded(JSON.stringify(stored))).toEqual({ lemon: LEMON });
});

it('keeps the choices made before new tags were kept with them (#448)', async () => {
  const { tags: _, ...older } = LEMON;
  expect(await reloaded(JSON.stringify({ lemon: older }))).toEqual({
    lemon: { ...LEMON, tags: [] },
  });
});

it.each(['null', '3', '"x"', '[]', '{', ''])('reads %s as nothing kept', async (stored) => {
  expect(await reloaded(stored)).toEqual({});
});
