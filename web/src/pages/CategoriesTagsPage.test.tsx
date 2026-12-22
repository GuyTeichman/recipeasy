import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type {
  CategoryOut,
  IngredientOut,
  TagNodeOut,
  TagUsageOut,
} from '../api/generated/recipeasy.schemas';
import { type Call, fakeApi, type Routes } from '../test/fakeApi';
import { renderApp } from '../test/render';

const PATH = '/categories-and-tags';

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

function api(extra: Routes = {}) {
  return fakeApi({
    'GET /api/ingredient-categories': () => [200, CATEGORIES],
    'GET /api/ingredients': () => [200, INGREDIENTS],
    'GET /api/tags': () => [200, TAGS],
    'GET /api/tags/usage': () => [200, USAGE],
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
const row = (name: string) => screen.getByRole('listitem', { name });

afterEach(() => vi.restoreAllMocks());

describe('categories', () => {
  it('lists every category in tree order with how many ingredients each holds', async () => {
    api();
    renderApp(PATH);
    const list = await screen.findByRole('list', { name: 'Ingredient categories' });
    await waitFor(() =>
      expect(within(row('Test tree nuts')).getByText('2 ingredients')).toBeTruthy(),
    );
    expect(
      within(list)
        .getAllByRole('listitem')
        .map((item) => item.getAttribute('aria-label')),
    ).toEqual(['Test baking', 'Test pantry', 'Test tree nuts', 'Test pistachios']);
  });

  it('adds a category under a parent', async () => {
    const calls = api({
      'POST /api/ingredient-categories': () => [
        201,
        { id: 'c-flour', name: 'Test flours', parent_id: 'c-pantry', implied_flags: {} },
      ],
    });
    renderApp(PATH);
    await screen.findByRole('list', { name: 'Ingredient categories' });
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

  it('renames and moves a category, never offering itself or a category inside it as the parent', async () => {
    const calls = api({
      'PUT /api/ingredient-categories/c-pantry': (body) => [
        200,
        { id: 'c-pantry', ...(body as object) },
      ],
    });
    renderApp(PATH);
    fireEvent.click(await screen.findByRole('button', { name: 'Edit Test pantry' }));
    const parent = within(row('Test pantry')).getByLabelText('Parent') as HTMLSelectElement;
    expect([...parent.options].map((o) => o.textContent)).toEqual([
      'None (top level)',
      'Test baking',
    ]);
    fireEvent.change(within(row('Test pantry')).getByLabelText('Name'), {
      target: { value: 'Test larder' },
    });
    fireEvent.change(parent, { target: { value: 'c-baking' } });
    fireEvent.click(within(row('Test pantry')).getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(writes(calls)).toEqual([
        {
          method: 'PUT',
          path: '/api/ingredient-categories/c-pantry',
          body: { name: 'Test larder', parent_id: 'c-baking' },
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
    renderApp(PATH);
    fireEvent.click(await screen.findByRole('button', { name: 'Edit Test baking' }));
    fireEvent.change(within(row('Test baking')).getByLabelText('Name'), {
      target: { value: 'Test pantry' },
    });
    fireEvent.click(within(row('Test baking')).getByRole('button', { name: 'Save' }));
    expect((await screen.findByRole('alert')).textContent).toBe(
      "Could not save: 'Test pantry' is already the name of category 'Test pantry'.",
    );
  });

  it('deletes an empty category after asking', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true);
    const calls = api({ 'DELETE /api/ingredient-categories/c-baking': () => [204, null] });
    renderApp(PATH);
    fireEvent.click(await screen.findByRole('button', { name: 'Delete Test baking' }));
    expect(confirm).toHaveBeenCalledWith('Delete the category Test baking?');
    await waitFor(() =>
      expect(writes(calls)).toEqual([
        { method: 'DELETE', path: '/api/ingredient-categories/c-baking', body: undefined },
      ]),
    );
    expect(queriesTo('/api/ingredient-categories/c-baking')).toEqual(['']);
  });

  it('asks where the contents of a category in use go, then moves them and deletes it', async () => {
    const calls = api({ 'DELETE /api/ingredient-categories/c-nuts': () => [204, null] });
    renderApp(PATH);
    await waitFor(() =>
      expect(within(row('Test tree nuts')).getByText('2 ingredients')).toBeTruthy(),
    );
    fireEvent.click(screen.getByRole('button', { name: 'Delete Test tree nuts' }));
    const item = row('Test tree nuts');
    expect(within(item).getByText(/2 ingredients and 1 subcategory/)).toBeTruthy();
    const target = within(item).getByLabelText('Move them to') as HTMLSelectElement;
    // Not into itself, nor into Pistachios, which is inside it.
    expect([...target.options].map((o) => o.textContent)).toEqual([
      'No category (subcategories go to the top level)',
      'Test baking',
      'Test pantry',
    ]);
    fireEvent.change(target, { target: { value: 'c-baking' } });
    fireEvent.click(within(item).getByRole('button', { name: 'Move and delete' }));
    await waitFor(() => expect(writes(calls)).toHaveLength(1));
    expect(queriesTo('/api/ingredient-categories/c-nuts')).toEqual([
      '?move_contents=true&move_to=c-baking',
    ]);
  });

  it('moves the contents of a category in use to no category', async () => {
    const calls = api({ 'DELETE /api/ingredient-categories/c-nuts': () => [204, null] });
    renderApp(PATH);
    await waitFor(() =>
      expect(within(row('Test tree nuts')).getByText('2 ingredients')).toBeTruthy(),
    );
    fireEvent.click(screen.getByRole('button', { name: 'Delete Test tree nuts' }));
    const target = within(row('Test tree nuts')).getByLabelText(
      'Move them to',
    ) as HTMLSelectElement;
    // Its own parent by default, so its ingredients stay inside every category above it.
    expect(target.value).toBe('c-pantry');
    fireEvent.change(target, { target: { value: '' } });
    fireEvent.click(within(row('Test tree nuts')).getByRole('button', { name: 'Move and delete' }));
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
    renderApp(PATH);
    fireEvent.click(await screen.findByRole('button', { name: 'Delete Test baking' }));
    expect(await within(row('Test baking')).findByLabelText('Move them to')).toBeTruthy();
    expect(screen.queryByRole('alert')).toBeNull();
  });
});

describe('tags', () => {
  it('lists every tag by kind, with how many use it', async () => {
    api();
    renderApp(PATH);
    await waitFor(() =>
      expect(within(row('Pinic')).getByText('3 recipes, 1 variant')).toBeTruthy(),
    );
    const occasions = screen.getByRole('list', { name: 'Occasion tags' });
    expect(within(occasions).getAllByRole('listitem')).toHaveLength(2);
    expect(screen.queryByRole('list', { name: 'Cuisine tags' })).toBeNull();
    expect(within(row('Loaf')).getByText('Not used')).toBeTruthy();
  });

  it('renames a tag and changes its kind', async () => {
    const calls = api({
      'PUT /api/tags/t-pinic': (body) => [200, { id: 't-pinic', ...(body as object) }],
    });
    renderApp(PATH);
    fireEvent.click(await screen.findByRole('button', { name: 'Edit Pinic' }));
    fireEvent.change(within(row('Pinic')).getByLabelText('Name'), {
      target: { value: 'Garden party' },
    });
    fireEvent.change(within(row('Pinic')).getByLabelText('Kind'), { target: { value: 'other' } });
    fireEvent.click(within(row('Pinic')).getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(writes(calls)).toEqual([
        { method: 'PUT', path: '/api/tags/t-pinic', body: { name: 'Garden party', kind: 'other' } },
      ]),
    );
  });

  it('merges a tag into another after saying what happens', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true);
    const calls = api({ 'POST /api/tags/t-pinic/merge': () => [200, TAGS[1]] });
    renderApp(PATH);
    fireEvent.click(await screen.findByRole('button', { name: 'Merge Pinic' }));
    const into = within(row('Pinic')).getByLabelText('Merge into') as HTMLSelectElement;
    expect([...into.options].map((o) => o.textContent)).toEqual(['Loaf', 'Picnic']);
    fireEvent.change(into, { target: { value: 't-picnic' } });
    fireEvent.click(within(row('Pinic')).getByRole('button', { name: 'Merge' }));
    expect(confirm).toHaveBeenCalledWith(
      'Merge Pinic into Picnic? Every recipe and variant tagged Pinic is tagged Picnic instead, ' +
        'and Pinic is removed. This cannot be undone.',
    );
    await waitFor(() =>
      expect(writes(calls)).toEqual([
        { method: 'POST', path: '/api/tags/t-pinic/merge', body: { into: 't-picnic' } },
      ]),
    );
  });

  it('asks before deleting a tag in use, saying how many use it, and keeps it if the cook says no', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    const calls = api({ 'DELETE /api/tags/t-pinic': () => [204, null] });
    renderApp(PATH);
    await waitFor(() =>
      expect(within(row('Pinic')).getByText('3 recipes, 1 variant')).toBeTruthy(),
    );
    fireEvent.click(screen.getByRole('button', { name: 'Delete Pinic' }));
    expect(confirm).toHaveBeenCalledWith(
      'Delete the tag Pinic? 3 recipes and 1 variant use it; it comes off all of them. ' +
        'This cannot be undone.',
    );
    expect(writes(calls)).toEqual([]);

    confirm.mockReturnValue(true);
    fireEvent.click(screen.getByRole('button', { name: 'Delete Pinic' }));
    await waitFor(() =>
      expect(writes(calls)).toEqual([
        { method: 'DELETE', path: '/api/tags/t-pinic', body: undefined },
      ]),
    );
  });
});

describe('the type tag hierarchy (#317)', () => {
  // Swiss meringue is four levels down, and in two places, as Meringue buttercreams is.
  const TREE: TagNodeOut[] = [
    tag('butter', 'Buttercreams', 'type', ['frost']),
    tag('french', 'French', 'cuisine'),
    tag('frost', 'Frostings', 'type'),
    tag('mbc', 'Meringue buttercreams', 'type', ['butter', 'mer']),
    tag('mer', 'Meringues', 'type'),
    tag('smbc', 'Swiss meringue', 'type', ['mbc']),
  ];
  const tree = (extra: Routes = {}) =>
    api({
      'GET /api/tags': () => [200, TREE],
      'GET /api/tags/usage': () => [
        200,
        TREE.map(({ id }) => ({ tag_id: id, recipes: id === 'smbc' ? 1 : 0, variants: 0 })),
      ],
      ...extra,
    });
  const under = (name: string) => screen.getByRole('list', { name: `Under ${name}` });
  const parentBoxes = () => screen.queryAllByLabelText(/^Sits under, tag/) as HTMLSelectElement[];
  const optionsOf = (select: HTMLSelectElement) => [...select.options].map((o) => o.textContent);
  /** Edit a tag at the first place it is listed. */
  const edit = async (name: string) =>
    fireEvent.click((await screen.findAllByRole('button', { name: `Edit ${name}` }))[0]!);

  it('nests type tags, one under several at each place, saying where else it is', async () => {
    tree();
    renderApp(PATH);
    const types = await screen.findByRole('list', { name: 'Type tags' });
    expect([...types.children].map((item) => item.getAttribute('aria-label'))).toEqual([
      'Meringues',
      'Frostings',
    ]);
    expect(within(under('Buttercreams')).getByText('also under Meringues')).toBeInTheDocument();
    expect(within(under('Meringues')).getByText('also under Buttercreams')).toBeInTheDocument();
    expect(await within(row('Frostings')).findAllByText('Not used itself')).toHaveLength(3);
    expect(within(row('Frostings')).getByText('1 recipe')).toBeInTheDocument();
  });

  it('opens a tag listed twice only where it was tapped', async () => {
    tree();
    renderApp(PATH);
    await screen.findByRole('list', { name: 'Type tags' });
    fireEvent.click(
      within(under('Buttercreams')).getByRole('button', { name: 'Edit Meringue buttercreams' }),
    );
    expect(within(under('Buttercreams')).getByLabelText('Name')).toHaveValue(
      'Meringue buttercreams',
    );
    expect(within(under('Meringues')).queryByLabelText('Name')).toBeNull();
  });

  it('finds a tag by part of its name, in its place', async () => {
    tree();
    renderApp(PATH);
    fireEvent.change(await screen.findByLabelText('Find a tag'), { target: { value: 'butter' } });
    // Swiss meringue, below a match, and French are left out; Frostings and Meringues are above one.
    expect(screen.queryAllByRole('listitem', { name: 'Swiss meringue' })).toHaveLength(0);
    expect(screen.queryByRole('list', { name: 'Cuisine tags' })).toBeNull();
    expect(row('Meringues')).toBeInTheDocument();
    expect(within(under('Frostings')).getByRole('listitem', { name: 'Buttercreams' })).toBeTruthy();
    fireEvent.change(screen.getByLabelText('Find a tag'), { target: { value: 'nothing' } });
    expect(screen.getByText('No tag matches.')).toBeInTheDocument();
  });

  it('puts a tag under others, and lists it there at once', async () => {
    let tags = TREE;
    const calls = tree({
      'GET /api/tags': () => [200, tags],
      'PUT /api/tags/butter': (body) => {
        const saved = { ...TREE[0]!, ...(body as { parents: string[] }) };
        tags = [saved, ...TREE.slice(1)];
        return [200, saved];
      },
    });
    renderApp(PATH);
    await edit('Buttercreams');
    expect(parentBoxes().map((box) => box.value)).toEqual(['frost', '']);
    // Not itself, nor the two under it, nor a cuisine, nor the one chosen already.
    expect(optionsOf(parentBoxes()[1]!)).toEqual(['Add another…', 'Meringues']);
    fireEvent.change(parentBoxes()[1]!, { target: { value: 'mer' } });
    fireEvent.change(parentBoxes()[0]!, { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect([...under('Meringues').children].map((i) => i.getAttribute('aria-label'))).toEqual([
        'Buttercreams',
        'Meringue buttercreams',
      ]),
    );
    expect(writes(calls)).toEqual([
      {
        method: 'PUT',
        path: '/api/tags/butter',
        body: { name: 'Buttercreams', kind: 'type', parents: ['mer'] },
      },
    ]);
    expect(screen.queryByRole('list', { name: 'Under Frostings' })).toBeNull();
    expect(screen.queryByLabelText('Name', { selector: '.manage-edit input' })).toBeNull();
  });

  it('says a type tag under nothing is a shelf of its own', async () => {
    tree();
    renderApp(PATH);
    await edit('Buttercreams');
    expect(screen.queryByText(/shelf of its own/)).toBeNull();
    fireEvent.change(parentBoxes()[0]!, { target: { value: '' } });
    expect(screen.getByText('Under no other tag, it is a shelf of its own.')).toBeInTheDocument();
  });

  it('shows the server’s refusal beside the tag, keeping the form', async () => {
    const detail =
      "too deep: under 'Buttercreams' a path would be 5 levels long, and a path has at most 4";
    tree({
      'PUT /api/tags/mer': () => [422, { detail: [{ loc: ['body', 'parents', 0], msg: detail }] }],
    });
    renderApp(PATH);
    await edit('Meringues');
    fireEvent.change(parentBoxes()[0]!, { target: { value: 'butter' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await within(row('Meringues')).findByRole('alert')).toHaveTextContent(
      `Could not save: ${detail}.`,
    );
    expect(parentBoxes()[0]).toHaveValue('butter');
  });

  it('explains why a linked tag cannot change kind', async () => {
    tree();
    renderApp(PATH);
    await edit('Buttercreams');
    fireEvent.change(screen.getByLabelText('Kind'), { target: { value: 'cuisine' } });
    expect(parentBoxes()).toEqual([]);
    expect(
      screen.getByText(
        'Only type tags sit under one another. To change the kind, first go back to Type and ' +
          'set “Sits under” to None (now Frostings) and move the 1 tag under this one elsewhere.',
      ),
    ).toBeInTheDocument();
  });

  it('says what deleting or merging does to the tags under it', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    const calls = tree();
    renderApp(PATH);
    await screen.findAllByText('Not used itself');
    fireEvent.click(screen.getByRole('button', { name: 'Delete Buttercreams' }));
    expect(confirm).toHaveBeenLastCalledWith(
      'Delete the tag Buttercreams? Nothing uses it. The tag under it, Meringue buttercreams, ' +
        'moves up under Frostings. This cannot be undone.',
    );
    fireEvent.click(screen.getByRole('button', { name: 'Merge Buttercreams' }));
    fireEvent.change(screen.getByLabelText('Merge into'), { target: { value: 'frost' } });
    fireEvent.click(screen.getByRole('button', { name: 'Merge' }));
    expect(confirm).toHaveBeenLastCalledWith(
      'Merge Buttercreams into Frostings? Every recipe and variant tagged Buttercreams is tagged ' +
        'Frostings instead, and Buttercreams is removed. The tag under it, Meringue ' +
        'buttercreams, moves under Frostings. This cannot be undone.',
    );
    expect(writes(calls)).toEqual([]);
  });

  it('reads tags listed without parents, as an old copy has them', async () => {
    tree({ 'GET /api/tags': () => [200, TREE.map(({ id, name, kind }) => ({ id, name, kind }))] });
    renderApp(PATH);
    const types = await screen.findByRole('list', { name: 'Type tags' });
    expect(types.children).toHaveLength(5);
  });
});

describe('where it lives', () => {
  it('is linked from the ingredients page', async () => {
    api();
    renderApp('/ingredients');
    expect(
      (await screen.findByRole('link', { name: 'Categories and tags' })).getAttribute('href'),
    ).toBe(PATH);
  });
});
