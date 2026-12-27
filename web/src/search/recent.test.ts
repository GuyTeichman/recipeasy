import { afterEach, describe, expect, it, vi } from 'vitest';
import { recipeSummary, variantListEntry } from '../test/builders';
import {
  forgetOpened,
  noteOpened,
  OPENED_KEY,
  OPENED_LIMIT,
  openedEntries,
  pruneOpened,
  readOpened,
  recentlyChanged,
  recordOpened,
} from './recent';

afterEach(() => {
  localStorage.removeItem(OPENED_KEY);
  vi.restoreAllMocks();
});

const SOUP = recipeSummary({ id: 'soup', title: 'Leek soup', updated_at: '2026-12-20T10:00:00Z' });
const POUND = recipeSummary({
  id: 'pound',
  title: 'Pound cake',
  updated_at: '2026-12-01T10:00:00Z',
});
const LEMON = variantListEntry({
  id: 'lemon',
  recipe_id: 'pound',
  name: 'Lemon drizzle',
  base_title: 'Pound cake',
  updated_at: '2026-12-24T09:00:00Z',
});

describe('recently opened (#392)', () => {
  it('puts the page opened last first, once, and keeps at most the limit', () => {
    expect(recordOpened([], 'soup')).toEqual(['soup']);
    expect(recordOpened(['soup', 'pound'], 'pound')).toEqual(['pound', 'soup']);
    const full = Array.from({ length: OPENED_LIMIT }, (_, i) => `r${i}`);
    const next = recordOpened(full, 'new');
    expect(next).toHaveLength(OPENED_LIMIT);
    expect(next[0]).toBe('new');
    expect(next).not.toContain(`r${OPENED_LIMIT - 1}`); // the least recent goes
  });

  it('is kept on this device, a variant as its recipe and variant', () => {
    noteOpened('soup');
    noteOpened('pound', 'lemon');
    noteOpened('soup');
    expect(readOpened()).toEqual(['soup', 'pound/lemon']);
    expect(JSON.parse(localStorage.getItem(OPENED_KEY)!)).toEqual(['soup', 'pound/lemon']);
    forgetOpened();
    expect(readOpened()).toEqual([]);
  });

  it('reads nothing from storage it cannot read, and still works when storage refuses', () => {
    localStorage.setItem(OPENED_KEY, '{not json');
    expect(readOpened()).toEqual([]);
    localStorage.setItem(OPENED_KEY, JSON.stringify(['soup', 3, null, 'pound']));
    expect(readOpened()).toEqual(['soup', 'pound']);
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new DOMException('full', 'QuotaExceededError');
    });
    expect(() => noteOpened('soup')).not.toThrow();
  });

  it('names each page from the lists, leaving out what no longer exists', () => {
    expect(
      openedEntries(['pound/lemon', 'gone', 'soup', 'pound/gone'], [SOUP, POUND], [LEMON]),
    ).toEqual([
      {
        key: 'pound/lemon',
        href: '/recipes/pound/variants/lemon',
        title: 'Lemon drizzle',
        variantOf: 'Pound cake',
        updatedAt: '2026-12-24T09:00:00Z',
      },
      {
        key: 'soup',
        href: '/recipes/soup',
        title: 'Leek soup',
        variantOf: null,
        updatedAt: '2026-12-20T10:00:00Z',
      },
    ]);
  });

  it('forgets on the device the pages whose recipe or variant is gone', () => {
    localStorage.setItem(OPENED_KEY, JSON.stringify(['pound/gone', 'soup', 'gone', 'pound/lemon']));
    pruneOpened([SOUP, POUND], [LEMON]);
    expect(readOpened()).toEqual(['soup', 'pound/lemon']);
  });
});

describe('recently changed (#392)', () => {
  it('lists recipes and variants by when they were last saved, newest first, up to the limit', () => {
    expect(recentlyChanged([POUND, SOUP], [LEMON], 10).map((entry) => entry.key)).toEqual([
      'pound/lemon',
      'soup',
      'pound',
    ]);
    expect(recentlyChanged([POUND, SOUP], [LEMON], 2).map((entry) => entry.title)).toEqual([
      'Lemon drizzle',
      'Leek soup',
    ]);
  });
});
