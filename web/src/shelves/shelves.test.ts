import { describe, expect, it } from 'vitest';
import type { TagNodeOut } from '../api/generated/recipeasy.schemas';
import {
  baseFirst,
  buildShelves,
  childShelves,
  drawLucky,
  filterEntries,
  luckyPool,
  moveShelf,
  readVariants,
  rememberPick,
  RECENT_PICKS,
  type ShelfEntry,
  shelfOrder,
  UNTAGGED,
} from './shelves';
import { tagOut } from '../test/builders';

// A small invented hierarchy, shaped like the starter tags: Ganache under both Frostings and
// Fillings, Layer cakes under Cakes, and one flat cuisine tag.
const tag = (id: string, name: string, parents: string[] = [], kind = 'type'): TagNodeOut => ({
  id,
  name,
  kind: kind as TagNodeOut['kind'],
  parents,
});
const CAKES = tag('cakes', 'Cakes');
const LAYER = tag('layer', 'Layer cakes', ['cakes']);
const CHEESE = tag('cheese', 'Cheesecakes', ['cakes']);
const FROSTINGS = tag('frostings', 'Frostings');
const FILLINGS = tag('fillings', 'Fillings');
const GANACHE = tag('ganache', 'Ganache', ['frostings', 'fillings']);
const COOKIES = tag('cookies', 'Cookies');
const SAUCES = tag('sauces', 'Sauces');
const OWN = tag('own', 'Breakfast things');
const FRENCH = tag('french', 'French', [], 'cuisine');
const TAGS = [CAKES, LAYER, CHEESE, FROSTINGS, FILLINGS, GANACHE, COOKIES, SAUCES, OWN, FRENCH];

const NO_LAYOUT = { order: [], hidden: [] };

function entry(key: string, tags: TagNodeOut[], updatedAt = '2026-01-01T00:00:00Z'): ShelfEntry {
  return {
    key,
    href: key,
    name: key,
    recipeId: key,
    variantOf: null,
    photoUrl: null,
    tags: tags.map(({ id, name, kind }) => tagOut({ id, name, kind })),
    updatedAt,
    work_time_s: null,
    total_time_s: null,
  };
}

/** A variant of the recipe `base` (an entry's key), named `name`, as its own card. */
function variant(
  base: string,
  name: string,
  tags: TagNodeOut[],
  updatedAt = '2026-01-01T00:00:00Z',
): ShelfEntry {
  const key = `${base}/variants/${name}`;
  return { ...entry(key, tags, updatedAt), name, recipeId: base, variantOf: base };
}

const keys = (entries: readonly ShelfEntry[]) => entries.map((e) => e.key);

describe('shelfOrder', () => {
  it('puts the top tags in the default order, then the others by name, then Untagged', () => {
    // Layer cakes, Cheesecakes and Ganache are under other tags, and French is a cuisine: no shelf.
    expect(shelfOrder(TAGS, NO_LAYOUT)).toEqual([
      'cakes',
      'cookies',
      'frostings',
      'fillings',
      'sauces',
      'own',
      UNTAGGED,
    ]);
  });

  it("puts the cook's order first, and the shelves it leaves out after, as by default", () => {
    // A gone tag and a tag that is no top tag are ignored; Untagged may be moved up.
    const layout = { order: ['sauces', 'gone', UNTAGGED, 'layer', 'frostings'] };
    expect(shelfOrder(TAGS, layout)).toEqual([
      'sauces',
      UNTAGGED,
      'frostings',
      'cakes',
      'cookies',
      'fillings',
      'own',
    ]);
  });
});

describe('an old offline copy of the tags, without parents', () => {
  it('reads each type tag as a top tag', () => {
    const old = [CAKES, LAYER].map(({ id, name, kind }) => ({ id, name, kind }) as TagNodeOut);
    expect(shelfOrder(old, NO_LAYOUT)).toEqual(['cakes', 'layer', UNTAGGED]);
    const shelves = childShelves('cakes', [entry('/plain', [CAKES])], old);
    expect(shelves.map((shelf) => keys(shelf.entries))).toEqual([['/plain']]);
  });
});

describe('moveShelf', () => {
  // The default: cakes, cookies, frostings, fillings, sauces, own, untagged.
  it('stores the order without Untagged, which stays last', () => {
    expect(moveShelf(TAGS, NO_LAYOUT, 'sauces', -1)).toEqual([
      'cakes',
      'cookies',
      'frostings',
      'sauces',
      'fillings',
      'own',
    ]);
    // A top tag added after the move falls in after the stored ones, before Untagged.
    const stored = { order: ['cakes', 'cookies', 'frostings', 'sauces', 'fillings', 'own'] };
    const later = [...TAGS, tag('breads', 'Breads')];
    expect(shelfOrder(later, stored).slice(-2)).toEqual(['breads', UNTAGGED]);
  });

  it('stores Untagged once the cook moves it, or moves a shelf past it', () => {
    expect(moveShelf(TAGS, NO_LAYOUT, UNTAGGED, -1)?.slice(-2)).toEqual([UNTAGGED, 'own']);
    expect(moveShelf(TAGS, NO_LAYOUT, 'own', 1)?.slice(-2)).toEqual([UNTAGGED, 'own']);
    const placed = { order: [UNTAGGED, 'cakes'] };
    expect(moveShelf(TAGS, placed, 'sauces', -1)).toContain(UNTAGGED);
  });

  it('goes no further than the ends', () => {
    expect(moveShelf(TAGS, NO_LAYOUT, 'cakes', -1)).toBeNull();
    expect(moveShelf(TAGS, NO_LAYOUT, UNTAGGED, 1)).toBeNull();
    expect(moveShelf(TAGS, NO_LAYOUT, 'gone', 1)).toBeNull();
  });
});

describe('readVariants', () => {
  it('reads an entry saved before #285 as untagged, as old as it was made', () => {
    const old = { id: 'v', recipe_id: 'r', name: 'Old', created_at: '2026-01-02T00:00:00Z' };
    const [read] = readVariants([old]);
    expect(read?.tags).toEqual([]);
    expect(read?.updated_at).toBe('2026-01-02T00:00:00Z');
    expect(readVariants(undefined)).toEqual([]);
  });
});

describe('buildShelves', () => {
  const sponge = entry('/sponge', [LAYER], '2026-03-01T00:00:00Z');
  const basque = entry('/basque', [CHEESE, FRENCH], '2026-05-01T00:00:00Z');
  const ganache = entry('/ganache', [GANACHE], '2026-04-01T00:00:00Z');
  const plain = entry('/plain', [CAKES], '2026-02-01T00:00:00Z');
  const toast = entry('/toast', [FRENCH]);
  const loose = entry('/loose', []);

  it('shelves each entry on every top tag it reaches, newest first, untagged last', () => {
    const shelves = buildShelves([sponge, basque, ganache, plain, toast, loose], TAGS, NO_LAYOUT);
    expect(shelves.map((s) => [s.id, s.name, s.tagId, keys(s.entries)])).toEqual([
      ['cakes', 'Cakes', 'cakes', ['/basque', '/sponge', '/plain']],
      // Ganache reaches both, through its two parents.
      ['frostings', 'Frostings', 'frostings', ['/ganache']],
      ['fillings', 'Fillings', 'fillings', ['/ganache']],
      // A cuisine tag alone is no type tag: untagged. Same time: by name.
      [UNTAGGED, 'Not sorted yet', null, ['/loose', '/toast']],
    ]);
  });

  it('leaves hidden shelves out, in the order the cook chose', () => {
    const layout = { order: ['fillings', 'cakes'], hidden: ['frostings', UNTAGGED] };
    const shelves = buildShelves([sponge, ganache, loose], TAGS, layout);
    expect(shelves.map((s) => s.id)).toEqual(['fillings', 'cakes']);
    // Arranging shows them all.
    const all = buildShelves([sponge, ganache, loose], TAGS, layout, { withHidden: true });
    expect(all.map((s) => s.id)).toEqual(['fillings', 'cakes', 'frostings', UNTAGGED]);
  });

  it('shelves an entry by its own type tags when the tag list is missing', () => {
    // No hierarchy: each carried type tag is a shelf of its own, never Untagged; a cuisine is not.
    const shelves = buildShelves([sponge, ganache, toast], [], NO_LAYOUT);
    expect(shelves.map((s) => [s.id, s.name, keys(s.entries)])).toEqual([
      ['ganache', 'Ganache', ['/ganache']],
      ['layer', 'Layer cakes', ['/sponge']],
      [UNTAGGED, 'Not sorted yet', ['/toast']],
    ]);
  });

  it('shelves only what the filter keeps', () => {
    // French takes in only the Basque cheesecake and the toast.
    const shown = filterEntries([sponge, basque, ganache, toast, loose], ['french'], TAGS);
    const shelves = buildShelves(shown, TAGS, NO_LAYOUT);
    expect(shelves.map((s) => [s.id, keys(s.entries)])).toEqual([
      ['cakes', ['/basque']],
      [UNTAGGED, ['/toast']],
    ]);
  });
});

describe('a recipe and its variants on a shelf (#385)', () => {
  // An old loaf cake with three variants made since, between a newer and an older recipe.
  const plum = entry('/plum', [CAKES], '2026-01-01T00:00:00Z');
  const loaf = entry('/loaf', [CAKES], '2026-02-01T00:00:00Z');
  const almond = entry('/almond', [CAKES], '2026-03-01T00:00:00Z');
  const lemon = variant('/loaf', 'Lemon poppy seed', [CAKES], '2026-06-01T00:00:00Z');
  const oil = variant('/loaf', 'Dairy-free with oil', [CAKES], '2026-05-01T00:00:00Z');
  const small = variant('/loaf', 'Two small loaves', [CAKES], '2026-07-01T00:00:00Z');

  it('puts the original where it sorts, then its variants by name', () => {
    // Newest first alone would give small, lemon, oil, almond, loaf, plum.
    const shelves = buildShelves([plum, small, loaf, lemon, almond, oil], TAGS, NO_LAYOUT);
    expect(shelves.map((s) => [s.id, keys(s.entries)])).toEqual([
      ['cakes', ['/almond', '/loaf', oil.key, lemon.key, small.key, '/plum']],
    ]);
  });

  it('leaves a variant whose original is not on the shelf where it sorts itself', () => {
    // The lemon variant is a filling too; the loaf cake is not.
    const lemonFilling = variant('/loaf', lemon.name, [CAKES, FILLINGS], lemon.updatedAt);
    const curd = entry('/curd', [FILLINGS], '2026-04-01T00:00:00Z');
    const later = entry('/later', [FILLINGS], '2026-08-01T00:00:00Z');
    const shelves = buildShelves([loaf, lemonFilling, curd, later, oil], TAGS, NO_LAYOUT);
    expect(shelves.map((s) => [s.id, keys(s.entries)])).toEqual([
      ['cakes', ['/loaf', oil.key, lemon.key]],
      ['fillings', ['/later', lemon.key, '/curd']],
    ]);
  });

  it('groups them the same way on a tag page', () => {
    const shelves = childShelves('cakes', [small, almond, loaf, lemon], TAGS);
    expect(shelves.map((s) => [s.name, keys(s.entries)])).toEqual([
      ['Other', ['/almond', '/loaf', lemon.key, small.key]],
    ]);
  });
});

describe('baseFirst', () => {
  it('keeps the order given, each original followed by its variants by name', () => {
    // As the List view sorts, by name: an original and an orphan variant keep their places.
    const items = [
      { key: 'b', name: 'Banana bread', recipeId: 'b', variant: false },
      { key: 'v2', name: 'Chocolate chip', recipeId: 'b', variant: true },
      { key: 'v3', name: 'Lime curd', recipeId: 'gone', variant: true },
      { key: 'v1', name: 'Apple walnut', recipeId: 'b', variant: true },
      { key: 'p', name: 'Plum jam', recipeId: 'p', variant: false },
    ];
    expect(
      baseFirst(
        items,
        (item) => item.recipeId,
        (item) => item.variant,
      ).map((item) => item.key),
    ).toEqual(['b', 'v1', 'v2', 'v3', 'p']);
  });
});

describe('childShelves', () => {
  it('gives a shelf per child tag by name, then Other for the rest', () => {
    const shelves = childShelves(
      'cakes',
      [
        entry('/sponge', [LAYER], '2026-03-01T00:00:00Z'),
        entry('/basque', [CHEESE], '2026-05-01T00:00:00Z'),
        entry('/both', [CHEESE, LAYER], '2026-06-01T00:00:00Z'),
        entry('/plain', [CAKES]),
        entry('/ganache', [GANACHE]),
      ],
      TAGS,
    );
    expect(shelves.map((s) => [s.name, s.tagId, keys(s.entries)])).toEqual([
      ['Cheesecakes', 'cheese', ['/both', '/basque']],
      ['Layer cakes', 'layer', ['/both', '/sponge']],
      ['Other', null, ['/plain']],
    ]);
  });

  it('gives a tag with nothing under it one shelf, All', () => {
    const shelves = childShelves('ganache', [entry('/ganache', [GANACHE])], TAGS);
    expect(shelves.map((s) => [s.name, keys(s.entries)])).toEqual([['All', ['/ganache']]]);
  });
});

describe('lucky draw', () => {
  const pool = ['/a', '/b', '/c', '/d'].map((key) => entry(key, []));

  it('picks by the random number across the pool', () => {
    expect(drawLucky(pool, [], () => 0)?.key).toBe('/a');
    expect(drawLucky(pool, [], () => 0.5)?.key).toBe('/c');
    expect(drawLucky(pool, [], () => 0.999)?.key).toBe('/d');
    expect(drawLucky([], [], () => 0)).toBeNull();
  });

  it('avoids the most recent picks, up to half the pool', () => {
    // Half of 4 is 2: /b and /a are avoided, /c (older) is not.
    expect(drawLucky(pool, ['/b', '/a', '/c'], () => 0)?.key).toBe('/c');
    expect(drawLucky(pool, ['/b', '/a', '/c'], () => 0.999)?.key).toBe('/d');
    // A pick outside the pool (another shelf's) does not count against it.
    expect(drawLucky(pool, ['/x', '/a'], () => 0)?.key).toBe('/b');
  });

  it('still answers from a pool of one or two', () => {
    const one = pool.slice(0, 1);
    expect(drawLucky(one, ['/a'], () => 0)?.key).toBe('/a');
    // Of two, the last pick is avoided: Try another gives the other.
    expect(drawLucky(pool.slice(0, 2), ['/a'], () => 0)?.key).toBe('/b');
    expect(drawLucky(pool.slice(0, 2), ['/b'], () => 0.9)?.key).toBe('/a');
  });

  it('draws only from the visible shelves, within the filter', () => {
    const sponge = entry('/sponge', [LAYER]);
    const ganache = entry('/ganache', [GANACHE]);
    const sauce = entry('/sauce', [SAUCES, FRENCH]);
    const crepe = entry('/crepe', [COOKIES, FRENCH]);
    // Sauces hidden, French chosen: only the crêpe is left, whatever the random number.
    const shown = filterEntries([sponge, ganache, sauce, crepe], ['french'], TAGS);
    const shelves = buildShelves(shown, TAGS, { order: [], hidden: ['sauces'] });
    const lucky = luckyPool(shelves);
    expect(keys(lucky)).toEqual(['/crepe']);
    for (const r of [0, 0.3, 0.6, 0.99]) expect(drawLucky(lucky, [], () => r)?.key).toBe('/crepe');
  });

  it('counts an entry on two visible shelves once', () => {
    const ganache = entry('/ganache', [GANACHE]);
    const shelves = buildShelves([ganache, entry('/sponge', [LAYER])], TAGS, NO_LAYOUT);
    expect(keys(luckyPool(shelves))).toEqual(['/sponge', '/ganache']);
  });

  it('keeps a hidden shelf’s entry when it is on a visible one too', () => {
    const shelves = buildShelves([entry('/ganache', [GANACHE])], TAGS, {
      order: [],
      hidden: ['fillings'],
    });
    expect(shelves.map((s) => s.id)).toEqual(['frostings']);
    expect(keys(luckyPool(shelves))).toEqual(['/ganache']);
  });

  it('remembers picks most recent first, each once, up to a limit', () => {
    expect(rememberPick(['/a', '/b'], '/b')).toEqual(['/b', '/a']);
    const many = Array.from({ length: RECENT_PICKS }, (_, i) => `/${i}`);
    const next = rememberPick(many, '/new');
    expect(next).toHaveLength(RECENT_PICKS);
    expect(next[0]).toBe('/new');
    expect(next).not.toContain(`/${RECENT_PICKS - 1}`);
  });
});
