import { describe, expect, it } from 'vitest';
import type { TagNodeOut } from '../api/generated/recipeasy.schemas';
import {
  deleteEffect,
  firstPath,
  keepParentEdits,
  keepPlaces,
  mergeEffect,
  recipesUnder,
  tagLevel,
  tagOutline,
  type TagPlace,
  tagsInside,
  usedTags,
} from './tagOutline';

const tag = (
  id: string,
  name: string,
  parents: string[] = [],
  kind: TagNodeOut['kind'] = 'type',
): TagNodeOut => ({ id, name, kind, parents });

// As the server lists them, by name. Meringue buttercreams sits under two, one of them a level down.
const BUTTER = tag('butter', 'Buttercreams', ['frost']);
const CAKES = tag('cakes', 'Cakes');
const FILL = tag('fill', 'Fillings');
const FRENCH = tag('french', 'French', [], 'cuisine');
const FROST = tag('frost', 'Frostings');
const GANACHE = tag('ganache', 'Ganache', ['fill', 'frost']);
const MBC = tag('mbc', 'Meringue buttercreams', ['butter', 'mer']);
const MER = tag('mer', 'Meringues');
const SMBC = tag('smbc', 'Swiss meringue buttercream', ['mbc']);
const TAGS = [BUTTER, CAKES, FILL, FRENCH, FROST, GANACHE, MBC, MER, SMBC];

/** Each place, indented by level, with the other tags it is under. */
const lines = (places: TagPlace[], level = 0): string[] =>
  places.flatMap(({ tag: { name }, alsoUnder, children }) => [
    `${'  '.repeat(level)}${name}${alsoUnder.length > 0 ? ` (also ${alsoUnder.join(', ')})` : ''}`,
    ...lines(children, level + 1),
  ]);

describe('tagOutline', () => {
  it('nests the type tags, top tags in the shelves’ order, a tag under several at each', () => {
    expect(lines(tagOutline(TAGS))).toEqual([
      'Cakes',
      'Meringues',
      '  Meringue buttercreams (also Buttercreams)',
      '    Swiss meringue buttercream',
      'Frostings',
      '  Buttercreams',
      '    Meringue buttercreams (also Meringues)',
      '      Swiss meringue buttercream',
      '  Ganache (also Fillings)',
      'Fillings',
      '  Ganache (also Frostings)',
    ]);
  });

  it('gives each place a path of its own', () => {
    const paths = (places: TagPlace[]): string[] =>
      places.flatMap((place) => [place.path, ...paths(place.children)]);
    const all = paths(tagOutline(TAGS));
    expect(all).toContain('mer/mbc/smbc');
    expect(all).toContain('frost/butter/mbc/smbc');
    expect(new Set(all).size).toBe(11);
  });

  it('says where a place is, from the top tag down, only for a tag listed more than once', () => {
    const where = (places: TagPlace[]): string[] =>
      places.flatMap((place) => [`${place.tag.name}${place.where}`, ...where(place.children)]);
    expect(where(tagOutline(TAGS))).toEqual([
      'Cakes',
      'Meringues',
      'Meringue buttercreams, under Meringues',
      'Swiss meringue buttercream, under Meringues, Meringue buttercreams',
      'Frostings',
      'Buttercreams',
      'Meringue buttercreams, under Frostings, Buttercreams',
      'Swiss meringue buttercream, under Frostings, Buttercreams, Meringue buttercreams',
      'Ganache, under Frostings',
      'Fillings',
      'Ganache, under Fillings',
    ]);
  });

  it('reads tags listed without parents (an old offline copy) as top tags', () => {
    const old = [CAKES, SMBC].map(({ id, name, kind }) => ({ id, name, kind }) as TagNodeOut);
    expect(lines(tagOutline(old))).toEqual(['Cakes', 'Swiss meringue buttercream']);
  });
});

describe('deleteEffect', () => {
  it('says the tags under it move up under its parents', () => {
    expect(deleteEffect(MBC, TAGS)).toBe(
      ' The tag under it, Swiss meringue buttercream, moves up under Buttercreams and Meringues.',
    );
  });

  it('under a top tag, tells those left with no parent from those with another', () => {
    expect(deleteEffect(FROST, TAGS)).toBe(
      ' Buttercreams becomes a shelf of its own. Ganache stays under its other parents.',
    );
  });

  it('says a tag moves only under what it is not under yet', () => {
    // Under Buttercreams and Frostings already; Rolled is under Meringues too, Piped under neither.
    const tags = [
      { ...BUTTER, parents: ['frost', 'mer'] },
      FROST,
      MER,
      tag('both', 'Both', ['butter', 'frost', 'mer']),
      tag('piped', 'Piped', ['butter']),
      tag('rolled', 'Rolled', ['butter', 'mer']),
    ];
    expect(deleteEffect(tags[0]!, tags)).toBe(
      ' The tag under it, Piped, moves up under Frostings and Meringues.' +
        ' The tag under it, Rolled, moves up under Frostings.' +
        ' Both stays under its other parents.',
    );
  });

  it('names two and three, and counts more', () => {
    const under = (names: string[]) => names.map((name) => tag(name, name, ['butter']));
    expect(deleteEffect(BUTTER, [FROST, BUTTER, ...under(['A', 'B'])])).toBe(
      ' The tags under it, A and B, move up under Frostings.',
    );
    expect(deleteEffect(BUTTER, [FROST, BUTTER, ...under(['A', 'B', 'C', 'D'])])).toBe(
      ' The 4 tags under it move up under Frostings.',
    );
  });

  it('counts the tags left at the top when there are many, and says nothing when there are none', () => {
    const many = ['A', 'B', 'C', 'D'].map((name) => tag(name, name, ['cakes']));
    expect(deleteEffect(CAKES, [...TAGS, ...many])).toBe(' 4 tags become shelves of their own.');
    expect(deleteEffect(SMBC, TAGS)).toBe('');
    expect(deleteEffect(FRENCH, TAGS)).toBe('');
  });
});

describe('mergeEffect', () => {
  it('moves the tags under it, and its own place, onto the kept tag', () => {
    expect(mergeEffect(MBC, GANACHE, TAGS)).toBe(
      ' The tag under it, Swiss meringue buttercream, moves under Ganache.' +
        ' Ganache is then also under Buttercreams and Meringues.',
    );
  });

  it('names no link that would put a tag under itself or is there already', () => {
    // Frostings into Buttercreams, which is under it: only Ganache moves, and Buttercreams is left at the top.
    expect(mergeEffect(FROST, BUTTER, TAGS)).toBe(
      ' The tag under it, Ganache, moves under Buttercreams.' +
        ' Buttercreams becomes a shelf of its own.',
    );
    // Buttercreams into Meringue buttercreams, which takes its place under Frostings.
    expect(mergeEffect(BUTTER, MBC, TAGS)).toBe(
      ' Meringue buttercreams is then also under Frostings.',
    );
    // Buttercreams into Frostings, its parent.
    expect(mergeEffect(BUTTER, FROST, TAGS)).toBe(
      ' The tag under it, Meringue buttercreams, moves under Frostings.',
    );
  });

  it('says when the kept tag stops being a shelf, or is under the new place only', () => {
    expect(mergeEffect(SMBC, CAKES, TAGS)).toBe(
      ' Cakes is then under Meringue buttercreams, no longer a shelf of its own.',
    );
    // Swiss meringue buttercream was under the merged tag alone.
    expect(mergeEffect(MBC, SMBC, TAGS)).toBe(
      ' Swiss meringue buttercream is then under Buttercreams and Meringues.',
    );
  });

  it('does not say a tag moves under the kept tag when it is there already', () => {
    // Ganache is under both.
    expect(mergeEffect(FILL, FROST, TAGS)).toBe(' Ganache stays under its other parents.');
  });

  it('says which tags cannot move: into a flat tag, or one that is under them', () => {
    expect(mergeEffect(FROST, FRENCH, TAGS)).toBe(
      ' French is not a type tag, so those recipes come off the shelves they are on through' +
        ' Frostings.' +
        ' Buttercreams becomes a shelf of its own. Ganache stays under its other parents.',
    );
    // Frostings into Swiss meringue buttercream, which is under Buttercreams.
    expect(mergeEffect(FROST, SMBC, TAGS)).toBe(
      ' The tag under it, Ganache, moves under Swiss meringue buttercream.' +
        ' Buttercreams becomes a shelf of its own.',
    );
  });
});

describe('keepParentEdits', () => {
  const all = new Set(['a', 'b', 'c', 'd']);
  it('leaves the choice alone while the stored parents are the ones it began from', () => {
    expect(keepParentEdits(['a', 'b'], ['c', 'b'], ['a', 'b'], all)).toEqual(['c', 'b']);
  });

  it('takes a change of the stored parents, and keeps what the cook added and removed', () => {
    // b was deleted, so the server put the tag under d; the cook had added c and removed a.
    expect(keepParentEdits(['a', 'b'], ['b', 'c'], ['a', 'd'], all)).toEqual(['d', 'c']);
    // An untouched choice follows the stored one.
    expect(keepParentEdits(['a'], ['a'], ['d'], all)).toEqual(['d']);
  });

  it('drops an added tag that is gone, whether or not the stored parents changed', () => {
    expect(keepParentEdits([], ['gone'], [], all)).toEqual([]);
    expect(keepParentEdits(['a'], ['a', 'gone'], ['d'], all)).toEqual(['d']);
  });
});

describe('the outline’s counts and filters (#499)', () => {
  it('finds every tag inside a tag, however far down, each once', () => {
    expect([...tagsInside('frost', TAGS)].sort()).toEqual(['butter', 'ganache', 'mbc', 'smbc']);
    expect([...tagsInside('mer', TAGS)].sort()).toEqual(['mbc', 'smbc']);
    expect(tagsInside('french', TAGS).size).toBe(0);
  });

  it('counts a tag as used when a recipe or variant uses it or a tag inside it', () => {
    const used = usedTags(TAGS, [
      { tag_id: 'smbc', recipes: 1, variants: 0 },
      { tag_id: 'french', recipes: 0, variants: 1 },
      { tag_id: 'cakes', recipes: 0, variants: 0 },
    ]);
    expect([...used].sort()).toEqual(['butter', 'french', 'frost', 'mbc', 'mer', 'smbc']);
  });

  it('counts each recipe once under every tag it is under', () => {
    const counts = recipesUnder(
      [
        { tags: [{ id: 'smbc' }] },
        { tags: [{ id: 'smbc' }, { id: 'mbc' }] },
        { tags: [{ id: 'french' }] },
      ],
      TAGS,
    );
    expect(Object.fromEntries(counts)).toEqual({
      smbc: 2,
      mbc: 2,
      butter: 2,
      frost: 2,
      mer: 2,
      french: 1,
    });
  });

  it('keeps only the places asked for, a tag inside a dropped one dropped with it', () => {
    const kept = keepPlaces(tagOutline(TAGS), new Set(['cakes', 'frost', 'butter', 'smbc']));
    expect(lines(kept)).toEqual(['Cakes', 'Frostings', '  Buttercreams']);
  });

  it('measures a tag’s level by its longest path from a top tag', () => {
    expect(tagLevel('cakes', TAGS)).toBe(1);
    expect(tagLevel('ganache', TAGS)).toBe(2);
    // Frostings › Buttercreams › Meringue buttercreams, though it is also right under Meringues.
    expect(tagLevel('mbc', TAGS)).toBe(3);
    expect(tagLevel('smbc', TAGS)).toBe(4);
  });

  it('gives the tags above a tag where the outline first lists it, top first', () => {
    expect(firstPath('smbc', TAGS)).toEqual(['mer', 'mbc']);
    expect(firstPath('ganache', TAGS)).toEqual(['frost']);
    expect(firstPath('cakes', TAGS)).toEqual([]);
    expect(firstPath('french', TAGS)).toEqual([]);
  });
});
