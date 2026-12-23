import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { LineOut, RecipeOut, VariantOut } from '../api/generated/recipeasy.schemas';
import { lineOut, recipeOut, recipeView, stepOut, tagOut } from '../test/builders';
import { fakeApi } from '../test/fakeApi';
import { renderApp } from '../test/render';
import { RECIPE_FIELDS, RECIPE_PATHS } from '../recipe-form/fields';
import { UNITS } from '../test/units';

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

afterEach(() => vi.restoreAllMocks());

const sent = (body: unknown) => body as { name: string; operations: Record<string, unknown>[] };

/** The editor for a new variant, or for one stored with `operations`, resolved as `resolved`. */
async function open(
  stored?: { operations: VariantOut['operations']; resolved: RecipeOut },
  base = biscuits(),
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
    'GET /api/ingredients': () => [
      200,
      [
        { id: 'i-oil', name: 'Sunflower oil', aliases: [] },
        { id: 'i-cocoa', name: 'Cocoa powder', aliases: [] },
      ],
    ],
    'GET /api/recipes/r1': () => [200, base],
    'GET /api/recipes/r1/variants/v1': () => [200, variant],
    'GET /api/recipes/r1/variants/v1/resolved': () => [200, stored?.resolved],
    'GET /api/recipes/r1/variants/v1/view': () => [
      200,
      {
        ...recipeView({ id: 'r1', title: 'Plain oat biscuits' }),
        photo_is_base: false,
        variant: { id: 'v1', name: 'With oil', status: 'ok', source: null },
        stale_operations: [],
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
  type(item.getByRole('searchbox'), name);
  fireEvent.click(await item.findByRole('button', { name }));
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
    expect(added.getByRole('searchbox')).toHaveFocus();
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
