import { describe, expect, it } from 'vitest';
import type { Draft } from '../api/generated/recipeasy.schemas';
import { type RecipeDraft, removeLine, toRequest, validateDraft } from '../recipe-form/draft';
import {
  activeMarks,
  confirmedInputs,
  externalLink,
  markLabel,
  markText,
  NOT_READ_ERROR,
  openSuggestions,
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

  it('shows the precise measure as the amount when the text alone reads another number', () => {
    const { draft, review } = reviewFromImport(
      {
        lines: [
          // The parser keeps the bracketed 3 g; read alone, the text is the leading ½.
          {
            text: 'Salt 1/2 tsp (3g)',
            quantity_text: '1/2 tsp (3g)',
            quantity: 3,
            unit: 'g',
            quantity_text_reads: 0.5,
          },
          // The text gives the quantity itself: kept as written.
          {
            text: '6 fl oz milk',
            quantity_text: '6 fl oz',
            quantity: 6,
            unit: 'us_fl_oz',
            quantity_text_reads: 6,
          },
          // No number in the text: kept as written.
          { text: 'a pinch of salt', quantity_text: 'a pinch', unit: null },
          { text: 'Oil 2 to about 3 tbsp', quantity_text: '2 to about 3', unit: 'us_tbsp' },
        ],
      },
      NAMES,
    );
    const [salt, milk, pinch, oil] = draft.lines;
    expect(salt).toMatchObject({
      quantityText: '3',
      known: { quantityText: '3', quantity: 3 },
      unit: 'g',
    });
    expect(review.lines[salt!.key]?.originalAmount).toBe('1/2 tsp (3g)');
    expect(milk).toMatchObject({
      quantityText: '6 fl oz',
      known: { quantityText: '6 fl oz', quantity: 6 },
    });
    expect(review.lines[milk!.key]?.originalAmount).toBeNull();
    expect(pinch).toMatchObject({ quantityText: 'a pinch' });
    expect(pinch?.known).toBeUndefined();
    expect(oil).toMatchObject({ quantityText: '2 to about 3' });
    expect(review.lines[oil!.key]?.originalAmount).toBeNull();
    // Saved unchanged, the line sends the stored 3 with the text that says so.
    const body = toRequest(draft);
    expect(body.lines[0]).toMatchObject({ quantity_text: '3', quantity: 3, unit: 'g' });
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
      originalAmount: null,
      recipeOffers: [],
    });
    expect(dragonfruit?.candidates).toEqual([{ id: 'i-sugar', name: 'Caster sugar', score: 0.41 }]);
    expect(dragonfruit?.newIngredientName).toBe('Dragonfruit');
    expect(unparsed).toMatchObject({
      text: 'flour and water, plus 2 more of the same',
      unparsed: true,
    });
    expect(review.regionClues).toEqual(['cups', '°F']);
  });

  it('keeps the recipes a line is offered, by title, saved ones and drafts apart', () => {
    const { draft, review } = reviewFromImport(
      {
        lines: [
          {
            text: '1 Recipe Chocolate Cake',
            unit: 'Recipe',
            name: 'Chocolate Cake',
            recipe_offers: [
              { recipe_id: 'r-cake', import_id: null },
              { recipe_id: null, import_id: 'j-cake' },
              // Titled by nothing the server sent (gone since): left out.
              { recipe_id: 'r-gone', import_id: null },
            ],
          },
        ],
      },
      NAMES,
      [
        { recipe_id: 'r-cake', import_id: null, title: 'Chocolate cake' },
        { recipe_id: null, import_id: 'j-cake', title: 'Chocolate Cake (draft)' },
      ],
    );
    const [line] = draft.lines;
    expect(line?.item).toBeNull(); // offered, never picked for the cook
    expect(review.lines[line?.key ?? '']?.recipeOffers).toEqual([
      { kind: 'recipe', id: 'r-cake', title: 'Chocolate cake' },
      { kind: 'import', id: 'j-cake', title: 'Chocolate Cake (draft)' },
    ]);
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
    expect(review).toEqual({ marks: {}, lines: {}, regionClues: [], suggestions: {} });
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
    expect(captureError({ status: 413, info: {} })).toBe(
      'The file is too large: a PDF may be up to 64 MiB, a photo 10 MiB.',
    );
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

/** An invented crumble's draft whose steps carry suggested inputs (#46), by line index. */
function crumble(): Draft {
  const line = (name: string) => ({ text: `100 g ${name}`, quantity_text: '100 g', name });
  return {
    lines: [line('butter'), line('brown sugar'), line('white sugar'), line('oats')],
    steps: [
      {
        text: 'Rub half the butter into the oats.',
        suggested_inputs: [
          { lines: [0], mention: 'butter', portion: '½', confidence: 'high' },
          { lines: [3], mention: 'oats' },
        ],
      },
      {
        text: 'Stir in the sugar.',
        suggested_inputs: [{ lines: [1, 2], mention: 'sugar', portion: null, confidence: 'low' }],
      },
      { text: 'Bake for 30 minutes.' },
    ],
  };
}

/** The draft once the cook confirms `lineKey` for the step, as the review screen does. */
function confirmSuggestion(
  draft: RecipeDraft,
  stepKey: string,
  lineKey: string,
  portion: string | null,
): RecipeDraft {
  return {
    ...draft,
    steps: draft.steps.map((step) =>
      step.key === stepKey ? { ...step, ...confirmedInputs(step, lineKey, portion) } : step,
    ),
  };
}

describe('suggested step inputs', () => {
  it('names each suggestion’s lines by their form keys, nothing yet an input', () => {
    const { draft, review } = reviewFromImport(crumble(), NAMES);
    const [butter, brown, white, oats] = draft.lines.map((l) => l.key);
    const [rub, stir, bake] = draft.steps;
    expect(draft.steps.map((s) => s.inputLineKeys)).toEqual([[], [], []]);
    expect(review.suggestions[rub!.key]).toEqual([
      {
        key: expect.any(String),
        lineKeys: [butter],
        mention: 'butter',
        portion: '½',
        confidence: 'high',
      },
      {
        key: expect.any(String),
        lineKeys: [oats],
        mention: 'oats',
        portion: null,
        confidence: 'high',
      },
    ]);
    expect(review.suggestions[stir!.key]).toEqual([
      {
        key: expect.any(String),
        lineKeys: [brown, white],
        mention: 'sugar',
        portion: null,
        confidence: 'low',
      },
    ]);
    expect(review.suggestions[bake!.key]).toBeUndefined();
  });

  it('confirms a line as an input with its portion, which saving sends as the form does', () => {
    const { draft, review } = reviewFromImport(crumble(), NAMES);
    const rub = draft.steps[0]!;
    const [butter, oats] = review.suggestions[rub.key]!;
    let next = confirmSuggestion(draft, rub.key, butter!.lineKeys[0]!, butter!.portion);
    next = confirmSuggestion(next, rub.key, oats!.lineKeys[0]!, oats!.portion);
    expect(next.steps[0]).toMatchObject({
      inputLineKeys: [butter!.lineKeys[0], oats!.lineKeys[0]],
      portions: { [butter!.lineKeys[0]!]: '½' },
    });
    expect(toRequest(next).steps[0]).toMatchObject({
      input_lines: [0, 3],
      portions: [{ line: 0, text: '½' }],
    });
  });

  it('keeps a portion the cook typed, and never adds a line twice', () => {
    const { draft, review } = reviewFromImport(crumble(), NAMES);
    const rub = draft.steps[0]!;
    const butter = review.suggestions[rub.key]![0]!.lineKeys[0]!;
    const typed = {
      ...draft,
      steps: draft.steps.map((s) =>
        s.key === rub.key ? { ...s, inputLineKeys: [butter], portions: { [butter]: '¼' } } : s,
      ),
    };
    const next = confirmSuggestion(typed, rub.key, butter, '½');
    expect(next.steps[0]).toMatchObject({ inputLineKeys: [butter], portions: { [butter]: '¼' } });
  });

  it('shows only suggestions still open: not confirmed, not for lines removed since', () => {
    const { draft, review } = reviewFromImport(crumble(), NAMES);
    const [rub, stir] = draft.steps;
    const [butter, brown] = [draft.lines[0]!.key, draft.lines[1]!.key];
    const confirmed = confirmSuggestion(draft, rub!.key, butter, '½');
    expect(openSuggestions(review.suggestions, confirmed, rub!.key).map((s) => s.mention)).toEqual([
      'oats',
    ]);
    // A choice loses a removed line, and a line already an input (the other may still be meant).
    const white = draft.lines[2]!.key;
    const removed = removeLine(draft, brown);
    expect(openSuggestions(review.suggestions, removed, stir!.key)).toEqual([
      expect.objectContaining({ lineKeys: [white] }),
    ]);
    const ticked = confirmSuggestion(draft, stir!.key, brown, null);
    expect(openSuggestions(review.suggestions, ticked, stir!.key)).toEqual([
      expect.objectContaining({ lineKeys: [white] }),
    ]);
    const both = confirmSuggestion(ticked, stir!.key, white, null);
    expect(openSuggestions(review.suggestions, both, stir!.key)).toEqual([]);
  });

  it('leaves out a suggestion naming a line the draft does not have', () => {
    const imported = crumble();
    imported.steps![2]!.suggested_inputs = [{ lines: [9], mention: 'salt' }];
    const { draft, review } = reviewFromImport(imported, NAMES);
    expect(review.suggestions[draft.steps[2]!.key]).toBeUndefined();
  });
});
