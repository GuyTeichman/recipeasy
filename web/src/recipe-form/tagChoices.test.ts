import { describe, expect, it } from 'vitest';
import type { TagNodeOut } from '../api/generated/recipeasy.schemas';
import { findTag, matchTags, tagChoices } from './tagChoices';

const tag = (id: string, name: string, parents: string[] = [], kind = 'type'): TagNodeOut => ({
  id,
  name,
  kind: kind as TagNodeOut['kind'],
  parents,
});
// In name order, as the server lists them; Swiss meringue sits three levels down, under two top tags.
const TAGS = [
  tag('butter', 'Buttercreams', ['frost']),
  tag('cakes', 'Cakes'),
  tag('creme', 'Crème pâtissière', ['fill']),
  tag('fill', 'Fillings'),
  tag('french', 'French', [], 'cuisine'),
  tag('frost', 'Frostings'),
  tag('layer', 'Layer cakes', ['cakes']),
  tag('mb', 'Meringue buttercreams', ['butter', 'mer']),
  tag('mer', 'Meringues'),
  tag('party', 'Birthday', [], 'occasion'),
  tag('quick', 'Quick', [], 'other'),
  tag('swiss', 'Swiss meringue buttercream', ['mb']),
];
const names = (query: string) => matchTags(tagChoices(TAGS), query).map(({ tag: t }) => t.name);

describe('tagChoices (#316)', () => {
  it('lists type tags as the shelves are ordered, each with those under it, then the rest by kind', () => {
    expect(tagChoices(TAGS).map(({ tag: t, place }) => [t.name, place])).toEqual([
      ['Cakes', 'Type'],
      ['Layer cakes', 'under Cakes'],
      ['Meringues', 'Type'],
      ['Meringue buttercreams', 'under Frostings, Meringues'],
      ['Swiss meringue buttercream', 'under Frostings, Meringues'],
      ['Frostings', 'Type'],
      ['Buttercreams', 'under Frostings'],
      ['Fillings', 'Type'],
      ['Crème pâtissière', 'under Fillings'],
      ['French', 'Cuisine'],
      ['Birthday', 'Occasion'],
      ['Quick', 'Other'],
    ]);
  });
});

describe('matchTags', () => {
  it("puts a match at a word's start before one inside a word", () => {
    // "Crème" starts with it; the buttercreams only hold it.
    expect(names('cre')).toEqual([
      'Crème pâtissière',
      'Meringue buttercreams',
      'Swiss meringue buttercream',
      'Buttercreams',
    ]);
    expect(names('cakes')).toEqual(['Cakes', 'Layer cakes']);
  });

  it('ignores case, accents and spacing', () => {
    expect(names('  CREME  patis')).toEqual(['Crème pâtissière']);
  });

  it('still shows the singular once a plural is typed past it', () => {
    expect(names('Swiss meringue buttercreams')).toEqual(['Swiss meringue buttercream']);
    expect(names('Goulash')).toEqual([]);
  });
});

describe('findTag', () => {
  it('compares names as the server does: case and spacing ignored, accents kept', () => {
    expect(findTag(TAGS, ' layer   CAKES ')?.id).toBe('layer');
    expect(findTag(TAGS, 'Creme patissiere')).toBeUndefined();
    expect(findTag(TAGS, ' ')).toBeUndefined();
  });
});
