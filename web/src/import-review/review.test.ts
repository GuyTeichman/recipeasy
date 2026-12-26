import { describe, expect, it } from 'vitest';
import type { Draft } from '../api/generated/recipeasy.schemas';
import {
  emptyAlias,
  emptyLine,
  type RecipeDraft,
  moveItem,
  removeLine,
  removeStep,
  toRequest,
  validateDraft,
} from '../recipe-form/draft';
import {
  activeMarks,
  confirmedInputs,
  externalLink,
  markLabel,
  NOT_READ_ERROR,
  openSuggestions,
  progressDraft,
  reviewErrors,
  reviewFromImport,
  tied,
  unreadText,
  valueAt,
  writtenName,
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

  it('shows the precise measure as the amount when it is the bracketed one', () => {
    const { draft, review } = reviewFromImport(
      {
        lines: [
          // The parser keeps the bracketed 3 g; read alone, the text is the leading ½.
          {
            text: 'Salt 1/2 tsp (3g)',
            quantity_text: '1/2 tsp (3g)',
            quantity: 3,
            unit: 'g',
            amount_in_brackets: true,
          },
          // The text gives the quantity itself: kept as written.
          {
            text: '6 fl oz milk',
            quantity_text: '6 fl oz',
            quantity: 6,
            unit: 'us_fl_oz',
            amount_in_brackets: false,
          },
          // A bracketed third of a cup: 0.3333… writes neither short nor exactly, so kept as written.
          {
            text: 'Milk 5 tbsp (1/3 cup)',
            quantity_text: '5 tbsp (1/3 cup)',
            quantity: 1 / 3,
            unit: 'us_cup',
            amount_in_brackets: true,
          },
          // No number in the text: kept as written.
          { text: 'a pinch of salt', quantity_text: 'a pinch', unit: null },
          { text: 'Oil 2 to about 3 tbsp', quantity_text: '2 to about 3', unit: 'us_tbsp' },
        ],
      },
      NAMES,
    );
    const [salt, milk, third, pinch, oil] = draft.lines;
    expect(salt).toMatchObject({
      quantityText: '3',
      known: { quantityText: '3', quantity: 3, unit: 'g' },
      unit: 'g',
    });
    expect(review.lines[salt!.key]?.originalAmount).toBe('1/2 tsp (3g)');
    expect(milk).toMatchObject({
      quantityText: '6 fl oz',
      known: { quantityText: '6 fl oz', quantity: 6 },
    });
    expect(review.lines[milk!.key]?.originalAmount).toBeNull();
    expect(third).toMatchObject({ quantityText: '5 tbsp (1/3 cup)' });
    expect(review.lines[third!.key]?.originalAmount).toBeNull();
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
    expect(review.lines[draft.lines[0]!.key]).toMatchObject({ unparsed: false });
  });

  it('keeps each line as written, its candidates named, a deleted one left out', () => {
    const { draft, review } = reviewFromImport(scones(), NAMES);
    const [, , pate, dragonfruit, unparsed] = draft.lines.map((l) => review.lines[l.key]);
    expect(pate).toEqual({
      text: '100 g pate',
      unparsed: false,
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
    expect(review).toMatchObject({ marks: {}, lines: {}, regionClues: [], suggestions: {} });
    expect(review.imported).toBeNull();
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
      extra_yields: [],
      aliases: [],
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
  it('says what was not read', () => {
    expect(unreadText('yield_unit')).toMatch(/^Low confidence: in the original but not read/);
    expect(unreadText('lines.k.item')).toBe(
      'Low confidence: no ingredient matched. Pick one, or create it.',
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
          { lines: [0], mention: 'butter', portion: '½', confidence: 'high', reason: 'named' },
          { lines: [3], mention: 'oats' }, // from a draft stored before a suggestion said why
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
        stepKeys: [],
        mention: 'butter',
        portion: '½',
        confidence: 'high',
        reason: 'named',
      },
      {
        key: expect.any(String),
        lineKeys: [oats],
        stepKeys: [],
        mention: 'oats',
        portion: null,
        confidence: 'high',
        reason: null,
      },
    ]);
    expect(review.suggestions[stir!.key]).toEqual([
      {
        key: expect.any(String),
        lineKeys: [brown, white],
        stepKeys: [],
        mention: 'sugar',
        portion: null,
        confidence: 'low',
        reason: null,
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

/** An invented sponge roll a model read (#230): step 3 uses step 1's egg mixture, step 4 half of step 2. */
function roll(): Draft {
  return {
    lines: [{ text: '200 ml cream', quantity_text: '200 ml', name: 'cream' }],
    steps: [
      { text: 'Whisk the eggs and sugar.' },
      { text: 'Whip the cream.' },
      {
        text: 'Fold the flour into the egg mixture.',
        suggested_inputs: [
          {
            steps: [0],
            mention: 'the egg mixture',
            portion: null,
            confidence: 'medium',
            reason: 'named loosely',
          },
        ],
      },
      {
        text: 'Spread with half the whipped cream.',
        suggested_inputs: [
          { lines: [0], mention: 'cream', portion: '½', confidence: 'medium' },
          {
            steps: [1],
            mention: 'half the whipped cream',
            portion: '½',
            confidence: 'medium',
            reason: "the model's reading",
          },
        ],
      },
    ],
  };
}

/** The draft once the cook confirms the earlier step `stepKey` uses, as the review screen does. */
function confirmStep(
  draft: RecipeDraft,
  stepKey: string,
  usedKey: string,
  portion: string | null,
): RecipeDraft {
  return {
    ...draft,
    steps: draft.steps.map((step) =>
      step.key === stepKey ? { ...step, ...confirmedInputs(step, usedKey, portion, 'step') } : step,
    ),
  };
}

describe('suggested earlier steps (#230)', () => {
  it('names each suggested step by its form key, nothing yet an input', () => {
    const { draft, review } = reviewFromImport(roll(), NAMES);
    const [whisk, whip, fold, spread] = draft.steps.map((s) => s.key);
    const cream = draft.lines[0]!.key;
    expect(draft.steps.map((s) => s.inputStepKeys)).toEqual([[], [], [], []]);
    expect(review.suggestions[fold!]).toEqual([
      {
        key: expect.any(String),
        lineKeys: [],
        stepKeys: [whisk],
        mention: 'the egg mixture',
        portion: null,
        confidence: 'medium',
        reason: 'named loosely',
      },
    ]);
    expect(review.suggestions[spread!]).toEqual([
      expect.objectContaining({ lineKeys: [cream], stepKeys: [] }),
      expect.objectContaining({ lineKeys: [], stepKeys: [whip], portion: '½' }),
    ]);
  });

  it('confirms an earlier step as an input with its portion, which saving sends as the form does', () => {
    const { draft, review } = reviewFromImport(roll(), NAMES);
    const [whisk, whip, fold, spread] = draft.steps.map((s) => s.key);
    let next = confirmStep(draft, fold!, whisk!, null);
    next = confirmStep(next, spread!, whip!, '½');
    expect(next.steps[2]).toMatchObject({ inputStepKeys: [whisk], portions: {} });
    expect(next.steps[3]).toMatchObject({
      inputLineKeys: [],
      inputStepKeys: [whip],
      portions: { [whip!]: '½' },
    });
    expect(toRequest(next).steps.map((s) => [s.input_steps, s.portions])).toEqual([
      [[], []],
      [[], []],
      [[0], []],
      [[1], [{ step: 1, text: '½' }]],
    ]);
    // Confirmed, it is no longer shown; the step's line suggestion still is.
    expect(openSuggestions(review.suggestions, next, fold!)).toEqual([]);
    expect(openSuggestions(review.suggestions, next, spread!).map((s) => s.mention)).toEqual([
      'cream',
    ]);
  });

  it('keeps a portion the cook typed for the step', () => {
    const { draft } = reviewFromImport(roll(), NAMES);
    const [, whip, , spread] = draft.steps.map((s) => s.key);
    const typed = {
      ...draft,
      steps: draft.steps.map((s) =>
        s.key === spread ? { ...s, inputStepKeys: [whip!], portions: { [whip!]: '⅓' } } : s,
      ),
    };
    const next = confirmStep(typed, spread!, whip!, '½');
    expect(next.steps[3]).toMatchObject({ inputStepKeys: [whip], portions: { [whip!]: '⅓' } });
  });

  it('shows a step suggestion only while its step is still an earlier one', () => {
    const { draft, review } = reviewFromImport(roll(), NAMES);
    const fold = draft.steps[2]!.key;
    expect(openSuggestions(review.suggestions, draft, fold)).toHaveLength(1);
    // The egg-mixture step removed, or moved after the fold: the suggestion names nothing it can use.
    expect(
      openSuggestions(review.suggestions, removeStep(draft, draft.steps[0]!.key), fold),
    ).toEqual([]);
    const moved = { ...draft, steps: moveItem(moveItem(draft.steps, 0, 1), 1, 1) };
    expect(moved.steps.map((s) => s.key)).toEqual([1, 2, 0, 3].map((i) => draft.steps[i]!.key));
    expect(openSuggestions(review.suggestions, moved, fold)).toEqual([]);
  });

  it('saves open step suggestions with progress by the steps’ places now', () => {
    const { draft: initial, review } = reviewFromImport(roll(), NAMES);
    // The cook removes the first step: whip is now step 0, the fold 1, the spread 2.
    const current = removeStep(initial, initial.steps[0]!.key);
    const result = progressDraft(review, initial, current, new Set(), review.suggestions);
    if (!('draft' in result)) throw new Error(result.problem);
    expect(result.draft.steps!.map((s) => s.suggested_inputs)).toEqual([
      [],
      [], // its step was removed
      [
        // Kept for later with why each was suggested (#484), or null where the import did not say.
        {
          lines: [0],
          steps: [],
          mention: 'cream',
          portion: '½',
          confidence: 'medium',
          reason: null,
        },
        {
          lines: [],
          steps: [0],
          mention: 'half the whipped cream',
          portion: '½',
          confidence: 'medium',
          reason: "the model's reading",
        },
      ],
    ]);
    const back = reviewFromImport(result.draft, NAMES);
    expect(back.review.suggestions[back.draft.steps[2]!.key]![1]).toMatchObject({
      stepKeys: [back.draft.steps[0]!.key],
      reason: "the model's reading",
    });
  });

  it('leaves out a suggestion naming a step the draft does not have, or no earlier one', () => {
    const imported = roll();
    imported.steps![2]!.suggested_inputs = [
      { steps: [9], mention: 'the batter' },
      { steps: [3], mention: 'the cream' },
    ];
    const { draft, review } = reviewFromImport(imported, NAMES);
    expect(review.suggestions[draft.steps[2]!.key]).toBeUndefined();
  });
});

describe('saving progress (#220)', () => {
  it('stores the edits and the checked marks beside the confidence the import read', () => {
    const { draft: initial, review } = reviewFromImport(scones(), NAMES);
    const [flour, butter, pate, dragonfruit, unparsed] = initial.lines;
    const [rub, bake] = initial.steps;
    // The cook marks the work time checked, changes the flour's unit (medium), picks an ingredient for
    // the pâte, and marks the bake temperature (low) checked; the yield unit (low) is left alone.
    const current: RecipeDraft = {
      ...initial,
      title: 'Test cheese scones, larger',
      lines: [
        { ...flour!, unit: 'g', quantityText: '250' },
        butter!,
        { ...pate!, item: { kind: 'ingredient', id: 'i-pate', name: 'Pâte' } },
        dragonfruit!,
        unparsed!,
      ],
    };
    const checked = new Set(['work_time_s', `steps.${bake!.key}.temperature`]);
    const result = progressDraft(review, initial, current, checked, review.suggestions);
    if (!('draft' in result)) throw new Error(result.problem);
    const saved = result.draft;

    expect(saved.title).toBe('Test cheese scones, larger');
    // The import's confidence, untouched; the cook's confirmations, beside it.
    expect(saved.confidence).toEqual({ work_time_s: 'medium', yield_unit: 'low' });
    expect(saved.checked).toEqual(['title', 'work_time_s']);
    expect(saved.work_time_s).toBe(900);
    expect(saved.lines?.map((line) => line.checked)).toEqual([
      ['quantity', 'unit'],
      [],
      ['name', 'ingredient'],
      [],
      [],
    ]);
    expect(saved.lines?.[0]).toMatchObject({
      text: '2 cups plain flour',
      quantity_text: '250',
      // The text changed, so its number is no longer known: the server reads "250" itself.
      quantity: null,
      unit: 'g',
      ingredient_id: 'i-flour',
      confidence: { unit: 'medium' },
    });
    expect(saved.lines?.[2]).toMatchObject({
      text: '100 g pate',
      ingredient_id: 'i-pate',
      candidates: [
        { ingredient_id: 'i-pate', score: 1 },
        { ingredient_id: 'i-pate2', score: 1 },
      ],
      confidence: { ingredient: 'low' },
    });
    expect(saved.lines?.[4]).toMatchObject({ status: 'unparsed', quantity_text: null });
    expect(saved.steps?.map((step) => step.checked)).toEqual([
      [],
      ['temperature', 'temperature_unit'],
    ]);
    expect(saved.steps?.[1]).toMatchObject({ temperature: 425, temperature_unit: 'F' });
    expect(saved.steps?.[0]?.text).toBe(rub!.text);
    expect(saved.image_url).toBe('https://cdn.example.test/scones.jpg');
    expect(saved.region_clues).toEqual(['cups', '°F']);

    // Coming back: the same values, and only the marks the cook has not answered.
    const back = reviewFromImport(saved, NAMES);
    const [flour2, butter2, pate2, dragonfruit2, unparsed2] = back.draft.lines.map((l) => l.key);
    const [, bake2] = back.draft.steps.map((s) => s.key);
    expect(back.review.marks).toEqual({
      yield_unit: 'low',
      [`lines.${butter2}.item`]: 'medium',
      [`lines.${dragonfruit2}.item`]: 'low',
      [`lines.${unparsed2}.quantity_text`]: 'low',
      [`lines.${unparsed2}.item`]: 'low',
    });
    expect(back.draft.title).toBe('Test cheese scones, larger');
    expect(back.draft.lines[0]).toMatchObject({ quantityText: '250', unit: 'g' });
    expect(back.draft.lines[0]?.known).toBeUndefined();
    expect(back.draft.lines[2]?.item).toEqual({ kind: 'ingredient', id: 'i-pate', name: 'Pâte' });
    // A picked ingredient is the cook's, never "matched by the import".
    expect(back.review.lines[pate2!]?.matchedId).toBeNull();
    expect(back.review.lines[flour2!]?.matchedId).toBe('i-flour');
    expect(bake2).toBeDefined();
  });

  it('reads a draft saved before checked marks as it always did', () => {
    // scones() has no `checked` anywhere: every mark stands (as the marks test above lists).
    const { review } = reviewFromImport(scones(), NAMES);
    expect(Object.keys(review.marks)).toHaveLength(9);
  });

  it('keeps step inputs, their portions and the open suggestions, by the places they have now', () => {
    const imported: Draft = {
      lines: [
        {
          text: '100 g brown sugar',
          quantity_text: '100 g',
          quantity: 100,
          unit: 'g',
          name: 'brown sugar',
        },
        {
          text: '50 g white sugar',
          quantity_text: '50 g',
          quantity: 50,
          unit: 'g',
          name: 'white sugar',
        },
        { text: '2 eggs', quantity_text: '2', quantity: 2, name: 'eggs' },
      ],
      steps: [
        {
          text: 'Beat the eggs with half the sugar.',
          suggested_inputs: [
            { lines: [2], mention: 'eggs' },
            { lines: [0, 1], mention: 'sugar', portion: '½', confidence: 'low' },
          ],
        },
        { text: 'Fold in the rest.' },
      ],
    };
    const { draft: initial, review } = reviewFromImport(imported, NAMES);
    const [brown, white, eggs] = initial.lines;
    const [beat, fold] = initial.steps;
    // The cook confirms the eggs, removes the white sugar, and makes the second step use the first.
    let current = removeLine(initial, white!.key);
    current = {
      ...current,
      steps: [
        { ...beat!, ...confirmedInputs(beat!, eggs!.key, null) },
        { ...fold!, inputStepKeys: [beat!.key], portions: { [beat!.key]: '½' } },
      ],
    };
    const suggestions = { [beat!.key]: review.suggestions[beat!.key]!.slice(1) };
    const result = progressDraft(review, initial, current, new Set(), suggestions);
    if (!('draft' in result)) throw new Error(result.problem);
    const steps = result.draft.steps!;
    // Lines now: brown sugar (0), eggs (1). The sugar choice keeps only the brown sugar, at 0.
    expect(steps[0]).toMatchObject({
      input_lines: [1],
      input_steps: [],
      portions: [],
      suggested_inputs: [{ lines: [0], mention: 'sugar', portion: '½', confidence: 'low' }],
    });
    expect(steps[1]).toMatchObject({
      input_lines: [],
      input_steps: [0],
      portions: [{ line: null, step: 0, text: '½' }],
      suggested_inputs: [],
    });

    const back = reviewFromImport(result.draft, NAMES).draft;
    const [brown2, eggs2] = back.lines.map((l) => l.key);
    const [beat2, fold2] = back.steps;
    expect(back.lines.map((l) => l.quantityText)).toEqual(['100 g', '2']);
    expect(beat2?.inputLineKeys).toEqual([eggs2]);
    expect(fold2).toMatchObject({ inputStepKeys: [beat2!.key], portions: { [beat2!.key]: '½' } });
    expect(brown2).toBeDefined();
    expect(brown).toBeDefined();
  });

  it('marks every part of a line or step the cook added as theirs', () => {
    const { draft: initial, review } = reviewFromImport(scones(), NAMES);
    const added = {
      key: 'added-line',
      groupLabel: '',
      quantityText: '1 tsp',
      unit: 'tsp',
      itemSize: null,
      item: { kind: 'ingredient' as const, id: 'i-sugar', name: 'Caster sugar' },
      optional: false,
      prepNote: '',
    };
    const current = { ...initial, lines: [...initial.lines, added] };
    const result = progressDraft(review, initial, current, new Set(), {});
    if (!('draft' in result)) throw new Error(result.problem);
    const line = result.draft.lines!.at(-1)!;
    expect(line).toMatchObject({ text: '', name: 'Caster sugar', ingredient_id: 'i-sugar' });
    expect(line.checked).toEqual([
      'quantity',
      'unit',
      'item_size',
      'name',
      'ingredient',
      'prep_note',
      'optional',
    ]);
    const back = reviewFromImport(result.draft, NAMES);
    const key = back.draft.lines.at(-1)!.key;
    // Nothing as written beside it, and no mark on it.
    expect(back.review.lines[key]).toBeUndefined();
    expect(Object.keys(back.review.marks).filter((path) => path.includes(key))).toEqual([]);
  });

  it('keeps the amount as the original gives it beside a precise measure, through saved progress', () => {
    const imported: Draft = {
      lines: [
        {
          text: 'Salt 1/2 tsp (3g)',
          quantity_text: '1/2 tsp (3g)',
          quantity: 3,
          unit: 'g',
          amount_in_brackets: true,
        },
      ],
    };
    const { draft: initial, review } = reviewFromImport(imported, NAMES);
    const saved = progressDraft(review, initial, initial, new Set(), {});
    if (!('draft' in saved)) throw new Error(saved.problem);
    expect(saved.draft.lines?.[0]).toMatchObject({
      quantity_text: '1/2 tsp (3g)',
      quantity: 3,
      unit: 'g',
    });

    // An amount the cook typed is theirs: the original's is gone.
    const line = initial.lines[0]!;
    const edited = { ...initial, lines: [{ ...line, quantityText: '4' }] };
    const changed = progressDraft(review, initial, edited, new Set(), {});
    if (!('draft' in changed)) throw new Error(changed.problem);
    expect(changed.draft.lines?.[0]?.quantity_text).toBe('4');
  });

  it('says nothing of an original amount that only repeats the number shown', () => {
    // Progress saved before the text was kept: the number alone, once "1/2 tsp (3g)".
    const { review, draft } = reviewFromImport(
      {
        lines: [
          { text: 'x', quantity_text: '3', quantity: 3, unit: 'g', amount_in_brackets: true },
        ],
      },
      NAMES,
    );
    expect(review.lines[draft.lines[0]!.key]?.originalAmount).toBeNull();
  });

  it('names a number the draft cannot keep instead of saving it', () => {
    const { draft: initial, review } = reviewFromImport(scones(), NAMES);
    const current = { ...initial, servingsLow: '2.5', yieldQuantity: 'lots' };
    expect(progressDraft(review, initial, current, new Set(), {})).toEqual({
      problem:
        'To save progress, fix or clear the yield, the servings: they are not numbers the draft can keep (never below zero, and whole for times, servings and complexity).',
    });
  });

  it('marks a line low again when what the cook checked has since been deleted', () => {
    // Saved with the ingredient checked; the server reads a deleted ingredient back as none.
    const imported: Draft = {
      lines: [
        { text: '2 eggs', quantity_text: '2', quantity: 2, name: 'eggs', checked: ['ingredient'] },
        { text: 'a pinch of mystery', status: 'unparsed', checked: ['quantity', 'ingredient'] },
      ],
    };
    const { draft, review } = reviewFromImport(imported, NAMES);
    const [eggs, mystery] = draft.lines.map((l) => l.key);
    expect(review.marks).toEqual({
      [`lines.${eggs}.item`]: 'low',
      [`lines.${mystery}.item`]: 'low',
    });
  });

  it('keeps the recipe variant a line links to', () => {
    const imported: Draft = {
      lines: [
        {
          text: '1 lime curd',
          name: 'lime curd',
          sub_recipe_id: 'r-curd',
          sub_recipe_variant_id: 'v-lime',
          checked: ['name', 'ingredient'],
        },
      ],
    };
    const titles = new Map([['r-curd', 'Test lemon curd']]);
    const { draft: initial, review } = reviewFromImport(imported, NAMES, [], titles);
    expect(initial.lines[0]?.item).toEqual({
      kind: 'recipe',
      id: 'r-curd',
      name: 'Test lemon curd',
      variantId: 'v-lime',
    });
    expect(review.marks).toEqual({});
    const result = progressDraft(review, initial, initial, new Set(), review.suggestions);
    if (!('draft' in result)) throw new Error(result.problem);
    expect(result.draft.lines?.[0]).toMatchObject({
      sub_recipe_id: 'r-curd',
      sub_recipe_variant_id: 'v-lime',
    });
  });
});

describe('extra yields in the review (#259)', () => {
  // An invented buttercream: "Yield 6 cups, or enough to frost 30 cupcakes, or 18 to 24 cupcakes".
  function buttercream(): Draft {
    return {
      ...scones(),
      yield_quantity: 6,
      yield_unit: 'cups',
      yield_label: null,
      confidence: {},
      extra_yields: [
        {
          quantity: 30,
          unit: 'cupcakes',
          note: 'enough to frost',
          tin: null,
          confidence: { quantity: 'medium', unit: 'medium', note: 'medium' },
          checked: [],
        },
        {
          quantity: null,
          unit: null,
          note: '18 to 24 cupcakes',
          tin: null,
          confidence: { quantity: 'low', unit: 'low' },
          checked: [],
        },
      ],
    };
  }

  it('reads the value of a real part only, never an inherited property', () => {
    const { draft } = reviewFromImport(buttercream(), NAMES);
    const frost = draft.extraYields![0]!.key;
    expect(valueAt(draft, `extra_yields.${frost}.unit`)).toBe('"cupcakes"');
    expect(valueAt(draft, `extra_yields.${frost}.__proto__`)).toBeUndefined();
  });

  it('fills a row for each, a range left for the cook to set, each part marked', () => {
    const { draft, review } = reviewFromImport(buttercream(), NAMES);
    const [frost, range] = draft.extraYields!;
    expect([frost!.quantity, frost!.unit, frost!.note, frost!.tin]).toEqual([
      '30',
      'cupcakes',
      'enough to frost',
      '',
    ]);
    expect([range!.quantity, range!.unit, range!.note]).toEqual(['', '', '18 to 24 cupcakes']);
    expect(review.marks[`extra_yields.${frost!.key}.quantity`]).toBe('medium');
    expect(review.marks[`extra_yields.${range!.key}.quantity`]).toBe('low');
    expect(markLabel(`extra_yields.${range!.key}.quantity`, draft)).toBe(
      'the amount of other yield 2',
    );
  });

  it('refuses to save the range until its amount is set, then sends both', () => {
    const { draft: initial, review } = reviewFromImport(buttercream(), NAMES);
    const [frost, range] = initial.extraYields!;
    const unset = reviewErrors(activeMarks(review.marks, initial, initial, new Set()));
    expect(unset[`extra_yields.${range!.key}.quantity`]).toBe(NOT_READ_ERROR);
    expect(validateDraft(initial)[`extra_yields.${range!.key}.quantity`]).toBe(
      'Enter a number above zero.',
    );

    const current: RecipeDraft = {
      ...initial,
      extraYields: [frost!, { ...range!, quantity: '24', unit: 'cupcakes', note: '' }],
    };
    const marks = activeMarks(review.marks, initial, current, new Set());
    expect(marks[`extra_yields.${range!.key}.quantity`]).toBeUndefined();
    expect(toRequest(current).extra_yields).toEqual([
      { quantity: 30, unit: 'cupcakes', note: 'enough to frost', tin: null },
      { quantity: 24, unit: 'cupcakes', note: null, tin: null },
    ]);
  });

  it('saves progress with the range still unset, and what the cook set as checked', () => {
    const { draft: initial, review } = reviewFromImport(buttercream(), NAMES);
    const [frost, range] = initial.extraYields!;
    const current: RecipeDraft = {
      ...initial,
      extraYields: [frost!, { ...range!, unit: 'cupcakes' }],
    };
    const result = progressDraft(review, initial, current, new Set(), review.suggestions);
    if (!('draft' in result)) throw new Error(result.problem);
    expect(result.draft.extra_yields).toEqual([
      { ...buttercream().extra_yields![0], checked: [] },
      {
        quantity: null,
        unit: 'cupcakes',
        note: '18 to 24 cupcakes',
        tin: null,
        confidence: { quantity: 'low', unit: 'low' },
        checked: ['unit'],
      },
    ]);
  });

  it('reads a draft stored before extra yields as having none', () => {
    const { extra_yields: _, ...old } = buttercream();
    expect(reviewFromImport(old as Draft, NAMES).draft.extraYields).toEqual([]);
  });
});

describe('other names in the review (#268)', () => {
  it('saves progress with the names the cook added, and reads them back', () => {
    const { draft: initial, review } = reviewFromImport(scones(), NAMES);
    expect(initial.aliases).toEqual([]);
    const current: RecipeDraft = {
      ...initial,
      aliases: [emptyAlias('  Fruit scones '), emptyAlias('Tea scones')],
    };
    const result = progressDraft(review, initial, current, new Set(), review.suggestions);
    if (!('draft' in result)) throw new Error(result.problem);
    expect(result.draft.aliases).toEqual(['Fruit scones', 'Tea scones']);

    const back = reviewFromImport(result.draft, NAMES).draft;
    expect(back.aliases!.map((alias) => alias.name)).toEqual(['Fruit scones', 'Tea scones']);
  });

  it('reads a draft stored before other names as having none', () => {
    const { aliases: _, ...old } = scones();
    expect(reviewFromImport(old as Draft, NAMES).draft.aliases).toEqual([]);
  });
});

describe('other names the import suggests (#270)', () => {
  it('keeps the suggestions with saved progress, as the import read them', () => {
    const imported: Draft = {
      ...scones(),
      alias_suggestions: ['Cheese biscuits', 'Savoury scones'],
    };
    const { draft: initial, review } = reviewFromImport(imported, NAMES);
    // None is added on its own.
    expect(initial.aliases).toEqual([]);
    const result = progressDraft(review, initial, initial, new Set(), review.suggestions);
    if (!('draft' in result)) throw new Error(result.problem);
    expect(result.draft.alias_suggestions).toEqual(['Cheese biscuits', 'Savoury scones']);
  });
});

describe('a translated draft (#294)', () => {
  it('keeps the language it was translated from with saved progress, and never in the recipe', () => {
    const imported: Draft = { ...scones(), source_language: 'Hebrew' };
    const { draft: initial, review } = reviewFromImport(imported, NAMES);
    const result = progressDraft(review, initial, initial, new Set(), review.suggestions);
    if (!('draft' in result)) throw new Error(result.problem);
    expect(result.draft.source_language).toBe('Hebrew');
    // The recipe the form saves holds no trace of it.
    expect(JSON.stringify(toRequest(initial))).not.toContain('Hebrew');
    expect(initial.notes ?? '').toBe(imported.notes ?? '');
  });

  it('saves a draft that was not translated, or stored before translation, with no language', () => {
    const { source_language: _, ...old } = scones();
    const { draft: initial, review } = reviewFromImport(old as Draft, NAMES);
    const result = progressDraft(review, initial, initial, new Set(), review.suggestions);
    if (!('draft' in result)) throw new Error(result.problem);
    expect(result.draft.source_language).toBeNull();
  });
});

describe('a variant written out in full (#320)', () => {
  it('stays complete with saved progress; a draft stored before it holds only its changes', () => {
    const saved = (imported: Draft) => {
      const { draft: initial, review } = reviewFromImport(imported, NAMES);
      const result = progressDraft(review, initial, initial, new Set(), review.suggestions);
      if (!('draft' in result)) throw new Error(result.problem);
      return [result.draft.variant_complete, result.draft.variant_cut_off];
    };
    expect(saved({ ...scones(), variant_complete: true, variant_cut_off: true })).toEqual([
      true,
      true,
    ]);
    const { variant_complete: _, variant_cut_off: __, ...old } = scones();
    expect(saved(old as Draft)).toEqual([false, false]);
  });
});

describe('writtenName (#484)', () => {
  const imported = (text: string, name: string | null) =>
    ({ text, name, unparsed: true }) as Parameters<typeof writtenName>[0];
  const blank = { ...emptyLine(), key: 'l1' };

  it("names a line with no amount or ingredient by the import's words", () => {
    expect(writtenName(imported('zest of 2 lemons', null), blank)).toBe('zest of 2 lemons');
    expect(writtenName(imported('2 cups flour, sifted', 'flour'), blank)).toBe('flour');
  });

  it('never repeats an amount the cook typed', () => {
    const typed = { ...blank, quantityText: '2 cups' };
    expect(writtenName(imported('2 cups flour, sifted', null), typed)).toBeNull();
    expect(writtenName(imported('2 cups flour, sifted', 'flour'), typed)).toBe('flour');
    expect(writtenName(undefined, blank)).toBeNull();
  });
});
