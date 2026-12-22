import { describe, expect, it } from 'vitest';
import type {
  LineOut,
  LineReplace,
  RecipeOut,
  StepOut,
  StepReplace,
} from '../api/generated/recipeasy.schemas';
import { changedFields, droppedPhotos, overwriteRequest, revisionConflict } from './conflict';
import { draftFromRecipe, emptyLine, type RecipeDraft } from './draft';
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

    expect(changedFields(base, mine, current)).toMatchObject([
      {
        key: 'title',
        label: 'Title',
        base: 'Lemon drizzle',
        mine: 'Lemon drizzle loaf',
        current: 'Lemon drizzle',
      },
      { key: 'notes', label: 'Notes', base: '', mine: '', current: 'Glaze while warm.' },
      {
        key: 'lines.l-sugar',
        label: 'Ingredient: sugar',
        base: '100 g sugar',
        mine: '200 g sugar',
        current: '150 g sugar',
      },
    ]);
  });

  it('matches lines and steps by stored id, so a reordered one is no change', () => {
    const base = draftOf(drizzle());
    const mine: RecipeDraft = {
      ...base,
      lines: [...base.lines].reverse(),
      steps: [...base.steps].reverse(),
    };
    expect(changedFields(base, mine, base)).toEqual([]);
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

    expect(changedFields(base, mine, current)).toMatchObject([
      {
        key: 'lines.l-flour',
        label: 'Ingredient: flour',
        base: '200 g flour',
        mine: null,
        current: '200 g flour',
      },
      {
        key: `lines.${zest.key}`,
        label: 'Ingredient: (none picked)',
        base: null,
        mine: '1 (none picked), zest of a lemon',
        current: null,
      },
      {
        key: 'lines.l-salt',
        label: 'Ingredient: salt',
        base: null,
        mine: null,
        current: 'a pinch salt',
      },
      {
        key: 'steps.s-bake',
        label: 'Step: Bake.',
        base: 'Bake. (45 min)',
        mine: 'Bake. (45 min)',
        current: null,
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
    expect(changedFields(base, mine, current)).toMatchObject([
      { key: 'workTime', label: 'Work time (min)', base: '15', mine: '20', current: '15' },
      { key: 'tags', label: 'Tags', base: 'Cake', mine: 'Cake, Teatime', current: 'Cake, Teatime' },
    ]);
  });
});

/** One saved field as it was, and as the server has it now. */
type Change<T> = [was: Partial<T>, now: Partial<T>];

const cakeLine = { ingredient_id: null, ingredient_name: null, sub_recipe_id: 'r-sponge' };

// Each field a save sends for a line or step, but for its id. A new one is a type error here until
// it has a change, which the tests below then expect the conflict view to list and to show.
const LINE_CHANGES: Record<Exclude<keyof LineReplace, 'id'>, Change<LineOut>> = {
  group_label: [{}, { group_label: 'Glaze' }],
  quantity_text: [{}, { quantity_text: '150 g', quantity: 150 }],
  quantity: [
    { quantity_text: 'a few', quantity: 3 },
    { quantity_text: 'a few', quantity: 4 },
  ],
  unit: [
    { quantity_text: '2 cups', quantity: 2, unit: 'cup' },
    { quantity_text: '2 cups', quantity: 2, unit: 'uk cup' },
  ],
  item_size: [{ item_size: 'm' }, { item_size: 'l' }],
  ingredient_id: [{}, { ingredient_id: 'i-honey', ingredient_name: 'honey' }],
  sub_recipe_id: [cakeLine, { ...cakeLine, sub_recipe_id: 'r-icing' }],
  sub_recipe_variant_id: [cakeLine, { ...cakeLine, sub_recipe_variant_id: 'v-lime' }],
  optional: [{}, { optional: true }],
  prep_note: [{}, { prep_note: 'sifted' }],
};
const half = { kind: 'fraction', value: 0.5, text: '½' } as const;
const STEP_CHANGES: Record<Exclude<keyof StepReplace, 'id'>, Change<StepOut>> = {
  text: [{}, { text: 'Bake until golden.' }],
  duration_s: [{}, { duration_s: 600 }],
  temperature: [{}, { temperature: 180, temperature_unit: 'C' }],
  temperature_unit: [
    { temperature: 180, temperature_unit: 'C' },
    { temperature: 180, temperature_unit: 'F' },
  ],
  input_lines: [{}, { input_line_ids: ['l-sugar'] }],
  input_steps: [{}, { input_step_ids: ['s-mix'] }],
  portions: [
    { input_line_ids: ['l-sugar'] },
    { input_line_ids: ['l-sugar'], portions: { 'l-sugar': half } },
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
    draftOf(drizzle({ steps: [step('s-mix', 'Mix.'), step('s-bake', 'Bake.', fields)] }));

  /** The one change listed, which must show the server's version as another than the base's. */
  function onlyChange(base: RecipeDraft, current: RecipeDraft) {
    const changes = changedFields(base, base, current, NAMES);
    expect(changes).toHaveLength(1);
    const change = changes[0]!;
    expect(change).toMatchObject({ mineChanged: false, currentChanged: true });
    expect(change.current).not.toBe(change.base);
    return change;
  }

  it.each(Object.entries(LINE_CHANGES))('lists a line whose %s changed', (_, [was, now]) => {
    expect(onlyChange(withLine(was), withLine(now)).key).toBe('lines.l-sugar');
  });

  it.each(Object.entries(STEP_CHANGES))('lists a step whose %s changed', (_, [was, now]) => {
    expect(onlyChange(withStep(was), withStep(now)).key).toBe('steps.s-bake');
  });

  it('says in words a line’s size, variant and unit, and what a step uses', () => {
    const words = (field: keyof typeof LINE_CHANGES) => {
      const [was, now] = LINE_CHANGES[field];
      const { base, current } = onlyChange(withLine(was), withLine(now));
      return [base, current];
    };
    expect(words('item_size')).toEqual(['100 g sugar (size medium)', '100 g sugar (size large)']);
    expect(words('sub_recipe_variant_id')).toEqual(['100 g Sponge', '100 g Sponge (variant Lime)']);
    expect(words('unit')).toEqual([
      '2 cups sugar (saved as 2 cup)',
      '2 cups sugar (saved as 2 uk cup)',
    ]);
    expect(
      onlyChange(
        withStep({ input_line_ids: ['l-sugar'] }),
        withStep({
          input_line_ids: ['l-sugar'],
          input_step_ids: ['s-mix'],
          portions: { 's-mix': half },
        }),
      ),
    ).toMatchObject({
      base: 'Bake. Uses: 100 g sugar',
      current: 'Bake. Uses: 100 g sugar; ½ of step 1 (Mix.)',
    });
  });

  it('shows the stored amount of a line saved without text', () => {
    const { base, current } = onlyChange(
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
          line('l-cake', '', cakeLine),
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
        // Moved, so the steps' inputs are at other positions in the request.
        { ...sugar!, groupLabel: ' ', prepNote: ' ' },
        { ...flour!, quantityText: ' 2 ', unit: 'handful ' },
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
