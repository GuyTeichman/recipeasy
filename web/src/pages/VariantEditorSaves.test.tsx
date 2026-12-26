import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type {
  LineOut,
  RecipeOut,
  StaleOperationOut,
  VariantOut,
} from '../api/generated/recipeasy.schemas';
import { lineOut, recipeOut, recipeView, stepOut, tagOut } from '../test/builders';
import { fakeApi } from '../test/fakeApi';
import { openMore } from '../test/lines';
import { renderApp } from '../test/render';
import { RECIPE_FIELDS, RECIPE_PATHS } from '../recipe-form/fields';
import { UNITS } from '../test/units';
import { changeButtonId } from '../variant/rowIds';

/*
 * What the variant editor sends for a set of edits. Written against the editor that showed the whole
 * base as a form, before #377 replaced its screen: the same edits must go on sending the same bodies.
 */

const gram = (id: string, name: string, quantity: number, fields: Partial<LineOut> = {}) =>
  lineOut({
    id,
    quantity_text: String(quantity),
    quantity,
    unit: 'g',
    ingredient_id: `i-${id}`,
    ingredient_name: name,
    ...fields,
  });

/** Invented oat biscuits. */
function biscuits(): RecipeOut {
  return recipeOut({
    id: 'r1',
    title: 'Plain oat biscuits',
    yield_quantity: 12,
    yield_unit: 'biscuits',
    work_time_s: 900,
    total_time_s: 2700,
    tags: [tagOut({ id: 't-biscuit', name: 'Biscuit' })],
    lines: [
      gram('oats', 'Rolled oats', 200),
      gram('butter', 'Butter', 110, { prep_note: 'melted' }),
      gram('sugar', 'Brown sugar', 90),
    ],
    steps: [
      stepOut({ id: 's-heat', text: 'Heat the oven.', temperature: 180, temperature_unit: 'C' }),
      stepOut({
        id: 's-stir',
        text: 'Stir it all together.',
        input_line_ids: ['oats', 'butter', 'sugar'],
        portions: { sugar: { kind: 'fraction', value: 0.5, text: '1/2' } },
      }),
      stepOut({
        id: 's-bake',
        text: 'Bake until golden.',
        duration_s: 1200,
        input_step_ids: ['s-stir'],
      }),
    ],
  });
}

// The patch the page works out as it renders is the one it would send, readable without a save.
let wouldSend: VariantOut['operations'] = [];
vi.mock('../variant/patch', async (original) => {
  const patch = await original<typeof import('../variant/patch')>();
  return {
    ...patch,
    diffToOperations: (input: Parameters<typeof patch.diffToOperations>[0]) => {
      const diff = patch.diffToOperations(input);
      wouldSend = diff.operations;
      return diff;
    },
  };
});

afterEach(() => vi.restoreAllMocks());

const sent = (body: unknown) => body as { name: string; operations: Record<string, unknown>[] };

/** The editor for a new variant, or for one stored with `operations`, resolved as `resolved`. */
async function open(
  stored?: { operations: VariantOut['operations']; resolved: RecipeOut },
  base = biscuits(),
  stale: StaleOperationOut[] = [],
) {
  const at = '2026-12-02T00:00:00Z';
  const variant: VariantOut = {
    id: 'v1',
    base_recipe_id: 'r1',
    name: 'With oil',
    status: 'ok',
    operations: stored?.operations ?? [],
    photo_url: null,
    source: null,
    created_at: at,
    updated_at: at,
  };
  const calls = fakeApi({
    'GET /api/units': () => [200, UNITS],
    'GET /api/recipes': () => [200, [biscuits()]],
    'GET /api/variants': () => [200, []],
    'GET /api/ingredients': () => [
      200,
      [
        { id: 'i-oil', name: 'Sunflower oil', aliases: [] },
        { id: 'i-cocoa', name: 'Cocoa powder', aliases: [] },
      ],
    ],
    'GET /api/tags': () => [200, base.tags.map((tag) => ({ ...tag, parents: [] }))],
    'GET /api/recipes/r1': () => [200, base],
    'GET /api/recipes/r1/variants/v1': () => [200, variant],
    'GET /api/recipes/r1/variants/v1/resolved': () => [200, stored?.resolved],
    'GET /api/recipes/r1/variants/v1/view': () => [
      200,
      {
        ...recipeView({ id: 'r1', title: 'Plain oat biscuits' }),
        photo_is_base: false,
        variant: { id: 'v1', name: 'With oil', status: 'ok', source: null },
        stale_operations: stale,
      },
    ],
    'POST /api/recipes/r1/variants': () => [201, variant],
    'PUT /api/recipes/r1/variants/v1': () => [200, variant],
  });
  renderApp(stored ? '/recipes/r1/variants/v1/edit' : '/recipes/r1/variants/new');
  const name = await screen.findByLabelText('Variant name');
  if (!stored) fireEvent.change(name, { target: { value: 'With oil' } });
  return async () => {
    fireEvent.click(screen.getByRole('button', { name: /^(Create|Save) variant/ }));
    await waitFor(() => expect(calls.some((c) => c.method !== 'GET')).toBe(true));
    return sent(calls.find((c) => c.method !== 'GET')?.body).operations;
  };
}

/** The n-th ingredient or step of the variant, its inputs on the page. */
function row(what: 'Ingredient' | 'Step', n: number) {
  const item = screen.getByRole('listitem', { name: `${what} ${n}` });
  const change = within(item).queryByRole('button', { name: /^Change (?!the ingredient)/ });
  if (change) fireEvent.click(change);
  return within(screen.getByRole('listitem', { name: `${what} ${n}` }));
}

const type = (field: HTMLElement, value: string) => fireEvent.change(field, { target: { value } });

function leaveOut(what: 'Ingredient' | 'Step', n: number) {
  const item = within(screen.getByRole('listitem', { name: `${what} ${n}` }));
  fireEvent.click(item.getByRole('button', { name: /^(Remove|Leave out)/ }));
}

async function pick(item: ReturnType<typeof row>, name: string) {
  type(item.getByRole('combobox', { name: 'Ingredient' }), name);
  fireEvent.click(await item.findByRole('option', { name }));
}

const add = (what: 'ingredient' | 'step') =>
  fireEvent.click(screen.getByRole('button', { name: new RegExp(`^Add (an |a )?${what}`) }));

describe('what a new variant sends', () => {
  it('for a changed amount', async () => {
    const save = await open();
    type(row('Ingredient', 1).getByLabelText('Amount'), '250');
    expect(await save()).toEqual([
      {
        op: 'replace_line',
        line_id: 'oats',
        line: { quantity_text: '250', unit: 'g', ingredient_id: 'i-oats' },
      },
    ]);
  });

  it('for an amount typed with its unit: the number, once the cook leaves it', async () => {
    const save = await open();
    const amount = row('Ingredient', 1).getByLabelText('Amount');
    type(amount, '250 g');
    fireEvent.blur(amount);
    expect(await save()).toEqual([
      {
        op: 'replace_line',
        line_id: 'oats',
        line: { quantity_text: '250', unit: 'g', ingredient_id: 'i-oats' },
      },
    ]);
  });

  it('nothing for the base’s amount typed back, tidied or not', async () => {
    // The base's oats are stored as "200 g", its butter as "110".
    const base = biscuits();
    base.lines[0] = { ...base.lines[0]!, quantity_text: '200 g' };
    const more = gram('oats', 'Rolled oats', 300);
    await open(
      {
        operations: [
          {
            op: 'replace_line',
            line_id: 'oats',
            line: { quantity_text: '300', quantity: 300, unit: 'g', ingredient_id: 'i-oats' },
          } as VariantOut['operations'][number],
        ],
        resolved: { ...base, lines: [more, ...base.lines.slice(1)] },
      },
      base,
    );
    expect(wouldSend).toHaveLength(1);
    const oats = row('Ingredient', 1).getByLabelText('Amount');
    type(oats, '200 g');
    fireEvent.blur(oats);
    expect(oats).toHaveValue('200 g');
    expect(wouldSend).toEqual([]);

    const butter = row('Ingredient', 2).getByLabelText('Amount');
    fireEvent.focus(butter);
    fireEvent.blur(butter);
    expect(wouldSend).toEqual([]);
    type(butter, '110 g');
    fireEvent.blur(butter);
    expect(butter).toHaveValue('110');
    expect(wouldSend).toEqual([]);
  });

  it('for a swapped ingredient: the line keeps its amount and prep note', async () => {
    const save = await open();
    const butter = row('Ingredient', 2);
    fireEvent.click(butter.getByRole('button', { name: /^Change the ingredient/ }));
    await pick(butter, 'Sunflower oil');
    expect(await save()).toEqual([
      {
        op: 'replace_line',
        line_id: 'butter',
        line: {
          quantity_text: '110',
          quantity: 110,
          unit: 'g',
          ingredient_id: 'i-oil',
          prep_note: 'melted',
        },
      },
    ]);
  });

  it('for a line left out: its removal alone, not the step that used it', async () => {
    const save = await open();
    leaveOut('Ingredient', 3);
    expect(await save()).toEqual([{ op: 'remove_line', line_id: 'sugar' }]);
  });

  it('for an added line, and for one moved up', async () => {
    const save = await open();
    add('ingredient');
    const added = row('Ingredient', 4);
    type(added.getByLabelText('Amount'), '20');
    type(added.getByLabelText('Unit'), 'g');
    await pick(added, 'Cocoa powder');
    openMore(4);
    fireEvent.click(added.getByRole('button', { name: 'Move line 4 up' }));
    expect(await save()).toEqual([
      {
        op: 'add_line',
        after_line_id: 'butter',
        line: {
          id: expect.any(String),
          quantity_text: '20',
          unit: 'g',
          ingredient_id: 'i-cocoa',
        },
      },
    ]);
  });

  it('for lines added above the base’s first and below another of its lines, from their ⋯', async () => {
    const save = await open();
    row('Ingredient', 1);
    openMore(1);
    fireEvent.click(screen.getByRole('button', { name: 'Add a line above line 1' }));
    // The new line is first, open, with the cursor in its amount; the oats are line 2. Queried as it
    // is, not through row(), which would open it.
    const first = within(screen.getByRole('listitem', { name: 'Ingredient 1' }));
    expect(first.getByLabelText('Amount')).toHaveFocus();
    type(first.getByLabelText('Amount'), '20');
    type(first.getByLabelText('Unit'), 'g');
    await pick(first, 'Cocoa powder');
    row('Ingredient', 3); // the butter
    openMore(3);
    fireEvent.click(screen.getByRole('button', { name: 'Add a line below line 3' }));
    const fourth = within(screen.getByRole('listitem', { name: 'Ingredient 4' }));
    expect(fourth.getByLabelText('Amount')).toHaveFocus();
    type(fourth.getByLabelText('Amount'), '30');
    type(fourth.getByLabelText('Unit'), 'g');
    await pick(fourth, 'Sunflower oil');
    expect(await save()).toEqual([
      {
        op: 'add_line',
        after_line_id: null,
        line: { id: expect.any(String), quantity_text: '20', unit: 'g', ingredient_id: 'i-cocoa' },
      },
      {
        op: 'add_line',
        after_line_id: 'butter',
        line: { id: expect.any(String), quantity_text: '30', unit: 'g', ingredient_id: 'i-oil' },
      },
    ]);
  });

  it('for an added line put in a group, which this page has no heading to name', async () => {
    await open();
    add('ingredient');
    const added = row('Ingredient', 4);
    await pick(added, 'Cocoa powder');
    openMore(4);
    type(added.getByLabelText('Group'), 'Topping');
    expect(wouldSend).toEqual([
      expect.objectContaining({
        op: 'add_line',
        line: expect.objectContaining({ group_label: 'Topping' }),
      }),
    ]);
  });

  it('for an edited step, with its time and temperature', async () => {
    const save = await open();
    const heat = row('Step', 1);
    type(heat.getByRole('textbox', { name: 'Step 1' }), 'Heat the oven well.');
    type(heat.getByLabelText('Temperature'), '170');
    type(row('Step', 3).getByLabelText('Time (min)'), '25');
    expect(await save()).toEqual([
      {
        op: 'replace_step',
        step_id: 's-heat',
        step: { text: 'Heat the oven well.', temperature: 170, temperature_unit: 'C' },
      },
      {
        op: 'replace_step',
        step_id: 's-bake',
        step: { text: 'Bake until golden.', duration_s: 1500, input_step_ids: ['s-stir'] },
      },
    ]);
  });

  it('for a step left out and one added', async () => {
    const save = await open();
    leaveOut('Step', 1);
    add('step');
    type(screen.getByRole('textbox', { name: 'Step 3' }), 'Cool on a rack.');
    expect(await save()).toEqual([
      { op: 'remove_step', step_id: 's-heat' },
      {
        op: 'add_step',
        after_step_id: 's-bake',
        step: { id: expect.any(String), text: 'Cool on a rack.' },
      },
    ]);
  });

  it('for changed times, and a base tag taken off', async () => {
    const save = await open();
    type(screen.getByLabelText('Work time (min)'), '20');
    type(screen.getByLabelText('Total time (min)'), '');
    fireEvent.click(screen.getByRole('button', { name: /^(Remove tag 1|Leave out .*Biscuit)/ }));
    expect(await save()).toEqual([
      { op: 'remove_tag', tag_id: 't-biscuit' },
      { op: 'set_meta', work_time_s: 1200, total_time_s: null },
    ]);
  });

  it('for a changed line, one left out, and an edit of the step that used both', async () => {
    const save = await open();
    type(row('Ingredient', 1).getByLabelText('Amount'), '180');
    leaveOut('Ingredient', 2);
    type(row('Step', 2).getByRole('textbox', { name: 'Step 2' }), 'Stir the oats and sugar.');
    expect(await save()).toEqual([
      { op: 'remove_line', line_id: 'butter' },
      {
        op: 'replace_line',
        line_id: 'oats',
        line: { quantity_text: '180', unit: 'g', ingredient_id: 'i-oats' },
      },
      {
        op: 'replace_step',
        step_id: 's-stir',
        step: {
          text: 'Stir the oats and sugar.',
          input_line_ids: ['oats', 'sugar'],
          portions: { sugar: { text: '1/2' } },
        },
      },
    ]);
  });
});

describe('what a stored variant sends', () => {
  const swap = {
    op: 'replace_line' as const,
    line_id: 'butter',
    line: { quantity_text: '100', quantity: 100, unit: 'g', ingredient_id: 'i-oil' },
  };
  const noSugar = { op: 'remove_line' as const, line_id: 'sugar' };
  const cocoa = {
    op: 'add_line' as const,
    after_line_id: 'butter',
    line: { id: 'a-cocoa', quantity_text: '20', quantity: 20, unit: 'g', ingredient_id: 'i-cocoa' },
  };
  const operations: VariantOut['operations'] = [swap, noSugar, cocoa];

  function resolved(): RecipeOut {
    const base = biscuits();
    return {
      ...base,
      lines: [
        base.lines[0]!,
        gram('butter', 'Sunflower oil', 100, { ingredient_id: 'i-oil' }),
        gram('a-cocoa', 'Cocoa powder', 20, { ingredient_id: 'i-cocoa' }),
      ],
      steps: [
        base.steps[0]!,
        { ...base.steps[1]!, input_line_ids: ['oats', 'butter'], portions: {} },
        base.steps[2]!,
      ],
    };
  }

  it('unedited: its operations as stored', async () => {
    const save = await open({ operations, resolved: resolved() });
    expect(await save()).toEqual(operations);
  });

  it('with one more change: the others as stored', async () => {
    const save = await open({ operations, resolved: resolved() });
    type(row('Ingredient', 3).getByLabelText('Amount'), '25');
    expect(await save()).toEqual([
      noSugar,
      swap,
      {
        ...cocoa,
        line: { id: 'a-cocoa', quantity_text: '25', unit: 'g', ingredient_id: 'i-cocoa' },
      },
    ]);
  });

  it('with its removal restored: no operation for that line, nor for the step that uses it', async () => {
    const save = await open({ operations, resolved: resolved() });
    fireEvent.click(screen.getByRole('button', { name: /^Restore .*Brown sugar/ }));
    expect(await save()).toEqual([swap, cocoa]);
  });

  it('with its removal restored, and an edit of the step that uses it: the step takes it back', async () => {
    const save = await open({ operations, resolved: resolved() });
    fireEvent.click(screen.getByRole('button', { name: /^Restore .*Brown sugar/ }));
    type(row('Step', 2).getByRole('textbox', { name: 'Step 2' }), 'Stir well.');
    const saved = await save();
    expect(saved.slice(0, 2)).toEqual([swap, cocoa]);
    expect(saved[2]).toEqual({
      op: 'replace_step',
      step_id: 's-stir',
      step: {
        text: 'Stir well.',
        input_line_ids: ['oats', 'butter', 'sugar'],
        portions: { sugar: { text: '1/2' } },
      },
    });
  });
});

/** The variant halves the oats, and the stirring step takes 100 g of them: 50 g in the variant. */
const HALF = { op: 'rescale_line' as const, line_id: 'oats', factor: 0.5 };

function withAmount(): RecipeOut {
  const base = biscuits();
  base.steps[1] = {
    ...base.steps[1]!,
    portions: { oats: { kind: 'amount', value: 100, text: '100 g' } },
  };
  return base;
}

function halved(): RecipeOut {
  const base = withAmount();
  base.lines[0] = { ...base.lines[0]!, quantity: 100, scaled_by: 0.5 };
  base.steps[1]!.portions = { oats: { kind: 'amount', value: 50, text: '50 g' } };
  return base;
}

const openHalved = () => open({ operations: [HALF], resolved: halved() }, withAmount());

const stirring = (text: string, inputs: string[], oats: string) => ({
  op: 'replace_step',
  step_id: 's-stir',
  step: { text, input_line_ids: inputs, portions: { oats: { text: oats } } },
});

describe('what a variant that rescales a line sends, with a step taking an amount of it', () => {
  it('unedited, and with another step edited: the rescale as stored', async () => {
    const save = await openHalved();
    type(row('Step', 1).getByRole('textbox', { name: 'Step 1' }), 'Heat it.');
    expect(await save()).toEqual([
      HALF,
      {
        op: 'replace_step',
        step_id: 's-heat',
        step: { text: 'Heat it.', temperature: 180, temperature_unit: 'C' },
      },
    ]);
  });

  it('with that step edited: its amount as shown, not the base’s', async () => {
    const save = await openHalved();
    type(row('Step', 2).getByRole('textbox', { name: 'Step 2' }), 'Stir.');
    expect(await save()).toEqual([HALF, stirring('Stir.', ['oats', 'butter', 'sugar'], '50 g')]);
  });

  it('with another line of that step left out: the step too, its amount as shown', async () => {
    const save = await openHalved();
    leaveOut('Ingredient', 2);
    expect(await save()).toEqual([
      { op: 'remove_line', line_id: 'butter' },
      HALF,
      stirring('Stir it all together.', ['oats', 'sugar'], '50 g'),
    ]);
  });
});

describe('the marks on the page (#377)', () => {
  const rowOf = (name: string | RegExp) => screen.getByRole('listitem', { name });
  const button = (name: string | RegExp) => screen.getByRole('button', { name });

  it('counts each change, and an undone one leaves no operation', async () => {
    const save = await open();
    expect(button('Save variant')).toBeInTheDocument();
    type(row('Ingredient', 1).getByLabelText('Amount'), '250');
    expect(within(rowOf('Ingredient 1')).getByText('Changed')).toBeInTheDocument();
    expect(rowOf('Ingredient 1')).toHaveTextContent('Was: 200 g Rolled oats');
    expect(button('Save variant · 1 change')).toBeInTheDocument();
    leaveOut('Ingredient', 3);
    type(screen.getByLabelText('Work time (min)'), '20');
    expect(screen.getByRole('group', { name: 'work time' })).toHaveTextContent('Was: 15 min');
    leaveOut('Step', 1);
    expect(button('Save variant · 4 changes')).toBeInTheDocument();

    fireEvent.click(button('Undo the change to 250 g Rolled oats'));
    expect(rowOf('Ingredient 1')).toHaveTextContent('200 g Rolled oats');
    expect(button('Change 200 g Rolled oats')).toHaveFocus();
    fireEvent.click(button(/^Undo the change to the work time/));
    expect(screen.getByLabelText('Work time (min)')).toHaveValue('15');
    expect(screen.getByLabelText('Work time (min)')).toHaveFocus();
    fireEvent.click(button('Restore the step “Heat the oven.”'));
    expect(button('Change step 1')).toHaveFocus();
    fireEvent.click(button('Restore 90 g Brown sugar'));
    expect(button('Change 90 g Brown sugar')).toHaveFocus();
    expect(button('Save variant')).toBeInTheDocument();
    expect(await save()).toEqual([]);
  });

  it('opens a row where the cook types, and closes it again when nothing was changed', async () => {
    await open();
    fireEvent.click(button('Change 110 g Butter, melted'));
    const amount = within(rowOf('Ingredient 2')).getByLabelText('Amount');
    expect(amount).toHaveFocus();
    expect(within(rowOf('Ingredient 2')).getByText('No change yet')).toBeInTheDocument();
    // Typed back to what it was: no change, and the inputs stay while they are being typed in.
    type(amount, '11');
    type(amount, '110');
    expect(within(rowOf('Ingredient 2')).getByText('No change yet')).toBeInTheDocument();
    expect(amount).toBeInTheDocument();
    fireEvent.click(button('Close 110 g Butter, melted'));
    expect(button('Change 110 g Butter, melted')).toHaveFocus();
  });

  it('moves focus to Restore when a row is left out, and on from an added one removed', async () => {
    await open();
    leaveOut('Ingredient', 2);
    expect(button('Restore 110 g Butter, melted')).toHaveFocus();
    // Its place is kept, between the lines around it, and the others are counted without it.
    const names = within(screen.getByRole('region', { name: 'Ingredients' }))
      .getAllByRole('listitem')
      .map((item) => item.getAttribute('aria-label'));
    expect(names).toEqual(['Ingredient 1', 'Left out: 110 g Butter, melted', 'Ingredient 2']);

    fireEvent.click(button('Add an ingredient'));
    expect(within(rowOf('Ingredient 3')).getByLabelText('Amount')).toHaveFocus();
    expect(within(rowOf('Ingredient 3')).getByText('Added')).toBeInTheDocument();
    openMore(3);
    fireEvent.click(button('Remove line 3'));
    expect(button('Change 90 g Brown sugar')).toHaveFocus();
  });

  it('says what a step used where only that changed', async () => {
    await open();
    const stir = row('Step', 2);
    fireEvent.click(stir.getByRole('checkbox', { name: '110 g Butter' }));
    expect(rowOf('Step 2')).toHaveTextContent(
      'Was: Stir it all together. · uses 200 g Rolled oats, 110 g Butter, 1/2 of 90 g Brown sugar',
    );
  });

  it('says what an added row lacks, and puts the cook there', async () => {
    await open();
    fireEvent.click(button('Add an ingredient'));
    fireEvent.click(button(/^Save variant/));
    const added = within(rowOf('Ingredient 4'));
    expect(await added.findByText('Choose an ingredient or recipe.')).toBeInTheDocument();
    expect(added.getByRole('combobox', { name: 'Ingredient' })).toHaveFocus();
  });

  it('has an input for every detail a variant can change', async () => {
    await open();
    const inputs = RECIPE_PATHS.filter((path) => RECIPE_FIELDS[path].inVariant);
    expect(inputs.filter((path) => document.getElementById(`f-${path}`) === null)).toEqual([]);
  });

  it('is not held up by a field of the base it does not show', async () => {
    // A yield whose separator the form would ask about: the base's to settle, not the variant's.
    const save = await open(undefined, { ...biscuits(), yield_quantity: 1.125 });
    type(row('Ingredient', 1).getByLabelText('Amount'), '250');
    expect(await save()).toHaveLength(1);
  });

  it('marks a stored variant’s changes as it opens, and undoes a stored one', async () => {
    const base = biscuits();
    const half = { op: 'rescale_line' as const, line_id: 'oats', factor: 0.5 };
    const operations: VariantOut['operations'] = [
      half,
      { op: 'remove_line', line_id: 'sugar' },
      { op: 'remove_tag', tag_id: 't-biscuit' },
      { op: 'set_meta', servings_low: 4, servings_high: null },
    ];
    const save = await open({
      operations,
      resolved: {
        ...base,
        servings_low: 4,
        tags: [],
        lines: [{ ...base.lines[0]!, quantity: 100, scaled_by: 0.5 }, base.lines[1]!],
        steps: [
          base.steps[0]!,
          { ...base.steps[1]!, input_line_ids: ['oats', 'butter'], portions: {} },
          base.steps[2]!,
        ],
      },
    });
    expect(button('Save variant · 4 changes')).toBeInTheDocument();
    expect(within(rowOf('Ingredient 1')).getByText('Changed')).toBeInTheDocument();
    expect(rowOf('Ingredient 1')).toHaveTextContent('scales the amount ×0.5');
    expect(rowOf('Left out: 90 g Brown sugar')).toBeInTheDocument();
    expect(rowOf('Left out: Biscuit')).toBeInTheDocument();
    expect(screen.getByRole('group', { name: 'servings' })).toHaveTextContent('Was: not set');

    // The rescale leaves the amount's text as the base's: only the undo says it is to go.
    fireEvent.click(button(/^Undo the change to 200 g Rolled oats/));
    expect(button('Save variant · 3 changes')).toBeInTheDocument();
    fireEvent.click(button('Restore the tag Biscuit'));
    expect(button('Leave out the tag Biscuit')).toHaveFocus();
    expect(await save()).toEqual([operations[1], operations[3]]);
  });

  it('asks before leaving when the only edit is an undone change the inputs do not show', async () => {
    const base = biscuits();
    await open({
      operations: [{ op: 'rescale_line', line_id: 'oats', factor: 0.5 }],
      resolved: {
        ...base,
        lines: [{ ...base.lines[0]!, quantity: 100, scaled_by: 0.5 }, ...base.lines.slice(1)],
      },
    });
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    fireEvent.click(button(/^Undo the change to 200 g Rolled oats/));
    fireEvent.click(screen.getByRole('link', { name: 'Cancel' }));
    await waitFor(() => expect(confirm).toHaveBeenCalledOnce());
  });
});

describe('undoing under a rescaled line (review of #411)', () => {
  const button = (name: string | RegExp) => screen.getByRole('button', { name });
  const step2 = () => screen.getByRole('listitem', { name: 'Step 2' });

  it('undoes an edit of the step that takes an amount of it: the step follows the base again', async () => {
    const save = await openHalved();
    type(row('Step', 2).getByRole('textbox', { name: 'Step 2' }), 'Stir.');
    fireEvent.click(button('Undo the change to step 2'));
    expect(within(step2()).queryByText('Changed')).toBeNull();
    expect(button('Save variant · 1 change')).toBeInTheDocument();
    // Opened again it shows what it takes in the variant.
    expect(row('Step', 2).getByLabelText('How much of 200 g Rolled oats')).toHaveValue('50 g');
    expect(await save()).toEqual([HALF]);
  });

  it('restores that step, left out: it follows the base again', async () => {
    const save = await openHalved();
    leaveOut('Step', 2);
    fireEvent.click(button(/^Restore the step/));
    expect(await save()).toEqual([HALF]);
  });

  it('undoes the rescale: the step’s amount is the base’s, and is what a later edit sends', async () => {
    const save = await openHalved();
    fireEvent.click(button(/^Undo the change to 200 g Rolled oats/));
    expect(button('Save variant')).toBeInTheDocument();
    type(row('Step', 2).getByRole('textbox', { name: 'Step 2' }), 'Stir.');
    expect(await save()).toEqual([stirring('Stir.', ['oats', 'butter', 'sugar'], '100 g')]);
  });

  it('does so too for a step edited before, whose amount the cook did not type', async () => {
    const save = await openHalved();
    type(row('Step', 2).getByRole('textbox', { name: 'Step 2' }), 'Stir.');
    fireEvent.click(button(/^Undo the change to 200 g Rolled oats/));
    expect(await save()).toEqual([stirring('Stir.', ['oats', 'butter', 'sugar'], '100 g')]);
  });

  it('keeps an amount the cook typed, though it is what the rescale made of it', async () => {
    const save = await openHalved();
    fireEvent.click(button(/^Undo the change to 200 g Rolled oats/));
    type(row('Step', 2).getByLabelText('How much of 200 g Rolled oats'), '50 g');
    expect(await save()).toEqual([
      stirring('Stir it all together.', ['oats', 'butter', 'sugar'], '50 g'),
    ]);
  });

  it('says why a step is marked that the cook did not edit, and lets it be undone', async () => {
    const save = await openHalved();
    leaveOut('Ingredient', 2);
    expect(
      within(step2()).getByText(/^Marked because it used what you left out/),
    ).toBeInTheDocument();
    fireEvent.click(button('Undo the change to step 2'));
    expect(await save()).toEqual([{ op: 'remove_line', line_id: 'butter' }, HALF]);
  });

  it('restores a line left out under it: only the rescale is left', async () => {
    const save = await openHalved();
    leaveOut('Ingredient', 2);
    fireEvent.click(button(/^Restore 110 g Butter/));
    expect(await save()).toEqual([HALF]);
  });
});

/** The variant of `openHalved` once saved with another change of the stirring step: its amount is stored. */
const PINNED = {
  op: 'replace_step' as const,
  step_id: 's-stir',
  step: {
    text: 'Stir well.',
    input_line_ids: ['oats', 'butter', 'sugar'],
    portions: { oats: { kind: 'amount' as const, value: 50, unit: 'g' } },
  },
};

const openPinned = () => {
  const resolved = halved();
  resolved.steps[1]!.text = 'Stir well.';
  return open({ operations: [HALF, PINNED], resolved }, withAmount());
};

const OATS = 'f-steps-s-stir-portion-oats';
const oatsTaken = () => (document.getElementById(OATS) as HTMLInputElement | null)?.value;

describe('what a step shows it takes is what the server will resolve (second review of #411)', () => {
  const button = (name: string | RegExp) => screen.getByRole('button', { name });
  const all = ['oats', 'butter', 'sugar'];

  it('undoes a stored change of the step: still half, as the oats are', async () => {
    const save = await openPinned();
    fireEvent.click(button('Undo the change to step 2'));
    row('Step', 2);
    expect(oatsTaken()).toBe('50 g');
    expect(await save()).toEqual([HALF]);
  });

  it('sends that half when its text is then edited', async () => {
    const save = await openPinned();
    fireEvent.click(button('Undo the change to step 2'));
    type(row('Step', 2).getByRole('textbox', { name: 'Step 2' }), 'Stir gently.');
    expect(await save()).toEqual([HALF, stirring('Stir gently.', all, '50 g')]);
  });

  it('restores a step the stored patch leaves out: half too', async () => {
    const resolved = halved();
    resolved.steps.splice(1, 1);
    resolved.steps[1]!.input_step_ids = [];
    const removed = { op: 'remove_step' as const, step_id: 's-stir' };
    const save = await open({ operations: [HALF, removed], resolved }, withAmount());
    fireEvent.click(button(/^Restore the step/));
    row('Step', 2);
    expect(oatsTaken()).toBe('50 g');
    expect(await save()).toEqual([HALF]);
  });

  it('retypes the oats’ amount: the rescale is gone, so the step takes the base’s', async () => {
    const save = await openHalved();
    row('Step', 2);
    type(row('Ingredient', 1).getByLabelText('Amount'), '150');
    expect(oatsTaken()).toBe('100 g');
    const [replaced, ...rest] = await save();
    expect(rest).toEqual([]);
    expect(replaced).toMatchObject({ op: 'replace_line', line: { quantity_text: '150' } });
  });

  it('types the oats’ amount back: rescaled again, and nothing is changed', async () => {
    const save = await openHalved();
    row('Step', 2);
    type(row('Ingredient', 1).getByLabelText('Amount'), '150');
    type(row('Ingredient', 1).getByLabelText('Amount'), '200');
    expect(oatsTaken()).toBe('50 g');
    expect(await save()).toEqual([HALF]);
  });

  it('moves the amount of a step edited before too, and never one the cook typed', async () => {
    const save = await openHalved();
    type(row('Step', 2).getByRole('textbox', { name: 'Step 2' }), 'Stir.');
    type(row('Ingredient', 1).getByLabelText('Amount'), '150');
    expect(oatsTaken()).toBe('100 g');
    type(document.getElementById(OATS)!, '70 g');
    type(row('Ingredient', 1).getByLabelText('Amount'), '160');
    expect(oatsTaken()).toBe('70 g');
    expect((await save())[1]).toEqual(stirring('Stir.', all, '70 g'));
  });

  it('follows a rescale under “Needs review” pointed at the line, and lets go of it', async () => {
    const lost = { ...HALF, line_id: 'gone' };
    const save = await open({ operations: [lost], resolved: withAmount() }, withAmount(), [
      { index: 0, operation: lost, missing_id: 'gone', reason: 'missing' },
    ]);
    row('Step', 2);
    const target = screen.getByLabelText('Apply to the line');
    fireEvent.change(target, { target: { value: 'oats' } });
    expect(oatsTaken()).toBe('50 g');
    fireEvent.change(target, { target: { value: '' } });
    expect(oatsTaken()).toBe('100 g');
    fireEvent.change(target, { target: { value: 'oats' } });
    expect(screen.getByRole('button', { name: 'Save variant · 1 change' })).toBeInTheDocument();
    expect(await save()).toEqual([HALF]);
  });
});

describe('a change under “Needs review” pointed at another line', () => {
  const lost = {
    op: 'replace_line' as const,
    line_id: 'gone',
    line: { quantity_text: '70', quantity: 70, unit: 'g', ingredient_id: 'i-oil' },
  };
  it('marks that line and is counted, as it will be saved', async () => {
    const save = await open({ operations: [lost], resolved: biscuits() }, biscuits(), [
      { index: 0, operation: lost, missing_id: 'gone', reason: 'missing' },
    ]);
    expect(screen.getByRole('button', { name: 'Save variant' })).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Apply to the line'), { target: { value: 'sugar' } });
    const sugar = within(screen.getByRole('listitem', { name: 'Ingredient 3' }));
    expect(sugar.getByText('Changed')).toBeInTheDocument();
    expect(sugar.getByText('By the change under “Needs review”.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Save variant · 1 change' })).toBeInTheDocument();
    expect(await save()).toEqual([{ ...lost, line_id: 'sugar' }]);
  });
});

describe('what counts as unsaved', () => {
  const button = (name: string | RegExp) => screen.getByRole('button', { name });
  const asked = async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    fireEvent.click(screen.getByRole('link', { name: 'Cancel' }));
    await new Promise((resolve) => setTimeout(resolve, 20));
    return confirm.mock.calls.length;
  };

  it('is the rescale that restoring its line undid, though every input reads as it did', async () => {
    await openHalved();
    leaveOut('Ingredient', 1);
    leaveOut('Ingredient', 1);
    fireEvent.click(button(/^Restore 110 g Butter/));
    type(row('Step', 1).getByRole('textbox', { name: 'Step 1' }), 'x');
    fireEvent.click(button('Undo the change to step 1'));
    // The oats' rescale is gone with their restoring, so that is still to save; the rest is not.
    fireEvent.click(button(/^Restore 200 g Rolled oats/));
    expect(await asked()).toBe(1);
  });

  it('asks nothing after an edit is undone, a tag included', async () => {
    await openHalved();
    leaveOut('Ingredient', 2);
    fireEvent.click(button(/^Restore 110 g Butter/));
    type(row('Step', 2).getByRole('textbox', { name: 'Step 2' }), 'x');
    fireEvent.click(button('Undo the change to step 2'));
    fireEvent.click(button('Leave out the tag Biscuit'));
    fireEvent.click(button('Restore the tag Biscuit'));
    expect(await asked()).toBe(0);
  });

  it('is a time that cannot be read, and a tag typed, though no patch has them yet', async () => {
    await openHalved();
    type(screen.getByLabelText('Work time (min)'), 'soon');
    expect(await asked()).toBe(1);
    type(screen.getByLabelText('Work time (min)'), '');
    fireEvent.click(button('Add a tag'));
    expect(await asked()).toBe(2);
  });

  it('takes a base tag typed again as the base’s: no change', async () => {
    await open();
    fireEvent.click(button('Leave out the tag Biscuit'));
    fireEvent.click(button('Add a tag'));
    type(screen.getByRole('textbox', { name: 'Tag 1' }), 'biscuit');
    expect(await screen.findByRole('button', { name: 'Save variant' })).toBeInTheDocument();
    expect(screen.queryByText('Left out')).toBeNull();
  });

  it('keeps a tag that differs from the base’s by an accent: another tag, as the server has it', async () => {
    const base = biscuits();
    base.tags = [tagOut({ id: 't-pate', name: 'Pate' })];
    await open(undefined, base);
    fireEvent.click(button('Add a tag'));
    type(screen.getByRole('textbox', { name: 'Tag 2' }), 'Pâté');
    fireEvent.click(button('Create tag “Pâté”'));
    expect(button('Save variant · 1 change')).toBeInTheDocument();
    // The same tag in other capitals is the base's.
    type(screen.getByRole('textbox', { name: 'Tag 2' }), 'PATE');
    expect(button('Save variant')).toBeInTheDocument();
  });

  it.each(['Variant name', 'Variant source'])('does not save on Enter in the %s', async (label) => {
    await open();
    expect(fireEvent.keyDown(screen.getByLabelText(label), { key: 'Enter' })).toBe(false);
  });
});

describe('any run of edits, undone', () => {
  /** A repeatable stream of numbers below `n` (mulberry32). */
  function random(seed: number) {
    let state = seed;
    return (n: number) => {
      state = (state + 0x6d2b79f5) | 0;
      let t = Math.imul(state ^ (state >>> 15), 1 | state);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) % n;
    };
  }
  const EDITS =
    /^(Change (?!the ingredient)|Leave out|Restore|Undo|Close|Remove|Insert step|Add an? (ingredient|step|tag)$|Move )/;
  const BASE_LINES = ['oats', 'butter', 'sugar'];
  /** What each portion of the stirring step comes to, as the server applies a patch (domain/patch.py). */
  function resolve(operations: readonly unknown[]) {
    let taken: Record<string, string | number> = { oats: 100 };
    for (const op of operations as Record<string, any>[]) {
      const oats = taken.oats;
      if (op.op === 'remove_line') delete taken[op.line_id];
      if (op.op === 'rescale_line' && typeof oats === 'number') taken.oats = oats * op.factor;
      if (op.op === 'remove_step' && op.step_id === 's-stir') return undefined;
      if (op.op === 'replace_step' && op.step_id === 's-stir') {
        taken = Object.fromEntries(
          Object.entries<any>(op.step.portions ?? {}).map(([id, { text, value }]) => [
            id,
            text === undefined ? value : read(text),
          ]),
        );
      }
    }
    return Object.fromEntries(BASE_LINES.flatMap((id) => (id in taken ? [[id, taken[id]!]] : [])));
  }
  /** "50 g" as its number of grams, a fraction as typed. */
  const read = (text: string) => (/g$/.test(text) ? parseFloat(text) : text);
  /** The same, of what the open stirring step shows. */
  const shown = () =>
    Object.fromEntries(
      BASE_LINES.flatMap((id) => {
        const input = document.getElementById(`f-steps-s-stir-portion-${id}`);
        const { value } = (input ?? { value: '' }) as HTMLInputElement;
        return value === '' ? [] : [[id, read(value)]];
      }),
    );

  /** Whether an element is not on the rescaled oats' row. */
  const elsewhere = (element: Element) =>
    !element.closest('li')?.textContent?.includes('scales the amount ×0.5');
  const anywhere = () => true;
  const editButtons = (which: RegExp, on: (element: Element) => boolean) => {
    openEveryMore();
    return screen
      .getAllByRole<HTMLButtonElement>('button')
      .filter(
        (b) =>
          !b.disabled && on(b) && which.test(b.getAttribute('aria-label') ?? b.textContent ?? ''),
      );
  };
  /** Opens every "⋯", so that what is behind it is among what is changed at random. */
  const openEveryMore = () =>
    screen
      .queryAllByRole('button', { name: /^More for line/, expanded: false })
      .forEach((more) => fireEvent.click(more));

  const seeds = [1, 2, 3, 4];
  const starts = [
    { of: 'a rescale', start: openHalved, on: elsewhere, left: [HALF], asStored: true },
    {
      of: 'a rescale, its line edited too,',
      start: openHalved,
      on: anywhere,
      left: [],
      asStored: false,
    },
    {
      of: 'a rescale and a changed step',
      start: openPinned,
      on: elsewhere,
      left: [HALF],
      asStored: false,
    },
    {
      of: 'both, the line edited too,',
      start: openPinned,
      on: anywhere,
      left: [],
      asStored: false,
    },
  ];
  it.each(starts.flatMap((from) => seeds.map((seed) => ({ ...from, seed }))))(
    'of a variant with $of leaves $left.length operations, and shows what is saved (seed $seed)',
    async ({ start, on, left, asStored, seed }) => {
      const pick = random(seed);
      const save = await start();
      const seen: unknown[] = [];
      const expected: unknown[] = [];
      for (let n = 0; n < 80; n++) {
        openEveryMore();
        const inputs = [
          ...document.querySelectorAll<HTMLInputElement>(
            '.change-card input[type=text], .change-card textarea, .change-details input',
          ),
        ].filter(on);
        const ticks = [
          ...document.querySelectorAll<HTMLElement>('.change-card .check input'),
        ].filter(on);
        const kind = pick(6);
        const amount = document.getElementById('f-lines-oats-quantity_text');
        let did: string;
        if (kind === 5 && amount !== null && on(amount)) {
          // Retyped, or typed back: what ends the rescale and brings it back.
          const text = ['150', '200'][pick(2)]!;
          did = `the oats := ${text}`;
          type(amount, text);
        } else if (kind < 2 && inputs.length > 0) {
          const input = inputs[pick(inputs.length)]!;
          const text = ['7', '50 g', '100 g', '1/2', '', '200'][pick(6)]!;
          did = `${input.id} := ${text}`;
          type(input, text);
        } else if (kind === 2 && ticks.length > 0) {
          const tick = ticks[pick(ticks.length)]!;
          did = `tick ${tick.id}`;
          fireEvent.click(tick);
        } else {
          const buttons = editButtons(EDITS, on);
          const button = buttons[pick(buttons.length)]!;
          did = button.getAttribute('aria-label') ?? '';
          fireEvent.click(button);
        }
        const closed = document.getElementById(changeButtonId('row-steps-s-stir'));
        if (closed !== null) fireEvent.click(closed);
        if (document.getElementById('f-steps-s-stir-text') !== null) {
          seen.push({ n, did, taken: shown() });
          expected.push({ n, did, taken: resolve(wouldSend) });
        }
      }
      expect(seen).toEqual(expected);
      expect(seen).not.toEqual([]);
      for (let turns = 200; turns > 0; turns--) {
        const back = editButtons(/^(Restore|Undo|Remove)/, on)[0];
        if (back === undefined) break;
        fireEvent.click(back);
      }
      const name = left.length > 0 ? 'Save variant · 1 change' : 'Save variant';
      expect(screen.getByRole('button', { name })).toBeInTheDocument();
      // Nor is anything unsaved, once only what was stored is left.
      const leaving = new Event('beforeunload', { cancelable: true });
      window.dispatchEvent(leaving);
      expect(leaving.defaultPrevented).toBe(!asStored);
      expect(await save()).toEqual(left);
    },
    // 80 edits and their undoing, each reading every button on the page: up to 2 s alone, and
    // several times that on a busy machine, so the 5 s default timed out under load (#490).
    30_000,
  );
});
