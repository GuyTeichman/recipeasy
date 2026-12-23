import { describe, expect, it } from 'vitest';
import type {
  LineOut,
  LineReplace,
  RecipeOut,
  RecipeReplace,
  StepOut,
  StepReplace,
} from '../api/generated/recipeasy.schemas';
import { changedFields, droppedPhotos, overwriteRequest, revisionConflict } from './conflict';
import { draftFromRecipe, emptyLine, type LineDraft, type RecipeDraft } from './draft';
import { lineOut, recipeOut, stepOut, tagOut } from '../test/builders';

function line(id: string, name: string, overrides: Partial<LineOut> = {}): LineOut {
  return lineOut({
    id,
    quantity_text: '100 g',
    quantity: 100,
    unit: 'g',
    ingredient_id: `i-${id}`,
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

/** An invented lemon drizzle at revision 1: two lines, two steps. */
function drizzle(overrides: Partial<RecipeOut> = {}): RecipeOut {
  return recipeOut({
    id: 'r-drizzle',
    title: 'Lemon drizzle',
    yield_quantity: 1,
    yield_unit: 'loaf',
    work_time_s: 900,
    total_time_s: 3600,
    complexity: 2,
    region: 'eu',
    tags: [tagOut({ id: 't-cake', name: 'Cake', kind: 'type' })],
    revision: 1,
    lines: [line('l-flour', 'flour', { quantity_text: '200 g' }), line('l-sugar', 'sugar')],
    steps: [step('s-mix', 'Mix.'), step('s-bake', 'Bake.', { duration_s: 2700 })],
    ...overrides,
  });
}

const draftOf = (recipe: RecipeOut): RecipeDraft => draftFromRecipe(recipe);

describe('changedFields', () => {
  it('lists each field changed on either side, with the three values', () => {
    const base = draftOf(drizzle());
    // The phone retitled it and doubled the sugar; the PC wrote notes and changed the sugar too.
    const mine: RecipeDraft = {
      ...base,
      title: 'Lemon drizzle loaf',
      lines: base.lines.map((l) => (l.id === 'l-sugar' ? { ...l, quantityText: '200 g' } : l)),
    };
    const current = draftOf(
      drizzle({
        revision: 3,
        notes: 'Glaze while warm.',
        lines: [
          line('l-flour', 'flour', { quantity_text: '200 g' }),
          line('l-sugar', 'sugar', { quantity_text: '150 g' }),
        ],
      }),
    );

    expect(changedFields(base, mine, current)).toEqual([
      {
        key: 'title',
        label: 'Title',
        base: 'Lemon drizzle',
        mine: 'Lemon drizzle loaf',
        current: 'Lemon drizzle',
        mineChanged: true,
        currentChanged: false,
      },
      {
        key: 'notes',
        label: 'Notes',
        base: '',
        mine: '',
        current: 'Glaze while warm.',
        mineChanged: false,
        currentChanged: true,
      },
      {
        key: 'lines.l-sugar',
        label: 'Ingredient: sugar',
        base: '100 g sugar',
        mine: '200 g sugar',
        current: '150 g sugar',
        mineChanged: true,
        currentChanged: true,
      },
    ]);
  });

  it('lists a changed order once, for the lines and for the steps (#313)', () => {
    const base = draftOf(drizzle());
    const moved: RecipeDraft = {
      ...base,
      lines: [...base.lines].reverse(),
      steps: [...base.steps].reverse(),
    };
    const order = { base: 'As it was', mine: 'As it was', current: 'As it was' };
    const label = { lines: 'Order of the ingredients', steps: 'Order of the steps' };
    expect(changedFields(base, moved, base)).toEqual(
      (['lines', 'steps'] as const).map((list) => ({
        key: `${list}.order`,
        label: label[list],
        ...order,
        mine: 'Changed',
        mineChanged: true,
        currentChanged: false,
      })),
    );
    expect(changedFields(base, base, { ...base, steps: moved.steps })).toEqual([
      {
        key: 'steps.order',
        label: label.steps,
        ...order,
        current: 'Changed',
        mineChanged: false,
        currentChanged: true,
      },
    ]);
  });

  it('says whether both sides changed the order the same way', () => {
    const [flour, sugar] = drizzle().lines;
    const ordered = (...lines: LineOut[]) => draftOf(drizzle({ lines }));
    const salt = line('l-salt', 'salt');
    const base = ordered(flour!, sugar!, salt);
    const mine = ordered(sugar!, flour!, salt);
    const words = (current: RecipeDraft) =>
      changedFields(base, mine, current).map((c) => [c.key, c.mine, c.current]);
    expect(words(mine)).toEqual([['lines.order', 'Changed', 'Changed, in the same way']]);
    expect(words(ordered(salt, flour!, sugar!))).toEqual([
      ['lines.order', 'Changed', 'Changed, in another way'],
    ]);
  });

  it('shows a line added or removed on either side as missing from the others', () => {
    const base = draftOf(drizzle());
    const zest = { ...emptyLine(), quantityText: '1', item: null, prepNote: 'zest of a lemon' };
    const mine: RecipeDraft = {
      ...base,
      // The phone removed the flour line and added a line it has not picked an ingredient for yet.
      lines: [...base.lines.filter((l) => l.id !== 'l-flour'), zest],
    };
    const current = draftOf(
      drizzle({
        lines: [
          ...drizzle().lines,
          line('l-salt', 'salt', { quantity_text: 'a pinch', unit: null }),
        ],
        steps: [step('s-mix', 'Mix.')],
      }),
    );

    expect(changedFields(base, mine, current)).toEqual([
      {
        key: 'lines.l-flour',
        label: 'Ingredient: flour',
        base: '200 g flour',
        mine: null,
        current: '200 g flour',
        mineChanged: true,
        currentChanged: false,
      },
      {
        key: `lines.${zest.key}`,
        label: 'Ingredient: (none picked)',
        base: null,
        mine: '1 (none picked), zest of a lemon',
        current: null,
        mineChanged: true,
        currentChanged: false,
      },
      {
        key: 'lines.l-salt',
        label: 'Ingredient: salt',
        base: null,
        mine: null,
        current: 'a pinch salt',
        mineChanged: false,
        currentChanged: true,
      },
      {
        key: 'steps.s-bake',
        label: 'Step: Bake.',
        base: 'Bake. (45 min)',
        mine: 'Bake. (45 min)',
        current: null,
        mineChanged: false,
        currentChanged: true,
      },
    ]);
  });

  it('compares tags as a set and times in minutes', () => {
    const base = draftOf(drizzle());
    const mine: RecipeDraft = {
      ...base,
      workTime: '20',
      tags: [...base.tags, { key: 'new-tag', name: 'Teatime', kind: 'occasion' }],
    };
    const current = draftOf(
      drizzle({
        tags: [
          tagOut({ id: 't-tea', name: 'Teatime', kind: 'occasion' }),
          tagOut({ id: 't-cake', name: 'Cake', kind: 'type' }),
        ],
      }),
    );
    expect(changedFields(base, mine, current)).toEqual([
      {
        key: 'workTime',
        label: 'Work time (min)',
        base: '15',
        mine: '20',
        current: '15',
        mineChanged: true,
        currentChanged: false,
      },
      {
        key: 'tags',
        label: 'Tags',
        base: 'Cake',
        mine: 'Cake, Teatime',
        current: 'Cake, Teatime',
        mineChanged: true,
        currentChanged: true,
      },
    ]);
  });
});

/** One saved field at the start of the edit, in the edit, and on the server now. */
type Change<T> = [base: Partial<T>, mine: Partial<T>, current: Partial<T>];

const sponge = { ingredient_id: null, ingredient_name: null, sub_recipe_id: 'r-sponge' };
const half = { kind: 'fraction', value: 0.5, text: '½' } as const;
const third = { kind: 'fraction', value: 1 / 3, text: '⅓' } as const;
const sugarUsed = { input_line_ids: ['l-sugar'] };

// Each field a save sends, for the recipe, a line and a step. A new one is a type error here until
// it has a change, which the test below then expects the conflict view to list and to show.
type RecipeChanged = Exclude<
  keyof RecipeReplace,
  | 'lines'
  | 'steps' // these two below
  | 'region_inferred' // says how the region was found, not what it is
  | 'expected_revision'
>;
const RECIPE_CHANGES: Record<RecipeChanged, Change<RecipeOut>> = {
  title: [{}, { title: 'Lemon loaf' }, { title: 'Lemon cake' }],
  description: [{}, { description: 'Sharp.' }, { description: 'Sweet.' }],
  // The parts of the yield, and of the servings, can read the same as one another.
  yield_quantity: [
    { yield_quantity: 2, yield_unit: 'layers' },
    { yield_quantity: 3, yield_unit: 'layers' },
    { yield_quantity: 4, yield_unit: 'layers' },
  ],
  yield_unit: [{ yield_unit: 'loaf' }, { yield_unit: 'cakes' }, { yield_unit: 'tins' }],
  yield_label: [
    { yield_quantity: 2, yield_unit: 'layers', yield_label: null },
    { yield_quantity: null, yield_unit: null, yield_label: '2 layers' },
    { yield_quantity: 2, yield_unit: null, yield_label: 'layers' },
  ],
  extra_yields: [
    {},
    { extra_yields: [{ quantity: 12, unit: 'slices', note: 'thin', tin: null }] },
    { extra_yields: [{ quantity: 12, unit: 'slices', note: null, tin: 'thin' }] },
  ],
  aliases: [{}, { aliases: ['Loaf, sharp'] }, { aliases: ['Loaf', 'sharp'] }],
  work_time_s: [{}, { work_time_s: 600 }, { work_time_s: 1200 }],
  total_time_s: [{}, { total_time_s: 4200 }, { total_time_s: 4800 }],
  complexity: [{}, { complexity: 3 }, { complexity: 4 }],
  tin_size: [{}, { tin_size: '20 cm' }, { tin_size: '23 cm' }],
  servings_low: [{}, { servings_low: 4 }, { servings_low: 6 }],
  servings_high: [
    { servings_low: 4 },
    { servings_low: 4, servings_high: 6 },
    { servings_low: 4, servings_high: 8 },
  ],
  measured_weight_g: [{}, { measured_weight_g: 700 }, { measured_weight_g: 750 }],
  source: [{}, { source: 'A friend' }, { source: 'A book' }],
  notes: [{}, { notes: 'Chill.' }, { notes: 'Freeze.' }],
  region: [{ region: null }, { region: 'us' }, { region: 'eu' }],
  tags: [{}, { tags: [] }, { tags: [tagOut({ name: 'Teatime' })] }],
};
const LINE_CHANGES: Record<Exclude<keyof LineReplace, 'id'>, Change<LineOut>> = {
  group_label: [{}, { group_label: 'Glaze' }, { group_label: 'Batter' }],
  quantity_text: [{}, { quantity_text: '150 g' }, { quantity_text: '175 g' }],
  quantity: [
    { quantity_text: 'a few', quantity: 3 },
    { quantity_text: 'a few', quantity: 4 },
    { quantity_text: 'a few', quantity: 5 },
  ],
  unit: [
    { quantity_text: '2 cups', quantity: 2, unit: 'cup' },
    { quantity_text: '2 cups', quantity: 2, unit: 'uk cup' },
    { quantity_text: '2 cups', quantity: 2, unit: 'metric cup' },
  ],
  item_size: [{ item_size: 'm' }, { item_size: 'l' }, { item_size: 'each' }],
  // Two ingredients that read the same differ all the same.
  ingredient_id: [{}, { ingredient_id: 'i-other' }, { ingredient_id: 'i-third' }],
  sub_recipe_id: [
    sponge,
    { ...sponge, sub_recipe_id: 'r-icing' },
    { ...sponge, sub_recipe_id: 'r-unnamed' },
  ],
  sub_recipe_variant_id: [
    sponge,
    { ...sponge, sub_recipe_variant_id: 'v-lime' },
    { ...sponge, sub_recipe_variant_id: 'v-unnamed' },
  ],
  optional: [{}, { optional: true }, { optional: true }],
  prep_note: [{}, { prep_note: 'sifted' }, { prep_note: 'warm' }],
};
const STEP_CHANGES: Record<Exclude<keyof StepReplace, 'id'>, Change<StepOut>> = {
  text: [{}, { text: 'Bake until golden.' }, { text: 'Bake until firm.' }],
  duration_s: [{}, { duration_s: 600 }, { duration_s: 900 }],
  temperature: [
    {},
    { temperature: 180, temperature_unit: 'C' },
    { temperature: 170, temperature_unit: 'C' },
  ],
  temperature_unit: [
    { temperature: 180, temperature_unit: 'C' },
    { temperature: 180, temperature_unit: 'F' },
    { temperature: 180, temperature_unit: 'F' },
  ],
  input_lines: [{}, sugarUsed, { input_line_ids: ['l-flour'] }],
  input_steps: [{}, { input_step_ids: ['s-mix'] }, { input_step_ids: ['s-rest'] }],
  portions: [
    sugarUsed,
    { ...sugarUsed, portions: { 'l-sugar': half } },
    { ...sugarUsed, portions: { 'l-sugar': third } },
  ],
};

describe('every field a save sends (#304)', () => {
  const NAMES = new Map([
    ['r-sponge', 'Sponge'],
    ['r-icing', 'Icing'],
    ['v-lime', 'Lime'],
  ]);
  const withLine = (fields: Partial<LineOut>) =>
    draftOf(drizzle({ lines: [line('l-flour', 'flour'), line('l-sugar', 'sugar', fields)] }));
  const withStep = (fields: Partial<StepOut>) =>
    draftOf(
      drizzle({
        steps: [step('s-mix', 'Mix.'), step('s-rest', 'Rest.'), step('s-bake', 'Bake.', fields)],
      }),
    );

  function onlyChange(base: RecipeDraft, mine: RecipeDraft, current: RecipeDraft) {
    const changes = changedFields(base, mine, current, NAMES);
    expect(changes).toHaveLength(1);
    return changes[0]!;
  }

  const cases = [
    ...Object.entries(RECIPE_CHANGES).map(([field, change]) => ({
      field,
      values: change,
      drafts: change.map((fields) => draftOf(drizzle(fields))),
    })),
    ...Object.entries(LINE_CHANGES).map(([field, change]) => ({
      field: `lines.${field}`,
      values: change,
      drafts: change.map(withLine),
    })),
    ...Object.entries(STEP_CHANGES).map(([field, change]) => ({
      field: `steps.${field}`,
      values: change,
      drafts: change.map(withStep),
    })),
  ];

  it.each(cases)('$field: listed on the side that changed it, and shown', ({ values, drafts }) => {
    const [base, mine, current] = drafts as [RecipeDraft, RecipeDraft, RecipeDraft];

    const theirs = onlyChange(base, base, current);
    expect(theirs).toMatchObject({ mineChanged: false, currentChanged: true });
    expect(theirs.mine).toBe(theirs.base);
    expect(theirs.current).not.toBe(theirs.base);

    const ours = onlyChange(base, mine, base);
    expect(ours).toMatchObject({ mineChanged: true, currentChanged: false });
    expect(ours.current).toBe(ours.base);
    expect(ours.mine).not.toBe(ours.base);

    // Both changed it: the two read the same only when they are the same.
    const both = onlyChange(base, mine, current);
    expect(both).toMatchObject({ mineChanged: true, currentChanged: true });
    expect(both.mine).not.toBe(both.base);
    expect(both.current).not.toBe(both.base);
    const same = JSON.stringify(values[1]) === JSON.stringify(values[2]);
    expect(both.mine === both.current).toBe(same);
  });

  it.each([
    'yieldQuantity',
    'workTime',
    'totalTime',
    'complexity',
    'servingsLow',
    'servingsHigh',
    'measuredWeight',
  ] as const)('lists a typed %s that cannot be read as a number', (prop) => {
    const base = draftOf(
      drizzle({ yield_quantity: null, work_time_s: null, total_time_s: null, complexity: null }),
    );
    const change = onlyChange(base, { ...base, [prop]: '1,000' }, base);
    expect(change.mineChanged).toBe(true);
    expect(change.mine).toContain('1,000');
  });

  it.each(['duration', 'temperature'] as const)(
    'lists a step’s typed %s that cannot be read as a number',
    (prop) => {
      const base = withStep({});
      const steps = base.steps.map((s) => (s.id === 's-bake' ? { ...s, [prop]: '1,000' } : s));
      const change = onlyChange(base, { ...base, steps }, base);
      expect(change.mineChanged).toBe(true);
      expect(change.mine).toContain('1,000');
    },
  );

  // "1.125" is not read as typed (1125?), but a stored number can be written so.
  it('lists a stored number changed for another when neither can be read as typed', () => {
    const base = draftOf(drizzle());
    const yields = onlyChange(
      { ...base, yieldQuantity: '1.125' },
      { ...base, yieldQuantity: '1.125' },
      { ...base, yieldQuantity: '1.875' },
    );
    expect(yields.currentChanged).toBe(true);
    expect(yields.mineChanged).toBe(false);

    const at = (temperature: string) => ({
      ...withStep({}),
      steps: withStep({}).steps.map((s) => (s.id === 's-bake' ? { ...s, temperature } : s)),
    });
    expect(onlyChange(at('180.125'), at('180.125'), at('190.125')).currentChanged).toBe(true);
    expect(changedFields(at('180.125'), at('180.125'), at('180.125'))).toEqual([]);
  });

  it('says in words a line’s size, variant and unit, and what a step uses', () => {
    const words = (field: keyof typeof LINE_CHANGES) => {
      const [base, mine] = LINE_CHANGES[field];
      const change = onlyChange(withLine(base), withLine(mine), withLine(base));
      return [change.base, change.mine];
    };
    expect(words('item_size')).toEqual(['100 g sugar (size medium)', '100 g sugar (size large)']);
    expect(words('sub_recipe_variant_id')).toEqual(['100 g Sponge', '100 g Sponge (variant Lime)']);
    expect(words('unit')).toEqual([
      '2 cups sugar (number 2, unit cup)',
      '2 cups sugar (number 2, unit uk cup)',
    ]);
    const base = withStep(sugarUsed);
    expect(
      onlyChange(
        base,
        base,
        withStep({ ...sugarUsed, input_step_ids: ['s-mix'], portions: { 's-mix': half } }),
      ),
    ).toMatchObject({
      base: 'Bake. Uses: 100 g sugar',
      current: 'Bake. Uses: 100 g sugar; ½ of step 1 (Mix.)',
    });
  });

  /** The sugar line as typed over: its known number goes with the old text only. */
  const typed = (base: RecipeDraft, fields: Partial<LineDraft>): RecipeDraft => ({
    ...base,
    lines: base.lines.map((l) => (l.id === 'l-sugar' ? { ...l, ...fields } : l)),
  });

  it('tells my version from the server’s when only their units differ', () => {
    const base = withLine({ quantity_text: '1 cup', quantity: 1, unit: 'cup' });
    const mine = typed(base, { quantityText: '2 cups' });
    const current = withLine({ quantity_text: '2 cups', quantity: 2, unit: 'uk cup' });
    const change = onlyChange(base, mine, current);
    expect([change.mine, change.current]).toEqual([
      '2 cups sugar (unit cup)',
      '2 cups sugar (number 2, unit uk cup)',
    ]);
  });

  it('shows the same text typed on both sides as the same', () => {
    const base = withLine({ quantity_text: '1 cup', quantity: 1, unit: 'cup' });
    const mine = typed(base, { quantityText: '2 cups' });
    const current = withLine({ quantity_text: '2 cups', quantity: 2, unit: 'cup' });
    const change = onlyChange(base, mine, current);
    expect([change.mine, change.current]).toEqual(['2 cups sugar', '2 cups sugar']);
  });

  it('takes two amounts typed again for a change, but the same new ones on both sides for one edit', () => {
    // "1 lb 2 oz" saved as 1 lb, then typed again to be read as the sum.
    const base = withLine({ quantity_text: '1 lb 2 oz', quantity: 1, unit: 'lb' });
    expect(changedFields(base, typed(base, { known: undefined }), base)).toHaveLength(1);
    expect(changedFields(base, base, base)).toEqual([]);

    const other = withLine({ quantity_text: '1 lb', quantity: 1, unit: 'lb' });
    const mine = typed(other, { quantityText: '1 lb 2 oz' });
    const change = onlyChange(
      other,
      mine,
      withLine({ quantity_text: '1 lb 2 oz', quantity: 1.125, unit: 'lb' }),
    );
    expect(change.mine).toBe(change.current);
  });

  it('does not say what number the server will read from a text', () => {
    const base = withLine({ quantity_text: '2 cups', quantity: 2, unit: 'cup' });
    const change = onlyChange(base, typed(base, { unit: null }), base);
    expect([change.base, change.mine]).toEqual([
      '2 cups sugar (number 2, unit cup)',
      '2 cups sugar (no unit picked)',
    ]);
  });

  it('tells apart two lines that read the same, in what a step uses', () => {
    const uses = (id: string) =>
      draftOf(
        drizzle({
          lines: [line('l-1', 'sugar'), line('l-2', 'sugar')],
          steps: [step('s-mix', 'Mix.', { input_line_ids: [id] })],
        }),
      );
    const change = onlyChange(uses('l-1'), uses('l-1'), uses('l-2'));
    expect([change.base, change.current]).toEqual([
      'Mix. Uses: 100 g sugar (ingredient 1)',
      'Mix. Uses: 100 g sugar (ingredient 2)',
    ]);
  });

  it('shows the stored amount of a line saved without text', () => {
    const { base, current } = onlyChange(
      withLine({ quantity_text: null, quantity: 100 }),
      withLine({ quantity_text: null, quantity: 100 }),
      withLine({ quantity_text: null, quantity: 150 }),
    );
    expect([base, current]).toEqual(['100 g sugar', '150 g sugar']);
  });

  it('lists nothing for a difference in form only', () => {
    const base = draftOf(
      drizzle({
        lines: [
          line('l-flour', 'flour', { unit: 'handful', quantity_text: '2', quantity: 2 }),
          line('l-sugar', 'sugar'),
          line('l-cake', '', sponge),
        ],
        steps: [
          step('s-mix', 'Mix.'),
          step('s-bake', 'Bake.', {
            duration_s: 600,
            temperature: 180,
            temperature_unit: 'C',
            input_line_ids: ['l-flour', 'l-sugar'],
          }),
        ],
      }),
    );
    const [flour, sugar, cake] = base.lines;
    const [mix, bake] = base.steps;
    const mine: RecipeDraft = {
      ...base,
      lines: [
        { ...flour!, quantityText: ' 2 ', unit: 'handful ' },
        { ...sugar!, groupLabel: ' ', prepNote: ' ' },
        // Named when picked; a size left from an ingredient is not sent for a recipe.
        { ...cake!, item: { ...cake!.item!, name: 'Sponge' }, itemSize: 'l' },
      ],
      steps: [
        // The unit of a temperature not given means nothing.
        { ...mix!, text: ' Mix. ', temperatureUnit: 'F' },
        {
          ...bake!,
          duration: '10.0',
          temperature: '180,0 ',
          inputLineKeys: [...bake!.inputLineKeys].reverse(), // unticked and ticked again
          portions: { 'l-flour': ' ' },
        },
      ],
    };
    expect(changedFields(base, mine, base, NAMES)).toEqual([]);
  });

  it('does not list a step because the lines it uses moved', () => {
    const base = draftOf(
      drizzle({ steps: [step('s-mix', 'Mix.', { input_line_ids: ['l-sugar'] })] }),
    );
    const mine = { ...base, lines: [...base.lines].reverse() };
    expect(changedFields(base, mine, base).map((c) => c.key)).toEqual(['lines.order']);
  });

  it('does not list a step because a line it uses changed', () => {
    const uses = { steps: [step('s-mix', 'Mix.', { input_line_ids: ['l-sugar'] })] };
    const base = draftOf(drizzle(uses));
    const current = draftOf(
      drizzle({
        ...uses,
        lines: [drizzle().lines[0]!, line('l-sugar', 'sugar', { quantity_text: '150 g' })],
      }),
    );
    expect(changedFields(base, base, current).map((c) => c.key)).toEqual(['lines.l-sugar']);
  });
});

describe('revisionConflict', () => {
  it('reads the recipe as it is now from a 409 revision_changed', () => {
    const current = drizzle({ revision: 3 });
    const error = {
      status: 409,
      info: { detail: 'changed', code: 'revision_changed', current },
    };
    expect(revisionConflict(error)).toBe(current);
  });

  it('is null for any other failure', () => {
    expect(revisionConflict({ status: 409, info: { detail: 'a cycle' } })).toBeNull();
    expect(revisionConflict({ status: 422, info: { detail: [] } })).toBeNull();
    expect(revisionConflict(new TypeError('Failed to fetch'))).toBeNull();
    expect(revisionConflict(undefined)).toBeNull();
  });
});

describe('overwriteRequest', () => {
  it('sends my edit expecting the revision now on the server', () => {
    const base = draftOf(drizzle());
    const mine: RecipeDraft = { ...base, title: 'Lemon drizzle loaf' };
    const body = overwriteRequest(mine, drizzle({ revision: 3 }));
    expect(body.title).toBe('Lemon drizzle loaf');
    expect(body.expected_revision).toBe(3);
    expect(body.lines.map((l) => l.id)).toEqual(['l-flour', 'l-sugar']);
  });

  it('sends a line or step the server has since removed as a new one', () => {
    const base = draftOf(drizzle());
    // The PC removed the sugar line and the bake step; the phone kept both.
    const current = drizzle({
      revision: 2,
      lines: [line('l-flour', 'flour', { quantity_text: '200 g' })],
      steps: [step('s-mix', 'Mix.')],
    });
    const body = overwriteRequest(base, current);
    expect(body.lines.map((l) => [l.id, l.quantity_text])).toEqual([
      ['l-flour', '200 g'],
      [undefined, '100 g'],
    ]);
    expect(body.steps.map((s) => [s.id, s.text])).toEqual([
      ['s-mix', 'Mix.'],
      [undefined, 'Bake.'],
    ]);
  });
});

describe('droppedPhotos', () => {
  const photo = (id: string) => ({ id, url: `/p/${id}`, caption: null });
  it('counts the photos of the server’s steps the edit leaves out', () => {
    const mine = draftOf(drizzle()); // steps s-mix and s-bake
    // The PC gave s-bake a photo and added s-glaze with two: only s-glaze's two are dropped.
    const current = drizzle({
      steps: [
        step('s-mix', 'Mix.'),
        step('s-bake', 'Bake.', { photos: [photo('p1')] }),
        step('s-glaze', 'Glaze.', { photos: [photo('p2'), photo('p3')] }),
      ],
    });
    expect(droppedPhotos(mine, current)).toBe(2);
    expect(droppedPhotos(mine, drizzle())).toBe(0);
  });
});

describe('a draft from before extra yields (#258)', () => {
  it('lists no change to extra yields, which saving it leaves alone', () => {
    const base = draftOf(drizzle());
    const { extraYields: _, ...mine } = base;
    const current = draftOf(
      drizzle({
        revision: 3,
        extra_yields: [{ quantity: 12, unit: 'slices', note: null, tin: null }],
      }),
    );
    expect(changedFields(base, mine as RecipeDraft, current).map((c) => c.key)).not.toContain(
      'extraYields',
    );
    // A draft that has them does list the server's change.
    expect(changedFields(base, base, current).map((c) => c.key)).toContain('extraYields');
  });
});
