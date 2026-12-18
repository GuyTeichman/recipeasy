import { describe, expect, it } from 'vitest';
import type { Draft } from '../api/generated/recipeasy.schemas';
import { toRequest, validateDraft } from '../recipe-form/draft';
import {
  activeMarks,
  externalLink,
  markLabel,
  markText,
  NOT_READ_ERROR,
  reviewErrors,
  reviewFromImport,
  tied,
  valueAt,
} from './review';
import { captureError } from './capture';

const NAMES = new Map([
  ['i-flour', 'Plain flour'],
  ['i-butter', 'Butter'],
  ['i-pate', 'Pâte'],
  ['i-pate2', 'Pâté'],
  ['i-sugar', 'Caster sugar'],
]);

/** An invented page's draft: a scone recipe with one line of each kind of match. */
function scones(): Draft {
  return {
    title: 'Test cheese scones',
    description: null,
    yield_quantity: 8,
    yield_unit: 'scones',
    servings_low: 4,
    servings_high: 6,
    work_time_s: 900,
    total_time_s: 2700,
    source: 'https://example.test/scones',
    notes: 'By A. Baker',
    region: 'us',
    region_inferred: true,
    region_clues: ['cups', '°F'],
    image_url: 'https://cdn.example.test/scones.jpg',
    tags: [{ name: 'Baking', kind: 'type' }],
    confidence: { work_time_s: 'medium', yield_unit: 'low' },
    lines: [
      {
        text: '2 cups plain flour',
        quantity_text: '2 cups',
        quantity: 2,
        unit: 'us_cup',
        name: 'plain flour',
        ingredient_id: 'i-flour',
        confidence: { unit: 'medium' },
      },
      {
        text: '50 g softened butter',
        quantity_text: '50 g',
        quantity: 50,
        unit: 'g',
        name: 'softened butter',
        ingredient_id: 'i-butter',
        confidence: { ingredient: 'medium' },
      },
      {
        text: '100 g pate',
        quantity_text: '100 g',
        quantity: 100,
        unit: 'g',
        name: 'pate',
        ingredient_id: null,
        candidates: [
          { ingredient_id: 'i-pate', score: 1 },
          { ingredient_id: 'i-pate2', score: 1 },
        ],
        new_ingredient_name: null,
        confidence: { ingredient: 'low' },
      },
      {
        text: '1 dragonfruit, chopped',
        quantity_text: '1',
        quantity: 1,
        unit: null,
        name: 'dragonfruit',
        prep_note: 'chopped',
        ingredient_id: null,
        candidates: [
          { ingredient_id: 'i-sugar', score: 0.41 },
          { ingredient_id: 'i-gone', score: 0.4 },
        ],
        new_ingredient_name: 'Dragonfruit',
        confidence: { ingredient: 'low' },
      },
      { text: 'flour and water, plus 2 more of the same', status: 'unparsed' },
    ],
    steps: [
      { text: 'Rub the butter into the flour.', duration_s: 300 },
      {
        text: 'Bake.',
        temperature: 425,
        temperature_unit: 'F',
        confidence: { temperature: 'low' },
      },
    ],
  };
}

describe('reviewFromImport', () => {
  it('fills the form field for field, times in minutes, numbers as text', () => {
    const { draft } = reviewFromImport(scones(), NAMES);
    expect(draft).toMatchObject({
      title: 'Test cheese scones',
      description: '',
      yieldQuantity: '8',
      yieldUnit: 'scones',
      yieldLabel: '',
      servingsLow: '4',
      servingsHigh: '6',
      workTime: '15', // 900 s
      totalTime: '45', // 2700 s
      complexity: '',
      measuredWeight: '',
      source: 'https://example.test/scones',
      notes: 'By A. Baker',
      region: 'us',
      regionInferred: true,
    });
    expect(draft.tags.map(({ name, kind }) => ({ name, kind }))).toEqual([
      { name: 'Baking', kind: 'type' },
    ]);
    expect(draft.steps.map(({ key: _key, ...step }) => step)).toEqual([
      {
        text: 'Rub the butter into the flour.',
        duration: '5',
        temperature: '',
        temperatureUnit: 'C',
        inputLineKeys: [],
        inputStepKeys: [],
        portions: {},
      },
      {
        text: 'Bake.',
        duration: '',
        temperature: '425',
        temperatureUnit: 'F',
        inputLineKeys: [],
        inputStepKeys: [],
        portions: {},
      },
    ]);
  });

  it('picks a matched ingredient by its catalogue name, and leaves an unmatched line empty', () => {
    const { draft } = reviewFromImport(scones(), NAMES);
    const [flour, butter, pate, dragonfruit, unparsed] = draft.lines;
    expect(flour).toMatchObject({
      quantityText: '2 cups',
      known: { quantityText: '2 cups', quantity: 2 },
      unit: 'us_cup',
      item: { kind: 'ingredient', id: 'i-flour', name: 'Plain flour' },
      optional: false,
      prepNote: '',
      groupLabel: '',
    });
    expect(butter?.item).toEqual({ kind: 'ingredient', id: 'i-butter', name: 'Butter' });
    expect(pate?.item).toBeNull();
    expect(dragonfruit).toMatchObject({ item: null, prepNote: 'chopped', unit: null });
    expect(unparsed).toMatchObject({ quantityText: '', unit: null, item: null });
    expect(unparsed?.known).toBeUndefined();
  });

  it('marks every field below high on its form path, the lower of two on one input', () => {
    const { draft, review } = reviewFromImport(scones(), NAMES);
    const [flour, butter, pate, dragonfruit, unparsed] = draft.lines.map((l) => l.key);
    const [, bake] = draft.steps.map((s) => s.key);
    expect(review.marks).toEqual({
      work_time_s: 'medium',
      yield_unit: 'low',
      [`lines.${flour}.unit`]: 'medium',
      [`lines.${butter}.item`]: 'medium',
      [`lines.${pate}.item`]: 'low',
      [`lines.${dragonfruit}.item`]: 'low',
      // Nothing read: the amount and the ingredient are each left to the cook.
      [`lines.${unparsed}.quantity_text`]: 'low',
      [`lines.${unparsed}.item`]: 'low',
      [`steps.${bake}.temperature`]: 'low',
    });
  });

  it('says when a match rests on a name read with an assumption', () => {
    const { draft, review } = reviewFromImport(
      {
        lines: [
          {
            text: '2 eggs',
            name: 'eggs',
            ingredient_id: 'i-flour',
            confidence: { name: 'medium', ingredient: 'medium' },
          },
        ],
      },
      NAMES,
    );
    const key = draft.lines[0]!.key;
    expect(review.marks).toEqual({ [`lines.${key}.item`]: 'medium' });
    expect(review.lines[key]?.nameUnsure).toBe(true);
    expect(review.lines[draft.lines[0]!.key]).toMatchObject({ unparsed: false });
  });

  it('keeps each line as written, its candidates named, a deleted one left out', () => {
    const { draft, review } = reviewFromImport(scones(), NAMES);
    const [, , pate, dragonfruit, unparsed] = draft.lines.map((l) => review.lines[l.key]);
    expect(pate).toEqual({
      text: '100 g pate',
      unparsed: false,
      nameUnsure: false,
      name: 'pate',
      matchedId: null,
      candidates: [
        { id: 'i-pate', name: 'Pâte', score: 1 },
        { id: 'i-pate2', name: 'Pâté', score: 1 },
      ],
      newIngredientName: null,
    });
    expect(dragonfruit?.candidates).toEqual([{ id: 'i-sugar', name: 'Caster sugar', score: 0.41 }]);
    expect(dragonfruit?.newIngredientName).toBe('Dragonfruit');
    expect(unparsed).toMatchObject({
      text: 'flour and water, plus 2 more of the same',
      unparsed: true,
    });
    expect(review.regionClues).toEqual(['cups', '°F']);
  });

  it('reads a match whose ingredient is gone as unmatched and low', () => {
    const { draft, review } = reviewFromImport(
      { lines: [{ text: '1 egg', name: 'egg', ingredient_id: 'i-deleted' }] },
      NAMES,
    );
    const [line] = draft.lines;
    expect(line?.item).toBeNull();
    expect(review.marks).toEqual({ [`lines.${line?.key}.item`]: 'low' });
    expect(review.lines[line?.key ?? '']?.matchedId).toBeNull();
  });

  it('starts an empty form when the import has no draft', () => {
    const { draft, review } = reviewFromImport(null, NAMES);
    expect(draft.title).toBe('');
    expect(draft.lines).toEqual([]);
    expect(review).toEqual({ marks: {}, lines: {}, regionClues: [] });
  });

  it('builds the same request body the recipe form sends once the lines are picked', () => {
    const { draft } = reviewFromImport(
      {
        title: 'Test shortbread',
        work_time_s: 600,
        region: 'eu',
        region_inferred: true,
        lines: [
          {
            text: '1 ½ cups (180 g) flour',
            quantity_text: '1 ½ cups (180 g)',
            quantity: 180,
            unit: 'g',
            name: 'flour',
            ingredient_id: 'i-flour',
          },
        ],
        steps: [{ text: 'Bake.', temperature: 160, temperature_unit: 'C' }],
      },
      NAMES,
    );
    expect(validateDraft(draft)).toEqual({});
    expect(toRequest(draft)).toEqual({
      title: 'Test shortbread',
      description: null,
      yield_quantity: null,
      yield_unit: null,
      yield_label: null,
      work_time_s: 600,
      total_time_s: null,
      complexity: null,
      tin_size: null,
      servings_low: null,
      servings_high: null,
      measured_weight_g: null,
      source: null,
      notes: null,
      region: 'eu',
      region_inferred: true,
      lines: [
        {
          group_label: null,
          quantity_text: '1 ½ cups (180 g)',
          quantity: 180,
          unit: 'g',
          item_size: null,
          ingredient_id: 'i-flour',
          sub_recipe_id: null,
          sub_recipe_variant_id: null,
          optional: false,
          prep_note: null,
        },
      ],
      steps: [
        {
          text: 'Bake.',
          duration_s: null,
          temperature: 160,
          temperature_unit: 'C',
          input_lines: [],
          input_steps: [],
          portions: [],
        },
      ],
      tags: [],
    });
  });
});

describe('activeMarks and reviewErrors', () => {
  it('drops a mark once its field is edited or checked, or its line removed', () => {
    const { draft: initial, review } = reviewFromImport(scones(), NAMES);
    const [flour, butter, pate, dragonfruit, unparsed] = initial.lines;
    const current = {
      ...initial,
      workTime: '20',
      lines: [
        { ...flour!, unit: 'g' },
        butter!,
        { ...pate!, item: { kind: 'ingredient' as const, id: 'i-pate2', name: 'Pâté' } },
        dragonfruit!,
        unparsed!,
      ].filter((line) => line.key !== dragonfruit!.key),
    };
    const active = activeMarks(review.marks, initial, current, new Set(['yield_unit']));
    expect(active).toEqual({
      [`lines.${butter!.key}.item`]: 'medium',
      [`lines.${unparsed!.key}.quantity_text`]: 'low',
      [`lines.${unparsed!.key}.item`]: 'low',
      [`steps.${initial.steps[1]!.key}.temperature`]: 'low',
    });
  });

  it('keeps an unread line’s amount marked until the amount itself is filled in', () => {
    const { draft: initial, review } = reviewFromImport(scones(), NAMES);
    const unparsed = initial.lines[4]!;
    const edit = (patch: object) => ({
      ...initial,
      lines: initial.lines.map((l) => (l.key === unparsed.key ? { ...l, ...patch } : l)),
    });
    const picked = { item: { kind: 'ingredient' as const, id: 'i-flour', name: 'Plain flour' } };
    expect(
      activeMarks(review.marks, initial, edit({ ...picked, optional: true }), new Set()),
    ).toHaveProperty(`lines.${unparsed.key}.quantity_text`, 'low');
    expect(
      activeMarks(review.marks, initial, edit({ ...picked, quantityText: '2 cups' }), new Set()),
    ).not.toHaveProperty(`lines.${unparsed.key}.quantity_text`);
  });

  it('refuses to save while a low mark stands, never a medium one', () => {
    expect(
      reviewErrors({
        yield_unit: 'low',
        work_time_s: 'medium',
        'lines.k2.unit': 'low',
        'lines.k3.item': 'medium',
      }),
    ).toEqual({
      yield_unit: NOT_READ_ERROR,
      'lines.k2.unit': NOT_READ_ERROR,
    });
  });

  it('reads a value by its form path', () => {
    const { draft } = reviewFromImport(scones(), NAMES);
    const flour = draft.lines[0]!.key;
    expect(valueAt(draft, 'work_time_s')).toBe('"15"');
    expect(valueAt(draft, `lines.${flour}.item`)).toBe('"i-flour"');
    expect(valueAt(draft, 'lines.missing.unit')).toBeUndefined();
  });
});

describe('wording', () => {
  it('says how sure the import is, in the confidence levels’ words', () => {
    expect(markText('work_time_s', 'medium')).toMatch(
      /^Medium confidence: read with an assumption/,
    );
    expect(markText('yield_unit', 'low')).toMatch(/^Low confidence: in the original but not read/);
    expect(markText('lines.k.item', 'medium')).toMatch(/^Medium confidence: matched loosely/);
    expect(markText('lines.k.item', 'low')).toBe(
      'Low confidence: no ingredient matched. Pick one, or create it.',
    );
    expect(markText('lines.k.item', 'medium', true)).toMatch(
      /^Medium confidence: the name was read with an assumption/,
    );
  });

  it('tells a tie from merely similar names', () => {
    expect(
      tied([
        { id: 'a', name: 'Pâte', score: 1 },
        { id: 'b', name: 'Pâté', score: 1 },
      ]),
    ).toBe(true);
    expect(
      tied([
        { id: 'a', name: 'Pâte', score: 1 },
        { id: 'b', name: 'Paste', score: 0.6 },
      ]),
    ).toBe(false);
    expect(tied([{ id: 'a', name: 'Pâte', score: 1 }])).toBe(false);
  });

  it('links only to http(s) addresses, with the host to show', () => {
    expect(externalLink('https://cdn.example.test/a/b.jpg?x=1')).toEqual({
      href: 'https://cdn.example.test/a/b.jpg?x=1',
      host: 'cdn.example.test',
    });
    expect(externalLink('javascript:alert(1)')).toBeNull();
    expect(externalLink('data:text/html,hi')).toBeNull();
    expect(externalLink('not a url')).toBeNull();
    expect(externalLink(null)).toBeNull();
  });

  it('explains a refused capture with the server’s reason', () => {
    expect(
      captureError({
        status: 422,
        info: {
          detail: [
            {
              loc: ['body', 'url'],
              msg: '10.0.0.1 is not a public address, so it is not fetched',
              type: 'x',
            },
          ],
        },
      }),
    ).toBe('10.0.0.1 is not a public address, so it is not fetched.');
    expect(
      captureError({ status: 429, info: { detail: '4 URL imports are already running' } }),
    ).toBe('4 URL imports are already running.');
    expect(captureError({ status: 413, info: {} })).toMatch(/too large/);
    expect(captureError(new TypeError('Failed to fetch'))).toMatch(/server is running/);
  });
});

describe('markLabel', () => {
  it('names a field, a line’s part, or a whole line by its place', () => {
    const { draft } = reviewFromImport(scones(), NAMES);
    const second = draft.lines[1]!.key;
    expect(markLabel('work_time_s', draft)).toBe('work time');
    expect(markLabel(`lines.${second}.item`, draft)).toBe('the ingredient of line 2');
    expect(markLabel(`lines.${draft.lines[4]!.key}`, draft)).toBe('line 5');
    expect(markLabel(`steps.${draft.steps[1]!.key}.temperature`, draft)).toBe(
      'the temperature of step 2',
    );
  });
});
