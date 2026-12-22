import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type {
  CategoryOut,
  IngredientOut,
  TagOut,
  TagUsageOut,
} from '../api/generated/recipeasy.schemas';
import { type Call, fakeApi, type Routes } from '../test/fakeApi';
import { renderApp } from '../test/render';
import { tagOut } from '../test/builders';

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

const TAGS: TagOut[] = [
  tagOut({ id: 't-loaf', name: 'Loaf', kind: 'type' }),
  tagOut({ id: 't-picnic', name: 'Picnic', kind: 'occasion' }),
  tagOut({ id: 't-pinic', name: 'Pinic', kind: 'occasion' }),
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
  it('lists every tag with its kind and how many use it', async () => {
    api();
    renderApp(PATH);
    await waitFor(() =>
      expect(within(row('Pinic')).getByText('3 recipes, 1 variant')).toBeTruthy(),
    );
    expect(within(row('Pinic')).getByText('Occasion')).toBeTruthy();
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

describe('where it lives', () => {
  it('is linked from the ingredients page', async () => {
    api();
    renderApp('/ingredients');
    expect(
      (await screen.findByRole('link', { name: 'Categories and tags' })).getAttribute('href'),
    ).toBe(PATH);
  });
});
