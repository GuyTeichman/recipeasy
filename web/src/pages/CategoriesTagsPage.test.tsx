import { QueryClient } from '@tanstack/react-query';
import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type {
  CategoryOut,
  IngredientOut,
  RecipeSummaryOut,
  TagNodeOut,
  TagUsageOut,
} from '../api/generated/recipeasy.schemas';
import { type Call, fakeApi, type Routes } from '../test/fakeApi';
import { renderApp, stubFetch } from '../test/render';

const PATH = '/categories-and-tags';
const TAG = (id: string) => `${PATH}/tags/${id}`;
const CATEGORIES_PATH = `${PATH}/categories`;
const CATEGORY = (id: string) => `${CATEGORIES_PATH}/${id}`;

// Pantry > Tree nuts > Pistachios, and Baking apart. Tree nuts holds two ingredients.
const CATEGORIES: CategoryOut[] = [
  { id: 'c-pantry', name: 'Test pantry', parent_id: null, implied_flags: {} },
  { id: 'c-nuts', name: 'Test tree nuts', parent_id: 'c-pantry', implied_flags: {} },
  { id: 'c-pist', name: 'Test pistachios', parent_id: 'c-nuts', implied_flags: {} },
  { id: 'c-baking', name: 'Test baking', parent_id: null, implied_flags: {} },
];

const ingredient = (id: string, name: string, category_id: string | null) =>
  ({ id, name, category_id, aliases: [] }) as unknown as IngredientOut;

const INGREDIENTS = [
  ingredient('i-walnut', 'Test walnut', 'c-nuts'),
  ingredient('i-pecan', 'Test pecan', 'c-nuts'),
];

const tag = (id: string, name: string, kind: TagNodeOut['kind'], parents: string[] = []) => ({
  id,
  name,
  kind,
  parents,
});

const TAGS: TagNodeOut[] = [
  tag('t-loaf', 'Loaf', 'type'),
  tag('t-picnic', 'Picnic', 'occasion'),
  tag('t-pinic', 'Pinic', 'occasion'),
];

const USAGE: TagUsageOut[] = [
  { tag_id: 't-loaf', recipes: 0, variants: 0 },
  { tag_id: 't-picnic', recipes: 2, variants: 0 },
  { tag_id: 't-pinic', recipes: 3, variants: 1 },
];

const recipe = (id: string, title: string, tags: TagNodeOut[]) =>
  ({
    id,
    title,
    tags: tags.map(({ id, name, kind }) => ({ id, name, kind })),
  }) as unknown as RecipeSummaryOut;

function api(extra: Routes = {}) {
  return fakeApi({
    'GET /api/ingredient-categories': () => [200, CATEGORIES],
    'GET /api/ingredients': () => [200, INGREDIENTS],
    'GET /api/tags': () => [200, TAGS],
    'GET /api/tags/usage': () => [200, USAGE],
    'GET /api/recipes': () => [200, []],
    ...extra,
  });
}

/** The query strings of every request to this path, in order. */
function queriesTo(path: string): string[] {
  return vi
    .mocked(fetch)
    .mock.calls.map(([input]) => new URL(String(input), 'http://app.test'))
    .filter((url) => url.pathname === path)
    .map((url) => url.search);
}

const writes = (calls: Call[]) => calls.filter((call) => call.method !== 'GET');
const outline = () => screen.getByRole('region', { name: 'All recipe tags' });
const categoryOutline = () => screen.getByRole('region', { name: 'All ingredient categories' });
/** The open tag's or category's page, found by its heading. */
const page = (name: string) => screen.getByRole('region', { name });
const findPage = (name: string) => screen.findByRole('region', { name });
/** The outline's row for a name: the list item holding its link. */
const row = (name: string, within_ = outline()) =>
  within(within_).getAllByRole('link', { name })[0]!.closest('li')!;
const names = (list: HTMLElement) =>
  [...list.children].map(
    (item) => within(item as HTMLElement).getAllByRole('link')[0]!.textContent,
  );
const path = (router: { state: { location: { pathname: string } } }) =>
  router.state.location.pathname;

afterEach(() => vi.restoreAllMocks());

describe('the two tabs (#499)', () => {
  it('opens on the recipe tags, the ingredient categories at an address of their own', async () => {
    api();
    const { router } = renderApp(PATH);
    const tabs = await screen.findByRole('navigation', { name: 'Categories and tags' });
    expect(within(tabs).getByRole('link', { name: 'Recipe tags' })).toHaveAttribute(
      'aria-current',
      'page',
    );
    expect(await within(outline()).findByRole('link', { name: 'Loaf' })).toBeInTheDocument();

    fireEvent.click(within(tabs).getByRole('link', { name: 'Ingredient categories' }));
    expect(path(router)).toBe(CATEGORIES_PATH);
    expect(within(tabs).getByRole('link', { name: 'Ingredient categories' })).toHaveAttribute(
      'aria-current',
      'page',
    );
    expect(
      await within(categoryOutline()).findByRole('link', { name: 'Test pantry' }),
    ).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'All recipe tags' })).toBeNull();

    await act(() => router.navigate(-1));
    expect(path(router)).toBe(PATH);
    expect(await within(outline()).findByRole('link', { name: 'Loaf' })).toBeInTheDocument();
  });

  it('keeps the recipe tags tab chosen on a tag’s page', async () => {
    api();
    renderApp(TAG('t-loaf'));
    await findPage('Loaf');
    const tabs = screen.getByRole('navigation', { name: 'Categories and tags' });
    // Within the tab, not the tab's own page.
    expect(within(tabs).getByRole('link', { name: 'Recipe tags' })).toHaveAttribute(
      'aria-current',
      'true',
    );
  });

  it('heads each outline with the tab’s name, under the page’s h1', async () => {
    api();
    renderApp(PATH);
    expect(
      await within(outline()).findByRole('heading', { level: 2, name: 'Recipe tags' }),
    ).toBeInTheDocument();
  });
});

describe('when a background reload fails', () => {
  it('keeps the tag being renamed, and says the tags are as last loaded', async () => {
    api();
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    renderApp(TAG('t-loaf'), queryClient);
    fireEvent.click(within(await findPage('Loaf')).getByRole('button', { name: 'Rename' }));
    fireEvent.change(within(page('Loaf')).getByLabelText('Name'), {
      target: { value: 'Half-typed tag' },
    });

    stubFetch(500, { detail: 'down' });
    await act(() => queryClient.refetchQueries());

    expect(screen.getByDisplayValue('Half-typed tag')).toBeInTheDocument();
    expect(await screen.findByText(/Could not reload the tags/)).toBeInTheDocument();
  });

  it('keeps the category being renamed, and says the categories are as last loaded', async () => {
    api();
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    renderApp(CATEGORY('c-baking'), queryClient);
    fireEvent.click(within(await findPage('Test baking')).getByRole('button', { name: 'Rename' }));
    fireEvent.change(within(page('Test baking')).getByLabelText('Name'), {
      target: { value: 'Half-typed category' },
    });

    stubFetch(500, { detail: 'down' });
    await act(() => queryClient.refetchQueries());

    expect(screen.getByDisplayValue('Half-typed category')).toBeInTheDocument();
    expect(await screen.findByText(/Could not reload the categories/)).toBeInTheDocument();
  });
});

describe('the category outline and pages', () => {
  it('shows the top categories until one is opened, with what each holds', async () => {
    api();
    renderApp(CATEGORIES_PATH);
    const list = await within(categoryOutline()).findByRole('list', {
      name: 'Ingredient categories',
    });
    expect(names(list)).toEqual(['Test baking', 'Test pantry']);
    await waitFor(() =>
      expect(row('Test pantry', categoryOutline())).toHaveTextContent(
        'No ingredients · 1 category inside',
      ),
    );
    const open = within(categoryOutline()).getByRole('button', {
      name: 'Categories inside Test pantry',
    });
    expect(open).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(open);
    expect(open).toHaveAttribute('aria-expanded', 'true');
    expect(row('Test tree nuts', categoryOutline())).toHaveTextContent(
      '2 ingredients · 1 category inside',
    );
    expect(within(categoryOutline()).queryByRole('link', { name: 'Test pistachios' })).toBeNull();
  });

  it('adds a category under a parent', async () => {
    const calls = api({
      'POST /api/ingredient-categories': () => [
        201,
        { id: 'c-flour', name: 'Test flours', parent_id: 'c-pantry', implied_flags: {} },
      ],
    });
    renderApp(CATEGORIES_PATH);
    await within(categoryOutline()).findByRole('link', { name: 'Test pantry' });
    const form = screen.getByRole('form', { name: 'New category' });
    fireEvent.change(within(form).getByLabelText('Name'), { target: { value: 'Test flours' } });
    fireEvent.change(within(form).getByLabelText('Under'), { target: { value: 'c-pantry' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Add category' }));
    await waitFor(() =>
      expect(writes(calls)).toEqual([
        {
          method: 'POST',
          path: '/api/ingredient-categories',
          body: { name: 'Test flours', parent_id: 'c-pantry' },
        },
      ]),
    );
  });

  it('opens a category’s page from the outline: where it is, what is inside, its ingredients', async () => {
    api();
    const { router } = renderApp(CATEGORIES_PATH);
    fireEvent.click(
      await within(categoryOutline()).findByRole('button', {
        name: 'Categories inside Test pantry',
      }),
    );
    fireEvent.click(within(categoryOutline()).getByRole('link', { name: 'Test tree nuts' }));
    expect(path(router)).toBe(CATEGORY('c-nuts'));
    const nuts = await findPage('Test tree nuts');
    expect(within(nuts).getByRole('heading', { name: 'Test tree nuts' })).toHaveFocus();
    const crumbs = within(nuts).getByRole('navigation', { name: 'Breadcrumb' });
    expect(
      within(crumbs)
        .getAllByRole('link')
        .map((link) => link.textContent),
    ).toEqual(['Ingredient categories', 'Test pantry']);
    expect(
      within(within(nuts).getByRole('list', { name: 'Inside Test tree nuts' })).getByRole('link', {
        name: 'Test pistachios',
      }),
    ).toHaveAttribute('href', CATEGORY('c-pist'));
    const held = await within(nuts).findByRole('list', { name: 'Ingredients in Test tree nuts' });
    expect(
      within(held)
        .getAllByRole('link')
        .map((link) => link.getAttribute('href')),
    ).toEqual(['/ingredients/i-pecan', '/ingredients/i-walnut']);
  });

  it('renames a category', async () => {
    const calls = api({
      'PUT /api/ingredient-categories/c-pantry': (body) => [
        200,
        { id: 'c-pantry', ...(body as object) },
      ],
    });
    renderApp(CATEGORY('c-pantry'));
    fireEvent.click(within(await findPage('Test pantry')).getByRole('button', { name: 'Rename' }));
    fireEvent.change(within(page('Test pantry')).getByLabelText('Name'), {
      target: { value: 'Test larder' },
    });
    fireEvent.click(within(page('Test pantry')).getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(writes(calls)).toEqual([
        {
          method: 'PUT',
          path: '/api/ingredient-categories/c-pantry',
          body: { name: 'Test larder', parent_id: null },
        },
      ]),
    );
  });

  it('moves a category, never offering itself or a category inside it as the parent', async () => {
    const calls = api({
      'PUT /api/ingredient-categories/c-pantry': (body) => [
        200,
        { id: 'c-pantry', ...(body as object) },
      ],
    });
    renderApp(CATEGORY('c-pantry'));
    fireEvent.click(within(await findPage('Test pantry')).getByRole('button', { name: 'Move…' }));
    const parent = within(page('Test pantry')).getByLabelText('Parent') as HTMLSelectElement;
    expect([...parent.options].map((o) => o.textContent)).toEqual([
      'None (top level)',
      'Test baking',
    ]);
    fireEvent.change(parent, { target: { value: 'c-baking' } });
    fireEvent.click(within(page('Test pantry')).getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(writes(calls)).toEqual([
        {
          method: 'PUT',
          path: '/api/ingredient-categories/c-pantry',
          body: { name: 'Test pantry', parent_id: 'c-baking' },
        },
      ]),
    );
  });

  it('shows the server’s refusal of a save', async () => {
    api({
      'PUT /api/ingredient-categories/c-baking': () => [
        409,
        { detail: "'Test pantry' is already the name of category 'Test pantry'" },
      ],
    });
    renderApp(CATEGORY('c-baking'));
    fireEvent.click(within(await findPage('Test baking')).getByRole('button', { name: 'Rename' }));
    fireEvent.change(within(page('Test baking')).getByLabelText('Name'), {
      target: { value: 'Test pantry' },
    });
    fireEvent.click(within(page('Test baking')).getByRole('button', { name: 'Save' }));
    expect((await screen.findByRole('alert')).textContent).toBe(
      "Could not save: 'Test pantry' is already the name of category 'Test pantry'.",
    );
    expect(within(page('Test baking')).getByLabelText('Name')).toHaveValue('Test pantry');
  });

  it('deletes an empty category after asking, then shows the categories', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true);
    const calls = api({ 'DELETE /api/ingredient-categories/c-baking': () => [204, null] });
    const { router } = renderApp(CATEGORY('c-baking'));
    await within(await findPage('Test baking')).findByText('No ingredients');
    fireEvent.click(within(page('Test baking')).getByRole('button', { name: 'Delete' }));
    expect(confirm).toHaveBeenCalledWith('Delete the category Test baking?');
    await waitFor(() =>
      expect(writes(calls)).toEqual([
        { method: 'DELETE', path: '/api/ingredient-categories/c-baking', body: undefined },
      ]),
    );
    expect(queriesTo('/api/ingredient-categories/c-baking')).toEqual(['']);
    await waitFor(() => expect(path(router)).toBe(CATEGORIES_PATH));
  });

  it('asks where the contents of a category in use go, then moves them and deletes it', async () => {
    const calls = api({ 'DELETE /api/ingredient-categories/c-nuts': () => [204, null] });
    const { router } = renderApp(CATEGORY('c-nuts'));
    await within(await findPage('Test tree nuts')).findByText('2 ingredients');
    fireEvent.click(within(page('Test tree nuts')).getByRole('button', { name: 'Delete' }));
    const group = within(page('Test tree nuts')).getByRole('group', {
      name: 'Delete Test tree nuts',
    });
    expect(within(group).getByText(/2 ingredients and 1 subcategory/)).toBeTruthy();
    const target = within(group).getByLabelText('Move them to') as HTMLSelectElement;
    // Not into itself, nor into Pistachios, which is inside it.
    expect([...target.options].map((o) => o.textContent)).toEqual([
      'No category (subcategories go to the top level)',
      'Test baking',
      'Test pantry',
    ]);
    fireEvent.change(target, { target: { value: 'c-baking' } });
    fireEvent.click(within(group).getByRole('button', { name: 'Move and delete' }));
    await waitFor(() => expect(writes(calls)).toHaveLength(1));
    expect(queriesTo('/api/ingredient-categories/c-nuts')).toEqual([
      '?move_contents=true&move_to=c-baking',
    ]);
    // To the category it was in.
    await waitFor(() => expect(path(router)).toBe(CATEGORY('c-pantry')));
  });

  it('moves the contents of a category in use to no category', async () => {
    const calls = api({ 'DELETE /api/ingredient-categories/c-nuts': () => [204, null] });
    renderApp(CATEGORY('c-nuts'));
    await within(await findPage('Test tree nuts')).findByText('2 ingredients');
    fireEvent.click(within(page('Test tree nuts')).getByRole('button', { name: 'Delete' }));
    const target = within(page('Test tree nuts')).getByLabelText(
      'Move them to',
    ) as HTMLSelectElement;
    // Its own parent by default, so its ingredients stay inside every category above it.
    expect(target.value).toBe('c-pantry');
    fireEvent.change(target, { target: { value: '' } });
    fireEvent.click(
      within(page('Test tree nuts')).getByRole('button', { name: 'Move and delete' }),
    );
    await waitFor(() => expect(writes(calls)).toHaveLength(1));
    expect(queriesTo('/api/ingredient-categories/c-nuts')).toEqual(['?move_contents=true']);
  });

  it('asks where the contents go when a category that looked empty is refused as in use', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    api({
      'GET /api/ingredients': () => [500, {}],
      'DELETE /api/ingredient-categories/c-baking': () => [
        409,
        {
          detail:
            "category 'Test baking' still has 1 ingredient(s) and 0 subcategory(ies); move them first",
        },
      ],
    });
    renderApp(CATEGORY('c-baking'));
    fireEvent.click(within(await findPage('Test baking')).getByRole('button', { name: 'Delete' }));
    expect(await within(page('Test baking')).findByLabelText('Move them to')).toBeTruthy();
    expect(screen.queryByRole('alert')).toBeNull();
  });
});

describe('the flat recipe tags', () => {
  it('lists the tags by kind, each with how many recipes carry it', async () => {
    api({
      'GET /api/recipes': () => [
        200,
        [recipe('r-1', 'Invented sandwiches', [TAGS[1]!]), recipe('r-2', 'Invented rolls', [])],
      ],
    });
    renderApp(PATH);
    const occasions = await within(outline()).findByRole('list', { name: 'Occasion tags' });
    expect(names(occasions)).toEqual(['Picnic', 'Pinic']);
    await waitFor(() => expect(row('Picnic')).toHaveTextContent('1 recipe'));
    expect(row('Pinic')).toHaveTextContent('No recipes');
    expect(within(outline()).queryByRole('list', { name: 'Cuisine tags' })).toBeNull();
    // No buttons on the rows: a tag's actions are on its page.
    expect(within(occasions).queryAllByRole('button')).toEqual([]);
  });

  it('shows a tag’s page with how many use it and the recipes tagged with it', async () => {
    api({
      'GET /api/recipes': () => [
        200,
        [
          recipe('r-2', 'Invented sandwiches', [TAGS[2]!]),
          recipe('r-1', 'Invented lemonade', [TAGS[2]!]),
          recipe('r-3', 'Invented rolls', []),
        ],
      ],
    });
    renderApp(TAG('t-pinic'));
    const pinic = await findPage('Pinic');
    expect(await within(pinic).findByText('Occasion tag · 3 recipes, 1 variant')).toBeTruthy();
    const tagged = await within(pinic).findByRole('list', { name: 'Recipes tagged Pinic' });
    expect(
      within(tagged)
        .getAllByRole('link')
        .map((link) => [link.textContent, link.getAttribute('href')]),
    ).toEqual([
      ['Invented lemonade', '/recipes/r-1'],
      ['Invented sandwiches', '/recipes/r-2'],
    ]);
    expect(within(pinic).queryByRole('button', { name: 'Move…' })).toBeNull();
    expect(within(pinic).queryByRole('button', { name: /Add a tag inside/ })).toBeNull();
  });

  it('says a tag that is gone is gone', async () => {
    api();
    renderApp(TAG('t-gone'));
    expect(await screen.findByRole('heading', { name: 'No such tag' })).toBeInTheDocument();
  });

  it('renames a tag', async () => {
    const calls = api({
      'PUT /api/tags/t-pinic': (body) => [200, { id: 't-pinic', ...(body as object) }],
    });
    renderApp(TAG('t-pinic'));
    fireEvent.click(within(await findPage('Pinic')).getByRole('button', { name: 'Rename' }));
    fireEvent.change(within(page('Pinic')).getByLabelText('Name'), {
      target: { value: 'Garden party' },
    });
    fireEvent.click(within(page('Pinic')).getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(writes(calls)).toEqual([
        {
          method: 'PUT',
          path: '/api/tags/t-pinic',
          body: { name: 'Garden party', kind: 'occasion' },
        },
      ]),
    );
  });

  it('changes a tag’s kind', async () => {
    const calls = api({
      'PUT /api/tags/t-pinic': (body) => [200, { id: 't-pinic', ...(body as object) }],
    });
    renderApp(TAG('t-pinic'));
    fireEvent.click(within(await findPage('Pinic')).getByRole('button', { name: 'Change kind' }));
    fireEvent.change(within(page('Pinic')).getByLabelText('Kind'), { target: { value: 'other' } });
    fireEvent.click(within(page('Pinic')).getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(writes(calls)).toEqual([
        { method: 'PUT', path: '/api/tags/t-pinic', body: { name: 'Pinic', kind: 'other' } },
      ]),
    );
  });

  it('merges a tag into another after saying what happens, then shows the kept tag', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true);
    const calls = api({ 'POST /api/tags/t-pinic/merge': () => [200, TAGS[1]] });
    const { router } = renderApp(TAG('t-pinic'));
    fireEvent.click(within(await findPage('Pinic')).getByRole('button', { name: 'Merge…' }));
    const into = within(page('Pinic')).getByLabelText('Merge into') as HTMLSelectElement;
    // Nothing chosen to begin with, so one stray press merges nothing (#388).
    expect([...into.options].map((o) => o.textContent)).toEqual([
      'Choose a tag…',
      'Loaf',
      'Picnic',
    ]);
    expect(into.value).toBe('');
    const mergeButton = within(page('Pinic')).getByRole('button', { name: 'Merge' });
    expect(mergeButton).toBeDisabled();
    fireEvent.click(mergeButton);
    expect(confirm).not.toHaveBeenCalled();
    fireEvent.change(into, { target: { value: 't-picnic' } });
    expect(mergeButton).toBeEnabled();
    fireEvent.click(within(page('Pinic')).getByRole('button', { name: 'Merge' }));
    expect(confirm).toHaveBeenCalledWith(
      'Merge Pinic into Picnic? Every recipe and variant tagged Pinic is tagged Picnic instead, ' +
        'and Pinic is removed. This cannot be undone.',
    );
    await waitFor(() =>
      expect(writes(calls)).toEqual([
        { method: 'POST', path: '/api/tags/t-pinic/merge', body: { into: 't-picnic' } },
      ]),
    );
    await waitFor(() => expect(path(router)).toBe(TAG('t-picnic')));
  });

  it.each([
    [1, 0, '1 recipe uses it; it comes off that one.'],
    [0, 1, '1 variant uses it; it comes off that one.'],
    [1, 1, '1 recipe and 1 variant use it; it comes off all of them.'],
    [2, 0, '2 recipes use it; it comes off all of them.'],
  ])(
    'counts %i recipes and %i variants in the delete question',
    async (recipes, variants, says) => {
      const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
      api({ 'GET /api/tags/usage': () => [200, [{ tag_id: 't-pinic', recipes, variants }]] });
      renderApp(TAG('t-pinic'));
      await within(await findPage('Pinic')).findByText(/^Occasion tag · [12]/);
      fireEvent.click(within(page('Pinic')).getByRole('button', { name: 'Delete' }));
      expect(confirm).toHaveBeenCalledWith(`Delete the tag Pinic? ${says} This cannot be undone.`);
    },
  );

  it('asks before deleting a tag in use and keeps it if the cook says no; deleted, shows the outline', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    const calls = api({ 'DELETE /api/tags/t-pinic': () => [204, null] });
    const { router } = renderApp(TAG('t-pinic'));
    await within(await findPage('Pinic')).findByText('Occasion tag · 3 recipes, 1 variant');
    fireEvent.click(within(page('Pinic')).getByRole('button', { name: 'Delete' }));
    expect(confirm).toHaveBeenCalledWith(
      'Delete the tag Pinic? 3 recipes and 1 variant use it; it comes off all of them. ' +
        'This cannot be undone.',
    );
    expect(writes(calls)).toEqual([]);

    confirm.mockReturnValue(true);
    fireEvent.click(within(page('Pinic')).getByRole('button', { name: 'Delete' }));
    await waitFor(() =>
      expect(writes(calls)).toEqual([
        { method: 'DELETE', path: '/api/tags/t-pinic', body: undefined },
      ]),
    );
    await waitFor(() => expect(path(router)).toBe(PATH));
  });
});

describe('the type tag outline and pages (#317, #499)', () => {
  // Swiss meringue is four levels down, and in two places, as Meringue buttercreams is.
  const TREE: TagNodeOut[] = [
    tag('butter', 'Buttercreams', 'type', ['frost']),
    tag('cookie', 'Cookies', 'type'),
    tag('french', 'French', 'cuisine'),
    tag('frost', 'Frostings', 'type'),
    tag('mbc', 'Meringue buttercreams', 'type', ['butter', 'mer']),
    tag('mer', 'Meringues', 'type'),
    tag('smbc', 'Swiss meringue', 'type', ['mbc']),
  ];
  const byId = (id: string) => TREE.find((t) => t.id === id)!;
  const RECIPES = [
    recipe('r-smbc', 'Invented vanilla SMBC', [byId('smbc')]),
    recipe('r-mac', 'Invented macarons', [byId('french')]),
  ];
  const tree = (extra: Routes = {}) =>
    api({
      'GET /api/tags': () => [200, TREE],
      'GET /api/tags/usage': () => [
        200,
        TREE.map(({ id }) => ({
          tag_id: id,
          recipes: id === 'smbc' || id === 'french' ? 1 : 0,
          variants: 0,
        })),
      ],
      'GET /api/recipes': () => [200, RECIPES],
      ...extra,
    });
  /** A tree whose reads give what its writes stored: `tags` and the PUTs, DELETEs and merges of `extra`. */
  const editable = (extra: (set: (tags: TagNodeOut[]) => void) => Routes) => {
    let tags = TREE;
    return tree({ 'GET /api/tags': () => [200, tags], ...extra((next) => (tags = next)) });
  };
  const types = () => within(outline()).getByRole('list', { name: 'Type tags' });
  const under = (name: string, list = outline()) =>
    within(list).getByRole('list', { name: `Inside ${name}` });
  const openRow = (name: string) =>
    fireEvent.click(within(outline()).getAllByRole('button', { name: `Tags inside ${name}` })[0]!);
  // The Move form's "Belongs to" (#388): the parents chosen, as chips, and a box to find another.
  const chips = (name: string) =>
    within(within(page(name)).getByRole('group', { name: 'Belongs to' }))
      .queryAllByRole('listitem')
      .map((chip) => chip.textContent?.replace('×', '').trim());
  const findBox = () => screen.queryByRole('combobox', { name: 'Add a tag it belongs to' });
  const matches = () => screen.queryAllByRole('option').map((option) => option.textContent);
  const find = (text: string) => fireEvent.change(findBox()!, { target: { value: text } });
  const action = async (name: string, button: string) =>
    fireEvent.click(within(await findPage(name)).getByRole('button', { name: button }));

  describe('the outline', () => {
    it('shows only the top tags until one is opened, each with its recipes and the tags inside', async () => {
      tree();
      renderApp(PATH);
      await within(outline()).findByRole('link', { name: 'Frostings' });
      expect(names(types())).toEqual(['Cookies', 'Meringues', 'Frostings']);
      await waitFor(() => expect(row('Frostings')).toHaveTextContent('1 recipe · 1 tag inside'));
      expect(row('Meringues')).toHaveTextContent('1 recipe · 1 tag inside');
      expect(row('Cookies')).toHaveTextContent('No recipes');
      expect(row('Cookies')).not.toHaveTextContent('inside');
      expect(within(outline()).queryByRole('button', { name: 'Tags inside Cookies' })).toBeNull();
      expect(within(outline()).queryByRole('link', { name: 'Buttercreams' })).toBeNull();

      const open = within(outline()).getByRole('button', { name: 'Tags inside Frostings' });
      expect(open).toHaveAttribute('aria-expanded', 'false');
      fireEvent.click(open);
      expect(open).toHaveAttribute('aria-expanded', 'true');
      expect(names(under('Frostings'))).toEqual(['Buttercreams']);
      expect(row('Buttercreams')).toHaveTextContent('1 recipe · 1 tag inside');
      // Only one level opens at a time.
      expect(within(outline()).queryByRole('link', { name: 'Meringue buttercreams' })).toBeNull();
      fireEvent.click(open);
      expect(within(outline()).queryByRole('link', { name: 'Buttercreams' })).toBeNull();
    });

    it('lists a tag under several under each, saying where else it is', async () => {
      tree();
      renderApp(PATH);
      await within(outline()).findByRole('link', { name: 'Frostings' });
      openRow('Meringues');
      openRow('Frostings');
      openRow('Buttercreams');
      expect(within(under('Meringues')).getByText('also under Buttercreams')).toBeInTheDocument();
      expect(within(under('Buttercreams')).getByText('also under Meringues')).toBeInTheDocument();
      expect(
        within(outline()).getAllByRole('link', { name: 'Meringue buttercreams' }),
      ).toHaveLength(2);
    });

    it('finds a tag anywhere in the tree, opening the way to it', async () => {
      tree();
      renderApp(PATH);
      fireEvent.change(await within(outline()).findByLabelText('Find a tag'), {
        target: { value: 'swiss' },
      });
      // Both of its places, with every tag above them open; Cookies and French are left out.
      expect(within(outline()).getAllByRole('link', { name: 'Swiss meringue' })).toHaveLength(2);
      expect(names(types())).toEqual(['Meringues', 'Frostings']);
      expect(within(outline()).queryByRole('list', { name: 'Cuisine tags' })).toBeNull();
      expect(
        within(outline()).getAllByRole('button', { name: 'Tags inside Frostings' })[0],
      ).toHaveAttribute('aria-expanded', 'true');

      fireEvent.change(within(outline()).getByLabelText('Find a tag'), {
        target: { value: 'nothing' },
      });
      expect(within(outline()).getByText('No tag matches.')).toBeInTheDocument();
    });

    it('claims no tags inside a match whose tags inside are left out of a search', async () => {
      tree();
      renderApp(PATH);
      fireEvent.change(await within(outline()).findByLabelText('Find a tag'), {
        target: { value: 'butter' },
      });
      // Swiss meringue, inside Meringue buttercreams, does not match.
      await waitFor(() => expect(row('Buttercreams')).toHaveTextContent('1 recipe · 1 tag inside'));
      const mbc = row('Meringue buttercreams');
      expect(mbc).not.toHaveTextContent('inside');
      expect(within(mbc).queryByRole('button')).toBeNull();
    });

    it('shows only the kinds chosen, any number of them', async () => {
      tree();
      renderApp(PATH);
      await within(outline()).findByRole('list', { name: 'Type tags' });
      const cuisine = within(outline()).getByRole('button', { name: 'Cuisine' });
      expect(cuisine).toHaveAttribute('aria-pressed', 'false');
      fireEvent.click(cuisine);
      expect(cuisine).toHaveAttribute('aria-pressed', 'true');
      expect(within(outline()).queryByRole('list', { name: 'Type tags' })).toBeNull();
      expect(names(within(outline()).getByRole('list', { name: 'Cuisine tags' }))).toEqual([
        'French',
      ]);
      fireEvent.click(within(outline()).getByRole('button', { name: 'Type' }));
      expect(within(outline()).getByRole('list', { name: 'Type tags' })).toBeInTheDocument();
      fireEvent.click(cuisine);
      fireEvent.click(within(outline()).getByRole('button', { name: 'Type' }));
      // None chosen: every kind.
      expect(within(outline()).getByRole('list', { name: 'Cuisine tags' })).toBeInTheDocument();
      expect(within(outline()).getByRole('list', { name: 'Type tags' })).toBeInTheDocument();
    });

    it('hides the unused tags, keeping those above a used one', async () => {
      tree();
      renderApp(PATH);
      await waitFor(() => expect(row('Frostings')).toHaveTextContent('1 recipe'));
      const hide = within(outline()).getByRole('button', { name: 'Hide unused' });
      fireEvent.click(hide);
      expect(hide).toHaveAttribute('aria-pressed', 'true');
      expect(names(types())).toEqual(['Meringues', 'Frostings']);
      openRow('Frostings');
      expect(names(under('Frostings'))).toEqual(['Buttercreams']);
      expect(names(within(outline()).getByRole('list', { name: 'Cuisine tags' }))).toEqual([
        'French',
      ]);
    });

    it('opens a tag’s page from its row, moving focus to its heading', async () => {
      tree();
      const { router } = renderApp(PATH);
      await within(outline()).findByRole('link', { name: 'Frostings' });
      openRow('Frostings');
      fireEvent.click(within(outline()).getByRole('link', { name: 'Buttercreams' }));
      expect(path(router)).toBe(TAG('butter'));
      const butter = await findPage('Buttercreams');
      expect(within(butter).getByRole('heading', { name: 'Buttercreams' })).toHaveFocus();
      // Its row is marked as the one open.
      expect(within(outline()).getByRole('link', { name: 'Buttercreams' })).toHaveAttribute(
        'aria-current',
        'page',
      );
    });

    it('puts focus back on the tag’s row on the way back from its page', async () => {
      tree();
      const { router } = renderApp(PATH);
      await within(outline()).findByRole('link', { name: 'Frostings' });
      openRow('Frostings');
      fireEvent.click(within(outline()).getByRole('link', { name: 'Buttercreams' }));
      await findPage('Buttercreams');
      await act(() => router.navigate(-1));
      await waitFor(() =>
        expect(within(outline()).getByRole('link', { name: 'Buttercreams' })).toHaveFocus(),
      );
    });

    it('opens the way to the tag whose page is open', async () => {
      tree();
      renderApp(TAG('smbc'));
      await findPage('Swiss meringue');
      expect(within(outline()).getAllByRole('link', { name: 'Swiss meringue' })).toHaveLength(2);
    });

    it('reads tags listed without parents, as an old copy has them', async () => {
      tree({
        'GET /api/tags': () => [200, TREE.map(({ id, name, kind }) => ({ id, name, kind }))],
      });
      renderApp(PATH);
      await within(outline()).findByRole('link', { name: 'Frostings' });
      expect(types().children).toHaveLength(6);
    });
  });

  describe('a tag’s page', () => {
    it('shows where it is, its kind, its recipes own and with the tags inside, and what is inside', async () => {
      tree();
      renderApp(TAG('butter'));
      const butter = await findPage('Buttercreams');
      const crumbs = within(butter).getByRole('navigation', { name: 'Breadcrumb' });
      expect(
        within(crumbs)
          .getAllByRole('link')
          .map((link) => [link.textContent, link.getAttribute('href')]),
      ).toEqual([
        ['Recipe tags', PATH],
        ['Frostings', TAG('frost')],
      ]);
      expect(
        await within(butter).findByText(
          'Type tag · No recipes of its own · 1 recipe counting the tags inside',
        ),
      ).toBeInTheDocument();
      const inside = within(butter).getByRole('list', { name: 'Inside Buttercreams' });
      expect(within(inside).getByRole('link', { name: 'Meringue buttercreams' })).toHaveAttribute(
        'href',
        TAG('mbc'),
      );
      expect(within(inside).getByText('also under Meringues')).toBeInTheDocument();
      expect(within(butter).getByText('No recipe carries it itself.')).toBeInTheDocument();
      expect(
        within(butter).getByRole('link', { name: 'Every recipe under Buttercreams, on its shelf' }),
      ).toHaveAttribute('href', '/shelves/butter');
    });

    it('says what else a tag under several sits under, and lists its recipes', async () => {
      tree();
      renderApp(TAG('mbc'));
      const mbc = await findPage('Meringue buttercreams');
      // The outline lists it first under Meringues.
      const crumbs = within(mbc).getByRole('navigation', { name: 'Breadcrumb' });
      expect(
        within(crumbs)
          .getAllByRole('link')
          .map((link) => link.textContent),
      ).toEqual(['Recipe tags', 'Meringues']);
      expect(within(mbc).getByText('Also under Buttercreams')).toBeInTheDocument();

      fireEvent.click(within(mbc).getByRole('link', { name: 'Swiss meringue' }));
      const smbc = await findPage('Swiss meringue');
      expect(await within(smbc).findByText('Type tag · 1 recipe')).toBeInTheDocument();
      expect(
        within(within(smbc).getByRole('list', { name: 'Recipes tagged Swiss meringue' })).getByRole(
          'link',
          { name: 'Invented vanilla SMBC' },
        ),
      ).toHaveAttribute('href', '/recipes/r-smbc');
    });

    it('moves a tag under others, and shows it there at once', async () => {
      const calls = editable((set) => ({
        'PUT /api/tags/butter': (body) => {
          const saved = { ...byId('butter'), ...(body as { parents: string[] }) };
          set(TREE.map((t) => (t.id === 'butter' ? saved : t)));
          return [200, saved];
        },
      }));
      renderApp(TAG('butter'));
      await action('Buttercreams', 'Move…');
      expect(chips('Buttercreams')).toEqual(['Frostings']);
      expect(findBox()).toHaveFocus();
      // Not itself, nor the two inside it, nor a cuisine, nor the one chosen already.
      expect(matches()).toEqual(['Cookies', 'Meringues']);
      find('mer');
      expect(matches()).toEqual(['Meringues']);
      fireEvent.click(screen.getByRole('option', { name: 'Meringues' }));
      // Chosen, it is a chip, and the box is empty again, ready for the next.
      expect(chips('Buttercreams')).toEqual(['Frostings', 'Meringues']);
      expect(findBox()).toHaveValue('');
      expect(findBox()).toHaveFocus();
      fireEvent.click(
        within(page('Buttercreams')).getByRole('button', { name: 'Remove Frostings' }),
      );
      expect(chips('Buttercreams')).toEqual(['Meringues']);
      fireEvent.click(within(page('Buttercreams')).getByRole('button', { name: 'Save' }));
      await waitFor(() =>
        expect(
          within(
            within(page('Buttercreams')).getByRole('navigation', { name: 'Breadcrumb' }),
          ).getByRole('link', { name: 'Meringues' }),
        ).toBeInTheDocument(),
      );
      expect(writes(calls)).toEqual([
        {
          method: 'PUT',
          path: '/api/tags/butter',
          body: { name: 'Buttercreams', kind: 'type', parents: ['mer'] },
        },
      ]);
      expect(findBox()).toBeNull();
      expect(within(page('Buttercreams')).getByRole('button', { name: 'Move…' })).toHaveFocus();
    });

    it('leaves the parents out of a rename', async () => {
      const calls = tree({ 'PUT /api/tags/butter': () => [200, TREE[0]] });
      renderApp(TAG('butter'));
      await action('Buttercreams', 'Rename');
      fireEvent.change(within(page('Buttercreams')).getByLabelText('Name'), {
        target: { value: 'Butter creams' },
      });
      fireEvent.click(within(page('Buttercreams')).getByRole('button', { name: 'Save' }));
      await waitFor(() => expect(writes(calls)).toHaveLength(1));
      expect(writes(calls)[0]!.body).toEqual({ name: 'Butter creams', kind: 'type' });
    });

    it('says where each match sits, picks one with the keyboard, and stops at 3', async () => {
      tree();
      renderApp(TAG('smbc'));
      await action('Swiss meringue', 'Move…');
      expect(chips('Swiss meringue')).toEqual(['Meringue buttercreams']);
      find('butt');
      expect(matches()).toEqual(['Buttercreams · in Frostings']);
      fireEvent.keyDown(findBox()!, { key: 'Enter' });
      expect(chips('Swiss meringue')).toEqual(['Meringue buttercreams', 'Buttercreams']);
      expect(screen.getByText(/^Up to 3/)).toHaveTextContent(
        'Up to 3 · a tag can’t go under itself or under anything inside it.',
      );
      find('cook');
      fireEvent.keyDown(findBox()!, { key: 'Enter' });

      expect(chips('Swiss meringue')).toEqual(['Meringue buttercreams', 'Buttercreams', 'Cookies']);
      expect(findBox()).toBeNull();
      expect(screen.getByText('Up to 3: remove one to choose another.')).toBeInTheDocument();
      fireEvent.click(
        within(page('Swiss meringue')).getByRole('button', { name: 'Remove Cookies' }),
      );
      expect(findBox()).toHaveFocus();
    });

    it('never saves on an Enter in the box that picks nothing', async () => {
      const calls = tree();
      renderApp(TAG('butter'));
      await action('Buttercreams', 'Move…');
      find('zzz');
      expect(matches()).toEqual([]);
      const enter = new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true });
      findBox()!.dispatchEvent(enter);
      expect(enter.defaultPrevented).toBe(true);
      expect(chips('Buttercreams')).toEqual(['Frostings']);
      expect(writes(calls)).toEqual([]);
    });

    it('says a type tag under nothing is a shelf of its own', async () => {
      tree();
      renderApp(TAG('butter'));
      await action('Buttercreams', 'Move…');
      expect(screen.queryByText(/shelf of its own/)).toBeNull();
      fireEvent.click(
        within(page('Buttercreams')).getByRole('button', { name: 'Remove Frostings' }),
      );
      expect(chips('Buttercreams')).toEqual([]);
      // No empty list for a screen reader to land on.
      expect(
        within(within(page('Buttercreams')).getByRole('group', { name: 'Belongs to' })).queryByRole(
          'list',
        ),
      ).toBeNull();
      expect(screen.getByText('Under no other tag, it is a shelf of its own.')).toBeInTheDocument();
    });

    it('shows the server’s refusal on the page, keeping the form', async () => {
      const detail =
        "too deep: under 'Buttercreams' a path would be 5 levels long, and a path has at most 4";
      tree({
        'PUT /api/tags/mer': () => [
          422,
          { detail: [{ loc: ['body', 'parents', 0], msg: detail }] },
        ],
      });
      renderApp(TAG('mer'));
      await action('Meringues', 'Move…');
      find('butter');
      fireEvent.click(screen.getByRole('option', { name: 'Buttercreams · in Frostings' }));
      fireEvent.click(within(page('Meringues')).getByRole('button', { name: 'Save' }));
      expect(await within(page('Meringues')).findByRole('alert')).toHaveTextContent(
        `Could not save: ${detail}.`,
      );
      expect(chips('Meringues')).toEqual(['Buttercreams']);
    });

    it('explains why a linked tag cannot change kind', async () => {
      tree();
      renderApp(TAG('butter'));
      await action('Buttercreams', 'Change kind');
      fireEvent.change(within(page('Buttercreams')).getByLabelText('Kind'), {
        target: { value: 'cuisine' },
      });
      expect(
        screen.getByText(
          'Only type tags can belong to one another. To change the kind, first take it out from ' +
            'under Frostings with Move… and move the 1 tag inside it elsewhere.',
        ),
      ).toBeInTheDocument();
    });

    it('says what deleting or merging does to the tags inside', async () => {
      const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
      const calls = tree();
      renderApp(TAG('butter'));
      await within(await findPage('Buttercreams')).findByText(/No recipes of its own/);
      fireEvent.click(within(page('Buttercreams')).getByRole('button', { name: 'Delete' }));
      expect(confirm).toHaveBeenLastCalledWith(
        'Delete the tag Buttercreams? Nothing uses it. The tag under it, Meringue buttercreams, ' +
          'moves up under Frostings. This cannot be undone.',
      );
      fireEvent.click(within(page('Buttercreams')).getByRole('button', { name: 'Merge…' }));
      fireEvent.change(screen.getByLabelText('Merge into'), { target: { value: 'frost' } });
      fireEvent.click(within(page('Buttercreams')).getByRole('button', { name: 'Merge' }));
      expect(confirm).toHaveBeenLastCalledWith(
        'Merge Buttercreams into Frostings? Every recipe and variant tagged Buttercreams is tagged ' +
          'Frostings instead, and Buttercreams is removed. The tag under it, Meringue ' +
          'buttercreams, moves under Frostings. This cannot be undone.',
      );
      expect(writes(calls)).toEqual([]);
    });

    it('shows the tag it sat under once it is deleted', async () => {
      vi.spyOn(window, 'confirm').mockReturnValue(true);
      editable((set) => ({
        'DELETE /api/tags/butter': () => {
          set(
            TREE.filter((t) => t.id !== 'butter').map((t) =>
              t.id === 'mbc' ? { ...t, parents: ['frost', 'mer'] } : t,
            ),
          );
          return [204, null];
        },
      }));
      const { router } = renderApp(TAG('butter'));
      await action('Buttercreams', 'Delete');
      await waitFor(() => expect(path(router)).toBe(TAG('frost')));
      const frost = await findPage('Frostings');
      expect(
        within(within(frost).getByRole('list', { name: 'Inside Frostings' })).getByRole('link', {
          name: 'Meringue buttercreams',
        }),
      ).toBeInTheDocument();
    });

    it('adds a new tag inside it', async () => {
      const calls = tree({
        'POST /api/tags': (body) => [200, { id: 'imer', ...(body as object) }],
        'PUT /api/tags/imer': (body) => [200, { id: 'imer', ...(body as object) }],
      });
      renderApp(TAG('butter'));
      await action('Buttercreams', '+ Add a tag inside');
      fireEvent.change(within(page('Buttercreams')).getByLabelText('Name of the new tag'), {
        target: { value: ' Italian meringue ' },
      });
      fireEvent.click(within(page('Buttercreams')).getByRole('button', { name: 'Add' }));
      await waitFor(() =>
        expect(writes(calls)).toEqual([
          { method: 'POST', path: '/api/tags', body: { name: 'Italian meringue', kind: 'type' } },
          {
            method: 'PUT',
            path: '/api/tags/imer',
            body: { name: 'Italian meringue', kind: 'type', parents: ['butter'] },
          },
        ]),
      );
    });

    it('adds no tag by a name a tag was given since the list was read', async () => {
      let tags = TREE;
      const calls = tree({ 'GET /api/tags': () => [200, tags] });
      renderApp(TAG('butter'));
      await action('Buttercreams', '+ Add a tag inside');
      tags = [...TREE, tag('imer', 'Italian meringue', 'type', ['mer'])];
      fireEvent.change(within(page('Buttercreams')).getByLabelText('Name of the new tag'), {
        target: { value: 'Italian meringue' },
      });
      fireEvent.click(within(page('Buttercreams')).getByRole('button', { name: 'Add' }));
      expect(await within(page('Buttercreams')).findByRole('alert')).toHaveTextContent(
        'There is already a tag Italian meringue: open it and use Move… to put it here.',
      );
      expect(writes(calls)).toEqual([]);
    });

    it('takes back a new tag the server will not put inside, saying why', async () => {
      const detail = 'a path has at most 4 tags';
      const calls = tree({
        'POST /api/tags': (body) => [200, { id: 'imer', ...(body as object) }],
        'PUT /api/tags/imer': () => [
          422,
          { detail: [{ loc: ['body', 'parents', 0], msg: detail }] },
        ],
        'DELETE /api/tags/imer': () => [204, null],
      });
      renderApp(TAG('butter'));
      await action('Buttercreams', '+ Add a tag inside');
      fireEvent.change(within(page('Buttercreams')).getByLabelText('Name of the new tag'), {
        target: { value: 'Italian meringue' },
      });
      fireEvent.click(within(page('Buttercreams')).getByRole('button', { name: 'Add' }));
      expect(await within(page('Buttercreams')).findByRole('alert')).toHaveTextContent(
        `Could not put Italian meringue inside Buttercreams: ${detail}. Italian meringue was not kept.`,
      );
      expect(writes(calls).map(({ method, path }) => `${method} ${path}`)).toEqual([
        'POST /api/tags',
        'PUT /api/tags/imer',
        'DELETE /api/tags/imer',
      ]);
    });

    it('says a new tag was made but not placed when it cannot be taken back either', async () => {
      const reads = { count: 0 };
      const calls = tree({
        'GET /api/tags': () => {
          reads.count += 1;
          return [200, TREE];
        },
        'POST /api/tags': (body) => [200, { id: 'imer', ...(body as object) }],
        'PUT /api/tags/imer': () => [409, { detail: 'too many parents' }],
        'DELETE /api/tags/imer': () => [409, { detail: 'in use' }],
      });
      renderApp(TAG('butter'));
      await action('Buttercreams', '+ Add a tag inside');
      fireEvent.change(within(page('Buttercreams')).getByLabelText('Name of the new tag'), {
        target: { value: 'Italian meringue' },
      });
      const before = reads.count;
      fireEvent.click(within(page('Buttercreams')).getByRole('button', { name: 'Add' }));
      expect(await within(page('Buttercreams')).findByRole('alert')).toHaveTextContent(
        'Could not put Italian meringue inside Buttercreams: too many parents. Italian meringue ' +
          'was made but not placed: it is a shelf of its own until you move it.',
      );
      expect(writes(calls)).toHaveLength(3);
      // The lists are read again: the new tag shows in the outline.
      await waitFor(() => expect(reads.count).toBeGreaterThan(before + 1));
    });

    it('adds no tag by a name a tag already has, saying where to move that one from', async () => {
      const calls = tree();
      renderApp(TAG('butter'));
      await action('Buttercreams', '+ Add a tag inside');
      fireEvent.change(within(page('Buttercreams')).getByLabelText('Name of the new tag'), {
        target: { value: 'meringues' },
      });
      fireEvent.click(within(page('Buttercreams')).getByRole('button', { name: 'Add' }));
      expect(await within(page('Buttercreams')).findByRole('alert')).toHaveTextContent(
        'There is already a tag Meringues: open it and use Move… to put it here.',
      );
      expect(writes(calls)).toEqual([]);
    });

    it('offers no tag inside one four levels down', async () => {
      tree();
      renderApp(TAG('smbc'));
      const smbc = await findPage('Swiss meringue');
      expect(within(smbc).queryByRole('button', { name: '+ Add a tag inside' })).toBeNull();
      expect(
        within(smbc).getByText('It is four levels down already, so no tag can go inside it.'),
      ).toBeInTheDocument();
    });
  });
});

describe('where it lives', () => {
  it('is linked from the ingredients page', async () => {
    api();
    renderApp('/ingredients');
    expect(
      (await screen.findByRole('link', { name: 'Categories and tags' })).getAttribute('href'),
    ).toBe(CATEGORIES_PATH);
  });
});
