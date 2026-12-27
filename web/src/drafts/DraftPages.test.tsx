import { QueryClient } from '@tanstack/react-query';
import { act, cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { type IDBPDatabase, openDB } from 'idb';
import { afterEach, describe, expect, it, onTestFinished, vi } from 'vitest';
import type { RecipeOut } from '../api/generated/recipeasy.schemas';
import { reportReachable } from '../offline/connection';
import { draftFromRecipe, emptyDraft, emptyLine } from '../recipe-form/draft';
import { fakeApi, type Routes } from '../test/fakeApi';
import { renderApp } from '../test/render';
import { UNITS } from '../test/units';
import {
  freshDraft,
  getDraft,
  listDraftPhotos,
  listDrafts,
  type LocalDraft,
  putDraft,
  putDraftPhoto,
} from './store';
import { DRAFT_SAVE_DELAY_MS } from './DraftEditPage';
import {
  lineOut,
  recipeOut,
  recipeSummary,
  variantListEntry,
  variantSummary,
} from '../test/builders';

/** An invented recipe as the server stores it. */
function soda(revision = 3, overrides: Partial<RecipeOut> = {}): RecipeOut {
  return recipeOut({
    id: 'r-soda',
    title: 'Test soda bread',
    yield_quantity: 1,
    yield_unit: 'loaf',
    revision,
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
    ...overrides,
  });
}

const ID = '0b7c2d4e-6f81-4a3b-9c5d-7e9f1a2b3c4d';

function api(routes: Routes = {}) {
  return fakeApi({
    'GET /api/units': () => [200, UNITS],
    'GET /api/recipes': () => [200, []],
    'GET /api/ingredients': () => [200, []],
    'GET /api/recipes/r-soda': () => [200, soda()],
    'GET /api/recipes/r-soda/variants': () => [200, []],
    ...routes,
  });
}

const writes = (calls: ReturnType<typeof api>) => calls.filter((call) => call.method !== 'GET');

async function stored(fields: Partial<LocalDraft> & Pick<LocalDraft, 'form'>) {
  const draft = {
    ...freshDraft({
      id: ID,
      kind: 'new',
      recipeId: null,
      baseRevision: null,
      base: null,
      ...fields,
    }),
    ...fields,
  };
  await putDraft(draft);
  return draft;
}

afterEach(() => vi.restoreAllMocks());

describe('offline, the recipe editors keep a draft on the device', () => {
  it('"New recipe" opens a draft, marked as not saved, kept once something is typed (#392)', async () => {
    const calls = api();
    reportReachable(false);
    renderApp('/recipes/new');

    expect(await screen.findByText('On this device only: not saved to the server.')).toBeVisible();
    // Opening the form is not a draft yet: nothing typed, nothing kept.
    expect(await listDrafts()).toEqual([]);

    fireEvent.change(screen.getByLabelText('Title'), {
      target: { value: 'Oat biscuits' },
    });
    await waitFor(async () => expect(await listDrafts()).toHaveLength(1));
    const draft = (await listDrafts())[0]!;
    expect([draft.kind, draft.state, draft.recipeId]).toEqual(['new', 'unsent', null]);
    await waitFor(async () => expect((await getDraft(draft.id))?.form.title).toBe('Oat biscuits'));
    // Typed on, the same draft: not a second one.
    fireEvent.change(screen.getByLabelText('Title'), {
      target: { value: 'Oat biscuits, thin' },
    });
    await waitFor(async () =>
      expect((await getDraft(draft.id))?.form.title).toBe('Oat biscuits, thin'),
    );
    expect(await listDrafts()).toHaveLength(1);
    // Nothing went to the server: that waits for Upload.
    expect(writes(calls)).toEqual([]);
  });

  it('"New recipe" opened offline and left untouched keeps no draft (#392)', async () => {
    api();
    reportReachable(false);
    const { router } = renderApp('/recipes/new');
    expect(await screen.findByLabelText('Title')).toBeVisible();
    await act(() => router.navigate('/'));
    await act(() => new Promise((resolve) => setTimeout(resolve, DRAFT_SAVE_DELAY_MS + 50)));
    expect(await listDrafts()).toEqual([]);

    // "Done" with nothing typed goes to the drafts, keeping none either.
    await act(() => router.navigate('/recipes/new'));
    fireEvent.click(await screen.findByRole('button', { name: 'Done' }));
    await waitFor(() => expect(router.state.location.pathname).toBe('/drafts'));
    expect(await listDrafts()).toEqual([]);
  });

  it('a new draft first kept after its page was left does not take over the next page’s address', async () => {
    api();
    reportReachable(false);
    window.history.replaceState(null, '', '/');
    const { router } = renderApp('/recipes/new');
    fireEvent.change(await screen.findByLabelText('Title'), {
      target: { value: 'Oat biscuits' },
    });
    // Left before the pause is over: the draft is kept as the page closes, after the next one opened.
    await act(() => router.navigate('/'));
    await waitFor(async () => expect(await listDrafts()).toHaveLength(1));
    expect(window.location.pathname).toBe('/');
  });

  it('"Done" stays on a new draft the device would not keep, saying so (#392)', async () => {
    api();
    reportReachable(false);
    const { router } = renderApp('/recipes/new');
    fireEvent.change(await screen.findByLabelText('Title'), {
      target: { value: 'Oat biscuits' },
    });
    vi.spyOn(IDBObjectStore.prototype, 'put').mockImplementation(() => {
      throw new DOMException('full', 'QuotaExceededError');
    });
    fireEvent.click(screen.getByRole('button', { name: 'Done' }));
    expect(
      await screen.findByText(
        'Could not keep the latest changes on this device: storage may be full.',
      ),
    ).toBeVisible();
    expect(router.state.location.pathname).toBe('/recipes/new');
    expect(screen.getByLabelText('Title')).toHaveValue('Oat biscuits');
  });

  it('a draft opened again after a reload has what was typed', async () => {
    api();
    reportReachable(false);
    await stored({ form: { ...emptyDraft(), title: 'Rye crackers' } });
    renderApp(`/drafts/${ID}`);
    expect(await screen.findByLabelText('Title')).toHaveValue('Rye crackers');
  });

  it('suggests tags from the offline copy, but never calls one new (#316)', async () => {
    api({
      'GET /api/tags': () => [200, [{ id: 't-fr', name: 'French', kind: 'cuisine', parents: [] }]],
    });
    reportReachable(false);
    await stored({ form: { ...emptyDraft(), title: 'Rye crackers' } });
    renderApp(`/drafts/${ID}`);
    fireEvent.click(await screen.findByRole('button', { name: 'Add tag' }));
    const tag = screen.getByRole('textbox', { name: 'Tag 1' });
    fireEvent.change(tag, { target: { value: 'Swedish' } });
    expect(screen.queryByText(/New tag/)).toBeNull();
    fireEvent.change(tag, { target: { value: 'fre' } });
    fireEvent.click(await screen.findByRole('button', { name: 'French Cuisine' }));

    // The kept draft has the tag's own kind, so its upload is not refused for it.
    await waitFor(async () =>
      expect((await getDraft(ID))?.form.tags).toMatchObject([{ name: 'French', kind: 'cuisine' }]),
    );
  });

  it('text left in a tag box is no tag, in the draft kept or its upload (#383)', async () => {
    const calls = api({ 'GET /api/tags': () => [200, []] });
    await stored({ form: { ...emptyDraft(), title: 'Rye crackers' } });
    const { router } = renderApp(`/drafts/${ID}`);
    fireEvent.click(await screen.findByRole('button', { name: 'Add tag' }));
    const tag = screen.getByRole('textbox', { name: 'Tag 1' });
    fireEvent.change(tag, { target: { value: 'Cris' } });
    fireEvent.click(screen.getByRole('button', { name: 'Done' }));
    await waitFor(() => expect(tag).toHaveAttribute('aria-invalid', 'true'));
    expect(router.state.location.pathname).toBe(`/drafts/${ID}`);

    // Left without Done: the draft kept as typed holds no such tag, and is not sent.
    fireEvent.click(screen.getByRole('link', { name: 'All drafts' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Upload Rye crackers' }));
    expect(await screen.findByText(/open it to see what to fix/)).toBeInTheDocument();
    expect((await getDraft(ID))?.form.tags).toMatchObject([{ name: '' }]);
    expect(calls.filter((call) => call.method === 'POST')).toEqual([]);
  });

  it('finds a recipe’s variant by name for a line, and keeps it in the draft', async () => {
    const ganache = recipeSummary({ id: 'r-ganache', title: 'Ganache' });
    const vegan = { id: 'v-vegan', name: 'Vegan ganache', recipe_id: 'r-ganache' };
    api({
      'GET /api/recipes': () => [200, [ganache]],
      'GET /api/variants': () => [200, [variantListEntry({ ...vegan, base_title: 'Ganache' })]],
      'GET /api/recipes/r-ganache/variants': () => [200, [variantSummary(vegan)]],
    });
    await stored({ form: { ...emptyDraft(), title: 'Layer cake', lines: [emptyLine()] } });
    renderApp(`/drafts/${ID}`);
    fireEvent.change(await screen.findByLabelText('Ingredient'), {
      target: { value: 'vegan ganache' },
    });
    fireEvent.click(await screen.findByRole('option', { name: 'Ganache (Vegan ganache)' }));

    const select = await screen.findByLabelText('Variant of Ganache on line 1');
    await waitFor(() => expect(select).toHaveDisplayValue('Vegan ganache'));
    fireEvent.click(screen.getByRole('button', { name: 'Done' }));
    expect(await screen.findByRole('link', { name: 'Open Layer cake' })).toBeInTheDocument();
    expect((await getDraft(ID))?.form.lines.map((line) => line.item)).toEqual([
      { kind: 'recipe', id: 'r-ganache', name: 'Ganache', variantId: 'v-vegan' },
    ]);
  });

  it('opening a refused draft keeps its error; "Done" keeps the tag with the kind shown (#316)', async () => {
    api({
      'GET /api/tags': () => [200, [{ id: 't-fr', name: 'French', kind: 'cuisine', parents: [] }]],
    });
    const msg = "tag 'French' already exists with kind 'cuisine'";
    await stored({
      form: {
        ...emptyDraft(),
        title: 'Rye crackers',
        tags: [{ key: 'new-t', name: 'French', kind: 'type' }],
      },
      state: 'refused',
      problem: {
        status: 422,
        detail: { detail: [{ loc: ['body', 'tags', 0, 'kind'], msg, type: 'value_error' }] },
      },
    });
    const before = await getDraft(ID);
    renderApp(`/drafts/${ID}`);
    expect(await screen.findByText('Cuisine', { selector: '.tag-kind' })).toBeInTheDocument();
    expect(screen.getByText(/already exists with kind/)).toBeInTheDocument();
    await act(() => new Promise((resolve) => setTimeout(resolve, DRAFT_SAVE_DELAY_MS + 100)));
    expect(await getDraft(ID)).toEqual(before);

    fireEvent.click(screen.getByRole('button', { name: 'Done' }));
    // Once the page is left, with its last write done.
    expect(await screen.findByRole('link', { name: 'Open Rye crackers' })).toBeInTheDocument();
    await act(() => new Promise((resolve) => setTimeout(resolve, 100)));
    const kept = await getDraft(ID);
    expect(kept?.state).toBe('unsent');
    expect(kept?.form.tags).toMatchObject([{ name: 'French', kind: 'cuisine' }]);
  });

  it('"Edit" starts from the copy on the device, expecting its revision, once per recipe', async () => {
    api();
    reportReachable(false);
    const first = renderApp('/recipes/r-soda/edit');
    await screen.findByText('On this device only: not saved to the server.');
    const draft = (await listDrafts())[0]!;
    expect([draft.kind, draft.recipeId, draft.baseRevision, draft.form.title]).toEqual([
      'edit',
      'r-soda',
      3,
      'Test soda bread',
    ]);
    first.unmount();

    // Editing the same recipe again opens the same draft, not a second one.
    const again = renderApp('/recipes/r-soda/edit');
    await screen.findByText('On this device only: not saved to the server.');
    expect(again.router.state.location.pathname).toBe(`/drafts/${draft.id}`);
    expect(await listDrafts()).toHaveLength(1);
  });

  it('an editor open when the connection drops keeps the edit as a draft', async () => {
    api();
    renderApp('/recipes/r-soda/edit');
    const title = await screen.findByLabelText('Title');
    fireEvent.change(title, { target: { value: 'Brown soda bread' } });
    act(() => reportReachable(false));

    fireEvent.click(screen.getByRole('button', { name: 'Keep it as a draft' }));
    await screen.findByText('On this device only: not saved to the server.');
    const draft = (await listDrafts())[0]!;
    expect([draft.kind, draft.baseRevision, draft.form.title]).toEqual([
      'edit',
      3,
      'Brown soda bread',
    ]);
  });
});

describe('the Drafts page', () => {
  it('lists each draft with where it stands; Upload waits for the server', async () => {
    api();
    reportReachable(false);
    await stored({ form: { ...emptyDraft(), title: 'Oat biscuits' } });
    renderApp('/drafts');
    const item = (await screen.findByRole('link', { name: 'Oat biscuits' })).closest('li')!;
    expect(item).toHaveTextContent('New recipe');
    expect(item).toHaveTextContent('Not uploaded yet.');
    expect(within(item).getByRole('button', { name: 'Upload Oat biscuits' })).toBeDisabled();
    // The header counts them.
    expect(screen.getByRole('link', { name: 'Drafts (1)' })).toBeVisible();
  });

  it('uploads a new recipe under the draft’s id, then forgets the draft', async () => {
    const calls = api({
      'POST /api/recipes': () => [201, soda(1, { id: ID, title: 'Oat biscuits' })],
    });
    await stored({ form: { ...emptyDraft(), title: 'Oat biscuits' } });
    renderApp('/drafts');
    fireEvent.click(await screen.findByRole('button', { name: 'Upload Oat biscuits' }));

    expect(await screen.findByText('No drafts on this device.')).toBeVisible();
    expect(screen.getByRole('link', { name: 'Oat biscuits' })).toHaveAttribute(
      'href',
      `/recipes/${ID}`,
    );
    expect(writes(calls)).toEqual([
      expect.objectContaining({
        method: 'POST',
        path: '/api/recipes',
        body: expect.objectContaining({ id: ID, title: 'Oat biscuits' }),
      }),
    ]);
    expect(await listDrafts()).toEqual([]);
  });

  it('names a draft a newer version made, and neither opens, uploads nor discards it (#363)', async () => {
    const calls = api();
    await stored({ form: { ...emptyDraft(), title: 'Oat biscuits' } });
    // As a later version might store it: another shape, with none of the fields this one reads.
    const newer = { id: 'd-newer', format: 2, userId: null, recipe: { name: 'Rye crackers' } };
    // Closed at once: an open connection would block the next test's fresh database.
    const raw = async <T,>(work: (db: IDBPDatabase) => Promise<T>) => {
      const db = await openDB('recipeasy-drafts', 1);
      return work(db).finally(() => db.close());
    };
    await raw((db) => db.put('drafts', newer));
    renderApp('/drafts');

    const item = (await screen.findByText(/Kept by a newer version of the app/)).closest('li')!;
    expect(within(item).getByRole('heading')).toHaveTextContent('Untitled recipe');
    expect(item).not.toHaveTextContent('Invalid Date');
    expect(within(item).queryAllByRole('button')).toEqual([]);
    expect(within(item).queryAllByRole('link')).toEqual([]);
    // The one this version can read is still there to upload.
    expect(screen.getByRole('button', { name: 'Upload Oat biscuits' })).toBeEnabled();

    cleanup();
    renderApp('/drafts/d-newer');
    expect(await screen.findByText(/A newer version of the app kept this draft/)).toBeVisible();
    expect(screen.queryByRole('textbox')).toBeNull();
    expect(await raw((db) => db.get('drafts', 'd-newer'))).toEqual(newer);
    expect(writes(calls)).toEqual([]);
  });

  it('shows a refused draft’s errors on the inputs, once opened', async () => {
    api();
    const form = draftFromRecipe(soda());
    await stored({
      form,
      state: 'refused',
      problem: {
        status: 422,
        detail: {
          detail: [
            {
              loc: ['body', 'lines', 0, 'quantity_text'],
              msg: 'Value error, cannot read "lots"',
              type: 'value_error',
            },
          ],
        },
      },
    });
    renderApp('/drafts');
    const item = (await screen.findByRole('link', { name: 'Test soda bread' })).closest('li')!;
    expect(item).toHaveTextContent('The server refused it: open it to see what to fix');

    fireEvent.click(within(item).getByRole('link', { name: 'Open Test soda bread' }));
    expect(await screen.findByText(/cannot read "lots"/i)).toBeVisible();
  });

  it('keeps a draft with a number it cannot read, unsent, and shows the field once opened', async () => {
    const calls = api({
      'POST /api/recipes': (body) => [201, { ...soda(1), ...(body as object) } as RecipeOut],
    });
    await stored({ form: { ...emptyDraft(), title: 'Oat biscuits', workTime: 'abt 20' } });
    renderApp('/drafts');
    fireEvent.click(await screen.findByRole('button', { name: 'Upload Oat biscuits' }));
    expect(
      await screen.findByText('Not uploaded: open it to see what to fix, then upload it again.'),
    ).toBeVisible();
    expect(writes(calls)).toEqual([]);

    fireEvent.click(screen.getByRole('link', { name: 'Open Oat biscuits' }));
    const field = await screen.findByLabelText('Work time (min)');
    expect(field).toHaveValue('abt 20');
    expect(field).toHaveAccessibleDescription('Enter minutes, 0 or more.');

    // Fixed, it uploads as typed: 20 minutes is 1200 s.
    fireEvent.change(field, { target: { value: '20' } });
    fireEvent.click(screen.getByRole('button', { name: 'Done' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Upload Oat biscuits' }));
    await waitFor(async () => expect(await listDrafts()).toEqual([]));
    expect(writes(calls)).toEqual([
      expect.objectContaining({ body: expect.objectContaining({ work_time_s: 1200 }) }),
    ]);
  });

  it('keeps a draft to upload later when a proxy answers for a server that is down', async () => {
    api({ 'POST /api/recipes': () => [502, 'Bad Gateway'] });
    await stored({ form: { ...emptyDraft(), title: 'Oat biscuits' } });
    renderApp('/drafts');
    fireEvent.click(await screen.findByRole('button', { name: 'Upload Oat biscuits' }));
    expect(await screen.findByText(/Could not reach the server: the draft is kept/)).toBeVisible();
    expect(await getDraft(ID)).toMatchObject({ state: 'unsent', problem: null });
  });

  it('discards a draft only once asked', async () => {
    api();
    await stored({ form: { ...emptyDraft(), title: 'Oat biscuits' } });
    const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValue(true);
    renderApp('/drafts');
    const discard = await screen.findByRole('button', { name: 'Discard Oat biscuits' });
    fireEvent.click(discard);
    expect(await getDraft(ID)).toBeDefined();
    fireEvent.click(discard);
    await waitFor(async () => expect(await getDraft(ID)).toBeUndefined());
    expect(confirm).toHaveBeenCalledTimes(2);
  });

  it('a draft whose recipe was deleted can be kept as a new recipe', async () => {
    api();
    await stored({
      kind: 'edit',
      recipeId: 'r-soda',
      baseRevision: 3,
      base: soda(),
      form: draftFromRecipe(soda()),
      state: 'refused',
      problem: { status: 404, detail: { detail: 'no recipe' } },
    });
    renderApp('/drafts');
    fireEvent.click(await screen.findByRole('button', { name: 'Keep it as a new recipe' }));
    await waitFor(async () => expect((await getDraft(ID))?.kind).toBe('new'));
    const draft = (await getDraft(ID))!;
    expect([draft.recipeId, draft.state, draft.form.lines[0]?.id]).toEqual([
      null,
      'unsent',
      undefined,
    ]);
  });
});

describe('a draft that meets a newer version', () => {
  const conflicted = () =>
    stored({
      kind: 'edit',
      recipeId: 'r-soda',
      baseRevision: 3,
      base: soda(3),
      form: { ...draftFromRecipe(soda(3)), notes: 'Score a deep cross.' },
      state: 'conflict',
      problem: {
        status: 409,
        detail: {
          detail: 'changed',
          code: 'revision_changed',
          current: soda(5, { title: 'Brown soda bread' }),
        },
      },
    });

  it('edits on top of the server’s version, listing the draft’s change to copy in', async () => {
    api();
    await conflicted();
    renderApp(`/drafts/${ID}/conflict`);
    expect(await screen.findByRole('heading', { name: 'Notes' })).toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: 'Edit on top of the server’s version' }));

    expect(await screen.findByLabelText('Title')).toHaveValue('Brown soda bread');
    expect(
      screen.getByRole('complementary', { name: 'Your changes, to copy in' }),
    ).toHaveTextContent('Score a deep cross.');
    const draft = (await getDraft(ID))!;
    expect([draft.baseRevision, draft.state, draft.form.notes]).toEqual([5, 'unsent', '']);
  });

  it('names a sub-recipe and its variant, which the draft holds only by id (#304)', async () => {
    api({
      'GET /api/recipes': () => [200, [recipeSummary({ id: 'r-sponge', title: 'Test sponge' })]],
      'GET /api/variants': () => [200, [variantListEntry({ id: 'v-lime', name: 'Lime' })]],
    });
    const sponge = { id: 'l-sponge', ingredient_id: null, sub_recipe_id: 'r-sponge' };
    const base = soda(3, { lines: [lineOut(sponge)] });
    const current = soda(5, { lines: [lineOut({ ...sponge, sub_recipe_variant_id: 'v-lime' })] });
    await stored({
      kind: 'edit',
      recipeId: 'r-soda',
      baseRevision: 3,
      base,
      form: draftFromRecipe(base),
      state: 'conflict',
      problem: { status: 409, detail: { detail: 'x', code: 'revision_changed', current } },
    });
    renderApp(`/drafts/${ID}/conflict`);
    expect(await screen.findByText('Test sponge (variant Lime)')).toBeVisible();
    expect(screen.getAllByText('Test sponge')).toHaveLength(2);
  });

  it('keeping the server’s version forgets the draft', async () => {
    const calls = api();
    await conflicted();
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    renderApp(`/drafts/${ID}/conflict`);
    fireEvent.click(await screen.findByRole('button', { name: 'Keep the server’s version' }));
    await waitFor(async () => expect(await getDraft(ID)).toBeUndefined());
    expect(writes(calls)).toEqual([]);
  });

  it('never saves over it a draft changed since to a number it cannot read', async () => {
    const calls = api({ 'PUT /api/recipes/r-soda': () => [200, soda(6)] });
    const draft = await conflicted();
    await putDraft({ ...draft, form: { ...draft.form, totalTime: '1 hr' } });
    renderApp(`/drafts/${ID}/conflict`);
    fireEvent.click(await screen.findByRole('button', { name: 'Save mine over it' }));
    expect(await screen.findByText(/Your draft has something to fix first/)).toBeVisible();
    expect(writes(calls)).toEqual([]);
    expect((await getDraft(ID))?.form.totalTime).toBe('1 hr');

    fireEvent.click(screen.getByRole('link', { name: 'Open the draft' }));
    expect(await screen.findByLabelText('Total time (min)')).toHaveAccessibleDescription(
      'Enter minutes, 0 or more.',
    );
  });

  it('saving the draft over it expects the server’s revision', async () => {
    const calls = api({
      'PUT /api/recipes/r-soda': () => [200, soda(6)],
      'GET /api/recipes/r-soda/view': () => [404, { detail: 'not in this test' }],
    });
    await conflicted();
    renderApp(`/drafts/${ID}/conflict`);
    fireEvent.click(await screen.findByRole('button', { name: 'Save mine over it' }));
    await waitFor(async () => expect(await getDraft(ID)).toBeUndefined());
    expect(writes(calls)).toEqual([
      expect.objectContaining({
        method: 'PUT',
        body: expect.objectContaining({ expected_revision: 5, notes: 'Score a deep cross.' }),
      }),
    ]);
  });
});

describe('never losing what was typed', () => {
  it.each([
    ['Work time (min)', 'workTime', 'abt 20'],
    ['Total time (min)', 'totalTime', '1,200'],
  ])('"Done" keeps a draft holding only an unreadable %s', async (label, field, typed) => {
    api();
    reportReachable(false);
    await stored({ form: emptyDraft() });
    const { router } = renderApp(`/drafts/${ID}`);
    fireEvent.change(await screen.findByLabelText(label), { target: { value: typed } });
    fireEvent.click(screen.getByRole('button', { name: 'Done' }));
    await waitFor(() => expect(router.state.location.pathname).toBe('/drafts'));
    expect((await getDraft(ID))?.form).toMatchObject({ [field]: typed });
  });

  it('"Done" forgets a new draft nothing was typed in', async () => {
    api();
    await stored({ form: emptyDraft() });
    const { router } = renderApp(`/drafts/${ID}`);
    fireEvent.click(await screen.findByRole('button', { name: 'Done' }));
    await waitFor(() => expect(router.state.location.pathname).toBe('/drafts'));
    expect(await listDrafts()).toEqual([]);
  });

  it('keeps the form while units that never loaded are asked for again', async () => {
    const units = vi
      .fn<() => [number, unknown] | Promise<[number, unknown]>>()
      .mockReturnValueOnce([500, {}])
      .mockReturnValue(new Promise(() => {}));
    api({ 'GET /api/units': units });
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    await stored({ form: { ...emptyDraft(), title: 'Oat biscuits' } });
    renderApp(`/drafts/${ID}`, queryClient);
    fireEvent.change(await screen.findByLabelText('Title'), { target: { value: 'Rye biscuits' } });

    act(() => void queryClient.refetchQueries({ queryKey: ['/api/units'] }));
    await waitFor(() => expect(units).toHaveBeenCalledTimes(2));
    expect(screen.getByLabelText('Title')).toHaveValue('Rye biscuits');
  });

  it('keeping an edit as a draft beside an older draft of the recipe makes a second one', async () => {
    api();
    await stored({
      kind: 'edit',
      recipeId: 'r-soda',
      baseRevision: 3,
      base: soda(),
      form: { ...draftFromRecipe(soda()), notes: 'Older idea.' },
    });
    renderApp('/recipes/r-soda/edit');
    // The online editor says the device has one.
    expect(await screen.findByRole('link', { name: 'draft of this recipe' })).toHaveAttribute(
      'href',
      `/drafts/${ID}`,
    );
    fireEvent.change(screen.getByLabelText('Title'), { target: { value: 'Brown soda bread' } });
    act(() => reportReachable(false));
    const keep = screen.getByRole('button', { name: 'Keep it as a draft' });
    fireEvent.click(keep);
    fireEvent.click(keep); // a second tap makes no third draft
    await screen.findByText('On this device only: not saved to the server.');

    const drafts = await listDrafts();
    expect(drafts.map((draft) => draft.form.title).sort()).toEqual([
      'Brown soda bread',
      'Test soda bread',
    ]);
    expect((await getDraft(ID))?.form.notes).toBe('Older idea.');
  });

  it('a refused draft that is changed is no longer refused', async () => {
    api();
    await stored({
      form: { ...emptyDraft(), title: 'Oat biscuits' },
      state: 'refused',
      problem: { status: 422, detail: { detail: [] } },
    });
    renderApp(`/drafts/${ID}`);
    fireEvent.change(await screen.findByLabelText('Title'), {
      target: { value: 'Oat and honey biscuits' },
    });
    await waitFor(async () => expect((await getDraft(ID))?.state).toBe('unsent'));
    expect((await getDraft(ID))?.problem).toBeNull();
  });
});

describe('photos in a draft', () => {
  const jpeg = (size = 4) => new File([new Uint8Array(size)], 'scone.jpg', { type: 'image/jpeg' });

  it('keeps a step photo on the device, and refuses one over 10 MiB', async () => {
    api();
    reportReachable(false);
    await stored({ form: draftFromRecipe(soda(1, { steps: [] })) });
    // jsdom makes no object URLs: stand in for the two calls, and take them away after.
    const had = { create: URL.createObjectURL, revoke: URL.revokeObjectURL };
    URL.createObjectURL = () => 'blob:draft-photo';
    URL.revokeObjectURL = () => undefined;
    onTestFinished(() => {
      URL.createObjectURL = had.create;
      URL.revokeObjectURL = had.revoke;
    });
    renderApp(`/drafts/${ID}`);
    fireEvent.click(await screen.findByRole('button', { name: 'Add step' }));
    const step = await screen.findByRole('group', { name: 'Photos for step 1' });

    fireEvent.change(within(step).getByLabelText('Add a photo to step 1'), {
      target: { files: [jpeg()] },
    });
    await waitFor(async () => expect(await listDraftPhotos(ID)).toHaveLength(1));
    expect(await within(step).findByRole('img', { name: 'Photo 1 of step 1' })).toBeVisible();

    fireEvent.change(within(step).getByLabelText('Add a photo to step 1'), {
      target: { files: [jpeg(10 * 1024 * 1024 + 1)] },
    });
    expect(await within(step).findByRole('alert')).toHaveTextContent('over 10 MiB');
    expect(await listDraftPhotos(ID)).toHaveLength(1);
  });

  it('a photo picked first in a new offline recipe keeps the draft with it (#392)', async () => {
    api();
    reportReachable(false);
    const had = { create: URL.createObjectURL, revoke: URL.revokeObjectURL };
    URL.createObjectURL = () => 'blob:draft-photo';
    URL.revokeObjectURL = () => undefined;
    onTestFinished(() => {
      URL.createObjectURL = had.create;
      URL.revokeObjectURL = had.revoke;
    });
    renderApp('/recipes/new');
    const picker = await screen.findByLabelText('Add a photo');
    // An earlier test's editor may still be writing as it closes: only drafts made here count.
    const before = new Set((await listDrafts()).map((draft) => draft.id));
    const made = async () => (await listDrafts()).filter((draft) => !before.has(draft.id));
    fireEvent.change(picker, { target: { files: [jpeg()] } });
    await waitFor(async () => expect(await made()).toHaveLength(1));
    const [draft] = await made();
    await waitFor(async () => expect(await listDraftPhotos(draft!.id)).toHaveLength(1));
    expect(
      await screen.findByRole('img', { name: "The recipe's photo, kept on this device" }),
    ).toBeVisible();
  });

  it('lists a saved draft’s refused photo with why, and forgets it once asked', async () => {
    api();
    await stored({
      form: { ...emptyDraft(), title: 'Oat biscuits' },
      state: 'photos_pending',
      saved: { recipeId: ID, title: 'Oat biscuits', revision: 2, stepIds: {} },
    });
    await putDraftPhoto({
      id: 'ph-1',
      draftId: ID,
      target: { kind: 'recipe' },
      position: 0,
      caption: null,
      bytes: new Uint8Array([1]).buffer,
      type: 'image/jpeg',
      problem: 'Could not upload the photo: the file is too large.',
    });
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    renderApp('/drafts');
    const item = (await screen.findByRole('link', { name: 'Oat biscuits' })).closest('li')!;
    expect(item).toHaveAttribute('class', expect.stringContaining('photos_pending'));
    expect(item).toHaveTextContent('Saved to the server.');
    // The photos are read after the draft.
    await within(item).findByRole('button', {
      name: 'Try the refused photos of Oat biscuits again',
    });
    expect(item).toHaveTextContent(
      'The recipe photo: Could not upload the photo: the file is too large.',
    );
    fireEvent.click(
      within(item).getByRole('button', { name: 'Forget the photos of Oat biscuits' }),
    );
    await waitFor(async () => expect(await getDraft(ID)).toBeUndefined());
  });
});
