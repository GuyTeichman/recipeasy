import { openMenu, pick } from '../test/menus';
import { QueryClient } from '@tanstack/react-query';
import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { RecipeOut, RecipeView } from '../api/generated/recipeasy.schemas';
import { DISCARD_QUESTION } from '../recipe-form/useUnsavedChangesWarning';
import { type Answer, fakeApi, type Routes } from '../test/fakeApi';
import { justAfter } from '../test/justAfter';
import { renderApp } from '../test/render';
import { settled } from '../test/settled';
import { UNITS } from '../test/units';
import { reportReachable, resetConnection } from '../offline/connection';
import {
  lineOut,
  lineView,
  recipeOut,
  recipeView,
  stepOut,
  stepView,
  subRecipeView,
} from '../test/builders';

/** An invented soda bread as GET /api/recipes/:id returns it. */
function sodaBread(): RecipeOut {
  return recipeOut({
    id: 'r-soda',
    title: 'Test soda bread',
    yield_quantity: 1,
    yield_unit: 'loaf',
    work_time_s: 600,
    total_time_s: 3000,
    complexity: 2,
    revision: 1,
    lines: [
      lineOut({
        id: 'l-flour',
        quantity_text: '500 g',
        quantity: 500,
        unit: 'g',
        ingredient_id: 'i-flour',
        ingredient_name: 'wholemeal flour',
        normalised_quantity: 500,
        normalised_unit: 'g',
      }),
    ],
    steps: [
      stepOut({
        id: 's-mix',
        text: 'Mix and bake.',
        duration_s: 2400,
        temperature: 200,
        temperature_unit: 'C',
        input_line_ids: ['l-flour'],
      }),
    ],
  });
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
      extra_yields: [],
      aliases: [],
      work_time_s: null,
      total_time_s: null,
      complexity: null,
      tin_size: null,
      servings_low: null,
      servings_high: null,
      measured_weight_g: null,
      region: null,
      region_inferred: true,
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

  it('keeps what was typed while units that never loaded are asked for again', async () => {
    const units = vi
      .fn<() => [number, unknown] | Promise<[number, unknown]>>()
      .mockReturnValueOnce([500, {}])
      .mockReturnValue(new Promise(() => {}));
    fakeApi({ 'GET /api/units': units, 'GET /api/recipes': () => [200, []] });
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    renderApp('/recipes/new', queryClient);
    fireEvent.change(await screen.findByLabelText('Title'), { target: { value: 'Half-written' } });

    act(() => void queryClient.refetchQueries({ queryKey: ['/api/units'] }));
    await waitFor(() => expect(units).toHaveBeenCalledTimes(2));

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
        sub_recipe_variant_id: null,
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
        portions: [],
      },
    ]);
  });

  it('starts every step\'s "Uses" closed, with its count, so the steps stay short (#576)', async () => {
    // An invented two-step soda bread: step 1 uses both lines, step 2 uses step 1.
    const bread = sodaBread();
    const recipe: RecipeOut = {
      ...bread,
      lines: [
        ...bread.lines,
        lineOut({
          id: 'l-milk',
          quantity_text: '400 ml',
          quantity: 400,
          unit: 'ml',
          ingredient_id: 'i-milk',
          ingredient_name: 'buttermilk',
        }),
      ],
      steps: [
        stepOut({ id: 's-mix', text: 'Mix to a dough.', input_line_ids: ['l-flour', 'l-milk'] }),
        stepOut({ id: 's-bake', text: 'Bake.', input_step_ids: ['s-mix'] }),
      ],
    };
    fakeApi({
      'GET /api/units': () => [200, UNITS],
      'GET /api/recipes': () => [200, []],
      'GET /api/recipes/r-soda': () => [200, recipe],
    });
    renderApp('/recipes/r-soda/edit');

    const step1 = within(await screen.findByRole('listitem', { name: 'Step 1' }));
    const step2 = within(screen.getByRole('listitem', { name: 'Step 2' }));
    const uses1 = step1.getByText('Uses (2)').closest('details')!;
    const uses2 = step2.getByText('Uses (1)').closest('details')!;
    expect(uses1).not.toHaveAttribute('open');
    expect(uses2).not.toHaveAttribute('open');

    // Opened by the cook, it lists what the step uses, ticked; the other step stays closed.
    fireEvent.click(step1.getByText('Uses (2)'));
    await waitFor(() => expect(uses1).toHaveAttribute('open'));
    const own = step1.getByRole('group', { name: 'In this step' });
    expect(within(own).getByRole('checkbox', { name: /wholemeal flour/ })).toBeChecked();
    expect(within(own).getByRole('checkbox', { name: /buttermilk/ })).toBeChecked();
    expect(uses2).not.toHaveAttribute('open');
  });

  it('says once, on the saved recipe, what the method uses more than all of', async () => {
    const saved: RecipeOut = {
      ...sodaBread(),
      warnings: [
        { target: 'line', target_id: 'l-flour', reason: 'portion_overused' },
        { target: 'line', target_id: 'l-crumb', reason: 'portion_overused' },
        { target: 'step', target_id: 's-mix', reason: 'portion_overused' },
      ],
    };
    const view: RecipeView = {
      ...sodaView(),
      lines: [
        // An ingredient by its own name, not as its line inflects it; a sub-recipe with its variant.
        { ...viewLine('l-flour', 'wholemeal flour'), display_name: 'wholemeal flours' },
        {
          ...viewLine('l-crumb', 'Test crumble'),
          display_name: 'Test crumble (Oaty)',
          sub_recipe: subRecipeView({
            title: 'Test crumble',
            variant: { id: 'v-oaty', name: 'Oaty' },
          }),
        },
      ],
      steps: [viewStep('s-mix')],
    };
    fakeApi({
      'GET /api/units': () => [200, UNITS],
      'GET /api/recipes': () => [200, []],
      'GET /api/recipes/r-soda': () => [200, sodaBread()],
      'PUT /api/recipes/r-soda': () => [200, saved],
      'GET /api/recipes/r-soda/view': () => [200, view],
    });
    // From the recipe's page, as a cook comes: it is remembered, so it shows as soon as the save is through.
    const { router } = renderApp('/recipes/r-soda');
    fireEvent.click((await openMenu('More actions')).getByRole('menuitem', { name: 'Edit' }));

    fireEvent.click(await screen.findByRole('button', { name: 'Save changes' }));

    // Named as the view names them: an ingredient, a sub-recipe by its title and variant, a step by its number.
    // Focused as it shows, so a screen reader reads it out as the page opens, and not the heading before it.
    const shown = () => screen.queryByText(/^Saved, but the method uses more than all of/);
    const focused = await justAfter(
      () => shown() !== null,
      () => document.activeElement,
    );
    const notice = shown()!;
    expect(focused).toBe(notice);
    expect(notice).toHaveTextContent(
      'Saved, but the method uses more than all of the wholemeal flour, the Test crumble (Oaty) and step 1. ' +
        'Check the portions of its steps.',
    );
    expect(notice).toHaveFocus();
    // Said once: the history entry no longer carries it, so a reload or coming back shows none.
    await waitFor(() => expect(router.state.location.state).toBeNull());
    expect(router.state.location.pathname).toBe('/recipes/r-soda');
    expect(screen.getByText(/^Saved, but/)).toBeInTheDocument();

    // Another scale is still the same visit; going to a variant and coming back is not.
    await pick('Scale', '2×');
    await waitFor(() => expect(router.state.location.search).toBe('?factor=2'));
    expect(screen.getByText(/^Saved, but/)).toBeInTheDocument();
    await act(() => router.navigate('/recipes/r-soda/variants/v-none'));
    expect(screen.queryByText(/^Saved, but/)).toBeNull();
    await act(() => router.navigate('/recipes/r-soda'));
    await screen.findByRole('heading', { name: 'Test soda bread' });
    expect(screen.queryByText(/^Saved, but/)).toBeNull();
  });

  it('says nothing more after a save with no warnings', async () => {
    fakeApi({
      'GET /api/units': () => [200, UNITS],
      'GET /api/recipes': () => [200, []],
      'GET /api/recipes/r-soda': () => [200, sodaBread()],
      'PUT /api/recipes/r-soda': () => [200, sodaBread()],
      'GET /api/recipes/r-soda/view': () => [200, sodaView()],
    });
    renderApp('/recipes/r-soda/edit');

    fireEvent.click(await screen.findByRole('button', { name: 'Save changes' }));

    await screen.findByRole('heading', { name: 'Test soda bread' });
    expect(screen.queryByText(/more than all of/)).not.toBeInTheDocument();
  });

  it('says so for a recipe that does not exist', async () => {
    fakeApi({ 'GET /api/units': () => [200, UNITS], 'GET /api/recipes': () => [200, []] });
    renderApp('/recipes/missing/edit');
    expect(await screen.findByRole('heading', { name: 'Recipe not found' })).toBeInTheDocument();
  });
});

/** A line of a recipe view, named `name`. */
function viewLine(id: string, name: string): RecipeView['lines'][number] {
  return lineView({
    id,
    text: '100 g',
    quantity_text: '100 g',
    name,
    ingredient_id: null,
    flags: ['portion_overused'],
  });
}

/** A step of a recipe view. */
function viewStep(id: string): RecipeView['steps'][number] {
  return stepView({
    id,
    text: 'Mix and bake.',
  });
}

/** The soda bread as its view (GET /api/recipes/:id/view) shows it, without lines or steps. */
function sodaView(): RecipeView {
  return recipeView({
    id: 'r-soda',
    title: 'Test soda bread',
    units: 'metric_weight',
    yield_quantity: 1,
    yield_unit: 'loaf',
    yield_text: '1 loaf',
  });
}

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
    const view = (): RecipeView =>
      recipeView({
        id: 'r-soda',
        title: 'Test soda bread',
        units: 'metric_weight',
        yield_quantity: 1,
        yield_unit: 'loaf',
        yield_text: '1 loaf',
        photo_url: photo,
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
    const menu = await openMenu('More actions');
    fireEvent.click(menu.getByRole('menuitem', { name: 'Edit' }));
    await screen.findByRole('heading', { name: 'Edit Test soda bread' });
  }

  it('shows the new photo on coming back to the editor after an upload', async () => {
    photoServer(null);
    renderApp('/recipes/r-soda/edit');

    fireEvent.change(await screen.findByLabelText('Add a photo'), { target: { files: [jpeg()] } });
    await screen.findByRole('img', { name: 'Test soda bread' });
    await leaveAndComeBack();

    expect(screen.getByRole('img', { name: 'Test soda bread' })).toHaveAttribute(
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
    expect(screen.queryByRole('img', { name: 'Test soda bread' })).toBeNull();
  });

  it('updates the open view, and then the list, when an upload finishes after leaving', async () => {
    const server = photoServer(null, { holdUpload: true });
    renderApp('/recipes/r-soda/edit');

    fireEvent.change(await screen.findByLabelText('Add a photo'), { target: { files: [jpeg()] } });
    fireEvent.click(screen.getByRole('link', { name: 'Back to the recipe' }));
    await screen.findByRole('heading', { level: 1, name: 'Test soda bread' });
    expect(screen.queryByRole('img')).toBeNull();

    server.finishUpload();

    expect(await screen.findByRole('img', { name: 'Test soda bread' })).toHaveAttribute(
      'src',
      '/api/recipes/r-soda/photo?v=new',
    );
    fireEvent.click(screen.getByRole('link', { name: 'Recipes' }));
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

    await within(section).findByRole('img', { name: 'Test soda bread' });
    // The same element, emptied: a screen reader keeps listening to it.
    expect(within(section).getByRole('status')).toBe(status);
    expect(status).toBeEmptyDOMElement();
  });

  it('shows the current photo', async () => {
    editPage(withPhoto(), {});
    renderApp('/recipes/r-soda/edit');

    const photo = await screen.findByRole('img', { name: 'Test soda bread' });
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

    const photo = await screen.findByRole('img', { name: 'Test soda bread' });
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
    expect(screen.getByRole('img', { name: 'Test soda bread' })).toHaveAttribute(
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
    expect(screen.queryByRole('img', { name: 'Test soda bread' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Remove photo' })).toBeNull();
  });

  it('keeps the photo when removing is cancelled', async () => {
    const calls = editPage(withPhoto(), { 'DELETE /api/recipes/r-soda/photo': () => [204, null] });
    vi.spyOn(window, 'confirm').mockReturnValue(false);
    renderApp('/recipes/r-soda/edit');

    fireEvent.click(await screen.findByRole('button', { name: 'Remove photo' }));

    await settled();
    expect(calls.filter((c) => c.method === 'DELETE')).toHaveLength(0);
    expect(screen.getByRole('img', { name: 'Test soda bread' })).toBeInTheDocument();
  });

  it('reports a failed remove and keeps showing the photo', async () => {
    editPage(withPhoto(), { 'DELETE /api/recipes/r-soda/photo': () => [500, { detail: 'boom' }] });
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    renderApp('/recipes/r-soda/edit');

    fireEvent.click(await screen.findByRole('button', { name: 'Remove photo' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('Could not remove the photo: boom.');
    expect(screen.getByRole('img', { name: 'Test soda bread' })).toBeInTheDocument();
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

  it('keeps a saved step’s photos with it when a step is inserted before it', async () => {
    const calls = editPage(withStepPhotos([photo(1, 'Shaggy dough')]), {
      'PUT /api/recipes/r-soda': () => [200, withStepPhotos([photo(1)])],
    });
    renderApp('/recipes/r-soda/edit');
    await stepPhotos();

    fireEvent.click(screen.getByRole('button', { name: 'Insert step before step 1' }));

    // The new step 1 has no photos until it is saved; mixing, now step 2, keeps its own.
    const first = screen.getByRole('listitem', { name: 'Step 1' });
    expect(within(first).queryByRole('group', { name: /^Photos for step/ })).toBeNull();
    const mix = screen.getByRole('listitem', { name: 'Step 2' });
    expect(within(mix).getByRole('textbox', { name: 'Step 2' })).toHaveValue('Mix and bake.');
    expect(
      within(within(mix).getByRole('group', { name: 'Photos for step 2' })).getByLabelText(
        'Caption for photo 1 of step 2',
      ),
    ).toHaveValue('Shaggy dough');

    fireEvent.change(within(first).getByRole('textbox', { name: 'Step 1' }), {
      target: { value: 'Heat the oven.' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
    await waitFor(() => expect(calls.some((c) => c.method === 'PUT')).toBe(true));
    // The saved step goes with its id, so the server keeps its photo on it.
    const put = calls.find((c) => c.method === 'PUT')!.body as {
      steps: { id?: string; text: string; input_lines: number[] }[];
    };
    expect(put.steps.map((s) => [s.id ?? null, s.text, s.input_lines])).toEqual([
      [null, 'Heat the oven.', []],
      ['s-mix', 'Mix and bake.', [0]],
    ]);
  });

  it('does not save a caption that was not changed', async () => {
    const calls = editPage(withStepPhotos([photo(1, 'Same')]), {});
    renderApp('/recipes/r-soda/edit');

    const caption = within(await stepPhotos()).getByLabelText('Caption for photo 1 of step 1');
    fireEvent.blur(caption);

    await settled();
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

  it('keeps focus with a moved photo as its buttons come back, its place already read', async () => {
    let photos = [photo(1, 'a'), photo(2, 'b')];
    let finish = () => {};
    editPage(withStepPhotos(photos), {
      'GET /api/recipes/r-soda': () => [200, withStepPhotos(photos)],
      'PATCH /api/recipes/r-soda/steps/s-mix/photos/p2': () => {
        photos = [photo(2, 'b'), photo(1, 'a')];
        return new Promise((resolve) => {
          finish = () => resolve([200, withStepPhotos(photos)]);
        });
      },
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    renderApp('/recipes/r-soda/edit', client);
    const group = await stepPhotos();
    fireEvent.click(within(group).getByRole('button', { name: 'Move photo 2 of step 1 earlier' }));
    // Back on the tab, say: the recipe is read again before the move is answered.
    await act(() => client.invalidateQueries());
    await waitFor(() =>
      expect(within(group).getByLabelText('Caption for photo 1 of step 1')).toHaveValue('b'),
    );

    const later = within(group).getByRole('button', { name: 'Move photo 1 of step 1 later' });
    expect(later).toBeDisabled();
    setTimeout(finish);
    const focused = await justAfter(
      () => !later.matches(':disabled'),
      () => document.activeElement,
    );
    expect(focused).toBe(later);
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

    await settled();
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

describe('step photos on the edit page: overlapping and failed changes', () => {
  const photo = (step: string, n: number, caption: string | null = null) => ({
    id: `p${n}`,
    url: `/api/recipes/r-soda/steps/${step}/photos/p${n}?v=${n}`,
    caption,
  });
  const bakeStep = stepOut({
    id: 's-bake',
    text: 'Bake until hollow.',
    photos: [] as ReturnType<typeof photo>[],
  });
  /** The soda bread with these photos on its mix step and, optionally, a second (bake) step. */
  const recipeWith = (
    mix: ReturnType<typeof photo>[],
    bake?: ReturnType<typeof photo>[],
  ): RecipeOut => {
    const recipe = sodaBread();
    const steps = recipe.steps.map((step) => ({ ...step, photos: mix }));
    return { ...recipe, steps: bake ? [...steps, { ...bakeStep, photos: bake }] : steps };
  };
  const jpeg = () =>
    new File([new Uint8Array([0xff, 0xd8, 0xff])], 'peaks.jpg', { type: 'image/jpeg' });
  const MIX = '/api/recipes/r-soda/steps/s-mix/photos';

  /** A route answer held open until `release()` is called. */
  function held(answer: () => Answer) {
    let release = () => {};
    const route = () => new Promise<Answer>((done) => (release = () => done(answer())));
    return { route, release: () => release() };
  }

  function editPage(recipe: RecipeOut, routes: Routes) {
    return fakeApi({
      'GET /api/units': () => [200, UNITS],
      'GET /api/recipes': () => [200, []],
      'GET /api/recipes/r-soda': () => [200, recipe],
      ...routes,
    });
  }

  const group = (step = 1) => screen.findByRole('group', { name: `Photos for step ${step}` });

  it('keeps a caption typed while the previous one was saving', async () => {
    const patch = held(() => [200, recipeWith([photo('s-mix', 1, 'Soft')])]);
    editPage(recipeWith([photo('s-mix', 1)]), { [`PATCH ${MIX}/p1`]: patch.route });
    renderApp('/recipes/r-soda/edit');

    const caption = within(await group()).getByLabelText('Caption for photo 1 of step 1');
    fireEvent.change(caption, { target: { value: 'Soft' } });
    fireEvent.blur(caption);
    fireEvent.change(caption, { target: { value: 'Soft peaks' } });
    patch.release();

    // Let the reply land and the cache update before looking.
    await settled();
    expect(caption).toHaveValue('Soft peaks');
  });

  it('sends one caption save for Enter followed by leaving the field', async () => {
    const patch = held(() => [200, recipeWith([photo('s-mix', 1, 'Soft')])]);
    const calls = editPage(recipeWith([photo('s-mix', 1)]), { [`PATCH ${MIX}/p1`]: patch.route });
    renderApp('/recipes/r-soda/edit');

    const caption = within(await group()).getByLabelText('Caption for photo 1 of step 1');
    fireEvent.change(caption, { target: { value: 'Soft' } });
    fireEvent.keyDown(caption, { key: 'Enter' });
    fireEvent.blur(caption);
    patch.release();

    await waitFor(() => expect(caption).toHaveValue('Soft'));
    expect(calls.filter((c) => c.method === 'PATCH')).toHaveLength(1);
  });

  it('leaves move, remove and add usable while a caption saves', async () => {
    const patch = held(() => [200, recipeWith([photo('s-mix', 1, 'a'), photo('s-mix', 2)])]);
    editPage(recipeWith([photo('s-mix', 1), photo('s-mix', 2)]), {
      [`PATCH ${MIX}/p1`]: patch.route,
    });
    renderApp('/recipes/r-soda/edit');

    const photos = await group();
    const caption = within(photos).getByLabelText('Caption for photo 1 of step 1');
    fireEvent.change(caption, { target: { value: 'a' } });
    fireEvent.blur(caption);

    expect(
      within(photos).getByRole('button', { name: 'Move photo 2 of step 1 earlier' }),
    ).toBeEnabled();
    expect(within(photos).getByRole('button', { name: 'Remove photo 1 of step 1' })).toBeEnabled();
    expect(within(photos).getByLabelText('Add a photo to step 1')).toBeEnabled();
    patch.release();
  });

  it('moves focus to the step photos once the sixth upload replaces the picker', async () => {
    const five = [1, 2, 3, 4, 5].map((n) => photo('s-mix', n));
    editPage(recipeWith(five), {
      [`POST ${MIX}`]: () => [201, recipeWith([...five, photo('s-mix', 6)])],
    });
    renderApp('/recipes/r-soda/edit');

    const photos = await group();
    fireEvent.change(within(photos).getByLabelText('Add a photo to step 1'), {
      target: { files: [jpeg()] },
    });

    await within(photos).findByText('A step can have up to 6 photos.');
    expect(within(photos).getByText('Photos for step 1')).toHaveFocus();
  });

  it('moves focus to the step photos after a failed move', async () => {
    editPage(recipeWith([photo('s-mix', 1), photo('s-mix', 2)]), {
      [`PATCH ${MIX}/p2`]: () => [500, { detail: 'boom' }],
    });
    renderApp('/recipes/r-soda/edit');

    const photos = await group();
    fireEvent.click(within(photos).getByRole('button', { name: 'Move photo 2 of step 1 earlier' }));

    await within(photos).findByRole('alert');
    expect(within(photos).getByText('Photos for step 1')).toHaveFocus();
  });

  it('moves focus to the step photos after a failed remove', async () => {
    editPage(recipeWith([photo('s-mix', 1)]), {
      [`DELETE ${MIX}/p1`]: () => [500, { detail: 'boom' }],
    });
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    renderApp('/recipes/r-soda/edit');

    const photos = await group();
    fireEvent.click(within(photos).getByRole('button', { name: 'Remove photo 1 of step 1' }));

    expect(await within(photos).findByRole('alert')).toHaveTextContent(
      'Could not remove the photo: boom.',
    );
    expect(within(photos).getByText('Photos for step 1')).toHaveFocus();
  });

  it("a late reply for one step does not roll back another step's photos", async () => {
    const upload = held(() => [
      201,
      // Answered last, but read before the bake caption was saved: its bake step is stale.
      recipeWith([photo('s-mix', 1), photo('s-mix', 3)], [photo('s-bake', 2, 'old')]),
    ]);
    editPage(recipeWith([photo('s-mix', 1)], [photo('s-bake', 2, 'old')]), {
      [`POST ${MIX}`]: upload.route,
      'PATCH /api/recipes/r-soda/steps/s-bake/photos/p2': () => [
        200,
        recipeWith([photo('s-mix', 1)], [photo('s-bake', 2, 'new')]),
      ],
    });
    renderApp('/recipes/r-soda/edit');

    const mix = await group(1);
    fireEvent.change(within(mix).getByLabelText('Add a photo to step 1'), {
      target: { files: [jpeg()] },
    });
    const bakeCaption = within(await group(2)).getByLabelText('Caption for photo 1 of step 2');
    fireEvent.change(bakeCaption, { target: { value: 'new' } });
    fireEvent.blur(bakeCaption);
    await waitFor(() => expect(bakeCaption).toHaveValue('new'));
    upload.release();

    await waitFor(() => expect(within(mix).getAllByRole('img')).toHaveLength(2));
    expect(bakeCaption).toHaveValue('new');
  });

  it('asks before removing a step whose photos will be deleted on save', async () => {
    editPage(recipeWith([photo('s-mix', 1), photo('s-mix', 2)]), {});
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    renderApp('/recipes/r-soda/edit');

    await group();
    fireEvent.click(screen.getByRole('button', { name: 'Remove step 1' }));

    expect(confirm).toHaveBeenCalledWith(
      'Remove step 1? Its 2 photos will be deleted when you save.',
    );
    expect(screen.getByRole('listitem', { name: 'Step 1' })).toBeInTheDocument();

    confirm.mockReturnValue(true);
    fireEvent.click(screen.getByRole('button', { name: 'Remove step 1' }));
    expect(screen.queryByRole('listitem', { name: 'Step 1' })).toBeNull();
  });

  it('removes a step without photos without asking', async () => {
    editPage(recipeWith([]), {});
    const confirm = vi.spyOn(window, 'confirm');
    renderApp('/recipes/r-soda/edit');

    await group();
    fireEvent.click(screen.getByRole('button', { name: 'Remove step 1' }));

    expect(confirm).not.toHaveBeenCalled();
    expect(screen.queryByRole('listitem', { name: 'Step 1' })).toBeNull();
  });
});

describe('a save that meets a newer version (#106)', () => {
  type Put = { method: string; path: string; body: { title: string; expected_revision?: number } };
  const puts = (calls: { method: string; path: string; body: unknown }[]) =>
    calls.filter((c) => c.method === 'PUT' && c.path === '/api/recipes/r-soda') as Put[];
  /** What the PC saved meanwhile: revision 3, retitled, with notes. */
  const onThePc = (): RecipeOut => ({
    ...sodaBread(),
    revision: 3,
    title: 'Treacle soda bread',
    notes: 'Add treacle.',
  });
  const conflict = (): Answer => [
    409,
    { detail: 'changed', code: 'revision_changed', current: onThePc() },
  ];

  function editPage(put: (body: unknown) => Answer) {
    return fakeApi({
      'GET /api/units': () => [200, UNITS],
      'GET /api/recipes': () => [200, []],
      'GET /api/recipes/r-soda': () => [200, sodaBread()],
      'PUT /api/recipes/r-soda': put,
      'GET /api/recipes/r-soda/view': () => [404, { detail: 'not in this test' }],
      'GET /api/quantity-text': () => [200, { quantity: null, problem: null }],
    });
  }

  async function saveTitle(title: string) {
    fireEvent.change(await screen.findByLabelText('Title'), { target: { value: title } });
    fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
  }

  it('sends the revision the form opened at', async () => {
    const calls = editPage(() => [200, { ...sodaBread(), revision: 2 }]);
    renderApp('/recipes/r-soda/edit');
    await saveTitle('Brown soda bread');
    await screen.findByRole('heading', { name: 'Recipe not found' });
    expect(puts(calls).map((c) => c.body.expected_revision)).toEqual([1]);
  });

  it('counts its own photo changes, so they are no conflict', async () => {
    const calls = fakeApi({
      'GET /api/units': () => [200, UNITS],
      'GET /api/recipes': () => [200, []],
      'GET /api/recipes/r-soda': () => [200, sodaBread()],
      // The upload is write 2; the form's save then expects 2, not the 1 it opened at.
      'PUT /api/recipes/r-soda/photo': () => [
        200,
        { ...sodaBread(), revision: 2, photo_url: '/api/recipes/r-soda/photo?v=a' },
      ],
      'GET /api/recipes/r-soda/photo': () => [200, 'bytes'],
      'PUT /api/recipes/r-soda': () => [200, { ...sodaBread(), revision: 3 }],
      'GET /api/recipes/r-soda/view': () => [404, { detail: 'not in this test' }],
    });
    renderApp('/recipes/r-soda/edit');
    const file = new File([new Uint8Array([0xff, 0xd8, 0xff])], 'loaf.jpg', {
      type: 'image/jpeg',
    });
    fireEvent.change(await screen.findByLabelText('Add a photo'), { target: { files: [file] } });
    await screen.findByRole('button', { name: 'Remove photo' });
    await saveTitle('Brown soda bread');
    await screen.findByRole('heading', { name: 'Recipe not found' });
    expect(puts(calls).map((c) => c.body.expected_revision)).toEqual([2]);
  });

  it('shows the three versions of each changed field and saves nothing more', async () => {
    const calls = editPage(conflict);
    renderApp('/recipes/r-soda/edit');
    await saveTitle('Brown soda bread');

    expect(
      await screen.findByRole('heading', {
        name: 'Treacle soda bread changed while you were editing',
      }),
    ).toBeInTheDocument();
    const title = screen.getByRole('heading', { name: 'Title' }).closest('li') as HTMLElement;
    expect(
      within(title)
        .getAllByRole('definition')
        .map((d) => d.textContent),
    ).toEqual(['Test soda bread', 'Brown soda bread (changed)', 'Treacle soda bread (changed)']);
    const notes = screen.getByRole('heading', { name: 'Notes' }).closest('li') as HTMLElement;
    expect(
      within(notes)
        .getAllByRole('definition')
        .map((d) => d.textContent),
    ).toEqual(['Empty', 'Empty', 'Add treacle. (changed)']);
    // Unchanged on both sides: not listed.
    expect(screen.queryByRole('heading', { name: 'Work time (min)' })).toBeNull();
    expect(puts(calls)).toHaveLength(1);
  });

  /** The conflict screen, opened by a save that met `current`. */
  async function openConflict(
    current: RecipeOut,
    variants: () => Answer | Promise<Answer>,
    base = sodaBread(),
  ) {
    fakeApi({
      'GET /api/units': () => [200, UNITS],
      'GET /api/recipes': () => [200, []],
      'GET /api/variants': variants,
      'GET /api/recipes/r-soda': () => [200, base],
      'PUT /api/recipes/r-soda': () => [409, { code: 'revision_changed', current }],
      'GET /api/quantity-text': () => [200, { quantity: null, problem: null }],
    });
    renderApp('/recipes/r-soda/edit');
    await screen.findByLabelText('Title');
    fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
  }

  it('says so when only the order changed (#313)', async () => {
    const salt = lineOut({ id: 'l-salt', ingredient_name: 'salt' });
    const base = { ...sodaBread(), lines: [...sodaBread().lines, salt] };
    const current = { ...base, revision: 3, lines: [...base.lines].reverse() };
    await openConflict(current, () => [200, []], base);
    const heading = await screen.findByRole('heading', { name: 'Order of the ingredients' });
    expect(
      within(heading.closest('li') as HTMLElement)
        .getAllByRole('definition')
        .map((d) => d.textContent),
    ).toEqual(['As it was', 'As it was', 'Changed (changed)']);
    expect(screen.queryByText(/No field differs/)).toBeNull();
  });

  it('waits for the names of sub-recipes, and says when they could not be loaded', async () => {
    let answer: (value: Answer) => void = () => undefined;
    const variants = new Promise<Answer>((resolve) => (answer = resolve));
    await openConflict(onThePc(), () => variants);
    expect(await screen.findByText('Loading the comparison…')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Save mine over it' })).toBeNull();

    answer([404, { detail: 'not found' }]);
    expect(await screen.findByRole('button', { name: 'Save mine over it' })).toBeInTheDocument();
    expect(screen.getByText(/names of your recipes and variants could not be/)).toBeInTheDocument();
  });

  it('keeps the other version: no second save, and the recipe opens', async () => {
    const calls = editPage(conflict);
    renderApp('/recipes/r-soda/edit');
    await saveTitle('Brown soda bread');
    const keep = await screen.findByRole('button', { name: 'Keep the other version' });
    // The versions compared, in plain words (#388).
    const title = within(screen.getByRole('heading', { name: 'Title' }).parentElement!);
    expect(title.getAllByRole('term').map((term) => term.textContent)).toEqual([
      'When you started',
      'Your edit',
      'Saved meanwhile',
    ]);
    fireEvent.click(keep);
    await screen.findByRole('heading', { name: 'Recipe not found' });
    expect(puts(calls)).toHaveLength(1);
  });

  it('saves mine over it only when asked, expecting the server’s revision', async () => {
    let answered = 0;
    const calls = editPage(() => (answered++ === 0 ? conflict() : [200, onThePc()]));
    renderApp('/recipes/r-soda/edit');
    await saveTitle('Brown soda bread');
    fireEvent.click(await screen.findByRole('button', { name: 'Save mine over it' }));
    await screen.findByRole('heading', { name: 'Recipe not found' });
    expect(puts(calls).map((c) => [c.body.title, c.body.expected_revision])).toEqual([
      ['Brown soda bread', 1],
      ['Brown soda bread', 3],
    ]);
  });

  it('asks before saving mine over a server step with photos, and stops on no', async () => {
    const withPhotoStep = (): RecipeOut => ({
      ...onThePc(),
      steps: [
        ...onThePc().steps,
        stepOut({
          id: 's-glaze',
          text: 'Glaze.',
          photos: [{ id: 'p1', url: '/api/p1', caption: null }],
        }),
      ],
    });
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    const calls = editPage(() => [
      409,
      { detail: 'x', code: 'revision_changed', current: withPhotoStep() },
    ]);
    renderApp('/recipes/r-soda/edit');
    await saveTitle('Brown soda bread');
    fireEvent.click(await screen.findByRole('button', { name: 'Save mine over it' }));
    expect(confirm).toHaveBeenCalledWith(
      'Your version leaves out steps the other version has, with a photo. Saving yours deletes it. Save anyway?',
    );
    expect(puts(calls)).toHaveLength(1);
  });

  it('edits on top of the other version, listing my change to copy in', async () => {
    let answered = 0;
    const calls = editPage(() => (answered++ === 0 ? conflict() : [200, onThePc()]));
    renderApp('/recipes/r-soda/edit');
    await saveTitle('Brown soda bread');
    fireEvent.click(
      await screen.findByRole('button', { name: 'Edit on top of the other version' }),
    );

    // The form holds the server's version now; my title is listed beside it.
    expect(await screen.findByLabelText('Title')).toHaveValue('Treacle soda bread');
    expect(screen.getByLabelText('Notes')).toHaveValue('Add treacle.');
    const note = screen.getByRole('complementary', { name: 'Your changes, to copy in' });
    expect(within(note).getByText('Brown soda bread')).toBeInTheDocument();

    await saveTitle('Brown treacle soda bread');
    await screen.findByRole('heading', { name: 'Recipe not found' });
    expect(puts(calls).map((c) => [c.body.title, c.body.expected_revision])).toEqual([
      ['Brown soda bread', 1],
      ['Brown treacle soda bread', 3],
    ]);
  });
});

describe('extra yields in the form (#257)', () => {
  const routes = (stored: RecipeOut): Routes => ({
    'GET /api/units': () => [200, UNITS],
    'GET /api/recipes': () => [200, []],
    'GET /api/recipes/r-soda': () => [200, stored],
    'PUT /api/recipes/r-soda': () => [200, stored],
    'GET /api/recipes/r-soda/view': () => [404, { detail: 'not in this test' }],
  });
  const putBody = (calls: ReturnType<typeof fakeApi>) =>
    (calls.find((c) => c.method === 'PUT') as { body: Record<string, unknown> }).body;

  it('adds another yield under the main one and saves it', async () => {
    const calls = fakeApi(routes({ ...sodaBread(), yield_quantity: 1, yield_unit: 'loaf' }));
    renderApp('/recipes/r-soda/edit');
    fireEvent.click(await screen.findByRole('button', { name: '+ another yield' }));
    const row = screen.getByRole('group', { name: 'Other yield 1' });
    fireEvent.change(within(row).getByLabelText('Or makes'), { target: { value: '12' } });
    fireEvent.change(within(row).getByLabelText('Unit'), { target: { value: 'rolls' } });
    fireEvent.change(within(row).getByLabelText('Tin (optional)'), {
      target: { value: 'baking sheet' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));

    await screen.findByRole('heading', { name: 'Recipe not found' });
    expect(putBody(calls).extra_yields).toEqual([
      { quantity: 12, unit: 'rolls', note: null, tin: 'baking sheet' },
    ]);
  });

  it('keeps the stored ones, and removes one on request', async () => {
    const calls = fakeApi(
      routes({
        ...sodaBread(),
        yield_quantity: 1,
        yield_unit: 'loaf',
        extra_yields: [
          { quantity: 12, unit: 'rolls', note: null, tin: null },
          { quantity: 4, unit: 'mini loaves', note: 'bake 25 min', tin: null },
        ],
      }),
    );
    renderApp('/recipes/r-soda/edit');
    fireEvent.click(await screen.findByRole('button', { name: 'Remove other yield 1' }));
    // Focus moves to what was the next row's quantity.
    expect(screen.getByLabelText('Or makes')).toHaveFocus();
    fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));

    await screen.findByRole('heading', { name: 'Recipe not found' });
    expect(putBody(calls).extra_yields).toEqual([
      { quantity: 4, unit: 'mini loaves', note: 'bake 25 min', tin: null },
    ]);
  });

  it('refuses an empty row before saving, naming what it needs', async () => {
    const calls = fakeApi(routes({ ...sodaBread(), yield_quantity: 1, yield_unit: 'loaf' }));
    renderApp('/recipes/r-soda/edit');
    fireEvent.click(await screen.findByRole('button', { name: '+ another yield' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));

    expect(await screen.findByText('Enter a number above zero.')).toBeInTheDocument();
    expect(screen.getByText(/Say what it counts/)).toBeInTheDocument();
    expect(calls.some((c) => c.method === 'PUT')).toBe(false);
  });

  it('offers no more than five', async () => {
    fakeApi(routes({ ...sodaBread(), yield_quantity: 1, yield_unit: 'loaf' }));
    renderApp('/recipes/r-soda/edit');
    const add = await screen.findByRole('button', { name: '+ another yield' });
    for (let i = 0; i < 5; i += 1) fireEvent.click(add);
    expect(screen.getAllByLabelText('Or makes')).toHaveLength(5);
    expect(screen.queryByRole('button', { name: '+ another yield' })).not.toBeInTheDocument();
  });
});

describe('extra yields: errors on the list (#258)', () => {
  it('puts a refusal of the whole list where it takes focus', async () => {
    fakeApi({
      'GET /api/units': () => [200, UNITS],
      'GET /api/recipes': () => [200, []],
      'GET /api/recipes/r-soda': () => [
        200,
        { ...sodaBread(), extra_yields: [{ quantity: 12, unit: 'rolls', note: null, tin: null }] },
      ],
      'PUT /api/recipes/r-soda': () => [
        422,
        {
          detail: [
            {
              loc: ['body', 'extra_yields'],
              msg: 'Value error, this recipe has extra yields',
              type: 'x',
            },
          ],
        },
      ],
      'GET /api/recipes/r-soda/view': () => [404, { detail: 'not in this test' }],
    });
    renderApp('/recipes/r-soda/edit');
    fireEvent.click(await screen.findByRole('button', { name: 'Save changes' }));
    const error = await screen.findByText(/recipe has extra yields/i);
    await waitFor(() => expect(error).toHaveFocus());
  });
});

describe('other names in the form (#268)', () => {
  const others = [
    { ...sodaBread(), id: 'r-cake', title: 'Vegan chocolate cake', aliases: ['Wacky cake'] },
  ];
  const routes = (stored: RecipeOut, put: () => Answer = () => [200, stored]): Routes => ({
    'GET /api/units': () => [200, UNITS],
    'GET /api/recipes': () => [200, [stored, ...others]],
    'GET /api/recipes/r-soda': () => [200, stored],
    'PUT /api/recipes/r-soda': put,
    'GET /api/recipes/r-soda/view': () => [404, { detail: 'not in this test' }],
  });
  const putBody = (calls: ReturnType<typeof fakeApi>) =>
    (calls.find((c) => c.method === 'PUT') as { body: Record<string, unknown> }).body;

  it('adds a name with Enter and the button, removes one, and saves them in order', async () => {
    const calls = fakeApi(routes({ ...sodaBread(), aliases: ['Irish soda bread'] }));
    renderApp('/recipes/r-soda/edit');
    const box = await screen.findByLabelText('Also known as');
    fireEvent.change(box, { target: { value: '  Wheaten bread ' } });
    fireEvent.keyDown(box, { key: 'Enter' });
    fireEvent.change(box, { target: { value: 'Farl' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add name' }));
    const chips = screen.getByRole('list', { name: 'Other names' });
    expect(
      within(chips)
        .getAllByRole('listitem')
        .map((li) => li.textContent),
    ).toEqual(['Irish soda bread✕', 'Wheaten bread✕', 'Farl✕']);
    fireEvent.click(screen.getByRole('button', { name: 'Remove Irish soda bread' }));
    expect(box).toHaveFocus();
    fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));

    await screen.findByRole('heading', { name: 'Recipe not found' });
    expect(putBody(calls).aliases).toEqual(['Wheaten bread', 'Farl']);
  });

  it("refuses, as it is added, a name that is the title, listed already, or another recipe's", async () => {
    fakeApi(routes({ ...sodaBread(), aliases: ['Farl'] }));
    renderApp('/recipes/r-soda/edit');
    const box = await screen.findByLabelText('Also known as');
    const add = (name: string) => {
      fireEvent.change(box, { target: { value: name } });
      fireEvent.click(screen.getByRole('button', { name: 'Add name' }));
    };
    add('test SODA-bread');
    expect(screen.getByText('That is the title already.')).toBeInTheDocument();
    add('FARL');
    expect(screen.getByText('That name is listed already.')).toBeInTheDocument();
    add('Wacky cake!');
    expect(screen.getByText('Already another name of “Vegan chocolate cake”.')).toBeInTheDocument();
    add('vegan chocolate cake');
    expect(screen.getByText('Already the title of “Vegan chocolate cake”.')).toBeInTheDocument();
    expect(box).toHaveAttribute('aria-invalid', 'true');
    // None of them was added.
    expect(
      within(screen.getByRole('list', { name: 'Other names' })).getAllByRole('listitem'),
    ).toHaveLength(1);
  });

  it("refuses a title that is another recipe's other name before saving", async () => {
    const calls = fakeApi(routes(sodaBread()));
    renderApp('/recipes/r-soda/edit');
    fireEvent.change(await screen.findByLabelText('Title'), { target: { value: 'Wacky Cake' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
    expect(
      await screen.findByText(
        'Already another name of “Vegan chocolate cake”: pick another title.',
      ),
    ).toBeInTheDocument();
    expect(calls.some((c) => c.method === 'PUT')).toBe(false);
  });

  it("shows the server's refusal of a name on its chip", async () => {
    fakeApi(
      routes({ ...sodaBread(), aliases: ['Farl', 'Griddle bread'] }, () => [
        422,
        {
          detail: [
            {
              loc: ['body', 'aliases', 1],
              msg: "'Griddle bread' is already another name of 'Potato farls'",
              type: 'value_error',
            },
          ],
        },
      ]),
    );
    renderApp('/recipes/r-soda/edit');
    fireEvent.click(await screen.findByRole('button', { name: 'Save changes' }));
    const error = await screen.findByText(
      "Griddle bread: 'Griddle bread' is already another name of 'Potato farls'.",
    );
    await waitFor(() => expect(error).toHaveFocus());
  });

  it('offers no more than ten', async () => {
    fakeApi(
      routes({ ...sodaBread(), aliases: Array.from({ length: 10 }, (_, n) => `Bread ${n}`) }),
    );
    renderApp('/recipes/r-soda/edit');
    await screen.findByRole('list', { name: 'Other names' });
    expect(screen.queryByRole('button', { name: 'Add name' })).not.toBeInTheDocument();
    expect(screen.getByText('At most 10 other names.')).toBeInTheDocument();
  });
});

describe('deleting a recipe (#340)', () => {
  const DELETION = {
    revision: 1,
    fingerprint: 'f1',
    photo: true,
    step_photos: 2,
    imports: [],
    originals: 0,
    originals_kept: 0,
    refusal: null as string | null,
  };
  const QUESTION =
    'Delete “Test soda bread”? This cannot be undone.\n\nDeleted with it:\n• its photo\n• 2 step photos';
  afterEach(resetConnection);

  /** The edit page of a stored recipe that a delete takes away, as the server would. */
  function api(routes: Routes = {}) {
    let gone = false;
    const queries: string[] = [];
    const found = (answer: unknown): Answer => (gone ? [404, { detail: 'gone' }] : [200, answer]);
    const calls = fakeApi({
      'GET /api/units': () => [200, UNITS],
      'GET /api/recipes': () => [200, gone ? [] : [sodaBread()]],
      'GET /api/variants': () => [200, []],
      'GET /api/tags': () => [200, []],
      'GET /api/settings/shelves': () => [200, { order: [], hidden: [] }],
      'GET /api/recipes/r-soda': () => found(sodaBread()),
      'GET /api/recipes/r-soda/deletion': () => found(DELETION),
      'DELETE /api/recipes/r-soda': (_, query) => {
        queries.push(query.toString());
        gone = true;
        return [204, null];
      },
      ...routes,
    });
    return { deletes: () => calls.filter((c) => c.method === 'DELETE').length, queries };
  }
  const button = () => screen.findByRole('button', { name: 'Delete recipe' });

  it('asks, naming what goes with it, then deletes just that and says so on the recipes page', async () => {
    const { deletes, queries } = api();
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    const { router } = renderApp('/recipes/r-soda/edit');

    // Said no: nothing happens, and an edit not saved is still there.
    fireEvent.change(await screen.findByLabelText('Title'), { target: { value: 'Rye bread' } });
    fireEvent.click(await button());
    await waitFor(() => expect(confirm).toHaveBeenCalledExactlyOnceWith(QUESTION));
    await waitFor(async () => expect(await button()).toBeEnabled());
    expect(deletes()).toBe(0);
    expect(screen.getByLabelText('Title')).toHaveValue('Rye bread');

    // Said yes: not asked again about the unsaved edit.
    confirm.mockReturnValue(true);
    fireEvent.click(await button());
    const notice = await screen.findByText(/^Deleted/);
    expect(notice).toHaveTextContent('Deleted Test soda bread.');
    expect(notice).toHaveFocus();
    expect(screen.getByRole('heading', { level: 1, name: 'Recipes' })).toBeInTheDocument();
    expect(await screen.findByText('No recipes yet.')).toBeInTheDocument();
    expect(confirm).toHaveBeenCalledTimes(2);
    expect(queries).toEqual(['expected_fingerprint=f1']);
    // Said once: not again on a reload or on coming back.
    await waitFor(() => expect(router.state.location.state).toBeNull());
  });

  it('is off, with the server’s reason, while the server would refuse', async () => {
    const refusal = "recipe 'Test soda bread' has a variant 'Seeded'; delete it first";
    api({ 'GET /api/recipes/r-soda/deletion': () => [200, { ...DELETION, refusal }] });
    renderApp('/recipes/r-soda/edit');
    await waitFor(async () => expect(await button()).toBeDisabled());
    expect(await button()).toHaveAccessibleDescription(`It can’t be deleted now: ${refusal}.`);
  });

  it('asks nothing when a reason came up since the page opened', async () => {
    const refusal = "recipe 'Test soda bread' is a sub-recipe of 'Test pudding'; remove it first";
    let refuses = false;
    const { deletes } = api({
      'GET /api/recipes/r-soda/deletion': () => [
        200,
        { ...DELETION, refusal: refuses ? refusal : null },
      ],
    });
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true);
    renderApp('/recipes/r-soda/edit');
    const shown = await button();
    refuses = true;
    fireEvent.click(shown);
    expect(await screen.findByText(`It can’t be deleted now: ${refusal}.`)).toBeInTheDocument();
    expect(shown).toBeDisabled();
    expect(confirm).not.toHaveBeenCalled();
    expect(deletes()).toBe(0);
  });

  const HAS_VARIANT = "recipe 'Test soda bread' has a variant 'Seeded'; delete it first";
  it.each([
    ['a variant made meanwhile', { detail: HAS_VARIANT }, `Could not delete it: ${HAS_VARIANT}.`],
    [
      'something else to go with it by now',
      { detail: 'changed', code: 'deletion_changed' },
      'Not deleted: what goes with the recipe changed just now. Delete it again to see what.',
    ],
  ])('stays on the page when the delete is refused: %s', async (_, body, message) => {
    api({ 'DELETE /api/recipes/r-soda': () => [409, body] });
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    renderApp('/recipes/r-soda/edit');
    fireEvent.click(await button());
    expect(await screen.findByRole('alert')).toHaveTextContent(message);
    expect(screen.getByRole('heading', { name: 'Edit Test soda bread' })).toBeInTheDocument();
    expect(await button()).toBeEnabled();
  });

  it('deletes nothing when what goes with it cannot be read', async () => {
    const { deletes } = api({
      'GET /api/recipes/r-soda/deletion': () => [500, 'Internal Server Error'],
    });
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true);
    renderApp('/recipes/r-soda/edit');
    fireEvent.click(await button());
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Not deleted: could not read what goes with the recipe. Check that the server is running, then try again.',
    );
    expect(confirm).not.toHaveBeenCalled();
    expect(deletes()).toBe(0);
  });

  describe('when the answer to the delete is lost', () => {
    /** The delete fails without the server's word on it; asked then, `after` answers what goes with it. */
    async function lost(after: () => Answer) {
      let sent = false;
      const { deletes } = api({
        'DELETE /api/recipes/r-soda': () => {
          sent = true;
          throw new TypeError('Failed to fetch');
        },
        'GET /api/recipes/r-soda/deletion': () => (sent ? after() : [200, DELETION]),
      });
      vi.spyOn(window, 'confirm').mockReturnValue(true);
      renderApp('/recipes/r-soda/edit');
      fireEvent.click(await button());
      return deletes;
    }

    it('goes on as deleted when the recipe is gone', async () => {
      const deletes = await lost(() => [404, { detail: 'no recipe' }]);
      expect(await screen.findByText(/^Deleted/)).toHaveTextContent('Deleted Test soda bread.');
      expect(deletes()).toBe(1);
    });

    it('says that it is still there when it is', async () => {
      await lost(() => [200, DELETION]);
      expect(await screen.findByRole('alert')).toHaveTextContent(
        'The server did not confirm the delete, and the recipe is still there. Check that the server is running, then try again.',
      );
      expect(await button()).toBeEnabled();
    });

    it('says that it may be gone when that cannot be told either', async () => {
      await lost(() => {
        throw new TypeError('Failed to fetch');
      });
      expect(await screen.findByRole('alert')).toHaveTextContent(
        'The server did not answer, so the recipe may already be deleted. Look for it in Recipes before trying again.',
      );
    });
  });

  it('does not come back with Back', async () => {
    let gone = false;
    const seen = (answer: unknown) => (): Answer => (gone ? [404, {}] : [200, answer]);
    api({
      'GET /api/recipes/r-soda/variants': seen([]),
      'GET /api/recipes/r-soda/view': seen(
        recipeView({ id: 'r-soda', title: 'Test soda bread', lines: [], steps: [] }),
      ),
      'DELETE /api/recipes/r-soda': () => {
        gone = true;
        return [204, null];
      },
    });
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    const { router } = renderApp('/recipes/r-soda');
    await screen.findByRole('heading', { name: 'Test soda bread' });
    await act(() => router.navigate('/recipes/r-soda/edit'));
    fireEvent.click(await button());
    await screen.findByText(/^Deleted/);
    // The page then clears the notice from its history entry; a Back before that is overwritten by it.
    await waitFor(() => expect(router.state.location.state).toBeNull());
    await act(() => router.navigate(-1));
    expect(router.state.location.pathname).toBe('/recipes/r-soda'); // not the form
    expect(await screen.findByRole('heading', { name: 'Recipe not found' })).toBeInTheDocument();
  });

  /** An answer held until `send`. */
  function held(answer: Answer) {
    let send = () => {};
    const answered = new Promise<Answer>((resolve) => {
      send = () => resolve(answer);
    });
    return { answered, send: () => act(async () => send()) };
  }

  describe('a recipe saved elsewhere since the page opened', () => {
    const NOTICE =
      'Not deleted: this recipe has changed since you opened it. Look at it as it is now before deleting it.';

    async function changed(type: boolean) {
      let current = sodaBread();
      const { deletes } = api({
        'GET /api/recipes/r-soda': () => [200, current],
        'GET /api/recipes/r-soda/deletion': () => [
          200,
          { ...DELETION, revision: current.revision, fingerprint: `f${current.revision}` },
        ],
      });
      const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
      renderApp('/recipes/r-soda/edit');
      if (type) {
        fireEvent.change(await screen.findByLabelText('Title'), { target: { value: 'Rye bread' } });
      }
      const shown = await button();
      current = { ...current, revision: 2, title: 'Family soda bread' };
      fireEvent.click(shown);
      expect(await screen.findByText(NOTICE)).toBeInTheDocument();
      expect(confirm).not.toHaveBeenCalled();
      expect(deletes()).toBe(0);
      return confirm;
    }

    it('is shown again, and asked about as it is now', async () => {
      const confirm = await changed(false);
      expect(screen.getByLabelText('Title')).toHaveValue('Family soda bread');
      fireEvent.click(await button());
      await waitFor(() => expect(confirm).toHaveBeenCalledOnce());
      expect(confirm.mock.calls[0]![0]).toContain('Delete “Family soda bread”?');
    });

    it('keeps what is typed while it is being checked', async () => {
      const slow = held([200, { ...DELETION, revision: 2, fingerprint: 'f2' }]);
      let clicked = false;
      api({
        'GET /api/recipes/r-soda': () => [200, { ...sodaBread(), revision: clicked ? 2 : 1 }],
        'GET /api/recipes/r-soda/deletion': () => (clicked ? slow.answered : [200, DELETION]),
      });
      renderApp('/recipes/r-soda/edit');
      const shown = await button();
      clicked = true;
      fireEvent.click(shown);
      await screen.findByRole('button', { name: 'Checking…' });
      fireEvent.change(screen.getByLabelText('Title'), { target: { value: 'Rye bread' } });
      await slow.send();
      expect(await screen.findByText(NOTICE)).toBeInTheDocument();
      expect((await screen.findAllByText('Rye bread')).length).toBeGreaterThan(0);
    });

    it('is compared with an edit not saved, which is kept', async () => {
      await changed(true);
      expect(
        await screen.findByRole('heading', {
          name: 'Family soda bread changed while you were editing',
        }),
      ).toBeInTheDocument();
      expect(screen.getAllByText('Rye bread').length).toBeGreaterThan(0);
    });
  });

  describe('when the cook goes to another page meanwhile', () => {
    it('asks nothing once what goes with it is known', async () => {
      const slow = held([200, DELETION]);
      let clicked = false;
      const { deletes } = api({
        'GET /api/recipes/r-soda/deletion': () => (clicked ? slow.answered : [200, DELETION]),
      });
      const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true);
      const { router } = renderApp('/recipes/r-soda/edit');
      const shown = await button();
      clicked = true;
      fireEvent.click(shown);
      expect(await screen.findByRole('button', { name: 'Checking…' })).toBeInTheDocument();
      await act(() => router.navigate('/recipes/new'));
      await slow.send();
      await settled();
      expect(confirm).not.toHaveBeenCalled();
      expect(deletes()).toBe(0);
    });

    it.each([
      ['Deleted Test soda bread.', [204, null]],
      [`Test soda bread: Could not delete it: ${HAS_VARIANT}.`, [409, { detail: HAS_VARIANT }]],
    ] as [string, Answer][])(
      'says there how the delete ended, and leaves the page alone: %s',
      async (message, answer) => {
        const slow = held(answer);
        api({ 'DELETE /api/recipes/r-soda': () => slow.answered });
        vi.spyOn(window, 'confirm').mockReturnValue(true);
        const { router } = renderApp('/recipes/r-soda/edit');
        fireEvent.click(await button());
        expect(await screen.findByRole('button', { name: 'Deleting…' })).toBeInTheDocument();
        await act(() => router.navigate('/recipes/new'));
        fireEvent.change(await screen.findByLabelText('Title'), { target: { value: 'Oat bars' } });
        await slow.send();
        expect(await screen.findByText(message)).toBeInTheDocument();
        expect(router.state.location.pathname).toBe('/recipes/new');
        expect(screen.getByLabelText('Title')).toHaveValue('Oat bars');
      },
    );

    it('says how each of two ended, the one that failed too (#457)', async () => {
      const refused = held([409, { detail: HAS_VARIANT }]);
      const gone = held([204, null]);
      api({
        'DELETE /api/recipes/r-soda': () => refused.answered,
        'GET /api/recipes/r-tart': () => [
          200,
          { ...sodaBread(), id: 'r-tart', title: 'Test tart' },
        ],
        'GET /api/recipes/r-tart/deletion': () => [200, DELETION],
        'DELETE /api/recipes/r-tart': () => gone.answered,
      });
      vi.spyOn(window, 'confirm').mockReturnValue(true);
      const { router } = renderApp('/recipes/r-soda/edit');
      fireEvent.click(await button());
      expect(await screen.findByRole('button', { name: 'Deleting…' })).toBeInTheDocument();
      await act(() => router.navigate('/recipes/r-tart/edit'));
      expect(await screen.findByRole('heading', { name: 'Edit Test tart' })).toBeInTheDocument();
      fireEvent.click(await button());
      expect(await screen.findByRole('button', { name: 'Deleting…' })).toBeInTheDocument();
      await act(() => router.navigate('/recipes/new'));
      await screen.findByLabelText('Title');

      await refused.send();
      await gone.send();
      expect(await screen.findByText('Deleted Test tart.')).toBeInTheDocument();
      expect(
        screen.getByText(`Test soda bread: Could not delete it: ${HAS_VARIANT}.`),
      ).toBeInTheDocument();
    });
  });

  it('is off while offline', async () => {
    api();
    renderApp('/recipes/r-soda/edit');
    await button();
    act(() => reportReachable(false));
    expect(await button()).toBeDisabled();
    expect(await button()).toHaveAccessibleDescription('Needs a connection.');
  });
});
