import { describe, expect, it } from 'vitest';
import {
  EMPTY_STATE,
  pageKey,
  parseState,
  pickRecipes,
  pruneDeleted,
  RECENT_LIMIT,
  recordView,
  type OfflineState,
} from './policy';

const state = (over: Partial<OfflineState> = {}): OfflineState => ({ ...EMPTY_STATE, ...over });

describe('pageKey', () => {
  it('is the recipe id for a base recipe and recipe/variant for a variant', () => {
    expect(pageKey('r1')).toBe('r1');
    expect(pageKey('r1', 'v1')).toBe('r1/v1');
  });
});

describe('recordView', () => {
  it('puts the page first among the recent, without repeating it', () => {
    const after = recordView(state({ recent: ['a', 'b', 'c'] }), 'b', null);
    expect(after.recent).toEqual(['b', 'a', 'c']);
  });

  it(`keeps at most ${RECENT_LIMIT} recent pages, dropping the least recently viewed`, () => {
    const full = Array.from({ length: RECENT_LIMIT }, (_, i) => `r${i}`);
    const after = recordView(state({ recent: full }), 'new', null);
    expect(after.recent).toHaveLength(RECENT_LIMIT);
    expect(after.recent[0]).toBe('new');
    expect(after.recent).not.toContain(`r${RECENT_LIMIT - 1}`);
  });

  it('remembers the last scale a page was viewed at, and keeps it when viewed unscaled', () => {
    const scaled = recordView(state(), 'a', { kind: 'factor', value: 2 });
    expect(scaled.scales).toEqual({ a: { kind: 'factor', value: 2 } });
    const unscaled = recordView(scaled, 'a', null);
    expect(unscaled.scales).toEqual({ a: { kind: 'factor', value: 2 } });
  });

  it("forgets an evicted page's scale", () => {
    const full = Array.from({ length: RECENT_LIMIT }, (_, i) => `r${i}`);
    const last = `r${RECENT_LIMIT - 1}`;
    const two = { kind: 'factor', value: 2 } as const;
    const evicted = recordView(state({ recent: full, scales: { [last]: two } }), 'new', null);
    expect(evicted.scales).toEqual({});
  });
});

describe('pruneDeleted', () => {
  it('drops pages whose recipe or variant is gone, and their scales', () => {
    const two = { kind: 'factor', value: 2 } as const;
    const s = state({
      recent: ['gone', 'kept/v-gone', 'kept/v-kept', 'kept', 'gone/v1'],
      scales: { gone: two, kept: two, 'kept/v-gone': two },
    });
    const variants = new Map([['kept', new Set(['v-kept'])]]);
    const after = pruneDeleted(s, new Set(['kept']), variants);
    expect(after.recent).toEqual(['kept/v-kept', 'kept']);
    expect(after.scales).toEqual({ kept: two });
  });

  it("keeps a recipe's variant pages when its variant list could not be read", () => {
    const s = state({ recent: ['kept/v1'] });
    expect(pruneDeleted(s, new Set(['kept']), new Map()).recent).toEqual(['kept/v1']);
  });
});

describe('pickRecipes', () => {
  const recipe = (id: string, updated: string) => ({ id, updated_at: updated });

  it('takes every recipe when the library is within the limit', () => {
    const all = [recipe('a', '2026-01-01'), recipe('b', '2026-02-01')];
    // Most recently changed first, so storage running out costs the oldest.
    expect(pickRecipes(all, [], 10).map((r) => r.id)).toEqual(['b', 'a']);
  });

  it('past the limit takes the most recently changed, plus every kept one', () => {
    const all = [
      recipe('old', '2025-01-01'),
      recipe('new', '2026-03-01'),
      recipe('mid', '2026-01-01'),
      recipe('kept-old', '2024-01-01'),
    ];
    const picked = pickRecipes(all, ['kept-old/v1'], 3).map((r) => r.id);
    expect(picked).toEqual(['kept-old', 'new', 'mid']);
    // Kept recipes count toward the limit but are never cut by it.
    expect(pickRecipes(all, ['kept-old', 'old'], 1).map((r) => r.id)).toEqual(['old', 'kept-old']);
  });
});

describe('parseState', () => {
  it('reads a stored state', () => {
    const stored = state({ recent: ['b'], syncedAt: 5, units: 'metric_volume' });
    expect(parseState(JSON.stringify(stored))).toEqual(stored);
  });

  it('falls back to the empty state for nothing, junk or the wrong shape', () => {
    expect(parseState(null)).toEqual(EMPTY_STATE);
    expect(parseState('{not json')).toEqual(EMPTY_STATE);
    expect(parseState('{"recent": "a"}')).toEqual(EMPTY_STATE);
  });

  it('ignores the pins an older version stored, and the scales only they kept', () => {
    const two = { kind: 'factor', value: 2 } as const;
    const raw = JSON.stringify({
      pinned: ['old', 'b'],
      recent: ['b'],
      scales: { old: two, b: two },
      syncedAt: 5,
      units: 'metric_weight',
      storageFull: false,
    });
    expect(parseState(raw)).toEqual({
      recent: ['b'],
      scales: { b: two },
      syncedAt: 5,
      units: 'metric_weight',
      storageFull: false,
    });
  });

  it('drops a stored scale that is not a valid one', () => {
    const raw = JSON.stringify(
      state({
        recent: ['a', 'b'],
        scales: { a: { kind: 'factor', value: -1 }, b: { kind: 'yield', value: 3 } },
      }),
    );
    expect(parseState(raw).scales).toEqual({ b: { kind: 'yield', value: 3 } });
  });

  it('keeps a stored target weight with its unit, and drops one without a unit it knows', () => {
    const kg = { kind: 'weight', value: 1.5, unit: 'kg' } as const;
    const raw = JSON.stringify(
      state({
        recent: ['a', 'b'],
        scales: { a: kg, b: { kind: 'weight', value: 1.5, unit: 'stone' } as never },
      }),
    );
    expect(parseState(raw).scales).toEqual({ a: kg });
  });
});

describe('a saved target in an extra yield (#257)', () => {
  it('keeps its unit, and drops one whose unit is unreadable rather than read it in the main yield', () => {
    const stored = state({
      recent: ['r1', 'r2'],
      scales: {
        r1: { kind: 'yield', value: 36, unit: 'cupcakes' },
        r2: { kind: 'yield', value: 4 },
      },
    });
    expect(parseState(JSON.stringify(stored)).scales).toEqual(stored.scales);
    const bad = { ...stored, scales: { r1: { kind: 'yield', value: 36, unit: 7 } } };
    expect(parseState(JSON.stringify(bad)).scales).toEqual({});
  });
});
