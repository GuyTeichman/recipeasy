import { describe, expect, it } from 'vitest';
import type { TagNodeOut } from '../api/generated/recipeasy.schemas';
import { deleteEffect, mergeEffect, tagOutline, type TagPlace } from './tagOutline';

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

  it('says which tags cannot move: into a flat tag, or one that is under them', () => {
    expect(mergeEffect(FROST, FRENCH, TAGS)).toBe(
      ' Buttercreams becomes a shelf of its own. Ganache stays under its other parents.',
    );
    // Frostings into Swiss meringue buttercream, which is under Buttercreams.
    expect(mergeEffect(FROST, SMBC, TAGS)).toBe(
      ' The tag under it, Ganache, moves under Swiss meringue buttercream.' +
        ' Buttercreams becomes a shelf of its own.',
    );
  });
});
