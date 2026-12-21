import { describe, expect, it } from 'vitest';
import type { RecipeSummaryOut, TagNodeOut, TagOut } from '../api/generated/recipeasy.schemas';
import { filterByTags, partitionPlotted, tagParents, tagsInUse } from './matrix';

const LAYER: TagOut = { id: 't-layer', name: 'Multi-layer cake', kind: 'type' };
const FRENCH: TagOut = { id: 't-french', name: 'French', kind: 'cuisine' };
const BIRTHDAY: TagOut = { id: 't-bday', name: 'birthday', kind: 'occasion' };

function summary(fields: Partial<RecipeSummaryOut>): RecipeSummaryOut {
  return {
    id: 'r1',
    title: 'Quince tart',
    description: null,
    yield_quantity: null,
    yield_unit: null,
    yield_label: null,
    extra_yields: [],
    aliases: [],
    work_time_s: null,
    total_time_s: null,
    complexity: null,
    tin_size: null,
    servings_low: null,
    servings_high: null,
    measured_weight_g: null,
    region: null,
    region_inferred: false,
    photo_url: null,
    tags: [],
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    ...fields,
  };
}

const MIN = 60;
const HOUR = 60 * MIN;

describe('filterByTags', () => {
  const opera = summary({ id: 'opera', tags: [LAYER, FRENCH] });
  const sponge = summary({ id: 'sponge', tags: [LAYER] });
  const tart = summary({ id: 'tart', tags: [FRENCH] });
  const plain = summary({ id: 'plain' });
  const all = [opera, sponge, tart, plain];

  it('keeps every recipe when no tag is chosen', () => {
    expect(filterByTags(all, [])).toEqual(all);
  });

  it('keeps only the recipes carrying the chosen tag', () => {
    expect(filterByTags(all, ['t-layer']).map((r) => r.id)).toEqual(['opera', 'sponge']);
  });

  it('needs every chosen tag, so each one narrows the list', () => {
    expect(filterByTags(all, ['t-layer', 't-french']).map((r) => r.id)).toEqual(['opera']);
  });

  it('keeps nothing for a tag no recipe has', () => {
    expect(filterByTags(all, ['t-gone'])).toEqual([]);
  });
});

describe('tagsInUse', () => {
  it('lists each tag once, by name regardless of case', () => {
    const recipes = [
      summary({ id: 'a', tags: [LAYER, FRENCH] }),
      summary({ id: 'b', tags: [FRENCH, BIRTHDAY] }),
    ];
    expect(tagsInUse(recipes)).toEqual([BIRTHDAY, FRENCH, LAYER]);
  });
});

// Frostings › Buttercreams › Swiss meringue buttercream, which is also under Meringues; French is a
// cuisine tag, outside the hierarchy.
const node = (id: string, name: string, parents: string[] = []): TagNodeOut => ({
  id,
  name,
  kind: 'type',
  parents,
});
const HIERARCHY: TagNodeOut[] = [
  node('t-frost', 'Frostings'),
  node('t-butter', 'Buttercreams', ['t-frost']),
  node('t-mer', 'Meringues'),
  node('t-smbc', 'Swiss meringue buttercream', ['t-butter', 't-mer']),
  node('t-pav', 'Pavlova', ['t-mer']),
  { ...FRENCH, parents: [] },
];
const tagOf = (id: string): TagOut => {
  const { parents: _parents, ...tag } = HIERARCHY.find((t) => t.id === id)!;
  return tag;
};

describe('the type tag hierarchy in the matrix', () => {
  const smbc = summary({ id: 'smbc', tags: [tagOf('t-smbc')] });
  const pavlova = summary({ id: 'pavlova', tags: [tagOf('t-pav'), FRENCH] });
  const plain = summary({ id: 'plain' });
  const all = [smbc, pavlova, plain];
  const parents = tagParents(HIERARCHY);

  it('finds a recipe under every tag above the one it carries', () => {
    expect(filterByTags(all, ['t-frost'], parents).map((r) => r.id)).toEqual(['smbc']);
    expect(filterByTags(all, ['t-butter'], parents).map((r) => r.id)).toEqual(['smbc']);
    expect(filterByTags(all, ['t-mer'], parents).map((r) => r.id)).toEqual(['smbc', 'pavlova']);
    expect(filterByTags(all, ['t-mer', 't-french'], parents).map((r) => r.id)).toEqual(['pavlova']);
  });

  it('without the hierarchy, a tag finds only the recipes carrying it', () => {
    expect(filterByTags(all, ['t-frost']).map((r) => r.id)).toEqual([]);
  });

  it('offers the tags above the ones in use, each once, by name', () => {
    expect(tagsInUse(all, HIERARCHY).map((t) => t.name)).toEqual([
      'Buttercreams',
      'French',
      'Frostings',
      'Meringues',
      'Pavlova',
      'Swiss meringue buttercream',
    ]);
    expect(tagsInUse([pavlova], HIERARCHY)).toEqual([FRENCH, tagOf('t-mer'), tagOf('t-pav')]);
  });
});

describe('partitionPlotted', () => {
  it('is empty with no recipes', () => {
    expect(partitionPlotted([], 'total_time_s')).toEqual({ plotted: [], unplaced: [] });
  });

  it('plots each rated, timed recipe by complexity and total time, in the order given', () => {
    const cookies = summary({ id: 'cookies', complexity: 2, total_time_s: 25 * MIN });
    const opera = summary({ id: 'opera', complexity: 9, total_time_s: 5 * HOUR });
    expect(partitionPlotted([opera, cookies], 'total_time_s')).toEqual({
      plotted: [
        { recipe: opera, complexity: 9, seconds: 5 * HOUR },
        { recipe: cookies, complexity: 2, seconds: 25 * MIN },
      ],
      unplaced: [],
    });
  });

  it('uses work time when asked', () => {
    const bread = summary({
      id: 'bread',
      complexity: 3,
      work_time_s: 20 * MIN,
      total_time_s: 3 * HOUR,
    });
    expect(partitionPlotted([bread], 'work_time_s').plotted).toEqual([
      { recipe: bread, complexity: 3, seconds: 20 * MIN },
    ]);
    expect(partitionPlotted([bread], 'total_time_s').plotted).toEqual([
      { recipe: bread, complexity: 3, seconds: 3 * HOUR },
    ]);
  });

  it('lists recipes missing complexity or the chosen time as unplaced, saying what is missing', () => {
    const unrated = summary({ id: 'unrated', total_time_s: 10 * MIN });
    const untimed = summary({ id: 'untimed', complexity: 4 });
    const neither = summary({ id: 'neither' });
    const noWork = summary({ id: 'no-work', complexity: 4, total_time_s: HOUR });
    const total = partitionPlotted([unrated, untimed, neither, noWork], 'total_time_s');
    expect(total.unplaced).toEqual([
      { recipe: unrated, missingComplexity: true, missingTime: false },
      { recipe: untimed, missingComplexity: false, missingTime: true },
      { recipe: neither, missingComplexity: true, missingTime: true },
    ]);
    expect(total.plotted.map((p) => p.recipe)).toEqual([noWork]);

    // Switched to work time, the recipe with only a total time is unplaced too.
    const work = partitionPlotted([noWork], 'work_time_s');
    expect(work.plotted).toEqual([]);
    expect(work.unplaced).toEqual([
      { recipe: noWork, missingComplexity: false, missingTime: true },
    ]);
  });
});
