import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { RecipeOut, RecipeView } from '../api/generated/recipeasy.schemas';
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
        photos: [],
      },
    ],
  };
}

type Call = { method: string; path: string; body: unknown };

type Answer = [number, unknown];
type Routes = Record<string, (body: unknown) => Answer | Promise<Answer>>;

/**
 * A fake API: answers by method and path, and records every call with its JSON body. A route may
 * answer later (a promise), to hold a request open while the test moves on.
 */
function fakeApi(routes: Routes) {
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
      const [status, answer] = route ? await route(body) : [404, { detail: 'not found' }];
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

  function editPage(recipe: RecipeOut, routes: Routes) {
    return fakeApi({
      'GET /api/units': () => [200, UNITS],
      'GET /api/recipes': () => [200, []],
      'GET /api/recipes/r-soda': () => [200, recipe],
      ...routes,
    });
  }

  /**
   * A fake server that remembers the photo across requests, so leaving and coming back reads what
   * the last upload or remove left. `holdUpload` keeps an upload open until `finishUpload()`.
   */
  function photoServer(start: string | null, { holdUpload = false } = {}) {
    let photo = start;
    let finishUpload = () => {};
    const recipe = () => ({ ...sodaBread(), photo_url: photo });
    const view = (): RecipeView => ({
      id: 'r-soda',
      title: 'Test soda bread',
      description: null,
      factor: 1,
      units: 'metric_weight',
      yield_quantity: 1,
      yield_unit: 'loaf',
      yield_label: null,
      yield_text: '1 loaf',
      work_time_s: null,
      total_time_s: null,
      complexity: null,
      tin_size: null,
      photo_url: photo,
      source: null,
      notes: null,
      tags: [],
      flags: [],
      lines: [],
      steps: [],
    });
    const upload = (): Answer => {
      photo = '/api/recipes/r-soda/photo?v=new';
      return [200, recipe()];
    };
    fakeApi({
      'GET /api/units': () => [200, UNITS],
      'GET /api/recipes': () => [200, [recipe()]],
      'GET /api/recipes/r-soda': () => [200, recipe()],
      'GET /api/recipes/r-soda/view': () => [200, view()],
      'PUT /api/recipes/r-soda/photo': () =>
        holdUpload
          ? new Promise<Answer>((done) => (finishUpload = () => done(upload())))
          : upload(),
      'DELETE /api/recipes/r-soda/photo': () => {
        photo = null;
        return [204, null];
      },
    });
    return { finishUpload: () => finishUpload() };
  }

  /** Leave the editor for the recipe view, then open the editor again. */
  async function leaveAndComeBack() {
    fireEvent.click(screen.getByRole('link', { name: 'Back to the recipe' }));
    fireEvent.click(await screen.findByRole('link', { name: 'Edit' }));
    await screen.findByRole('heading', { name: 'Edit Test soda bread' });
  }

  it('shows the new photo on coming back to the editor after an upload', async () => {
    photoServer(null);
    renderApp('/recipes/r-soda/edit');

    fireEvent.change(await screen.findByLabelText('Add a photo'), { target: { files: [jpeg()] } });
    await screen.findByRole('img', { name: 'Photo of Test soda bread' });
    await leaveAndComeBack();

    expect(screen.getByRole('img', { name: 'Photo of Test soda bread' })).toHaveAttribute(
      'src',
      '/api/recipes/r-soda/photo?v=new',
    );
    expect(screen.queryByText('No photo yet.')).toBeNull();
  });

  it('shows no photo on coming back to the editor after removing it', async () => {
    photoServer('/api/recipes/r-soda/photo?v=old');
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    renderApp('/recipes/r-soda/edit');

    fireEvent.click(await screen.findByRole('button', { name: 'Remove photo' }));
    await screen.findByText('No photo yet.');
    await leaveAndComeBack();

    expect(screen.getByText('No photo yet.')).toBeInTheDocument();
    expect(screen.queryByRole('img', { name: 'Photo of Test soda bread' })).toBeNull();
  });

  it('updates the open view, and then the list, when an upload finishes after leaving', async () => {
    const server = photoServer(null, { holdUpload: true });
    renderApp('/recipes/r-soda/edit');

    fireEvent.change(await screen.findByLabelText('Add a photo'), { target: { files: [jpeg()] } });
    fireEvent.click(screen.getByRole('link', { name: 'Back to the recipe' }));
    await screen.findByRole('heading', { level: 1, name: 'Test soda bread' });
    expect(screen.queryByRole('img')).toBeNull();

    server.finishUpload();

    expect(await screen.findByRole('img', { name: 'Photo of Test soda bread' })).toHaveAttribute(
      'src',
      '/api/recipes/r-soda/photo?v=new',
    );
    fireEvent.click(screen.getByRole('link', { name: 'All recipes' }));
    const [card] = await screen.findAllByRole('listitem');
    await waitFor(() =>
      expect(card!.querySelector('img')).toHaveAttribute('src', '/api/recipes/r-soda/photo?v=new'),
    );
  });

  it('moves focus to the photo section after removing the photo', async () => {
    photoServer('/api/recipes/r-soda/photo?v=old');
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    renderApp('/recipes/r-soda/edit');

    fireEvent.click(await screen.findByRole('button', { name: 'Remove photo' }));
    await screen.findByText('No photo yet.');

    // The focused button is gone; focus must not fall back to the top of the page.
    expect(screen.getByRole('heading', { name: 'Photo' })).toHaveFocus();
  });

  it('keeps its status live region mounted, empty until something is in progress', async () => {
    const server = photoServer(null, { holdUpload: true });
    renderApp('/recipes/r-soda/edit');

    const section = await screen.findByRole('region', { name: 'Photo' });
    const status = within(section).getByRole('status');
    expect(status).toBeEmptyDOMElement();

    fireEvent.change(screen.getByLabelText('Add a photo'), { target: { files: [jpeg()] } });
    expect(status).toHaveTextContent('Uploading the photo…');
    server.finishUpload();

    await within(section).findByRole('img', { name: 'Photo of Test soda bread' });
    // The same element, emptied: a screen reader keeps listening to it.
    expect(within(section).getByRole('status')).toBe(status);
    expect(status).toBeEmptyDOMElement();
  });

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

describe('step photos on the edit page', () => {
  const STEP = '/api/recipes/r-soda/steps/s-mix/photos';
  const photo = (n: number, caption: string | null = null) => ({
    id: `p${n}`,
    url: `${STEP}/p${n}?v=${n}`,
    caption,
  });
  const withStepPhotos = (photos: ReturnType<typeof photo>[]): RecipeOut => {
    const recipe = sodaBread();
    return { ...recipe, steps: recipe.steps.map((step) => ({ ...step, photos })) };
  };
  // Generated bytes, never a real photo: the fake server does not look inside.
  const jpeg = () =>
    new File([new Uint8Array([0xff, 0xd8, 0xff])], 'peaks.jpg', { type: 'image/jpeg' });

  function editPage(recipe: RecipeOut, routes: Routes) {
    return fakeApi({
      'GET /api/units': () => [200, UNITS],
      'GET /api/recipes': () => [200, []],
      'GET /api/recipes/r-soda': () => [200, recipe],
      ...routes,
    });
  }

  async function stepPhotos() {
    return screen.findByRole('group', { name: 'Photos for step 1' });
  }

  it('uploads a photo to a saved step straight away and shows it', async () => {
    const calls = editPage(withStepPhotos([]), {
      'POST /api/recipes/r-soda/steps/s-mix/photos': () => [201, withStepPhotos([photo(1)])],
    });
    renderApp('/recipes/r-soda/edit');

    const group = await stepPhotos();
    const file = jpeg();
    fireEvent.change(within(group).getByLabelText('Add a photo to step 1'), {
      target: { files: [file] },
    });

    const thumbnail = await within(group).findByRole('img');
    expect(thumbnail).toHaveAttribute('src', photo(1).url);
    const post = calls.find((c) => c.method === 'POST');
    expect(post?.path).toBe(STEP);
    expect((post!.body as FormData).get('file')).toBe(file);
    expect(within(group).getByLabelText('Add a photo to step 1')).toHaveAttribute(
      'accept',
      'image/jpeg,image/png,image/webp',
    );
    // The recipe itself is not saved by a photo change.
    expect(calls.some((c) => c.method === 'PUT')).toBe(false);
  });

  it("shows the server's reason when it refuses a step photo", async () => {
    editPage(withStepPhotos([]), {
      'POST /api/recipes/r-soda/steps/s-mix/photos': () => [
        415,
        { detail: 'the file is not a JPEG, PNG or WebP image' },
      ],
    });
    renderApp('/recipes/r-soda/edit');

    const group = await stepPhotos();
    fireEvent.change(within(group).getByLabelText('Add a photo to step 1'), {
      target: { files: [jpeg()] },
    });

    expect(await within(group).findByRole('alert')).toHaveTextContent(
      'Could not upload the photo: the file is not a JPEG, PNG or WebP image.',
    );
  });

  it('saves a caption when the field is left, without saving the recipe', async () => {
    const calls = editPage(withStepPhotos([photo(1)]), {
      'PATCH /api/recipes/r-soda/steps/s-mix/photos/p1': () => [
        200,
        withStepPhotos([photo(1, 'Shaggy dough')]),
      ],
    });
    renderApp('/recipes/r-soda/edit');

    const caption = within(await stepPhotos()).getByLabelText('Caption for photo 1 of step 1');
    expect(caption).toHaveValue('');
    fireEvent.change(caption, { target: { value: 'Shaggy dough' } });
    fireEvent.blur(caption);

    await waitFor(() =>
      expect(calls.filter((c) => c.method === 'PATCH').map((c) => c.body)).toEqual([
        { caption: 'Shaggy dough' },
      ]),
    );
    await waitFor(() => expect(caption).toHaveValue('Shaggy dough'));
    expect(calls.some((c) => c.method === 'PUT')).toBe(false);
  });

  it('saves a caption on Enter instead of submitting the recipe form', async () => {
    const calls = editPage(withStepPhotos([photo(1, 'Old')]), {
      'PATCH /api/recipes/r-soda/steps/s-mix/photos/p1': () => [
        200,
        withStepPhotos([photo(1, 'New')]),
      ],
    });
    renderApp('/recipes/r-soda/edit');

    const caption = within(await stepPhotos()).getByLabelText('Caption for photo 1 of step 1');
    fireEvent.change(caption, { target: { value: 'New' } });
    expect(fireEvent.keyDown(caption, { key: 'Enter' })).toBe(false);

    await waitFor(() => expect(calls.filter((c) => c.method === 'PATCH')).toHaveLength(1));
    expect(calls.some((c) => c.method === 'PUT')).toBe(false);
  });

  it('does not save a caption that was not changed', async () => {
    const calls = editPage(withStepPhotos([photo(1, 'Same')]), {});
    renderApp('/recipes/r-soda/edit');

    const caption = within(await stepPhotos()).getByLabelText('Caption for photo 1 of step 1');
    fireEvent.blur(caption);

    expect(calls.some((c) => c.method === 'PATCH')).toBe(false);
  });

  it('moves a photo earlier and keeps focus on its button', async () => {
    const calls = editPage(withStepPhotos([photo(1, 'a'), photo(2, 'b')]), {
      'PATCH /api/recipes/r-soda/steps/s-mix/photos/p2': () => [
        200,
        withStepPhotos([photo(2, 'b'), photo(1, 'a')]),
      ],
    });
    renderApp('/recipes/r-soda/edit');

    const group = await stepPhotos();
    expect(
      within(group).getByRole('button', { name: 'Move photo 1 of step 1 earlier' }),
    ).toBeDisabled();
    expect(
      within(group).getByRole('button', { name: 'Move photo 2 of step 1 later' }),
    ).toBeDisabled();
    fireEvent.click(within(group).getByRole('button', { name: 'Move photo 2 of step 1 earlier' }));

    await waitFor(() =>
      expect(within(group).getByLabelText('Caption for photo 1 of step 1')).toHaveValue('b'),
    );
    expect(calls.find((c) => c.method === 'PATCH')?.body).toEqual({ position: 0 });
    expect(within(group).getByLabelText('Caption for photo 2 of step 1')).toHaveValue('a');
    // The moved photo is now first, so its "earlier" button is disabled: focus goes to "later".
    await waitFor(() =>
      expect(
        within(group).getByRole('button', { name: 'Move photo 1 of step 1 later' }),
      ).toHaveFocus(),
    );
  });

  it('removes a photo after asking, and moves focus to the step photos', async () => {
    const calls = editPage(withStepPhotos([photo(1), photo(2)]), {
      'DELETE /api/recipes/r-soda/steps/s-mix/photos/p1': () => [204, null],
    });
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true);
    renderApp('/recipes/r-soda/edit');

    const group = await stepPhotos();
    fireEvent.click(within(group).getByRole('button', { name: 'Remove photo 1 of step 1' }));

    await waitFor(() => expect(within(group).getAllByRole('img')).toHaveLength(1));
    expect(within(group).getByRole('img')).toHaveAttribute('src', photo(2).url);
    expect(confirm).toHaveBeenCalledOnce();
    expect(calls.filter((c) => c.method === 'DELETE').map((c) => c.path)).toEqual([`${STEP}/p1`]);
    expect(screen.getByText('Photos for step 1')).toHaveFocus();
  });

  it('keeps the photo when removing is cancelled', async () => {
    const calls = editPage(withStepPhotos([photo(1)]), {});
    vi.spyOn(window, 'confirm').mockReturnValue(false);
    renderApp('/recipes/r-soda/edit');

    fireEvent.click(
      within(await stepPhotos()).getByRole('button', { name: 'Remove photo 1 of step 1' }),
    );

    expect(calls.some((c) => c.method === 'DELETE')).toBe(false);
  });

  it('offers no upload once a step has 6 photos, and says why', async () => {
    editPage(withStepPhotos([1, 2, 3, 4, 5, 6].map((n) => photo(n))), {});
    renderApp('/recipes/r-soda/edit');

    const group = await stepPhotos();
    expect(within(group).queryByLabelText('Add a photo to step 1')).toBeNull();
    expect(within(group).getByText('A step can have up to 6 photos.')).toBeInTheDocument();
  });

  it('asks to save a new step before it takes photos', async () => {
    editPage(withStepPhotos([]), {});
    renderApp('/recipes/r-soda/edit');

    await stepPhotos();
    fireEvent.click(screen.getByRole('button', { name: 'Add step' }));

    const added = screen.getByRole('listitem', { name: 'Step 2' });
    expect(
      within(added).getByText('Save the recipe to add photos to this step.'),
    ).toBeInTheDocument();
    expect(within(added).queryByLabelText(/Add a photo/)).toBeNull();
  });

  it('on a new recipe, asks to save before a step takes photos', async () => {
    fakeApi({ 'GET /api/units': () => [200, UNITS], 'GET /api/recipes': () => [200, []] });
    renderApp('/recipes/new');

    fireEvent.click(await screen.findByRole('button', { name: 'Add step' }));

    const step = screen.getByRole('listitem', { name: 'Step 1' });
    expect(
      within(step).getByText('Save the recipe to add photos to this step.'),
    ).toBeInTheDocument();
  });
});
