import { describe, expect, it } from 'vitest';
import type { LineOut, RecipeOut, StepOut } from '../api/generated/recipeasy.schemas';
import {
  draftFromRecipe,
  emptyLine,
  emptyStep,
  emptyTag,
  insertStep,
  moveItem,
  removeLine,
  removeStep,
  type RecipeDraft,
  type StepDraft,
} from '../recipe-form/draft';
import {
  diffToOperations,
  draftFromResolved,
  type DiffInput,
  type Operation,
  rescaledLines,
  followOf,
  tagsNeedingIds,
  variantErrorsToForm,
} from './patch';
import { bringBack } from './rows';
import { lineOut, recipeOut, stepOut, tagOut } from '../test/builders';

function line(id: string, ingredient: string, overrides: Partial<LineOut> = {}): LineOut {
  return lineOut({
    id,
    quantity_text: '100 g',
    quantity: 100,
    unit: 'g',
    ingredient_id: `i-${ingredient}`,
    ingredient_name: ingredient,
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

/**
 * An invented hazelnut shortbread: 200 g flour, 100 g butter, 50 g sugar, a lemon-curd sub-recipe
 * line; creaming uses butter and sugar, baking uses the flour and the creaming step.
 */
function shortbread(): RecipeOut {
  return recipeOut({
    id: 'r-shortbread',
    title: 'Hazelnut shortbread',
    description: 'Short and nutty.',
    yield_quantity: 16,
    yield_unit: 'fingers',
    work_time_s: 1200,
    total_time_s: 3600,
    complexity: 3,
    tin_size: '20 cm square',
    servings_low: 8,
    servings_high: 16,
    measured_weight_g: 450,
    tags: [tagOut({ id: 't-biscuit', name: 'Biscuit', kind: 'type' })],
    created_at: '2026-12-01T10:00:00Z',
    updated_at: '2026-12-01T10:00:00Z',
    revision: 1,
    lines: [
      line('l-flour', 'flour', { quantity_text: '200 g', quantity: 200 }),
      line('l-butter', 'butter', { prep_note: 'soft' }),
      line('l-sugar', 'sugar', { quantity_text: '50 g', quantity: 50 }),
      line('l-curd', 'curd', {
        quantity_text: '1',
        quantity: 1,
        unit: 'x',
        ingredient_id: null,
        ingredient_name: null,
        sub_recipe_id: 'r-curd',
      }),
    ],
    steps: [
      step('s-cream', 'Cream the butter and sugar.', { input_line_ids: ['l-butter', 'l-sugar'] }),
      step('s-bake', 'Fold in the flour; bake.', {
        duration_s: 1500,
        temperature: 160,
        temperature_unit: 'C',
        input_line_ids: ['l-flour'],
        input_step_ids: ['s-cream'],
      }),
    ],
  });
}

const titles = new Map([
  ['r-curd', 'Lemon curd'],
  ['r-jam', 'Raspberry jam'],
]);

/** The editor's starting point for a new variant: the base in the form. */
function baseDraft(): RecipeDraft {
  return draftFromRecipe(shortbread(), titles);
}

/** Ids handed out in order, as the page's uuid minting would. */
function minter() {
  let count = 0;
  return () => {
    count += 1;
    return `n${count}`;
  };
}

function diff(draft: RecipeDraft, overrides: Partial<DiffInput> = {}) {
  return diffToOperations({
    base: shortbread(),
    initial: baseDraft(),
    draft,
    previous: [],
    stale: new Set(),
    keep: [],
    tagIds: new Map([['t-biscuit', 't-biscuit']]),
    mintId: minter(),
    ...overrides,
  });
}

const editLine = (
  draft: RecipeDraft,
  key: string,
  patch: Partial<RecipeDraft['lines'][number]>,
) => ({
  ...draft,
  lines: draft.lines.map((l) => (l.key === key ? { ...l, ...patch } : l)),
});
const editStep = (
  draft: RecipeDraft,
  key: string,
  patch: Partial<RecipeDraft['steps'][number]>,
) => ({
  ...draft,
  steps: draft.steps.map((s) => (s.key === key ? { ...s, ...patch } : s)),
});

describe('diffToOperations on a new variant', () => {
  it('makes no operation for an unchanged form', () => {
    expect(diff(baseDraft())).toMatchObject({ operations: [], origins: [], inexpressible: [] });
  });

  it('replaces a line whose amount changed, letting the server read the new text', () => {
    const draft = editLine(baseDraft(), 'l-butter', { quantityText: '120 g' });
    expect(diff(draft).operations).toEqual([
      {
        op: 'replace_line',
        line_id: 'l-butter',
        // No quantity: the text changed, so the server reads 120 from it. Nulls and false are left out.
        line: { quantity_text: '120 g', unit: 'g', ingredient_id: 'i-butter', prep_note: 'soft' },
      },
    ]);
  });

  it('keeps the stored quantity in a replaced line whose amount text is unchanged', () => {
    const draft = editLine(baseDraft(), 'l-sugar', { prepNote: 'caster', optional: true });
    expect(diff(draft).operations).toEqual([
      {
        op: 'replace_line',
        line_id: 'l-sugar',
        line: {
          quantity_text: '50 g',
          quantity: 50,
          unit: 'g',
          ingredient_id: 'i-sugar',
          optional: true,
          prep_note: 'caster',
        },
      },
    ]);
  });

  it('swaps the ingredient of a line, as a replacement keeping the line id', () => {
    const draft = editLine(baseDraft(), 'l-butter', {
      item: { kind: 'ingredient', id: 'i-margarine', name: 'margarine' },
    });
    expect(diff(draft).operations).toEqual([
      {
        op: 'replace_line',
        line_id: 'l-butter',
        line: {
          quantity_text: '100 g',
          quantity: 100,
          unit: 'g',
          ingredient_id: 'i-margarine',
          prep_note: 'soft',
        },
      },
    ]);
  });

  it('removes a line without replacing the steps that lose it as an input', () => {
    // remove_line drops the step input itself, so the creaming step needs no replace_step.
    const draft = removeLine(baseDraft(), 'l-sugar');
    expect(diff(draft)).toMatchObject({
      operations: [{ op: 'remove_line', line_id: 'l-sugar' }],
      origins: ['lines.l-sugar'],
      inexpressible: [],
    });
  });

  it('adds lines after the line before them, with minted ids; first goes after null', () => {
    const start = baseDraft();
    const nibs = {
      ...emptyLine(),
      quantityText: '30 g',
      unit: 'g',
      item: { kind: 'ingredient' as const, id: 'i-nibs', name: 'nibs' },
    };
    const zest = {
      ...emptyLine(),
      quantityText: '1',
      unit: 'piece',
      item: { kind: 'ingredient' as const, id: 'i-zest', name: 'zest' },
    };
    const salt = {
      ...emptyLine(),
      item: { kind: 'ingredient' as const, id: 'i-salt', name: 'salt' },
    };
    const lines = [salt, start.lines[0]!, nibs, zest, ...start.lines.slice(1)];
    const result = diff({ ...start, lines });
    expect(result.operations).toEqual([
      { op: 'add_line', after_line_id: null, line: { id: 'n1', ingredient_id: 'i-salt' } },
      {
        op: 'add_line',
        after_line_id: 'l-flour',
        line: { id: 'n2', quantity_text: '30 g', unit: 'g', ingredient_id: 'i-nibs' },
      },
      {
        op: 'add_line',
        after_line_id: 'n2',
        line: { id: 'n3', quantity_text: '1', unit: 'piece', ingredient_id: 'i-zest' },
      },
    ]);
    expect(result.origins).toEqual([`lines.${salt.key}`, `lines.${nibs.key}`, `lines.${zest.key}`]);
  });

  it('cannot express moving the base lines: no operation, but it says so', () => {
    const draft = { ...baseDraft(), lines: moveItem(baseDraft().lines, 0, 1) };
    expect(diff(draft)).toMatchObject({
      operations: [],
      origins: [],
      inexpressible: ['line_order'],
    });
  });

  it('can place an added line anywhere among the base lines', () => {
    const start = baseDraft();
    const nibs = {
      ...emptyLine(),
      item: { kind: 'ingredient' as const, id: 'i-nibs', name: 'nibs' },
    };
    // Added at the end, then moved up above the curd: base order unchanged.
    const lines = moveItem([...start.lines, nibs], 4, -1);
    expect(diff({ ...start, lines })).toMatchObject({
      operations: [
        { op: 'add_line', after_line_id: 'l-sugar', line: { id: 'n1', ingredient_id: 'i-nibs' } },
      ],
      origins: [`lines.${nibs.key}`],
      inexpressible: [],
    });
  });

  it('replaces a step whose text changed, with every field and its inputs by id', () => {
    const draft = editStep(baseDraft(), 's-bake', { text: 'Fold in the flour; bake 25 min.' });
    expect(diff(draft).operations).toEqual([
      {
        op: 'replace_step',
        step_id: 's-bake',
        step: {
          text: 'Fold in the flour; bake 25 min.',
          duration_s: 1500,
          temperature: 160,
          temperature_unit: 'C',
          input_line_ids: ['l-flour'],
          input_step_ids: ['s-cream'],
        },
      },
    ]);
  });

  it('ignores the order inputs were ticked in', () => {
    const draft = editStep(baseDraft(), 's-cream', { inputLineKeys: ['l-sugar', 'l-butter'] });
    expect(diff(draft).operations).toEqual([]);
  });

  it('adds a step using an added line, after the line operations', () => {
    const start = baseDraft();
    const nibs = {
      ...emptyLine(),
      item: { kind: 'ingredient' as const, id: 'i-nibs', name: 'nibs' },
    };
    const sprinkle = {
      ...emptyStep(),
      text: 'Sprinkle with nibs.',
      duration: '1',
      inputLineKeys: [nibs.key],
      inputStepKeys: ['s-bake'],
    };
    const result = diff({
      ...start,
      lines: [...start.lines, nibs],
      steps: [...start.steps, sprinkle],
    });
    expect(result.operations).toEqual([
      { op: 'add_line', after_line_id: 'l-curd', line: { id: 'n1', ingredient_id: 'i-nibs' } },
      {
        op: 'add_step',
        after_step_id: 's-bake',
        step: {
          id: 'n2',
          text: 'Sprinkle with nibs.',
          duration_s: 60,
          input_line_ids: ['n1'],
          input_step_ids: ['s-bake'],
        },
      },
    ]);
    expect(result.origins).toEqual([`lines.${nibs.key}`, `steps.${sprinkle.key}`]);
  });

  it('removes a step without replacing later steps that lose it as an input', () => {
    expect(diff(removeStep(baseDraft(), 's-cream')).operations).toEqual([
      { op: 'remove_step', step_id: 's-cream' },
    ]);
  });

  it('cannot express moving the base steps', () => {
    const draft = { ...baseDraft(), steps: moveItem(baseDraft().steps, 0, 1) };
    expect(diff(draft).inexpressible).toEqual(['step_order']);
  });

  describe('inserting a step', () => {
    /** The draft with a step inserted at `index`, its text typed (and any other fields). */
    function inserted(draft: RecipeDraft, index: number, fields: Partial<StepDraft>) {
      const next = insertStep(draft, index);
      return editStep(next, next.steps[index]!.key, fields);
    }

    it('adds a step inserted before the first one after no step (null)', () => {
      const draft = inserted(baseDraft(), 0, { text: 'Toast the hazelnuts.' });
      expect(diff(draft)).toMatchObject({
        operations: [
          { op: 'add_step', after_step_id: null, step: { id: 'n1', text: 'Toast the hazelnuts.' } },
        ],
        inexpressible: [],
      });
    });

    it('adds a step inserted between two after the base step before it', () => {
      const draft = inserted(baseDraft(), 1, { text: 'Chill the dough.' });
      expect(diff(draft).operations).toEqual([
        { op: 'add_step', after_step_id: 's-cream', step: { id: 'n1', text: 'Chill the dough.' } },
      ]);
    });

    it('chains two steps inserted one after the other: the second follows the first', () => {
      // Between creaming and baking: chill (n1), then roll (n2), which uses the chilled dough.
      let draft = inserted(baseDraft(), 1, { text: 'Chill the dough.' });
      const chill = draft.steps[1]!.key;
      draft = inserted(draft, 2, { text: 'Roll out.', inputStepKeys: [chill] });

      expect(draft.steps.map((s) => s.text)).toEqual([
        'Cream the butter and sugar.',
        'Chill the dough.',
        'Roll out.',
        'Fold in the flour; bake.',
      ]);
      expect(diff(draft)).toMatchObject({
        operations: [
          {
            op: 'add_step',
            after_step_id: 's-cream',
            step: { id: 'n1', text: 'Chill the dough.' },
          },
          {
            op: 'add_step',
            after_step_id: 'n1',
            step: { id: 'n2', text: 'Roll out.', input_step_ids: ['n1'] },
          },
        ],
        inexpressible: [],
      });
    });

    it('chains a step inserted before another one just inserted first', () => {
      // Toast first (n1 after nothing), then a step put before it: it goes first, toast follows it.
      let draft = inserted(baseDraft(), 0, { text: 'Toast the hazelnuts.' });
      draft = inserted(draft, 0, { text: 'Heat the oven.' });
      expect(diff(draft).operations).toEqual([
        { op: 'add_step', after_step_id: null, step: { id: 'n1', text: 'Heat the oven.' } },
        { op: 'add_step', after_step_id: 'n1', step: { id: 'n2', text: 'Toast the hazelnuts.' } },
      ]);
    });

    it('places an added step by where it is moved to, the base steps keeping their order', () => {
      // Added at the end, then moved up twice: it is now first.
      const start = baseDraft();
      const dust = { ...emptyStep(), text: 'Dust the tin.' };
      let steps = [...start.steps, dust];
      steps = moveItem(steps, 2, -1);
      expect(diff({ ...start, steps })).toMatchObject({
        operations: [
          { op: 'add_step', after_step_id: 's-cream', step: { id: 'n1', text: 'Dust the tin.' } },
        ],
        inexpressible: [],
      });
      steps = moveItem(steps, 1, -1);
      expect(diff({ ...start, steps })).toMatchObject({
        operations: [
          { op: 'add_step', after_step_id: null, step: { id: 'n1', text: 'Dust the tin.' } },
        ],
        inexpressible: [],
      });
    });

    it('re-anchors a stored added step when a step is inserted before it', () => {
      const ops: Operation[] = [
        { op: 'add_step', after_step_id: 's-bake', step: { id: 'a-dust', text: 'Dust.' } },
      ];
      const base = shortbread();
      const resolved: RecipeOut = { ...base, steps: [...base.steps, step('a-dust', 'Dust.')] };
      const initial = draftFromResolved(resolved, titles, {
        base,
        operations: ops,
        stale: new Set(),
      });

      // Between baking and dusting: cool (n1), after baking; dusting, untouched, now follows it.
      const draft = inserted(initial, 2, { text: 'Cool.' });

      expect(diff(draft, { initial, previous: ops }).operations).toEqual([
        { op: 'add_step', after_step_id: 's-bake', step: { id: 'n1', text: 'Cool.' } },
        { op: 'add_step', after_step_id: 'n1', step: { id: 'a-dust', text: 'Dust.' } },
      ]);
    });
  });

  it('removes a base tag and adds a tag by the id the page found for it', () => {
    const start = baseDraft();
    const vegan = { ...emptyTag(), name: 'Vegan', kind: 'other' as const };
    const result = diff({ ...start, tags: [vegan] }, { tagIds: new Map([[vegan.key, 't-vegan']]) });
    expect(result.operations).toEqual([
      { op: 'remove_tag', tag_id: 't-biscuit' },
      { op: 'add_tag', tag_id: 't-vegan' },
    ]);
    expect(result.origins).toEqual(['tags', 'tags']);
  });

  it('makes nothing of a tag retyped to the name of one the base has', () => {
    const start = baseDraft();
    const again = { ...emptyTag(), name: 'biscuit' };
    const result = diff(
      { ...start, tags: [again] },
      { tagIds: new Map([[again.key, 't-biscuit']]) },
    );
    expect(result.operations).toEqual([]);
  });

  it('overrides only the times and complexity that differ, a cleared one as null', () => {
    // 20 min -> 30 min of work: 1800 s; complexity cleared; total time unchanged.
    const draft = { ...baseDraft(), workTime: '30', complexity: '' };
    expect(diff(draft)).toMatchObject({
      operations: [{ op: 'set_meta', work_time_s: 1800, complexity: null }],
      origins: ['meta'],
      inexpressible: [],
    });
  });

  it('switches a sub-recipe line to a variant of its sub-recipe', () => {
    const start = baseDraft();
    const curd = start.lines[3]!;
    const draft = editLine(start, 'l-curd', { item: { ...curd.item!, variantId: 'v-lime' } });
    expect(diff(draft).operations).toEqual([
      { op: 'switch_sub_variant', line_id: 'l-curd', variant_id: 'v-lime' },
    ]);
  });

  it('replaces a line picking another sub-recipe, then switches it to that one’s variant', () => {
    const draft = editLine(baseDraft(), 'l-curd', {
      item: { kind: 'recipe', id: 'r-jam', name: 'Raspberry jam', variantId: 'v-seedless' },
    });
    expect(diff(draft).operations).toEqual([
      {
        op: 'replace_line',
        line_id: 'l-curd',
        line: { quantity_text: '1', quantity: 1, unit: 'x', sub_recipe_id: 'r-jam' },
      },
      { op: 'switch_sub_variant', line_id: 'l-curd', variant_id: 'v-seedless' },
    ]);
  });

  it('needs no switch when another sub-recipe is picked without a variant', () => {
    // replace_line drops the variant itself when the sub-recipe changes.
    const draft = editLine(baseDraft(), 'l-curd', {
      item: { kind: 'recipe', id: 'r-jam', name: 'Raspberry jam' },
    });
    expect(diff(draft).operations.map((op) => op.op)).toEqual(['replace_line']);
  });

  it('switches an added sub-recipe line to its variant after adding it', () => {
    const start = baseDraft();
    const jam = {
      ...emptyLine(),
      quantityText: '½',
      unit: 'x',
      item: {
        kind: 'recipe' as const,
        id: 'r-jam',
        name: 'Raspberry jam',
        variantId: 'v-seedless',
      },
    };
    expect(diff({ ...start, lines: [...start.lines, jam] }).operations).toEqual([
      {
        op: 'add_line',
        after_line_id: 'l-curd',
        line: { id: 'n1', quantity_text: '½', unit: 'x', sub_recipe_id: 'r-jam' },
      },
      { op: 'switch_sub_variant', line_id: 'n1', variant_id: 'v-seedless' },
    ]);
  });

  it('reports a change it cannot express: title, description, yield, tin size, source, notes', () => {
    const draft = {
      ...baseDraft(),
      title: 'Vegan shortbread',
      description: '',
      yieldQuantity: '20',
      tinSize: '23 cm',
      source: 'A friend',
      notes: 'Freezes well.',
    };
    expect(diff(draft)).toMatchObject({
      operations: [],
      origins: [],
      inexpressible: ['title', 'description', 'yield', 'tin_size', 'source', 'notes'],
    });
  });

  it('orders operations: lines (removals first), steps (removals first), tags, metadata', () => {
    const start = baseDraft();
    let draft = removeLine(start, 'l-sugar');
    draft = removeStep(draft, 's-cream');
    draft = editLine(draft, 'l-flour', { quantityText: '220 g' });
    draft = editStep(draft, 's-bake', { text: 'Bake.' });
    draft = { ...draft, tags: [], workTime: '25' };
    expect(diff(draft).operations.map((op) => op.op)).toEqual([
      'remove_line',
      'replace_line',
      'remove_step',
      'replace_step',
      'remove_tag',
      'set_meta',
    ]);
  });
});

/** A stored vegan variant of the shortbread, as the API returns it. */
const veganOps: Operation[] = [
  {
    op: 'replace_line',
    line_id: 'l-butter',
    line: { quantity_text: '100 g', quantity: 100, unit: 'g', ingredient_id: 'i-margarine' },
  },
  { op: 'rescale_line', line_id: 'l-sugar', factor: 0.5 },
  {
    op: 'add_line',
    after_line_id: 'l-flour',
    line: {
      id: 'a-oil',
      quantity_text: '1 tbsp',
      quantity: 1,
      unit: 'tbsp',
      ingredient_id: 'i-oil',
    },
  },
  { op: 'remove_tag', tag_id: 't-biscuit' },
  { op: 'set_meta', complexity: 3 },
];

/** The vegan variant resolved: what GET …/resolved gives for it. */
function veganResolved(): RecipeOut {
  const base = shortbread();
  return {
    ...base,
    tags: [],
    lines: [
      base.lines[0]!,
      line('a-oil', 'oil', { quantity_text: '1 tbsp', quantity: 1, unit: 'tbsp' }),
      line('l-butter', 'margarine', { prep_note: null }),
      // 50 g x 0.5: the quantity moves, the typed text stays.
      { ...base.lines[2]!, quantity: 25, normalised_quantity: 25, scaled_by: 0.5 },
      base.lines[3]!,
    ],
  };
}

/** The editor's starting point for the vegan variant. */
function veganInitial(): RecipeDraft {
  return draftFromResolved(veganResolved(), titles, {
    base: shortbread(),
    operations: veganOps,
    stale: new Set(),
  });
}

function editDiff(draft: RecipeDraft, overrides: Partial<DiffInput> = {}) {
  return diff(draft, {
    initial: veganInitial(),
    previous: veganOps,
    ...overrides,
  });
}

describe('draftFromResolved', () => {
  it('takes a rescaled line’s quantity back to the one its typed text gives', () => {
    const draft = veganInitial();
    const sugar = draft.lines.find((l) => l.key === 'l-sugar')!;
    // The base's 50 g, which "50 g" reads as (not 25 / 0.5, which float noise can move).
    expect(sugar.known).toEqual({ quantityText: '50 g', quantity: 50, unit: 'g' });
    expect(draft.lines.map((l) => l.key)).toEqual([
      'l-flour',
      'a-oil',
      'l-butter',
      'l-sugar',
      'l-curd',
    ]);
  });
});

describe('rescaledLines', () => {
  it('multiplies the factors of each line’s rescales, skipping stale ones', () => {
    const ops: Operation[] = [
      { op: 'rescale_line', line_id: 'l-sugar', factor: 0.5 },
      { op: 'rescale_line', line_id: 'l-flour', factor: 3 },
      { op: 'rescale_line', line_id: 'l-sugar', factor: 3 },
    ];
    expect(rescaledLines(ops, new Set([1]))).toEqual(new Map([['l-sugar', 1.5]]));
  });
});

describe('diffToOperations on an existing variant', () => {
  it('sends back exactly what was stored when nothing changed', () => {
    const initial = veganInitial();
    expect(editDiff(initial).operations).toEqual(veganOps);
  });

  it('rebuilds only the touched line, keeping its rescale when its amount text is unchanged', () => {
    const initial = veganInitial();
    const draft = editLine(initial, 'l-sugar', { prepNote: 'golden' });
    // Operations follow the form's order: the oil line, then butter, then sugar.
    expect(editDiff(draft).operations).toEqual([
      veganOps[2],
      veganOps[0],
      {
        op: 'replace_line',
        line_id: 'l-sugar',
        line: {
          quantity_text: '50 g',
          quantity: 50,
          unit: 'g',
          ingredient_id: 'i-sugar',
          prep_note: 'golden',
        },
      },
      veganOps[1], // after the replacement, so it still halves the sugar
      veganOps[3],
      veganOps[4],
    ]);
  });

  it('drops a rescale once the amount is retyped', () => {
    const initial = veganInitial();
    const draft = editLine(initial, 'l-sugar', { quantityText: '30 g' });
    expect(editDiff(draft).operations).toContainEqual({
      op: 'replace_line',
      line_id: 'l-sugar',
      line: { quantity_text: '30 g', unit: 'g', ingredient_id: 'i-sugar' },
    });
    expect(editDiff(draft).operations).not.toContainEqual(veganOps[1]);
  });

  it('drops the replacement of a line changed back to the base', () => {
    const initial = veganInitial();
    const draft = editLine(initial, 'l-butter', {
      item: { kind: 'ingredient', id: 'i-butter', name: 'butter' },
      prepNote: 'soft',
    });
    expect(editDiff(draft).operations).toEqual([
      veganOps[2],
      veganOps[1],
      veganOps[3],
      veganOps[4],
    ]);
  });

  it('re-anchors an added line whose line before it was removed', () => {
    const initial = veganInitial();
    const draft = removeLine(initial, 'l-flour');
    expect(editDiff(draft).operations.slice(0, 3)).toEqual([
      { op: 'remove_line', line_id: 'l-flour' },
      // Its stored body is kept as is; only the anchor moves.
      { ...veganOps[2], after_line_id: null },
      veganOps[0],
    ]);
  });

  it('rebuilds the metadata override from the base once a time is edited', () => {
    const initial = veganInitial();
    // Complexity 3 equals the base's, so only the new work time is overridden.
    const draft = { ...initial, workTime: '25' };
    expect(editDiff(draft).operations.at(-1)).toEqual({ op: 'set_meta', work_time_s: 1500 });
  });

  it('keeps the stale operations it is told to keep, at the end, and never carries one twice', () => {
    const gone: Operation = { op: 'remove_line', line_id: 'l-gone' };
    const switchGone: Operation = {
      op: 'switch_sub_variant',
      line_id: 'l-curd',
      variant_id: 'v-deleted',
    };
    const previous = [...veganOps, gone, switchGone];
    const initial = veganInitial();
    const result = editDiff(initial, { previous, stale: new Set([5, 6]), keep: [gone] });
    expect(result.operations).toEqual([...veganOps, gone]);
    expect(result.origins.at(-1)).toBe('kept.0');
  });
});

describe('tagsNeedingIds', () => {
  it('lists the tags not already stored under their key with that name and kind', () => {
    const start = baseDraft();
    const vegan = { ...emptyTag(), name: 'Vegan', kind: 'other' as const };
    const renamed = { ...start.tags[0]!, name: 'Cookie' };
    const known = [tagOut({ id: 't-biscuit', name: 'Biscuit', kind: 'type' })];
    expect(tagsNeedingIds([vegan, start.tags[0]!], known)).toEqual({
      ids: new Map([['t-biscuit', 't-biscuit']]),
      missing: [vegan],
    });
    expect(tagsNeedingIds([renamed], known).missing).toEqual([renamed]);
  });
});

describe('variantErrorsToForm', () => {
  it('puts a 422 on an operation back on the line or step it came from, by its place in the form', () => {
    const draft = baseDraft();
    const origins = ['lines.l-sugar', 'steps.s-bake', 'tags', 'kept.0'];
    expect(
      variantErrorsToForm(
        [
          { loc: ['body', 'operations', 0, 'line', 'quantity_text'], msg: 'bad text', type: 'x' },
          { loc: ['body', 'operations', 1, 'step', 'input_line_ids', 0], msg: 'gone', type: 'x' },
          { loc: ['body', 'operations', 2, 'tag_id'], msg: 'no tag', type: 'x' },
          { loc: ['body', 'operations', 0, 'line_id'], msg: 'no line', type: 'x' },
          { loc: ['body', 'name'], msg: 'blank', type: 'x' },
        ],
        origins,
        draft,
      ),
    ).toEqual([
      { loc: ['body', 'lines', 2, 'quantity_text'], msg: 'bad text', type: 'x' },
      { loc: ['body', 'steps', 1, 'input_line_ids'], msg: 'gone', type: 'x' },
      { loc: ['body', 'tags'], msg: 'no tag', type: 'x' },
      { loc: ['body', 'lines', 2], msg: 'no line', type: 'x' },
      { loc: ['body', 'name'], msg: 'blank', type: 'x' },
    ]);
  });
});

describe('an amount stored before "1 lb 2 oz" was summed', () => {
  /** The shortbread with its sugar "1 lb 2 oz", stored as 1 lb. */
  const old = () => {
    const base = shortbread();
    return {
      ...base,
      lines: base.lines.map((l) =>
        l.id === 'l-sugar' ? { ...l, quantity_text: '1 lb 2 oz', quantity: 1, unit: 'lb' } : l,
      ),
    };
  };
  const initial = () => draftFromRecipe(old(), titles);
  const operations = (patch: Partial<RecipeDraft['lines'][number]>) =>
    diff(editLine(initial(), 'l-sugar', patch), { base: old(), initial: initial() }).operations;

  it('goes along as stored with another change to its line', () => {
    expect(operations({ prepNote: 'caster' })).toMatchObject([
      {
        op: 'replace_line',
        line: { quantity_text: '1 lb 2 oz', quantity: 1, prep_note: 'caster' },
      },
    ]);
  });

  it('is read again once typed again, though the text is the base’s', () => {
    expect(operations({ known: undefined })).toEqual([
      {
        op: 'replace_line',
        line_id: 'l-sugar',
        line: { quantity_text: '1 lb 2 oz', unit: 'lb', ingredient_id: 'i-sugar' },
      },
    ]);
    // Nor once the server has said what it reads: 1 2/16, not the 1 stored.
    const reading = { quantityText: '1 lb 2 oz', quantity: 1.125, unit: 'lb' };
    expect(operations({ known: undefined, reading })).toHaveLength(1);
  });

  it('is no change typed again where the base holds what the text reads to', () => {
    const summed = () => {
      const base = old();
      return {
        ...base,
        lines: base.lines.map((l) => (l.id === 'l-sugar' ? { ...l, quantity: 1.125 } : l)),
      };
    };
    const start = draftFromRecipe(summed(), titles);
    const typed = (patch: Partial<RecipeDraft['lines'][number]>) =>
      diff(editLine(start, 'l-sugar', { known: undefined, ...patch }), {
        base: summed(),
        initial: start,
      }).operations;
    const reading = { quantityText: '1 lb 2 oz', quantity: 1.125, unit: 'lb' };
    expect(typed({ reading })).toEqual([]);
    // A reading of other text, or in another unit, says nothing of this one.
    expect(typed({ reading: { ...reading, quantityText: '1 lb 3 oz' } })).toHaveLength(1);
    expect(typed({ reading: { ...reading, unit: 'kg' } })).toHaveLength(1);
    expect(typed({ reading, prepNote: 'caster' })).toMatchObject([
      { op: 'replace_line', line: { quantity: 1.125, prep_note: 'caster' } },
    ]);
  });
});

describe('review fixes', () => {
  it('makes no replacement for an amount typed back to the base’s text', () => {
    // The variant replaced the sugar with 30 g; the cook types the base's "50 g" back.
    const ops: Operation[] = [
      {
        op: 'replace_line',
        line_id: 'l-sugar',
        line: { quantity_text: '30 g', quantity: 30, unit: 'g', ingredient_id: 'i-sugar' },
      },
    ];
    const base = shortbread();
    const resolved = {
      ...base,
      lines: base.lines.map((l) =>
        l.id === 'l-sugar' ? { ...l, quantity_text: '30 g', quantity: 30 } : l,
      ),
    };
    const initial = draftFromResolved(resolved, titles, {
      base,
      operations: ops,
      stale: new Set(),
    });
    const draft = editLine(initial, 'l-sugar', { quantityText: '50 g' });
    expect(diff(draft, { initial, previous: ops }).operations).toEqual([]);
  });

  it('replaces with the base’s quantity a line whose amount text is the base’s', () => {
    const ops: Operation[] = [
      {
        op: 'replace_line',
        line_id: 'l-sugar',
        line: { quantity_text: '30 g', quantity: 30, unit: 'g', ingredient_id: 'i-sugar' },
      },
    ];
    const base = shortbread();
    const resolved = {
      ...base,
      lines: base.lines.map((l) =>
        l.id === 'l-sugar' ? { ...l, quantity_text: '30 g', quantity: 30 } : l,
      ),
    };
    const initial = draftFromResolved(resolved, titles, {
      base,
      operations: ops,
      stale: new Set(),
    });
    const draft = editLine(initial, 'l-sugar', { quantityText: '50 g', prepNote: 'golden' });
    expect(diff(draft, { initial, previous: ops }).operations).toEqual([
      {
        op: 'replace_line',
        line_id: 'l-sugar',
        line: {
          quantity_text: '50 g',
          quantity: 50,
          unit: 'g',
          ingredient_id: 'i-sugar',
          prep_note: 'golden',
        },
      },
    ]);
  });

  it('reports a kept broken operation aimed at a line or step the edits already change', () => {
    const kept: Operation[] = [
      { op: 'remove_line', line_id: 'l-butter' },
      { op: 'remove_step', step_id: 's-cream' },
      { op: 'remove_line', line_id: 'l-flour' },
    ];
    let draft = editLine(baseDraft(), 'l-butter', { quantityText: '120 g' });
    draft = removeStep(draft, 's-cream');
    expect(diff(draft, { keep: kept }).conflicts).toEqual([0, 1]);
  });

  it('lists the lines and steps the edits change, to leave them out of retargeting', () => {
    let draft = editLine(baseDraft(), 'l-butter', { quantityText: '120 g' });
    draft = removeLine(draft, 'l-sugar');
    draft = editStep(draft, 's-bake', { text: 'Bake.' });
    const result = diff(draft);
    expect(result.touched).toEqual(new Set(['l-butter', 'l-sugar', 's-bake']));
  });

  it('carries every stored operation on an untouched added line, and folds them once it is edited', () => {
    const ops: Operation[] = [
      {
        op: 'add_line',
        after_line_id: 'l-curd',
        line: { id: 'a-nib', quantity: 10, unit: 'g', ingredient_id: 'i-nibs' },
      },
      {
        op: 'replace_line',
        line_id: 'a-nib',
        line: { quantity_text: '20 g', quantity: 20, unit: 'g', ingredient_id: 'i-nibs' },
      },
      { op: 'add_step', after_step_id: 's-bake', step: { id: 'a-dust', text: 'Dust.' } },
      {
        op: 'replace_step',
        step_id: 'a-dust',
        step: { text: 'Dust with nibs.', input_line_ids: ['a-nib'] },
      },
    ];
    const base = shortbread();
    const resolved: RecipeOut = {
      ...base,
      lines: [
        ...base.lines,
        line('a-nib', 'nibs', { quantity_text: '20 g', quantity: 20, ingredient_id: 'i-nibs' }),
      ],
      steps: [...base.steps, step('a-dust', 'Dust with nibs.', { input_line_ids: ['a-nib'] })],
    };
    const initial = draftFromResolved(resolved, titles, {
      base,
      operations: ops,
      stale: new Set(),
    });
    // Something else edited, these two not: their four operations go back unchanged.
    const other = { ...initial, workTime: '25' };
    expect(diff(other, { initial, previous: ops }).operations).toEqual([
      ...ops.slice(0, 2),
      ...ops.slice(2),
      { op: 'set_meta', work_time_s: 1500 },
    ]);
    // Edited: one fresh add each, from the form.
    let draft = editLine(initial, 'a-nib', { prepNote: 'crushed' });
    draft = editStep(draft, 'a-dust', { duration: '1' });
    expect(diff(draft, { initial, previous: ops }).operations).toEqual([
      {
        op: 'add_line',
        after_line_id: 'l-curd',
        line: {
          id: 'a-nib',
          quantity_text: '20 g',
          quantity: 20,
          unit: 'g',
          ingredient_id: 'i-nibs',
          prep_note: 'crushed',
        },
      },
      {
        op: 'add_step',
        after_step_id: 's-bake',
        step: { id: 'a-dust', text: 'Dust with nibs.', duration_s: 60, input_line_ids: ['a-nib'] },
      },
    ]);
  });

  it('compares base steps as the form sends them: stray spaces in the stored text change nothing', () => {
    const base = shortbread();
    base.steps = base.steps.map((s) =>
      s.id === 's-bake' ? { ...s, text: '  Fold in the flour; bake.\n' } : s,
    );
    const initial = draftFromRecipe(base, titles);
    const draft = editLine(initial, 'l-butter', { prepNote: 'cold' });
    expect(diff(draft, { base, initial }).operations.map((op) => op.op)).toEqual(['replace_line']);
  });

  it('takes a rescaled line’s quantity from its stored body, not by dividing', () => {
    // 0.1 x 3 is 0.30000000000000004 in floats; dividing back gives 0.10000000000000002.
    const ops: Operation[] = [
      {
        op: 'replace_line',
        line_id: 'l-sugar',
        line: { quantity_text: '0.1 kg', quantity: 0.1, unit: 'kg', ingredient_id: 'i-sugar' },
      },
      { op: 'rescale_line', line_id: 'l-sugar', factor: 3 },
    ];
    const base = shortbread();
    const resolved = {
      ...base,
      lines: base.lines.map((l) =>
        l.id === 'l-sugar'
          ? { ...l, quantity_text: '0.1 kg', quantity: 0.1 * 3, unit: 'kg', scaled_by: 3 }
          : l,
      ),
    };
    const initial = draftFromResolved(resolved, titles, {
      base,
      operations: ops,
      stale: new Set(),
    });
    expect(initial.lines.find((l) => l.key === 'l-sugar')!.known).toEqual({
      quantityText: '0.1 kg',
      quantity: 0.1,
      unit: 'kg',
    });
  });

  it('sends back two added lines anchored to the same line exactly as stored when nothing changed', () => {
    const ops: Operation[] = [
      { op: 'add_line', after_line_id: 'l-flour', line: { id: 'a-1', ingredient_id: 'i-one' } },
      { op: 'add_line', after_line_id: 'l-flour', line: { id: 'a-2', ingredient_id: 'i-two' } },
    ];
    const base = shortbread();
    // The second add goes right after the flour, before the first.
    const resolved: RecipeOut = {
      ...base,
      lines: [
        base.lines[0]!,
        line('a-2', 'two', {
          quantity_text: null,
          quantity: null,
          unit: null,
          ingredient_id: 'i-two',
        }),
        line('a-1', 'one', {
          quantity_text: null,
          quantity: null,
          unit: null,
          ingredient_id: 'i-one',
        }),
        ...base.lines.slice(1),
      ],
    };
    const initial = draftFromResolved(resolved, titles, {
      base,
      operations: ops,
      stale: new Set(),
    });
    expect(diff(initial, { initial, previous: ops }).operations).toEqual(ops);
  });
});

describe('second review fixes', () => {
  it('keeps the text’s own quantity of a rescaled line added in the form (no quantity stored)', () => {
    // An add_line made in the form carries no quantity: the server reads "1 tbsp" as 1.
    const ops: Operation[] = [
      {
        op: 'add_line',
        after_line_id: 'l-curd',
        line: { id: 'a-oil', quantity_text: '1 tbsp', unit: 'tbsp', ingredient_id: 'i-oil' },
      },
      { op: 'rescale_line', line_id: 'a-oil', factor: 2 },
    ];
    const base = shortbread();
    const resolved: RecipeOut = {
      ...base,
      lines: [
        ...base.lines,
        line('a-oil', 'oil', { quantity_text: '1 tbsp', quantity: 2, unit: 'tbsp', scaled_by: 2 }),
      ],
    };
    const initial = draftFromResolved(resolved, titles, {
      base,
      operations: ops,
      stale: new Set(),
    });
    const draft = editLine(initial, 'a-oil', { prepNote: 'cold' });
    // 1 tbsp ×2 resolves to 2 tbsp; storing quantity 2 beside the ×2 rescale would give 4 tbsp.
    // With no quantity, the server reads "1 tbsp" again.
    expect(diff(draft, { base, initial, previous: ops }).operations).toEqual([
      {
        op: 'add_line',
        after_line_id: 'l-curd',
        line: {
          id: 'a-oil',
          quantity_text: '1 tbsp',
          unit: 'tbsp',
          ingredient_id: 'i-oil',
          prep_note: 'cold',
        },
      },
      { op: 'rescale_line', line_id: 'a-oil', factor: 2 },
    ]);
  });

  it('keeps the text’s own quantity of a rescaled base line retyped in the form', () => {
    const ops: Operation[] = [
      {
        op: 'replace_line',
        line_id: 'l-sugar',
        line: { quantity_text: '60 g', unit: 'g', ingredient_id: 'i-sugar' },
      },
      { op: 'rescale_line', line_id: 'l-sugar', factor: 2 },
    ];
    const base = shortbread();
    const resolved: RecipeOut = {
      ...base,
      lines: base.lines.map((l) =>
        l.id === 'l-sugar' ? { ...l, quantity_text: '60 g', quantity: 120, scaled_by: 2 } : l,
      ),
    };
    const initial = draftFromResolved(resolved, titles, {
      base,
      operations: ops,
      stale: new Set(),
    });
    const draft = editLine(initial, 'l-sugar', { prepNote: 'caster' });
    expect(diff(draft, { base, initial, previous: ops }).operations).toEqual([
      {
        op: 'replace_line',
        line_id: 'l-sugar',
        line: { quantity_text: '60 g', unit: 'g', ingredient_id: 'i-sugar', prep_note: 'caster' },
      },
      { op: 'rescale_line', line_id: 'l-sugar', factor: 2 },
    ]);
  });

  it('counts no conflict for a broken operation kept as it is: the server leaves it unapplied', () => {
    // The switch is stale because variant v-gone was deleted; the line itself is still there.
    const ops: Operation[] = [
      {
        op: 'replace_line',
        line_id: 'l-curd',
        line: { quantity_text: '2', quantity: 2, unit: 'x', sub_recipe_id: 'r-curd' },
      },
      { op: 'switch_sub_variant', line_id: 'l-curd', variant_id: 'v-gone' },
    ];
    const base = shortbread();
    const resolved: RecipeOut = {
      ...base,
      lines: base.lines.map((l) =>
        l.id === 'l-curd' ? { ...l, quantity_text: '2', quantity: 2 } : l,
      ),
    };
    const stale = new Set([1]);
    const initial = draftFromResolved(resolved, titles, { base, operations: ops, stale });
    const edited = editLine(initial, 'l-curd', { quantityText: '3' });
    const asIs = diff(edited, { base, initial, previous: ops, stale, keep: [ops[1]!] });
    expect(asIs.conflicts).toEqual([]);
    // Retargeted onto the line the cook edited, it would be applied over the edit: refused.
    const retargeted: Operation = { op: 'remove_line', line_id: 'l-curd' };
    const moved = diff(edited, { base, initial, previous: ops, stale, keep: [retargeted] });
    expect(moved.conflicts).toEqual([0]);
  });

  it('sends a broken operation kept as it is back at its stored place when nothing changed', () => {
    const ops: Operation[] = [
      { op: 'switch_sub_variant', line_id: 'l-curd', variant_id: 'v-gone' },
      { op: 'rescale_line', line_id: 'l-sugar', factor: 0.5 },
      { op: 'remove_tag', tag_id: 't-biscuit' },
    ];
    const base = shortbread();
    const resolved: RecipeOut = {
      ...base,
      tags: [],
      lines: base.lines.map((l) =>
        l.id === 'l-sugar' ? { ...l, quantity: 25, normalised_quantity: 25, scaled_by: 0.5 } : l,
      ),
    };
    const stale = new Set([0]);
    const initial = draftFromResolved(resolved, titles, { base, operations: ops, stale });
    const result = diff(initial, { base, initial, previous: ops, stale, keep: [ops[0]!] });
    expect(result.operations).toEqual(ops);
    expect(result.origins).toEqual(['kept.0', 'lines.l-sugar', 'tags']);
    expect(result.conflicts).toEqual([]);
  });
});

describe('servings and a measured weight (#111)', () => {
  // The base serves 8–16 and weighs 450 g.
  it('overrides the servings as a pair, even when only the high end changes', () => {
    const draft = { ...baseDraft(), servingsHigh: '20' };
    expect(diff(draft)).toMatchObject({
      operations: [{ op: 'set_meta', servings_low: 8, servings_high: 20 }],
      origins: ['meta'],
      inexpressible: [],
    });
  });

  it('sends one number of servings as the low end with the high end null', () => {
    const draft = { ...baseDraft(), servingsLow: '10', servingsHigh: '' };
    expect(diff(draft).operations).toEqual([
      { op: 'set_meta', servings_low: 10, servings_high: null },
    ]);
  });

  it('clears the servings and the measured weight as nulls', () => {
    const draft = { ...baseDraft(), servingsLow: '', servingsHigh: '', measuredWeight: '' };
    expect(diff(draft).operations).toEqual([
      { op: 'set_meta', servings_low: null, servings_high: null, measured_weight_g: null },
    ]);
  });

  it('overrides a new weight beside a new time in one set_meta, leaving the servings out', () => {
    // 30 min of work: 1800 s.
    const draft = { ...baseDraft(), workTime: '30', measuredWeight: '500' };
    expect(diff(draft).operations).toEqual([
      { op: 'set_meta', work_time_s: 1800, measured_weight_g: 500 },
    ]);
  });

  it('makes nothing of servings and a weight typed back to the base’s', () => {
    let draft = { ...baseDraft(), servingsLow: '9', measuredWeight: '1' };
    draft = { ...draft, servingsLow: '8', measuredWeight: '450' };
    expect(diff(draft).operations).toEqual([]);
  });

  it('carries a stored servings override exactly, and rebuilds it from the base once a time is edited', () => {
    const base = shortbread();
    const ops: Operation[] = [
      { op: 'set_meta', servings_low: 12, servings_high: null, measured_weight_g: 300 },
    ];
    const resolved: RecipeOut = {
      ...base,
      servings_low: 12,
      servings_high: null,
      measured_weight_g: 300,
    };
    const initial = draftFromResolved(resolved, titles, {
      base,
      operations: ops,
      stale: new Set(),
    });
    expect(diff(initial, { base, initial, previous: ops }).operations).toEqual(ops);
    const lineEdited = editLine(initial, 'l-flour', { prepNote: 'sifted' });
    expect(diff(lineEdited, { base, initial, previous: ops }).operations).toContainEqual(ops[0]);
    // 25 min of work: 1500 s; the servings and weight still differ from the base's, so stay.
    const timed = { ...initial, workTime: '25' };
    expect(diff(timed, { base, initial, previous: ops }).operations).toEqual([
      {
        op: 'set_meta',
        work_time_s: 1500,
        servings_low: 12,
        servings_high: null,
        measured_weight_g: 300,
      },
    ]);
  });

  it('drops a stored servings override once the servings are typed back to the base’s', () => {
    const base = shortbread();
    const ops: Operation[] = [{ op: 'set_meta', servings_low: 12, servings_high: null }];
    const resolved: RecipeOut = { ...base, servings_low: 12, servings_high: null };
    const initial = draftFromResolved(resolved, titles, {
      base,
      operations: ops,
      stale: new Set(),
    });
    const draft = { ...initial, servingsLow: '8', servingsHigh: '16' };
    expect(diff(draft, { base, initial, previous: ops }).operations).toEqual([]);
  });
});

describe('step portions (#76)', () => {
  /** The shortbread with the creaming taking 50 g of the butter, and the bake half the creamed mix. */
  function portioned(): RecipeOut {
    const base = shortbread();
    return {
      ...base,
      steps: [
        {
          ...base.steps[0]!,
          portions: { 'l-butter': { kind: 'amount', value: 50, text: '50 g' } },
        },
        { ...base.steps[1]!, portions: { 's-cream': { kind: 'fraction', value: 0.5, text: '½' } } },
      ],
    };
  }
  const start = () => draftFromRecipe(portioned(), titles);
  const portionDiff = (draft: RecipeDraft, overrides: Partial<DiffInput> = {}) =>
    diff(draft, { base: portioned(), initial: start(), ...overrides });

  it('sends an edited portion as the text typed, by the input’s id, for the server to read', () => {
    const draft = editStep(start(), 's-cream', { portions: { 'l-butter': '60 g' } });
    expect(portionDiff(draft).operations).toEqual([
      {
        op: 'replace_step',
        step_id: 's-cream',
        step: {
          text: 'Cream the butter and sugar.',
          input_line_ids: ['l-butter', 'l-sugar'],
          portions: { 'l-butter': { text: '60 g' } },
        },
      },
    ]);
  });

  it('makes nothing of portions typed back to the base’s, stray spaces aside', () => {
    let draft = editStep(start(), 's-bake', { portions: { 's-cream': '⅓' } });
    draft = editStep(draft, 's-bake', { portions: { 's-cream': ' ½ ' } });
    expect(portionDiff(draft).operations).toEqual([]);
  });

  it('keeps the other portions of an edited step as their text, and leaves out a cleared one', () => {
    // The bake's text changes; its half of the creamed mix stays, sent as the text the form shows.
    const draft = editStep(start(), 's-bake', { text: 'Fold in the flour; bake 25 min.' });
    expect(portionDiff(draft).operations).toEqual([
      {
        op: 'replace_step',
        step_id: 's-bake',
        step: {
          text: 'Fold in the flour; bake 25 min.',
          duration_s: 1500,
          temperature: 160,
          temperature_unit: 'C',
          input_line_ids: ['l-flour'],
          input_step_ids: ['s-cream'],
          portions: { 's-cream': { text: '½' } },
        },
      },
    ]);
    // Cleared, the creaming takes the whole butter: no portions at all.
    const cleared = editStep(start(), 's-cream', { portions: { 'l-butter': '' } });
    expect(portionDiff(cleared).operations).toEqual([
      {
        op: 'replace_step',
        step_id: 's-cream',
        step: { text: 'Cream the butter and sugar.', input_line_ids: ['l-butter', 'l-sugar'] },
      },
    ]);
  });

  it('leaves out the portion of an input the step no longer uses', () => {
    const draft = editStep(start(), 's-cream', { inputLineKeys: ['l-sugar'] });
    expect(portionDiff(draft).operations).toEqual([
      {
        op: 'replace_step',
        step_id: 's-cream',
        step: { text: 'Cream the butter and sugar.', input_line_ids: ['l-sugar'] },
      },
    ]);
  });

  it('gives an added step’s portions of an added line and an earlier step by their ids', () => {
    const begin = start();
    const nibs = {
      ...emptyLine(),
      quantityText: '30 g',
      unit: 'g',
      item: { kind: 'ingredient' as const, id: 'i-nibs', name: 'nibs' },
    };
    const sprinkle = {
      ...emptyStep(),
      text: 'Sprinkle with nibs.',
      inputLineKeys: [nibs.key],
      inputStepKeys: ['s-cream'],
      portions: { [nibs.key]: '10 g', 's-cream': '¼' },
    };
    const result = portionDiff({
      ...begin,
      lines: [...begin.lines, nibs],
      steps: [...begin.steps, sprinkle],
    });
    expect(result.operations).toEqual([
      {
        op: 'add_line',
        after_line_id: 'l-curd',
        line: { id: 'n1', quantity_text: '30 g', unit: 'g', ingredient_id: 'i-nibs' },
      },
      {
        op: 'add_step',
        after_step_id: 's-bake',
        step: {
          id: 'n2',
          text: 'Sprinkle with nibs.',
          input_line_ids: ['n1'],
          input_step_ids: ['s-cream'],
          portions: { n1: { text: '10 g' }, 's-cream': { text: '¼' } },
        },
      },
    ]);
  });

  /** A variant storing the creaming's portion of butter as 0.25 kg; resolved, it reads 250 g. */
  function storedPortion() {
    const base = portioned();
    const ops: Operation[] = [
      {
        op: 'replace_step',
        step_id: 's-cream',
        step: {
          text: 'Cream the butter and sugar.',
          input_line_ids: ['l-butter', 'l-sugar'],
          portions: { 'l-butter': { kind: 'amount', value: 0.25, unit: 'kg' } },
        },
      },
    ];
    const resolved: RecipeOut = {
      ...base,
      steps: [
        {
          ...base.steps[0]!,
          portions: { 'l-butter': { kind: 'amount', value: 250, text: '250 g' } },
        },
        base.steps[1]!,
      ],
    };
    const initial = draftFromResolved(resolved, titles, {
      base,
      operations: ops,
      stale: new Set(),
    });
    return { base, ops, initial };
  }

  it('carries a stored step body with its portions exactly while the step is untouched', () => {
    const { base, ops, initial } = storedPortion();
    expect(diff(initial, { base, initial, previous: ops }).operations).toEqual(ops);
    const lineEdited = editLine(initial, 'l-flour', { prepNote: 'sifted' });
    const out = diff(lineEdited, { base, initial, previous: ops }).operations;
    expect(out.filter((op) => op.op === 'replace_step')).toEqual(ops);
  });

  it('rebuilds a stored step from the text the form shows once the step is edited', () => {
    const { base, ops, initial } = storedPortion();
    const draft = editStep(initial, 's-cream', { text: 'Cream well.' });
    expect(diff(draft, { base, initial, previous: ops }).operations).toEqual([
      {
        op: 'replace_step',
        step_id: 's-cream',
        step: {
          text: 'Cream well.',
          input_line_ids: ['l-butter', 'l-sugar'],
          portions: { 'l-butter': { text: '250 g' } },
        },
      },
    ]);
  });

  it('leaves a base step alone while untouched, though a rescale moved its portion', () => {
    // Butter ×2: the creaming's 50 g of it resolves to 100 g, which the base step does not say.
    const base = portioned();
    const ops: Operation[] = [{ op: 'rescale_line', line_id: 'l-butter', factor: 2 }];
    const resolved: RecipeOut = {
      ...base,
      lines: base.lines.map((l) =>
        l.id === 'l-butter' ? { ...l, quantity: 200, normalised_quantity: 200, scaled_by: 2 } : l,
      ),
      steps: [
        {
          ...base.steps[0]!,
          portions: { 'l-butter': { kind: 'amount', value: 100, text: '100 g' } },
        },
        base.steps[1]!,
      ],
    };
    const initial = draftFromResolved(resolved, titles, {
      base,
      operations: ops,
      stale: new Set(),
    });
    const draft = { ...initial, workTime: '25' };
    // 25 min of work: 1500 s. No step operation: the rescale moves the base's portion itself.
    expect(diff(draft, { base, initial, previous: ops }).operations).toEqual([
      { op: 'rescale_line', line_id: 'l-butter', factor: 2 },
      { op: 'set_meta', work_time_s: 1500 },
    ]);
  });

  it('puts a 422 on a typed portion back on that input’s portion in the form', () => {
    const draft = start();
    expect(
      variantErrorsToForm(
        [
          {
            loc: ['body', 'operations', 0, 'step', 'portions', 'l-butter', 'text'],
            msg: 'no amount',
            type: 'x',
          },
        ],
        ['steps.s-cream'],
        draft,
      ),
    ).toEqual([{ loc: ['body', 'steps', 0, 'portions', 0], msg: 'no amount', type: 'x' }]);
  });
});

describe('step portions under a rescale, and errors on new items (review of #112)', () => {
  function portioned(): RecipeOut {
    const base = shortbread();
    return {
      ...base,
      steps: [
        {
          ...base.steps[0]!,
          portions: { 'l-butter': { kind: 'amount', value: 50, text: '50 g' } },
        },
        base.steps[1]!,
      ],
    };
  }

  it('sends a portion typed back to the base’s text when its line is rescaled, so it is read after', () => {
    // Butter ×2: the creaming's 50 g resolves to 100 g. Typing "50 g" means 50 g: with no step
    // operation the rescale would make it 100 g again.
    const base = portioned();
    const ops: Operation[] = [{ op: 'rescale_line', line_id: 'l-butter', factor: 2 }];
    const resolved: RecipeOut = {
      ...base,
      lines: base.lines.map((l) =>
        l.id === 'l-butter' ? { ...l, quantity: 200, normalised_quantity: 200, scaled_by: 2 } : l,
      ),
      steps: [
        {
          ...base.steps[0]!,
          portions: { 'l-butter': { kind: 'amount', value: 100, text: '100 g' } },
        },
        base.steps[1]!,
      ],
    };
    const initial = draftFromResolved(resolved, titles, {
      base,
      operations: ops,
      stale: new Set(),
    });
    const draft = editStep(initial, 's-cream', { portions: { 'l-butter': '50 g' } });
    expect(diff(draft, { base, initial, previous: ops }).operations).toEqual([
      { op: 'rescale_line', line_id: 'l-butter', factor: 2 },
      {
        op: 'replace_step',
        step_id: 's-cream',
        step: {
          text: 'Cream the butter and sugar.',
          input_line_ids: ['l-butter', 'l-sugar'],
          portions: { 'l-butter': { text: '50 g' } },
        },
      },
    ]);
  });

  it('puts a kept line operation before the step operations, so a portion is read after it', () => {
    // A broken rescale pointed at the butter: run after the creaming's "60 g", it would scale it.
    const base = portioned();
    const initial = draftFromRecipe(base, titles);
    const previous: Operation[] = [{ op: 'rescale_line', line_id: 'l-gone', factor: 1.5 }];
    const kept: Operation = { op: 'rescale_line', line_id: 'l-butter', factor: 1.5 };
    const draft = editStep(initial, 's-cream', { portions: { 'l-butter': '60 g' } });
    const result = diff(draft, { base, initial, previous, stale: new Set([0]), keep: [kept] });
    expect(result.operations).toEqual([
      kept,
      {
        op: 'replace_step',
        step_id: 's-cream',
        step: {
          text: 'Cream the butter and sugar.',
          input_line_ids: ['l-butter', 'l-sugar'],
          portions: { 'l-butter': { text: '60 g' } },
        },
      },
    ]);
    expect(result.origins).toEqual(['kept.0', 'steps.s-cream']);
  });

  it('puts a 422 on a portion of a line added in this session on that input’s field', () => {
    const begin = draftFromRecipe(portioned(), titles);
    const nibs = {
      ...emptyLine(),
      quantityText: '30 g',
      unit: 'g',
      item: { kind: 'ingredient' as const, id: 'i-nibs', name: 'nibs' },
    };
    const sprinkle = {
      ...emptyStep(),
      text: 'Sprinkle.',
      inputLineKeys: [nibs.key],
      portions: { [nibs.key]: '1 cup' },
    };
    const draft = { ...begin, lines: [...begin.lines, nibs], steps: [...begin.steps, sprinkle] };
    const result = diff(draft, { base: portioned(), initial: begin });
    // The nibs line is minted n1, the step n2; the add_step is the second operation.
    expect(result.operations[1]).toMatchObject({ op: 'add_step', step: { id: 'n2' } });
    const error = {
      loc: ['body', 'operations', 1, 'step', 'portions', 'n1', 'text'],
      msg: 'x',
      type: 'x',
    };
    expect(variantErrorsToForm([error], result.origins, draft, result.keys)).toEqual([
      { ...error, loc: ['body', 'steps', 2, 'portions', 0] },
    ]);
  });

  it('leaves a broken line operation kept as it is at the end, where it stays broken', () => {
    // The rescale broke (×1000 of the step's 1e303 g overflows): moved ahead of the step it would
    // start applying, so it stays where it was, after the steps.
    const base = portioned();
    const previous: Operation[] = [
      {
        op: 'replace_step',
        step_id: 's-cream',
        step: {
          text: 'Cream the butter and sugar.',
          input_line_ids: ['l-butter', 'l-sugar'],
          portions: { 'l-butter': { kind: 'amount', value: 1e303, unit: 'g' } },
        },
      },
      { op: 'rescale_line', line_id: 'l-butter', factor: 1000 },
    ];
    const resolved: RecipeOut = {
      ...base,
      steps: [
        {
          ...base.steps[0]!,
          portions: { 'l-butter': { kind: 'amount', value: 1e303, text: '1e303 g' } },
        },
        base.steps[1]!,
      ],
    };
    const stale = new Set([1]);
    const initial = draftFromResolved(resolved, titles, { base, operations: previous, stale });
    const draft = editLine(initial, 'l-flour', { prepNote: 'sifted' });
    const result = diff(draft, { base, initial, previous, stale, keep: [previous[1]!] });
    expect(result.operations.map((op) => op.op)).toEqual([
      'replace_line',
      'replace_step',
      'rescale_line',
    ]);
    expect(result.operations.slice(1)).toEqual(previous);
  });

  it('sends no step for a fraction of a rescaled line typed back to the base’s: a rescale leaves fractions', () => {
    // The base creams ½ the butter; the variant rescales the butter and rewords the step. Reworded
    // back, the step is the base's again, and ½ is ½ at any amount of butter.
    const base = shortbread();
    const half = { kind: 'fraction' as const, value: 0.5, text: '½' };
    const portioned: RecipeOut = {
      ...base,
      steps: [{ ...base.steps[0]!, portions: { 'l-butter': half } }, base.steps[1]!],
    };
    const ops: Operation[] = [
      { op: 'rescale_line', line_id: 'l-butter', factor: 2 },
      {
        op: 'replace_step',
        step_id: 's-cream',
        step: {
          text: 'Cream well.',
          input_line_ids: ['l-butter', 'l-sugar'],
          portions: { 'l-butter': { kind: 'fraction', value: 0.5 } },
        },
      },
    ];
    const resolved: RecipeOut = {
      ...portioned,
      lines: portioned.lines.map((l) =>
        l.id === 'l-butter' ? { ...l, quantity: 200, normalised_quantity: 200, scaled_by: 2 } : l,
      ),
      steps: [{ ...portioned.steps[0]!, text: 'Cream well.' }, portioned.steps[1]!],
    };
    const initial = draftFromResolved(resolved, titles, {
      base: portioned,
      operations: ops,
      stale: new Set(),
    });
    const draft = editStep(initial, 's-cream', { text: 'Cream the butter and sugar.' });
    expect(diff(draft, { base: portioned, initial, previous: ops }).operations).toEqual([ops[0]]);
  });
});

describe('base lines and steps the form never showed (#281)', () => {
  /** The base after the variant was made: a salt line and a dusting step added. */
  function grown(): RecipeOut {
    const base = shortbread();
    return {
      ...base,
      lines: [...base.lines, line('l-salt', 'salt', { quantity_text: '1 g', quantity: 1 })],
      steps: [...base.steps, step('s-dust', 'Dust with sugar.', { input_line_ids: ['l-salt'] })],
    };
  }
  const swap: Operation[] = [
    {
      op: 'replace_line',
      line_id: 'l-butter',
      line: { quantity_text: '90 g', quantity: 90, unit: 'g', ingredient_id: 'i-oil' },
    },
  ];
  /** The form opened on the base as it was: no salt line, no dusting step. */
  const openedBefore = baseDraft;

  it('removes no base line or step that was not in the form it started from', () => {
    // An edit elsewhere, so the patch is rebuilt from the form rather than sent back as stored.
    const draft = editLine(openedBefore(), 'l-flour', { prepNote: 'sifted' });
    const result = diff(draft, { base: grown(), previous: swap });
    expect(result.operations.filter((op) => op.op.startsWith('remove'))).toEqual([]);
  });

  it('still removes a base line or step the cook took out of the form', () => {
    const draft = removeStep(removeLine(openedBefore(), 'l-sugar'), 's-cream');
    const result = diff(draft, { base: grown(), previous: swap });
    expect(result.operations.filter((op) => op.op.startsWith('remove'))).toEqual([
      { op: 'remove_line', line_id: 'l-sugar' },
      { op: 'remove_step', step_id: 's-cream' },
    ]);
  });

  it('keeps a removal the variant already stores, and drops it for a line or step being restored', () => {
    const previous: Operation[] = [
      ...swap,
      { op: 'remove_line', line_id: 'l-salt' },
      { op: 'remove_step', step_id: 's-dust' },
    ];
    // The variant resolved: without the salt line and the dusting step.
    const initial = draftFromRecipe(grown(), titles);
    const opened = {
      ...initial,
      lines: initial.lines.filter((l) => l.key !== 'l-salt'),
      steps: initial.steps.filter((s) => s.key !== 's-dust'),
    };
    const input = { base: grown(), initial: opened, previous };
    expect(diff(opened, input).operations).toEqual(previous);
    const salted = { ...opened, lines: initial.lines };
    expect(diff(salted, input).operations).toEqual([
      ...swap,
      { op: 'remove_step', step_id: 's-dust' },
    ]);
    expect(diff({ ...salted, steps: initial.steps }, input).operations).toEqual(swap);
  });
});

describe('restoring a removed line under an edited step (review of #281)', () => {
  it('keeps the restored line as an input, with its portion, of a base step the cook edits', () => {
    const base = shortbread();
    const grown: RecipeOut = {
      ...base,
      lines: [...base.lines, line('l-salt', 'salt', { quantity_text: '2 g', quantity: 2 })],
      steps: [
        ...base.steps,
        step('s-dust', 'Dust with the salt.', {
          input_line_ids: ['l-salt'],
          input_step_ids: ['s-bake'],
          portions: { 'l-salt': { kind: 'fraction', value: 0.5, text: 'half' } as never },
        }),
      ],
    };
    const previous: Operation[] = [{ op: 'remove_line', line_id: 'l-salt' }];
    // The variant resolved: no salt line, and the dusting step without it.
    const full = draftFromRecipe(grown, titles);
    const opened = removeLine(full, 'l-salt');
    const back = bringBack('lines', 'l-salt', {
      draft: opened,
      follow: followOf({
        base: grown,
        baseDraft: full,
        initial: opened,
        undone: new Set<string>(),
        live: [],
      }),
      order: full.lines.map((l) => l.key),
    });
    const draft = editStep(back, 's-dust', { text: 'Dust with the salt, lightly.' });
    const result = diff(draft, {
      base: grown,
      initial: opened,
      previous,
    });
    expect(result.operations).toEqual([
      {
        op: 'replace_step',
        step_id: 's-dust',
        step: {
          text: 'Dust with the salt, lightly.',
          input_line_ids: ['l-salt'],
          input_step_ids: ['s-bake'],
          portions: { 'l-salt': { text: 'half' } },
        },
      },
    ]);
  });
});

describe("a variant's own details the editor cannot edit yet (patch format v2, #287)", () => {
  // The base's notes are "Base notes." and its work time 20 min (1200 s); the variant sets complexity 2 and its own
  // notes, which the editor does not edit yet. Its own notes must survive any rebuild of the set_meta.
  const base = { ...shortbread(), notes: 'Base notes.' };
  const ops: Operation[] = [{ op: 'set_meta', complexity: 2, notes: 'Own notes.' }];
  const opened = () =>
    draftFromResolved({ ...base, complexity: 2, notes: 'Own notes.' }, titles, {
      base,
      operations: ops,
      stale: new Set(),
    });
  const run = (draft: RecipeDraft, previous: Operation[] = ops) =>
    diff(draft, { base, initial: opened(), previous }).operations;

  it('sends the stored set_meta back as it is when nothing is edited', () => {
    expect(run(opened())).toEqual(ops);
  });

  it('keeps the own notes when a time is edited', () => {
    // 25 min of work: 1500 s; complexity 2 still differs from the base's 3.
    expect(run({ ...opened(), workTime: '25' })).toEqual([
      { op: 'set_meta', complexity: 2, notes: 'Own notes.', work_time_s: 1500 },
    ]);
  });

  it('keeps the own notes alone when every editable detail is put back to the base’s', () => {
    expect(run({ ...opened(), complexity: '3' })).toEqual([
      { op: 'set_meta', notes: 'Own notes.' },
    ]);
  });

  it('keeps its own yields, main and extra, when a time is edited', () => {
    // The variant makes 24 cupcakes with an extra yield of 2 trays; the editor locks the yield fields (PR 3).
    const yields: Operation[] = [
      {
        op: 'set_meta',
        complexity: 2,
        yield_quantity: 24,
        yield_unit: 'cupcakes',
        yield_label: null,
        extra_yields: [{ quantity: 2, unit: 'trays', tin: 'muffin tin' }],
      },
    ];
    expect(run({ ...opened(), workTime: '25' }, yields)).toEqual([
      {
        op: 'set_meta',
        yield_quantity: 24,
        yield_unit: 'cupcakes',
        yield_label: null,
        extra_yields: [{ quantity: 2, unit: 'trays', tin: 'muffin tin' }],
        complexity: 2,
        work_time_s: 1500,
      },
    ]);
    // Every editable detail back to the base's: the yields alone stay, as one set_meta.
    expect(run({ ...opened(), complexity: '3' }, yields)).toEqual([
      {
        op: 'set_meta',
        yield_quantity: 24,
        yield_unit: 'cupcakes',
        yield_label: null,
        extra_yields: [{ quantity: 2, unit: 'trays', tin: 'muffin tin' }],
      },
    ]);
  });

  it('carries the later of two stored set_metas, and a cleared description as null', () => {
    const two: Operation[] = [
      { op: 'set_meta', notes: 'First notes.', description: null },
      { op: 'set_meta', notes: 'Own notes.', complexity: 2 },
    ];
    expect(run({ ...opened(), workTime: '25' }, two)).toEqual([
      { op: 'set_meta', notes: 'Own notes.', description: null, complexity: 2, work_time_s: 1500 },
    ]);
  });
});
