import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { LineOut, RecipeOut, VariantOut } from '../api/generated/recipeasy.schemas';
import { lineOut, recipeOut, recipeView, stepOut, tagOut } from '../test/builders';
import { fakeApi } from '../test/fakeApi';
import { renderApp } from '../test/render';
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
async function open(stored?: { operations: VariantOut['operations']; resolved: RecipeOut }) {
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
    'GET /api/recipes/r1': () => [200, biscuits()],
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
