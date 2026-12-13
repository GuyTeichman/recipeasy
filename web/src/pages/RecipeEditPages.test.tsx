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
      // A photo upload sends multipart form data; everything else sends JSON.
      const body =
        init?.body instanceof FormData
          ? init.body
          : init?.body
            ? JSON.parse(String(init.body))
            : undefined;
      calls.push({ method, path, body });
      const route = routes[`${method} ${path}`];
      const [status, answer] = route ? route(body) : [404, { detail: 'not found' }];
      // A string answer is sent as plain text, the way the server refuses an oversize body.
      const text =
        status === 204 ? null : typeof answer === 'string' ? answer : JSON.stringify(answer);
      return new Response(text, { status });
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

describe('photo on the edit page', () => {
  const withPhoto = () => ({ ...sodaBread(), photo_url: '/api/recipes/r-soda/photo?v=old' });
  // Generated bytes, never a real photo: the fake server does not look inside.
  const jpeg = () =>
    new File([new Uint8Array([0xff, 0xd8, 0xff])], 'loaf.jpg', { type: 'image/jpeg' });

  function editPage(
    recipe: RecipeOut,
    routes: Record<string, (body: unknown) => [number, unknown]>,
  ) {
    return fakeApi({
      'GET /api/units': () => [200, UNITS],
      'GET /api/recipes': () => [200, []],
      'GET /api/recipes/r-soda': () => [200, recipe],
      ...routes,
    });
  }

  it('shows the current photo', async () => {
    editPage(withPhoto(), {});
    renderApp('/recipes/r-soda/edit');

    const photo = await screen.findByRole('img', { name: 'Photo of Test soda bread' });
    expect(photo).toHaveAttribute('src', '/api/recipes/r-soda/photo?v=old');
    expect(photo).toHaveAttribute('width');
    expect(photo).toHaveAttribute('height');
    expect(screen.getByLabelText('Replace photo')).toHaveAttribute(
      'accept',
      'image/jpeg,image/png,image/webp',
    );
  });

  it('uploads a photo straight away and shows it', async () => {
    const calls = editPage(sodaBread(), {
      'PUT /api/recipes/r-soda/photo': () => [
        200,
        { ...sodaBread(), photo_url: '/api/recipes/r-soda/photo?v=new' },
      ],
    });
    renderApp('/recipes/r-soda/edit');

    expect(await screen.findByText('No photo yet.')).toBeInTheDocument();
    const file = jpeg();
    fireEvent.change(screen.getByLabelText('Add a photo'), { target: { files: [file] } });

    const photo = await screen.findByRole('img', { name: 'Photo of Test soda bread' });
    expect(photo).toHaveAttribute('src', '/api/recipes/r-soda/photo?v=new');
    const put = calls.find((c) => c.method === 'PUT' && c.path === '/api/recipes/r-soda/photo');
    expect((put!.body as FormData).get('file')).toBe(file);
    expect(screen.getByLabelText('Replace photo')).toBeInTheDocument();
    expect(screen.queryByText('No photo yet.')).toBeNull();
  });

  it("shows the server's reason when it refuses a photo, and keeps the old one", async () => {
    editPage(withPhoto(), {
      'PUT /api/recipes/r-soda/photo': () => [
        415,
        { detail: 'the file is not a JPEG, PNG or WebP image' },
      ],
    });
    renderApp('/recipes/r-soda/edit');

    fireEvent.change(await screen.findByLabelText('Replace photo'), {
      target: { files: [jpeg()] },
    });

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Could not upload the photo: the file is not a JPEG, PNG or WebP image.',
    );
    expect(screen.getByRole('img', { name: 'Photo of Test soda bread' })).toHaveAttribute(
      'src',
      '/api/recipes/r-soda/photo?v=old',
    );
  });

  it('says a file is too large when the server refuses it before reading it', async () => {
    // Over the body limit the server answers 413 in plain text, with no JSON detail.
    editPage(sodaBread(), { 'PUT /api/recipes/r-soda/photo': () => [413, 'Content Too Large'] });
    renderApp('/recipes/r-soda/edit');

    fireEvent.change(await screen.findByLabelText('Add a photo'), {
      target: { files: [jpeg()] },
    });

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Could not upload the photo: the file is too large.',
    );
  });

  it('removes the photo after asking', async () => {
    const calls = editPage(withPhoto(), { 'DELETE /api/recipes/r-soda/photo': () => [204, null] });
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true);
    renderApp('/recipes/r-soda/edit');

    fireEvent.click(await screen.findByRole('button', { name: 'Remove photo' }));

    expect(await screen.findByText('No photo yet.')).toBeInTheDocument();
    expect(confirm).toHaveBeenCalledOnce();
    expect(calls.filter((c) => c.method === 'DELETE')).toHaveLength(1);
    expect(screen.queryByRole('img', { name: 'Photo of Test soda bread' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Remove photo' })).toBeNull();
  });

  it('keeps the photo when removing is cancelled', async () => {
    const calls = editPage(withPhoto(), { 'DELETE /api/recipes/r-soda/photo': () => [204, null] });
    vi.spyOn(window, 'confirm').mockReturnValue(false);
    renderApp('/recipes/r-soda/edit');

    fireEvent.click(await screen.findByRole('button', { name: 'Remove photo' }));

    expect(calls.filter((c) => c.method === 'DELETE')).toHaveLength(0);
    expect(screen.getByRole('img', { name: 'Photo of Test soda bread' })).toBeInTheDocument();
  });

  it('reports a failed remove and keeps showing the photo', async () => {
    editPage(withPhoto(), { 'DELETE /api/recipes/r-soda/photo': () => [500, { detail: 'boom' }] });
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    renderApp('/recipes/r-soda/edit');

    fireEvent.click(await screen.findByRole('button', { name: 'Remove photo' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('Could not remove the photo: boom.');
    expect(screen.getByRole('img', { name: 'Photo of Test soda bread' })).toBeInTheDocument();
  });

  it('on a new recipe, says a photo can be added once it is saved', async () => {
    fakeApi({ 'GET /api/units': () => [200, UNITS], 'GET /api/recipes': () => [200, []] });
    renderApp('/recipes/new');

    expect(
      await screen.findByText('Save the recipe first, then add a photo from its edit page.'),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText('Add a photo')).toBeNull();
  });
});
