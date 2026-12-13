import { fireEvent, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { RecipeOut } from '../api/generated/recipeasy.schemas';
import { DISCARD_QUESTION } from '../recipe-form/useUnsavedChangesWarning';
import { renderApp } from '../test/render';
import { UNITS } from '../test/units';

/** An invented soda bread as GET /api/recipes/:id returns it. */
function sodaBread(): RecipeOut {
  return {
    id: 'r-soda',
    title: 'Test soda bread',
    description: null,
    yield_quantity: 1,
    yield_unit: 'loaf',
    yield_label: null,
    work_time_s: 600,
    total_time_s: 3000,
    complexity: 2,
    tin_size: null,
    photo_url: null,
    tags: [],
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    source: null,
    notes: null,
    lines: [
      {
        id: 'l-flour',
        group_label: null,
        quantity_text: '500 g',
        quantity: 500,
        unit: 'g',
        item_size: null,
        ingredient_id: 'i-flour',
        ingredient_name: 'wholemeal flour',
        sub_recipe_id: null,
        optional: false,
        prep_note: null,
        normalised_quantity: 500,
        normalised_unit: 'g',
        sub_recipe_factor: null,
        scaled_by: 1,
      },
    ],
    steps: [
      {
        id: 's-mix',
        text: 'Mix and bake.',
        duration_s: 2400,
        temperature: 200,
        temperature_unit: 'C',
        input_line_ids: ['l-flour'],
        input_step_ids: [],
      },
    ],
  };
}

type Call = { method: string; path: string; body: unknown };

/** A fake API: answers by method and path, and records every call with its JSON body. */
function fakeApi(routes: Record<string, (body: unknown) => [number, unknown]>) {
  const calls: Call[] = [];
  vi.stubGlobal(
    'fetch',
    vi.fn<typeof fetch>(async (input, init) => {
      const method = init?.method ?? 'GET';
      const path = new URL(String(input), 'http://app.test').pathname;
      const body = init?.body ? JSON.parse(String(init.body)) : undefined;
      calls.push({ method, path, body });
      const route = routes[`${method} ${path}`];
      const [status, answer] = route ? route(body) : [404, { detail: 'not found' }];
      return new Response(JSON.stringify(answer), { status });
    }),
  );
  return calls;
}

afterEach(() => vi.restoreAllMocks());

describe('new recipe page', () => {
  it('creates the recipe with POST and opens it', async () => {
    const calls = fakeApi({
      'GET /api/units': () => [200, UNITS],
      'POST /api/recipes': () => [201, { ...sodaBread(), id: 'r-new', title: 'Flatbread' }],
      'GET /api/recipes/r-new/view': () => [404, { detail: 'not in this test' }],
    });
    renderApp('/recipes/new');

    fireEvent.change(await screen.findByLabelText('Title'), { target: { value: ' Flatbread ' } });
    fireEvent.change(screen.getByLabelText('Makes'), { target: { value: '4' } });
    fireEvent.change(screen.getByLabelText('Yield unit'), { target: { value: 'breads' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create recipe' }));

    // Opens the new recipe's view.
    expect(await screen.findByRole('heading', { name: 'Recipe not found' })).toBeInTheDocument();
    const post = calls.find((c) => c.method === 'POST');
    expect(post?.body).toEqual({
      title: 'Flatbread',
      description: null,
      yield_quantity: 4,
      yield_unit: 'breads',
      yield_label: null,
      work_time_s: null,
      total_time_s: null,
      complexity: null,
      tin_size: null,
      source: null,
      notes: null,
      lines: [],
      steps: [],
      tags: [],
    });
  });

  it('asks before leaving with unsaved changes, and stays when told to', async () => {
    fakeApi({ 'GET /api/units': () => [200, UNITS], 'GET /api/recipes': () => [200, []] });
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    renderApp('/recipes/new');

    fireEvent.change(await screen.findByLabelText('Title'), { target: { value: 'Half-written' } });
    fireEvent.click(screen.getByRole('link', { name: 'Cancel' }));

    await waitFor(() => expect(confirm).toHaveBeenCalledWith(DISCARD_QUESTION));
    expect(screen.getByLabelText('Title')).toHaveValue('Half-written');
  });

  it('leaves without asking when nothing changed', async () => {
    fakeApi({ 'GET /api/units': () => [200, UNITS], 'GET /api/recipes': () => [200, []] });
    const confirm = vi.spyOn(window, 'confirm');
    renderApp('/recipes/new');

    fireEvent.click(await screen.findByRole('link', { name: 'Cancel' }));

    expect(await screen.findByRole('heading', { name: 'Recipes' })).toBeInTheDocument();
    expect(confirm).not.toHaveBeenCalled();
  });
});

describe('edit recipe page', () => {
  it('fills the form from the stored recipe and saves it with PUT, keeping ids', async () => {
    const calls = fakeApi({
      'GET /api/units': () => [200, UNITS],
      'GET /api/recipes': () => [200, []],
      'GET /api/recipes/r-soda': () => [200, sodaBread()],
      'PUT /api/recipes/r-soda': () => [200, sodaBread()],
      'GET /api/quantity-text': () => [200, { quantity: 450, problem: null }],
      'GET /api/recipes/r-soda/view': () => [404, { detail: 'not in this test' }],
    });
    renderApp('/recipes/r-soda/edit');

    expect(
      await screen.findByRole('heading', { name: 'Edit Test soda bread' }),
    ).toBeInTheDocument();
    expect(screen.getByLabelText('Work time (min)')).toHaveValue('10');
    expect(screen.getByLabelText('Amount')).toHaveValue('500 g');
    fireEvent.change(screen.getByLabelText('Amount'), { target: { value: '450 g' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));

    await screen.findByRole('heading', { name: 'Recipe not found' });
    const put = calls.find((c) => c.method === 'PUT') as {
      body: { lines: unknown[]; steps: unknown[] };
    };
    expect(put.body.lines).toEqual([
      {
        id: 'l-flour',
        group_label: null,
        // Edited text goes alone: the server reads 450 from it.
        quantity_text: '450 g',
        unit: 'g',
        item_size: null,
        ingredient_id: 'i-flour',
        sub_recipe_id: null,
        optional: false,
        prep_note: null,
      },
    ]);
    expect(put.body.steps).toEqual([
      {
        id: 's-mix',
        text: 'Mix and bake.',
        duration_s: 2400,
        temperature: 200,
        temperature_unit: 'C',
        input_lines: [0],
        input_steps: [],
      },
    ]);
  });

  it('says so for a recipe that does not exist', async () => {
    fakeApi({ 'GET /api/units': () => [200, UNITS], 'GET /api/recipes': () => [200, []] });
    renderApp('/recipes/missing/edit');
    expect(await screen.findByRole('heading', { name: 'Recipe not found' })).toBeInTheDocument();
  });
});
