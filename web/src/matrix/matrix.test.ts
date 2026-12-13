import { describe, expect, it } from 'vitest';
import type { RecipeSummaryOut, TagOut } from '../api/generated/recipeasy.schemas';
import {
  buildMatrix,
  COMPLEXITY_BANDS,
  complexityBandIndex,
  DURATION_BUCKETS,
  durationBucketIndex,
  filterByTags,
  tagsInUse,
} from './matrix';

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
    work_time_s: null,
    total_time_s: null,
    complexity: null,
    tin_size: null,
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

describe('durationBucketIndex', () => {
  // Buckets end at their upper bound: 30 min is "up to 30 min", 31 min the next one.
  it.each([
    [0, '≤ 30 min'],
    [30 * MIN, '≤ 30 min'],
    // Bucketed on whole minutes, as the time is shown: 30 min 20 s reads "30 min", 30 min 30 s "31 min".
    [30 * MIN + 20, '≤ 30 min'],
    [30 * MIN + 30, '30 min – 1 h'],
    [31 * MIN, '30 min – 1 h'],
    [HOUR, '30 min – 1 h'],
    [HOUR + MIN, '1 – 2 h'],
    [2 * HOUR, '1 – 2 h'],
    [4 * HOUR, '2 – 4 h'],
    [12 * HOUR, '4 – 12 h'],
    [12 * HOUR + MIN, 'Over 12 h'],
    [3 * 24 * HOUR, 'Over 12 h'],
  ])('puts %i s in "%s"', (seconds, label) => {
    expect(DURATION_BUCKETS[durationBucketIndex(seconds)]!.label).toBe(label);
  });
});

describe('complexityBandIndex', () => {
  it.each([
    [1, 0],
    [2, 0],
    [3, 1],
    [4, 1],
    [5, 2],
    [6, 2],
    [7, 3],
    [8, 3],
    [9, 4],
    [10, 4],
  ])('puts complexity %i in band %i', (complexity, band) => {
    expect(complexityBandIndex(complexity)).toBe(band);
  });
});

describe('buildMatrix', () => {
  it('has a row per duration bucket and a column per complexity band, empty with no recipes', () => {
    const matrix = buildMatrix([], 'total_time_s');
    expect(matrix.rows).toHaveLength(6);
    expect(COMPLEXITY_BANDS.map((band) => band.label)).toEqual([
      '1–2',
      '3–4',
      '5–6',
      '7–8',
      '9–10',
    ]);
    for (const row of matrix.rows) expect(row.cells).toEqual([[], [], [], [], []]);
    expect(matrix.unplaced).toEqual([]);
  });

  it('places each rated, timed recipe by complexity and total time', () => {
    const cookies = summary({ id: 'cookies', complexity: 2, total_time_s: 25 * MIN });
    const opera = summary({ id: 'opera', complexity: 9, total_time_s: 5 * HOUR });
    const brioche = summary({ id: 'brioche', complexity: 5, total_time_s: 14 * HOUR });
    const { rows, unplaced } = buildMatrix([cookies, opera, brioche], 'total_time_s');

    expect(rows[0]!.cells[0]).toEqual([cookies]); // ≤ 30 min, 1–2
    expect(rows[4]!.cells[4]).toEqual([opera]); // 4 – 12 h, 9–10
    expect(rows[5]!.cells[2]).toEqual([brioche]); // over 12 h, 5–6
    const placed = rows.flatMap((row) => row.cells.flat());
    expect(placed).toHaveLength(3);
    expect(unplaced).toEqual([]);
  });

  it('uses work time when asked', () => {
    const bread = summary({
      id: 'bread',
      complexity: 3,
      work_time_s: 20 * MIN,
      total_time_s: 3 * HOUR,
    });
    expect(buildMatrix([bread], 'work_time_s').rows[0]!.cells[1]).toEqual([bread]);
    expect(buildMatrix([bread], 'total_time_s').rows[3]!.cells[1]).toEqual([bread]);
  });

  it('keeps recipes in the order given within a cell', () => {
    const a = summary({ id: 'a', complexity: 1, total_time_s: 10 * MIN });
    const b = summary({ id: 'b', complexity: 2, total_time_s: 20 * MIN });
    expect(buildMatrix([a, b], 'total_time_s').rows[0]!.cells[0]).toEqual([a, b]);
  });

  it('lists recipes missing complexity or the chosen time as unplaced, saying what is missing', () => {
    const unrated = summary({ id: 'unrated', total_time_s: 10 * MIN });
    const untimed = summary({ id: 'untimed', complexity: 4 });
    const neither = summary({ id: 'neither' });
    const noWork = summary({ id: 'no-work', complexity: 4, total_time_s: HOUR });
    const total = buildMatrix([unrated, untimed, neither, noWork], 'total_time_s');
    expect(total.unplaced).toEqual([
      { recipe: unrated, missingComplexity: true, missingTime: false },
      { recipe: untimed, missingComplexity: false, missingTime: true },
      { recipe: neither, missingComplexity: true, missingTime: true },
    ]);
    expect(total.rows.flatMap((row) => row.cells.flat())).toEqual([noWork]);

    // Switched to work time, the recipe with only a total time is unplaced too.
    const work = buildMatrix([noWork], 'work_time_s');
    expect(work.unplaced).toEqual([
      { recipe: noWork, missingComplexity: false, missingTime: true },
    ]);
  });
});
