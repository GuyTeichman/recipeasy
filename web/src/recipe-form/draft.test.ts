import { describe, expect, it } from 'vitest';
import type { LineOut, RecipeOut, StepOut } from '../api/generated/recipeasy.schemas';
import {
  chooseRegion,
  draftFromRecipe,
  emptyDraft,
  emptyLine,
  emptyStep,
  FORM_ERROR,
  insertLine,
  insertStep,
  maybeTwoAmounts,
  mapServerErrors,
  minutes,
  moveItem,
  pickedItem,
  regionChoice,
  removeLine,
  removeStep,
  reserveKeys,
  textLengthProblems,
  titleProblem,
  typedAmount,
  toRequest,
  validateDraft,
  wantsMeasuredWeight,
  type RecipeDraft,
} from './draft';
import { UNITS } from '../test/units';
import { takenNames } from './names';
import { lineOut, recipeOut, stepOut, tagOut } from '../test/builders';

function line(id: string, name: string, overrides: Partial<LineOut> = {}): LineOut {
  return lineOut({
    id,
    quantity_text: '100',
    quantity: 100,
    unit: 'g',
    ingredient_id: `ing-${id}`,
    ingredient_name: name,
    normalised_quantity: 100,
    normalised_unit: 'g',
    ...overrides,
  });
}

function step(id: string, text: string, overrides: Partial<StepOut> = {}): StepOut {
  return stepOut({
    id,
    text,
    ...overrides,
  });
}

/** An invented shortbread: three lines, two steps, the second using the first. */
function shortbread(): RecipeOut {
  return recipeOut({
    id: 'r1',
    title: 'Test shortbread',
    description: 'Crumbly.',
    yield_quantity: 12,
    yield_unit: 'fingers',
    work_time_s: 900,
    total_time_s: 3600,
    complexity: 2,
    tin_size: '20 cm square',
    servings_low: 12,
    servings_high: 16,
    measured_weight_g: 480,
    region: 'eu',
    region_inferred: true,
    tags: [tagOut({ id: 't1', name: 'Biscuit', kind: 'type' })],
    revision: 1,
    lines: [
      line('l-flour', 'flour', { quantity_text: '1 1/2 cups', quantity: 1.5, unit: 'cup' }),
      line('l-butter', 'butter'),
      line('l-sugar', 'sugar', { quantity_text: null, quantity: 50 }),
    ],
    steps: [
      step('s-cream', 'Cream the butter and sugar.', { input_line_ids: ['l-butter', 'l-sugar'] }),
      step('s-bake', 'Add the flour and bake.', {
        duration_s: 1500,
        temperature: 160,
        temperature_unit: 'C',
        input_line_ids: ['l-flour'],
        input_step_ids: ['s-cream'],
      }),
    ],
  });
}

describe('draftFromRecipe', () => {
  it.each([
    [100, '1.67'],
    [90, '1.5'],
    [1, '0.02'],
    [20, '0.33'],
    [5400, '90'],
  ])('shows %i seconds as %s minutes, and saves it back unchanged', (seconds, shown) => {
    expect(minutes(seconds)).toBe(shown);
    const draft = { ...emptyDraft(), title: 'Toast', workTime: shown };
    expect(toRequest(draft).work_time_s).toBe(seconds);
  });

  it('keeps every stored field, with times in minutes', () => {
    const draft = draftFromRecipe(shortbread());

    expect(draft.workTime).toBe('15');
    expect(draft.totalTime).toBe('60');
    expect(draft.yieldQuantity).toBe('12');
    expect([draft.servingsLow, draft.servingsHigh, draft.measuredWeight]).toEqual([
      '12',
      '16',
      '480',
    ]);
    expect(draft.lines.map((l) => [l.key, l.id, l.quantityText, l.known?.quantity])).toEqual([
      ['l-flour', 'l-flour', '1 1/2 cups', 1.5],
      ['l-butter', 'l-butter', '100', 100],
      // Saved without typed text: an empty amount, never text the user didn't type.
      ['l-sugar', 'l-sugar', '', 50],
    ]);
    expect(draft.steps[1]).toMatchObject({
      duration: '25',
      temperature: '160',
      inputLineKeys: ['l-flour'],
      inputStepKeys: ['s-cream'],
    });
  });

  it('gives a sub-recipe line its recipe title', () => {
    const recipe = shortbread();
    recipe.lines = [
      line('l-curd', '', {
        ingredient_id: null,
        ingredient_name: null,
        sub_recipe_id: 'r-curd',
        unit: 'x',
      }),
    ];
    const draft = draftFromRecipe(recipe, new Map([['r-curd', 'Lemon curd']]));
    expect(draft.lines[0]?.item).toEqual({ kind: 'recipe', id: 'r-curd', name: 'Lemon curd' });
  });
});

describe('reordering', () => {
  it('moves an item and keeps every stored id with its own line', () => {
    const draft = draftFromRecipe(shortbread());
    const moved = moveItem(draft.lines, 2, -2);

    expect(moved.map((l) => [l.id, l.item?.name])).toEqual([
      ['l-sugar', 'sugar'],
      ['l-flour', 'flour'],
      ['l-butter', 'butter'],
    ]);
    const body = toRequest({ ...draft, lines: moved });
    expect(body.lines.map((l) => [l.id, l.ingredient_id])).toEqual([
      ['l-sugar', 'ing-l-sugar'],
      ['l-flour', 'ing-l-flour'],
      ['l-butter', 'ing-l-butter'],
    ]);
  });

  it('leaves the list alone for a move past either end', () => {
    const items = ['a', 'b', 'c'];
    expect(moveItem(items, 0, -1)).toEqual(['a', 'b', 'c']);
    expect(moveItem(items, 2, 1)).toEqual(['a', 'b', 'c']);
    expect(moveItem(items, 1, 1)).toEqual(['a', 'c', 'b']);
  });

  it('sends a new item without an id, in its place among the stored ones', () => {
    const draft = draftFromRecipe(shortbread());
    const added = {
      ...emptyLine(),
      item: { kind: 'ingredient' as const, id: 'ing-salt', name: 'salt' },
    };
    const lines = moveItem([...draft.lines, added], 3, -1);

    const body = toRequest({ ...draft, lines });

    expect(body.lines.map((l) => l.id ?? null)).toEqual(['l-flour', 'l-butter', null, 'l-sugar']);
    expect(Object.keys(body.lines[2] ?? {})).not.toContain('id');
  });
});

describe('step inputs as request indexes', () => {
  it('turns input keys into the indexes of this body, after any reordering', () => {
    const draft = draftFromRecipe(shortbread());
    // Move flour to the end: lines are now butter(0), sugar(1), flour(2).
    const reordered: RecipeDraft = { ...draft, lines: moveItem(draft.lines, 0, 2) };

    const body = toRequest(reordered);

    expect(body.steps.map((s) => [s.id, s.input_lines, s.input_steps])).toEqual([
      ['s-cream', [0, 1], []],
      ['s-bake', [2], [0]],
    ]);
  });

  it('points a new step at a new line before either has an id', () => {
    const start = emptyDraft();
    const flour = {
      ...emptyLine(),
      item: { kind: 'ingredient' as const, id: 'ing-f', name: 'flour' },
    };
    const sift = { ...emptyStep(), text: 'Sift.', inputLineKeys: [flour.key] };
    const bake = { ...emptyStep(), text: 'Bake.', inputStepKeys: [sift.key] };

    const body = toRequest({ ...start, title: 'X', lines: [flour], steps: [sift, bake] });

    expect(body.steps.map((s) => [s.input_lines, s.input_steps])).toEqual([
      [[0], []],
      [[], [0]],
    ]);
  });

  it("inserts an empty step at a place, keeping every step's inputs on the same steps", () => {
    const draft = draftFromRecipe(shortbread());

    const first = insertStep(draft, 0);
    const between = insertStep(draft, 1);
    const last = insertStep(draft, 2);

    expect(first.steps.map((s) => s.key).slice(1)).toEqual(['s-cream', 's-bake']);
    expect(between.steps.map((s) => s.key)).toEqual(['s-cream', between.steps[1]!.key, 's-bake']);
    expect(last.steps.map((s) => s.key).slice(0, 2)).toEqual(['s-cream', 's-bake']);
    for (const [after, at] of [
      [first, 0],
      [between, 1],
      [last, 2],
    ] as const) {
      expect(after.steps).toHaveLength(3);
      expect(after.steps[at]).toMatchObject({ text: '', inputLineKeys: [], inputStepKeys: [] });
      expect(after.steps[at]!.id).toBeUndefined();
    }
    // Baking uses the flour (line 0) and creaming: step 0, then step 1 once a step goes before it.
    expect(toRequest(between).steps[2]).toMatchObject({ input_lines: [0], input_steps: [0] });
    expect(toRequest(first).steps[2]).toMatchObject({ input_lines: [0], input_steps: [1] });
  });

  it('inserts an empty line above or below another, in its group, every step keeping its inputs', () => {
    const recipe = shortbread();
    const draft = draftFromRecipe({
      ...recipe,
      lines: recipe.lines.map((l, i) => ({ ...l, group_label: i === 0 ? null : 'Topping' })),
    });

    const below = insertLine(draft, 'l-flour', 'below');
    const above = insertLine(draft, 'l-butter', 'above');
    const last = insertLine(draft, 'l-sugar', 'below');

    expect(below.draft.lines.map((l) => l.key)).toEqual([
      'l-flour',
      below.key,
      'l-butter',
      'l-sugar',
    ]);
    expect(above.draft.lines.map((l) => l.key)).toEqual([
      'l-flour',
      above.key,
      'l-butter',
      'l-sugar',
    ]);
    expect(last.draft.lines.map((l) => l.key)).toEqual([
      'l-flour',
      'l-butter',
      'l-sugar',
      last.key,
    ]);
    // Below the flour it is in no group, as the flour; above the butter, in the butter's group.
    expect(below.draft.lines[1]).toMatchObject({ groupLabel: '', quantityText: '', item: null });
    expect(above.draft.lines[1]).toMatchObject({
      groupLabel: 'Topping',
      quantityText: '',
      item: null,
    });
    expect(last.draft.lines[3]).toMatchObject({ groupLabel: 'Topping' });
    expect(above.draft.lines[1]!.id).toBeUndefined();
    // Nothing else changes: the steps are the same objects, naming the same lines by key.
    expect(above.draft.steps).toBe(draft.steps);
    // Baking uses the flour, line 0 still; creaming the butter and sugar, now lines 2 and 3.
    expect(toRequest(above.draft).steps.map((s) => s.input_lines)).toEqual([[2, 3], [0]]);
    // An unknown key leaves the draft as it was.
    expect(insertLine(draft, 'nope', 'above').draft).toBe(draft);
  });

  it('drops a removed line and a removed step from every step that used them', () => {
    const draft = draftFromRecipe(shortbread());
    const after = removeStep(removeLine(draft, 'l-butter'), 's-cream');

    expect(after.steps.map((s) => [s.key, s.inputLineKeys, s.inputStepKeys])).toEqual([
      ['s-bake', ['l-flour'], []],
    ]);
    // Lines left: flour (0), sugar (1).
    expect(toRequest(after).steps[0]).toMatchObject({ input_lines: [0], input_steps: [] });
  });

  it('refuses a step that uses a step moved after it', () => {
    const draft = draftFromRecipe(shortbread());
    const swapped = { ...draft, steps: moveItem(draft.steps, 1, -1) };

    expect(validateDraft(swapped)).toEqual({
      'steps.s-bake.input_steps': 'Step 1 can only use earlier steps; untick step 2 or move it up.',
    });
  });
});

describe('region choice', () => {
  const stored = (region: RecipeOut['region'], inferred: boolean) =>
    draftFromRecipe({ ...shortbread(), region, region_inferred: inferred });

  it('shows the stored region, inferred or set by hand, and unknown without one', () => {
    expect(regionChoice(stored('us', false))).toBe('us');
    expect(regionChoice(stored('eu', true))).toBe('eu');
    expect(regionChoice(stored(null, true))).toBe('unknown');
    expect(regionChoice(stored(null, false))).toBe('unknown');
  });

  it('marks a picked region as the cook’s', () => {
    const initial = stored('eu', true);
    const picked = chooseRegion(initial, initial, 'us');
    expect([picked.region, picked.regionInferred]).toEqual(['us', false]);
    expect(regionChoice(picked)).toBe('us');
  });

  it('goes back to the stored inferred region when it is picked again', () => {
    const initial = stored('eu', true);
    const back = chooseRegion(chooseRegion(initial, initial, 'us'), initial, 'eu');
    expect(back).toEqual(initial);
  });

  it('leaves the region to the app when unknown is chosen', () => {
    for (const initial of [stored('us', false), stored('eu', true)]) {
      const cleared = chooseRegion(initial, initial, 'unknown');
      expect([cleared.region, cleared.regionInferred]).toEqual([null, true]);
      expect(regionChoice(cleared)).toBe('unknown');
    }
  });
});

describe('toRequest', () => {
  it('sends a stored region back as stored, inferred or not, so an edit never drops it', () => {
    const inferred = toRequest({ ...draftFromRecipe(shortbread()), title: 'Renamed shortbread' });
    expect([inferred.region, inferred.region_inferred]).toEqual(['eu', true]);

    const picked = toRequest({ ...emptyDraft(), title: 'US biscuits', region: 'us' });
    expect([picked.region, picked.region_inferred]).toEqual(['us', false]);
  });

  it('asks the server to infer a region that is not set', () => {
    const fresh = toRequest({ ...emptyDraft(), title: 'New biscuits' });
    expect([fresh.region, fresh.region_inferred]).toEqual([null, true]);
  });

  it('builds the full PUT body from the draft', () => {
    const body = toRequest(draftFromRecipe(shortbread()));

    expect(body).toMatchObject({
      title: 'Test shortbread',
      description: 'Crumbly.',
      yield_quantity: 12,
      yield_unit: 'fingers',
      yield_label: null,
      work_time_s: 900,
      total_time_s: 3600,
      complexity: 2,
      tin_size: '20 cm square',
      servings_low: 12,
      servings_high: 16,
      measured_weight_g: 480,
      source: null,
      notes: null,
      tags: [{ name: 'Biscuit', kind: 'type' }],
    });
    expect(body.lines[0]).toEqual({
      id: 'l-flour',
      group_label: null,
      quantity_text: '1 1/2 cups',
      quantity: 1.5,
      unit: 'cup',
      item_size: null,
      ingredient_id: 'ing-l-flour',
      sub_recipe_id: null,
      sub_recipe_variant_id: null,
      optional: false,
      prep_note: null,
    });
    expect(body.steps[1]).toEqual({
      id: 's-bake',
      text: 'Add the flour and bake.',
      duration_s: 1500,
      temperature: 160,
      temperature_unit: 'C',
      input_lines: [0],
      input_steps: [0],
      portions: [],
    });
  });

  it("keeps a sub-recipe line's variant while the line keeps its sub-recipe", () => {
    const recipe = shortbread();
    recipe.lines = [
      line('l-curd', '', {
        ingredient_id: null,
        ingredient_name: null,
        sub_recipe_id: 'r-curd',
        sub_recipe_variant_id: 'v-lime',
        unit: 'x',
      }),
    ];
    const draft = draftFromRecipe(recipe, new Map([['r-curd', 'Lemon curd']]));
    expect(toRequest(draft).lines[0]?.sub_recipe_variant_id).toBe('v-lime');

    // Another recipe picked for the line: the variant was the old recipe's, so it is dropped.
    const curd = draft.lines[0]!;
    const jam = { kind: 'recipe' as const, id: 'r-jam', name: 'Jam' };
    const switched = { ...draft, lines: [{ ...curd, item: jam }] };
    expect(toRequest(switched).lines[0]?.sub_recipe_variant_id).toBeNull();
  });

  it('keeps the variant when the same recipe is picked where variants are not offered, and drops it for any other item', () => {
    const curd = { kind: 'recipe' as const, id: 'r-curd', name: 'Lemon curd', variantId: 'v-lime' };
    expect(pickedItem(curd, { kind: 'recipe', id: 'r-curd', name: 'Lemon curd' })).toEqual(curd);
    expect(pickedItem(curd, { kind: 'recipe', id: 'r-jam', name: 'Jam' })).toEqual({
      kind: 'recipe',
      id: 'r-jam',
      name: 'Jam',
    });
    // An ingredient that happens to share the id is another item.
    expect(pickedItem(curd, { kind: 'ingredient', id: 'r-curd', name: 'Curd' })).toEqual({
      kind: 'ingredient',
      id: 'r-curd',
      name: 'Curd',
    });
    expect(pickedItem(null, { kind: 'recipe', id: 'r-curd', name: 'Lemon curd' })).toEqual({
      kind: 'recipe',
      id: 'r-curd',
      name: 'Lemon curd',
    });
  });

  it('drops the variant when the recipe itself is picked beside its variants', () => {
    const curd = { kind: 'recipe' as const, id: 'r-curd', name: 'Lemon curd', variantId: 'v-lime' };
    const plain = { kind: 'recipe' as const, id: 'r-curd', name: 'Lemon curd' };
    expect(pickedItem(curd, plain, true)).toEqual(plain);
  });

  it('takes the variant picked with a recipe over the one the line had', () => {
    const curd = { kind: 'recipe' as const, id: 'r-curd', name: 'Lemon curd', variantId: 'v-lime' };
    const yuzu = { ...curd, variantId: 'v-yuzu' };
    expect(pickedItem(curd, yuzu)).toEqual(yuzu);
    expect(pickedItem(null, yuzu)).toEqual(yuzu);
  });

  it("sends a stored line's quantity while its text is unchanged, and only the text once edited", () => {
    const recipe = shortbread();
    recipe.lines = [
      // Free text the server can't read, stored with the number an import knew.
      line('l-eggs', 'egg', { quantity_text: '2 to about 3', quantity: 3, unit: null }),
      line('l-milk', 'milk', { quantity_text: '100 ml', quantity: 100, unit: 'ml' }),
    ];
    const draft = draftFromRecipe(recipe);
    const edited = {
      ...draft,
      lines: draft.lines.map((l) => (l.key === 'l-milk' ? { ...l, quantityText: '150 ml' } : l)),
      steps: [],
    };

    const [eggs, milk] = toRequest(edited).lines;

    expect([eggs?.quantity_text, eggs?.quantity]).toEqual(['2 to about 3', 3]);
    // Edited: the server reads 150 from the text, so no quantity is sent.
    expect(milk?.quantity_text).toBe('150 ml');
    expect(Object.keys(milk ?? {})).not.toContain('quantity');
  });

  it('sends a line stored without text as its stored quantity while the amount stays empty', () => {
    const draft = draftFromRecipe(shortbread());
    const sugar = toRequest(draft).lines[2];
    expect([sugar?.quantity_text, sugar?.quantity]).toEqual([null, 50]);

    const typed = {
      ...draft,
      lines: draft.lines.map((l) => (l.key === 'l-sugar' ? { ...l, quantityText: '60 g' } : l)),
    };
    const edited = toRequest(typed).lines[2];
    expect(edited?.quantity_text).toBe('60 g');
    expect(Object.keys(edited ?? {})).not.toContain('quantity');
  });

  it('sends a new line as text alone', () => {
    const added = {
      ...emptyLine(),
      quantityText: ' 2-3 ',
      item: { kind: 'ingredient' as const, id: 'i', name: 'egg' },
    };
    const [sent] = toRequest({ ...emptyDraft(), title: 'X', lines: [added] }).lines;
    expect(sent?.quantity_text).toBe('2-3');
    expect(Object.keys(sent ?? {})).not.toContain('quantity');
  });

  it('reads a comma as a decimal point in yield, times and temperature', () => {
    const body = toRequest({
      ...emptyDraft(),
      title: 'X',
      yieldQuantity: '1,5',
      yieldUnit: 'kg',
      workTime: '2,5',
    });
    expect([body.yield_quantity, body.work_time_s]).toEqual([1.5, 150]);
  });

  it('sends one number of servings with no high end, and blank fields as null', () => {
    const one = toRequest({
      ...emptyDraft(),
      title: 'X',
      servingsLow: ' 6 ',
      measuredWeight: '1,2',
    });
    expect([one.servings_low, one.servings_high, one.measured_weight_g]).toEqual([6, null, 1.2]);
    const none = toRequest({ ...emptyDraft(), title: 'X' });
    expect([none.servings_low, none.servings_high, none.measured_weight_g]).toEqual([
      null,
      null,
      null,
    ]);
  });
});

describe('validateDraft', () => {
  it('asks for a title, an ingredient, step text and a yield unit', () => {
    const draft = emptyDraft();
    const blankLine = emptyLine();
    const blankStep = emptyStep();

    const errors = validateDraft({
      ...draft,
      yieldQuantity: '4',
      lines: [{ ...blankLine, quantityText: '1,000' }],
      steps: [blankStep],
    });

    expect(Object.keys(errors).sort()).toEqual(
      [
        'title',
        'yield_unit',
        `lines.${blankLine.key}.item`,
        // The amount is the server's to read; it answers with a 422 on quantity_text.
        `steps.${blankStep.key}.text`,
      ].sort(),
    );
  });

  it('refuses a comma or point that may be a thousands separator, asking for a rewrite', () => {
    const step = { ...emptyStep(), text: 'Bake.', temperature: '1,800' };
    const errors = validateDraft({
      ...emptyDraft(),
      title: 'X',
      yieldQuantity: '1,000',
      yieldUnit: 'g',
      workTime: '2,500',
      totalTime: '3.000',
      complexity: '1,000',
      steps: [step],
    });

    expect(errors).toEqual({
      yield_quantity: 'Could mean 1000 or 1: write it without the separator, as one of those.',
      work_time_s: 'Could mean 2500 or 2.5: write it without the separator, as one of those.',
      total_time_s: 'Could mean 3000 or 3: write it without the separator, as one of those.',
      complexity: 'Could mean 1000 or 1: write it without the separator, as one of those.',
      [`steps.${step.key}.temperature`]:
        'Could mean 1800 or 1.8: write it without the separator, as one of those.',
    });
    // A zero whole part is no thousands separator.
    expect(validateDraft({ ...emptyDraft(), title: 'X', workTime: '0,125' })).toEqual({});
    expect(validateDraft({ ...emptyDraft(), title: 'X', workTime: '1.5' })).toEqual({});
  });

  it('checks complexity and that total time covers work time', () => {
    const errors = validateDraft({
      ...emptyDraft(),
      title: 'X',
      complexity: '11',
      workTime: '30',
      totalTime: '20',
    });
    expect(Object.keys(errors).sort()).toEqual(['complexity', 'total_time_s']);
  });
});

describe('validateDraft: servings and measured weight', () => {
  const draft = (fields: Partial<RecipeDraft>) => ({ ...emptyDraft(), title: 'X', ...fields });

  it('accepts one number or a range, and a weight in grams', () => {
    expect(validateDraft(draft({ servingsLow: '8' }))).toEqual({});
    expect(validateDraft(draft({ servingsLow: '8', servingsHigh: '10' }))).toEqual({});
    expect(validateDraft(draft({ measuredWeight: '1200' }))).toEqual({});
  });

  it('refuses a high end without a low one, or below it', () => {
    expect(validateDraft(draft({ servingsHigh: '10' }))).toEqual({
      servings_low: 'Enter the low end too, or move this number there.',
    });
    expect(validateDraft(draft({ servingsLow: '10', servingsHigh: '8' }))).toEqual({
      servings_high: 'The high end cannot be below 10.',
    });
  });

  it('refuses servings that are not whole numbers above zero', () => {
    const errors = validateDraft(draft({ servingsLow: '2.5', servingsHigh: '0' }));
    expect(errors).toEqual({
      servings_low: 'Enter a whole number of servings.',
      servings_high: 'Enter a whole number of servings.',
    });
  });

  it('refuses a weight of zero or less, and an ambiguous separator', () => {
    expect(validateDraft(draft({ measuredWeight: '0' }))).toEqual({
      measured_weight_g: 'Enter the weight in grams, above zero.',
    });
    expect(validateDraft(draft({ measuredWeight: '1,200' }))).toEqual({
      measured_weight_g: 'Could mean 1200 or 1.2: write it without the separator, as one of those.',
    });
  });
});

describe('wantsMeasuredWeight', () => {
  const draft = (fields: Partial<RecipeDraft>) => ({ ...emptyDraft(), title: 'X', ...fields });

  it('asks for a weight when the yield is counted, a label, or missing', () => {
    expect(wantsMeasuredWeight(draft({ yieldQuantity: '2', yieldUnit: 'layers' }), UNITS)).toBe(
      true,
    );
    expect(wantsMeasuredWeight(draft({ yieldQuantity: '12', yieldUnit: 'eggs' }), UNITS)).toBe(
      true,
    );
    expect(wantsMeasuredWeight(draft({ yieldLabel: 'one tray' }), UNITS)).toBe(true);
    expect(wantsMeasuredWeight(draft({}), UNITS)).toBe(true);
  });

  it('does not when the yield is a weight or a volume, or the weight is already given', () => {
    expect(wantsMeasuredWeight(draft({ yieldQuantity: '1', yieldUnit: 'grams' }), UNITS)).toBe(
      false,
    );
    expect(wantsMeasuredWeight(draft({ yieldQuantity: '2', yieldUnit: 'cups' }), UNITS)).toBe(
      false,
    );
    const weighed = draft({ yieldQuantity: '2', yieldUnit: 'layers', measuredWeight: '900' });
    expect(wantsMeasuredWeight(weighed, UNITS)).toBe(false);
  });
});

describe('mapServerErrors', () => {
  it("puts an indexed error on that item's input, by form key", () => {
    const draft = draftFromRecipe(shortbread());

    const errors = mapServerErrors(
      [
        {
          loc: ['body', 'lines', 1, 'quantity_text'],
          msg: "'2' reads 2, but the quantity is 3.0",
          type: 'value_error',
        },
        { loc: ['body', 'title'], msg: 'Value error, must not be blank', type: 'value_error' },
      ],
      draft,
    );

    expect(errors).toEqual({
      'lines.l-butter.quantity_text': "'2' reads 2, but the quantity is 3.0.",
      title: 'Must not be blank.',
    });
  });

  it('shows errors on fields without an input of their own on the input they come from', () => {
    const draft = draftFromRecipe(shortbread());

    const errors = mapServerErrors(
      [
        {
          loc: ['body', 'lines', 0, 'quantity'],
          msg: 'Input should be greater than 0',
          type: 'greater_than',
        },
        {
          loc: ['body', 'lines', 2, 'ingredient_id'],
          msg: 'a line names exactly one',
          type: 'value_error',
        },
        {
          loc: ['body', 'steps', 1, 'input_step_ids', 0],
          msg: 'not an earlier step',
          type: 'value_error',
        },
        {
          loc: ['body', 'steps', 0, 'input_lines', 1],
          msg: 'there is no line at index 7',
          type: 'value_error',
        },
        {
          loc: ['body', 'lines', 1, 'sub_recipe_variant_id'],
          msg: 'no variant with id v-gone',
          type: 'value_error',
        },
        {
          loc: ['body', 'tags', 0, 'name'],
          msg: "tag 'Biscuit' is listed twice",
          type: 'value_error',
        },
      ],
      draft,
    );

    expect(errors).toEqual({
      'lines.l-flour.quantity_text': 'Input should be greater than 0.',
      'lines.l-sugar.item': 'A line names exactly one.',
      'lines.l-butter.item': 'No variant with id v-gone.',
      'steps.s-bake.input_steps': 'Not an earlier step.',
      'steps.s-cream.input_lines': 'There is no line at index 7.',
      'tags.t1.name': "Tag 'Biscuit' is listed twice.",
    });
  });

  it('keeps an error it cannot place as a form error', () => {
    const errors = mapServerErrors(
      [
        { loc: ['body', 'lines', 9, 'unit'], msg: 'no such line', type: 'value_error' },
        { loc: ['query', 'x'], msg: 'odd', type: 'value_error' },
      ],
      draftFromRecipe(shortbread()),
    );
    expect(errors).toEqual({ [FORM_ERROR]: 'No such line. Odd.' });
  });
});

describe('step input portions', () => {
  /** The shortbread with half the butter creamed, and a third of the creamed mix used to bake. */
  function portioned(): RecipeOut {
    const recipe = shortbread();
    recipe.steps = [
      step('s-cream', 'Cream half the butter with the sugar.', {
        input_line_ids: ['l-butter', 'l-sugar'],
        portions: { 'l-butter': { kind: 'fraction', value: 0.5, text: '½' } },
      }),
      step('s-bake', 'Add the flour and a third of the mix.', {
        input_line_ids: ['l-flour'],
        input_step_ids: ['s-cream'],
        portions: {
          's-cream': { kind: 'fraction', value: 1 / 3, text: '⅓' },
          'l-flour': { kind: 'amount', value: 0.5, text: '0.5 cup' },
        },
      }),
    ];
    return recipe;
  }

  it('starts each portion from the text the server gives, by input key', () => {
    const draft = draftFromRecipe(portioned());

    expect(draft.steps.map((s) => s.portions)).toEqual([
      { 'l-butter': '½' },
      { 's-cream': '⅓', 'l-flour': '0.5 cup' },
    ]);
  });

  it('sends the typed text of each used input, lines first, by index', () => {
    const draft = draftFromRecipe(portioned());

    expect(toRequest(draft).steps.map((s) => s.portions)).toEqual([
      [{ line: 1, text: '½' }],
      [
        { line: 0, text: '0.5 cup' },
        { step: 0, text: '⅓' },
      ],
    ]);
  });

  it('leaves out a blank portion and one of an input no longer used', () => {
    const draft = draftFromRecipe(portioned());
    const [cream, bake] = draft.steps;
    const edited: RecipeDraft = {
      ...draft,
      steps: [
        { ...cream!, portions: { 'l-butter': '  ' } },
        { ...bake!, inputStepKeys: [] }, // its ⅓ of step 1 stays in the draft, but is not sent
      ],
    };

    expect(toRequest(edited).steps.map((s) => s.portions)).toEqual([
      [],
      [{ line: 0, text: '0.5 cup' }],
    ]);
  });

  it('drops the portions of a removed line or step', () => {
    const after = removeStep(removeLine(draftFromRecipe(portioned()), 'l-flour'), 's-cream');

    expect(after.steps.map((s) => s.portions)).toEqual([{}]);
  });

  it("places a server's error about a portion on that input's field", () => {
    const draft = draftFromRecipe(portioned());

    const errors = mapServerErrors(
      [
        {
          loc: ['body', 'steps', 1, 'portions', 1, 'text'],
          msg: "an earlier step's output has no amount; give a fraction",
          type: 'value_error',
        },
        {
          loc: ['body', 'steps', 1, 'portions', 0, 'text'],
          msg: "'0.5 cup' is in 'cup', which can't be converted",
          type: 'value_error',
        },
        {
          loc: ['body', 'steps', 0, 'portions', 5],
          msg: 'no such portion',
          type: 'value_error',
        },
      ],
      draft,
    );

    expect(errors).toEqual({
      'steps.s-bake.portion.s-cream': "An earlier step's output has no amount; give a fraction.",
      'steps.s-bake.portion.l-flour': "'0.5 cup' is in 'cup', which can't be converted.",
      'steps.s-cream': 'No such portion.',
    });
  });
});

describe('reserveKeys', () => {
  it('makes new keys pass every new-N key of a kept draft', () => {
    const kept = {
      ...emptyDraft(),
      lines: [{ ...emptyLine(), key: 'new-9000' }],
      steps: [{ ...emptyStep(), key: 'new-9002' }],
    };
    reserveKeys(kept);
    const next = Number(emptyLine().key.slice('new-'.length));
    expect(next).toBeGreaterThan(9002);
  });
});

describe('extra yields (#257)', () => {
  const cake = (): RecipeOut => ({
    ...shortbread(),
    yield_quantity: 2,
    yield_unit: 'layers',
    yield_label: null,
    extra_yields: [
      { quantity: 18, unit: 'cupcakes', note: null, tin: 'muffin tin' },
      { quantity: 1.5, unit: 'l', note: 'to fill', tin: null },
    ],
  });

  it('reads them as typed text, in order, and sends them back as stored', () => {
    const draft = draftFromRecipe(cake());
    expect(
      draft.extraYields?.map(({ quantity, unit, note, tin }) => [quantity, unit, note, tin]),
    ).toEqual([
      ['18', 'cupcakes', '', 'muffin tin'],
      ['1.5', 'l', 'to fill', ''],
    ]);
    expect(toRequest(draft).extra_yields).toEqual([
      { quantity: 18, unit: 'cupcakes', note: null, tin: 'muffin tin' },
      { quantity: 1.5, unit: 'l', note: 'to fill', tin: null },
    ]);
  });

  it('leaves them out of a draft kept from before them, so saving it keeps the stored ones', () => {
    const { extraYields: _, ...old } = draftFromRecipe(cake());
    expect('extra_yields' in toRequest(old as RecipeDraft)).toBe(false);
  });

  it('sends none for a recipe that has none', () => {
    expect(toRequest(draftFromRecipe(shortbread())).extra_yields).toEqual([]);
  });

  it('checks each quantity and unit, by its key', () => {
    const draft = draftFromRecipe(cake());
    const [first, second] = draft.extraYields!;
    const errors = validateDraft({
      ...draft,
      extraYields: [
        { ...first!, quantity: '0' },
        { ...second!, unit: ' ' },
      ],
    });
    expect(errors[`extra_yields.${first!.key}.quantity`]).toBe('Enter a number above zero.');
    expect(errors[`extra_yields.${second!.key}.unit`]).toMatch(/Say what it counts/);
  });

  it('asks for a main yield before another one', () => {
    const draft = draftFromRecipe(cake());
    const errors = validateDraft({ ...draft, yieldQuantity: '', yieldUnit: '' });
    expect(errors.yield_quantity).toMatch(/main yield first/);
  });

  it('places a server error on the extra yield it names', () => {
    const draft = draftFromRecipe(cake());
    const second = draft.extraYields![1]!;
    const errors = mapServerErrors(
      [{ loc: ['body', 'extra_yields', 1, 'unit'], msg: 'unit must not be blank', type: 'x' }],
      draft,
    );
    expect(errors).toEqual({ [`extra_yields.${second.key}.unit`]: 'Unit must not be blank.' });
  });
});

describe('other names (#268)', () => {
  const cake = (): RecipeOut => ({
    ...shortbread(),
    title: 'Vegan chocolate cake',
    aliases: ['Depression cake', 'Wacky cake'],
  });
  const taken = takenNames([
    { id: 'other', title: 'Swiss meringue buttercream', aliases: ['SMBC'] },
  ]);

  it('reads them in order and sends them back trimmed', () => {
    const draft = draftFromRecipe(cake());
    expect(draft.aliases?.map((alias) => alias.name)).toEqual(['Depression cake', 'Wacky cake']);
    const [first, second] = draft.aliases!;
    expect(
      toRequest({ ...draft, aliases: [second!, { ...first!, name: '  Crazy cake ' }] }).aliases,
    ).toEqual(['Wacky cake', 'Crazy cake']);
  });

  it('leaves them out of a draft kept from before them, so saving it keeps the stored ones', () => {
    const { aliases: _, ...old } = draftFromRecipe(cake());
    expect('aliases' in toRequest(old as RecipeDraft)).toBe(false);
    expect(toRequest(draftFromRecipe(shortbread())).aliases).toEqual([]);
  });

  it('checks each against the title, the ones before it and the names other recipes have', () => {
    const draft = draftFromRecipe(cake());
    const [first, second] = draft.aliases!;
    const errors = validateDraft(
      {
        ...draft,
        aliases: [
          first!,
          { ...second!, name: 'depression-CAKE' },
          { key: 'a3', name: 'Vegan Chocolate Cake' },
          { key: 'a4', name: 'smbc' },
          { key: 'a5', name: 'Swiss meringue buttercream' },
          { key: 'a6', name: ' ?! ' },
          { key: 'a7', name: 'x'.repeat(201) },
        ],
      },
      taken,
    );
    expect(errors).toEqual({
      [`aliases.${second!.key}`]: 'That name is listed already.',
      'aliases.a3': 'That is the title already.',
      'aliases.a4': 'Already another name of “Swiss meringue buttercream”.',
      'aliases.a5': 'Already the title of “Swiss meringue buttercream”.',
      'aliases.a6': 'Type a name with a letter or a digit, or remove it.',
      'aliases.a7': 'Keep it to 200 characters or fewer.',
    });
  });

  it("refuses a title that is another recipe's other name, never one that is only its title", () => {
    const draft = { ...draftFromRecipe(cake()), title: 'S.M.B.C' };
    expect(validateDraft({ ...draft, title: 'SMBC' }, taken).title).toBe(
      'Already another name of “Swiss meringue buttercream”: pick another title.',
    );
    // Titles may repeat, as they always could.
    expect(validateDraft({ ...draft, title: 'Swiss meringue buttercream' }, taken).title).toBe(
      undefined,
    );
  });

  it('places a server error on the name it names, or on the list', () => {
    const draft = draftFromRecipe(cake());
    const second = draft.aliases![1]!;
    expect(
      mapServerErrors(
        [
          {
            loc: ['body', 'aliases', 1],
            msg: "'Wacky cake' is the title of 'Crazy cake'",
            type: 'x',
          },
          { loc: ['body', 'aliases'], msg: 'a recipe has at most 10 other names', type: 'x' },
        ],
        draft,
      ),
    ).toEqual({
      [`aliases.${second.key}`]: "'Wacky cake' is the title of 'Crazy cake'.",
      aliases: 'A recipe has at most 10 other names.',
    });
  });
});

describe('text that may hold two amounts', () => {
  it.each(['1 lb 2 oz', '1½ lb 3 oz', '1lb 14.5oz', '1 cup plus 2 tbsp', '½ cup 1 tbsp (150 ml)'])(
    'is "%s"',
    (text) => expect(maybeTwoAmounts(text)).toBe(true),
  );

  it.each([
    '200 g',
    '2 cups (475 ml)',
    '1 1/2 cups',
    '2-3 cups',
    '2 to 3',
    '2 to about 3',
    'a pinch',
    '',
  ])('is not "%s"', (text) => expect(maybeTwoAmounts(text)).toBe(false));

  it('loses its known number once typed in, even back to what it was; other text keeps it', () => {
    const old = { ...emptyLine(), quantityText: '1 lb 2 oz', unit: 'lb' };
    const known = { quantityText: '1 lb 2 oz', quantity: 1, unit: 'lb' };
    expect(typedAmount({ ...old, known }, '1 lb 2 o')).toEqual({
      quantityText: '1 lb 2 o',
      known: undefined,
    });
    const range = { quantityText: '2 to about 3', quantity: 3 };
    expect(typedAmount({ ...old, known: range }, '2 to about')).toEqual({
      quantityText: '2 to about',
    });
    // And what the server read from the text before, or the form would look edited once typed back.
    const reading = { quantityText: '1 lb 2 oz', quantity: 1.125, unit: 'lb' };
    expect(JSON.stringify({ ...old, reading, ...typedAmount({ ...old, reading }, '200 g') })).toBe(
      JSON.stringify({ ...old, quantityText: '200 g' }),
    );
  });
});

describe('titleProblem', () => {
  it('takes 50 characters, counted without the spaces around them', () => {
    expect(titleProblem(`  ${'a'.repeat(50)}  `)).toBeNull();
    expect(titleProblem('ע'.repeat(50))).toBeNull();
    expect(titleProblem('🍰'.repeat(50))).toBeNull(); // characters, as the server counts them
  });

  it('lets the stored one be, spaces around it aside', () => {
    expect(titleProblem('a'.repeat(62), ` ${'a'.repeat(62)} `)).toBeNull();
    expect(titleProblem('b'.repeat(62), 'a'.repeat(62))).toMatch(/this is 62/);
  });

  it('says how long a longer one is', () => {
    expect(titleProblem('a'.repeat(63))).toBe('At most 50 characters, and this is 63: shorten it.');
  });
});

describe('textLengthProblems', () => {
  const recipe = (changes: Partial<RecipeDraft> = {}): RecipeDraft => ({
    ...emptyDraft(),
    title: 'Invented fig loaf',
    lines: [{ ...emptyLine(), key: 'l1', prepNote: 'softened' }],
    steps: [{ ...emptyStep(), key: 's1', text: 'Whisk the eggs.' }],
    ...changes,
  });

  it('takes each field up to its cap, counted as the server counts', () => {
    const full = recipe({
      description: 'd'.repeat(5000),
      notes: `  ${'🍰'.repeat(10000)}\n`,
      source: 's'.repeat(2048),
      tinSize: 't'.repeat(200),
      lines: [
        { ...emptyLine(), key: 'l1', prepNote: 'p'.repeat(500), groupLabel: 'g'.repeat(200) },
      ],
      steps: [{ ...emptyStep(), key: 's1', text: 'ע'.repeat(5000) }],
    });
    expect(textLengthProblems(full)).toEqual({});
  });

  it('names the field and the cap of one past it, beside its input', () => {
    const long = recipe({
      description: 'd'.repeat(5001),
      yieldUnit: 'u'.repeat(201),
      lines: [{ ...emptyLine(), key: 'l1', prepNote: 'p'.repeat(501) }],
      steps: [{ ...emptyStep(), key: 's1', text: 'w'.repeat(5001) }],
    });
    expect(textLengthProblems(long)).toEqual({
      description: 'At most 5,000 characters for the description, and this is 5,001: shorten it.',
      yield_unit: 'At most 200 characters for the yield unit, and this is 201: shorten it.',
      'lines.l1.prep_note': 'At most 500 characters for a prep note, and this is 501: shorten it.',
      'steps.s1.text': 'At most 5,000 characters for a step, and this is 5,001: shorten it.',
    });
  });

  it('lets a longer value stored before be until it is changed', () => {
    const stored = recipe({
      notes: 'n'.repeat(10001),
      steps: [{ ...emptyStep(), key: 's1', text: 'w'.repeat(5001) }],
    });
    expect(textLengthProblems(stored, stored)).toEqual({});
    // The spaces around a stored text are no change: the form trims what it sends.
    const trimmed = { ...stored, steps: [{ ...stored.steps[0]!, text: ` ${'w'.repeat(5001)}` }] };
    const withNewline = {
      ...stored,
      steps: [{ ...stored.steps[0]!, text: `${'w'.repeat(5001)}\n` }],
    };
    expect(textLengthProblems(trimmed, withNewline)).toEqual({});
    // Moved to a new place, the step is still as stored.
    const moved = {
      ...stored,
      steps: [{ ...emptyStep(), key: 's0', text: 'Grease the tin.' }, ...stored.steps],
    };
    expect(textLengthProblems(moved, stored)).toEqual({});
    const changed = { ...stored, steps: [{ ...stored.steps[0]!, text: 'w'.repeat(5002) }] };
    expect(textLengthProblems(changed, stored)).toEqual({
      'steps.s1.text': 'At most 5,000 characters for a step, and this is 5,002: shorten it.',
    });
  });
});
