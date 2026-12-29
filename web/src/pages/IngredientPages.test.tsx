import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { QueryClient } from '@tanstack/react-query';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type {
  CategoryOut,
  DerivedTagGuideOut,
  IngredientOut,
  IngredientReplace,
} from '../api/generated/recipeasy.schemas';
import { getGetIngredientQueryKey } from '../api/generated/recipeasy';
import { type Call, fakeApi, type Routes } from '../test/fakeApi';
import { justAfter } from '../test/justAfter';
import { renderApp } from '../test/render';
import { settled } from '../test/settled';

/** An invented ingredient using every field, as GET /api/ingredients/:id returns it. */
function quailEgg(): IngredientOut {
  return {
    id: 'i-quail',
    name: 'Test quail egg',
    aliases: ['Quail egg (test)'],
    category_id: 'c-eggs',
    density_g_per_ml: 1.03,
    density_source: 'Weighed at home',
    default_item_size: 'm',
    item_weights: { each: { weight_g: 9, source: null } },
    regional_item_weights: {
      us: { m: { weight_g: 10, source: 'Carton' } },
      eu: { m: { weight_g: 11.5, source: '' } },
    },
    // `legacy_flag` is not in the guide's list: it must survive a save all the same.
    flags: { egg: true, animal_derived: true, gluten: false, legacy_flag: true },
    depends: [],
    leavening: false,
    measured_as: 'count',
    display_as_count: true,
    plural_name: 'test quail eggs',
  };
}

const CATEGORIES: CategoryOut[] = [
  { id: 'c-eggs', name: 'Eggs', parent_id: null, implied_flags: {} },
  { id: 'c-nuts', name: 'Nuts', parent_id: null, implied_flags: {} },
  // What the server sends for the curated categories (#233): the flags every member has.
  {
    id: 'c-dairy',
    name: 'Dairy',
    parent_id: null,
    implied_flags: { dairy: true, animal_derived: true, meat: false, egg: false },
  },
  {
    id: 'c-meat',
    name: 'Meat',
    parent_id: null,
    implied_flags: { meat: true, animal_derived: true, dairy: false, egg: false },
  },
];

const GUIDE: DerivedTagGuideOut = {
  tags: [],
  flags: [
    { key: 'meat', label: 'Meat' },
    { key: 'animal_derived', label: 'Animal-derived' },
    { key: 'dairy', label: 'Dairy' },
    { key: 'egg', label: 'Egg' },
    { key: 'gluten', label: 'Gluten' },
    { key: 'soy', label: 'Soy' },
  ],
  disclaimer: '',
  sourcing_note: '',
};

/** The body of the one PUT sent. */
const putBody = (calls: Call[]) => calls.find((c) => c.method === 'PUT')!.body as IngredientReplace;

// The stored ingredient as a PUT sends it: no id, and no display_as_count, which measured_as replaced (#169).
const withoutId = ({ id: _id, display_as_count: _count, ...body }: IngredientOut) => body;

/** The edit page's API: the ingredient, the guide and categories, plus `extra` routes. */
function editApi(stored: IngredientOut, extra: Routes = {}) {
  return fakeApi({
    [`GET /api/ingredients/${stored.id}`]: () => [200, stored],
    'GET /api/derived-tags': () => [200, GUIDE],
    'GET /api/ingredient-categories': () => [200, CATEGORIES],
    'GET /api/ingredients': () => [200, [stored]],
    ...extra,
  });
}

const flagGroup = (label: string) => screen.getByRole('group', { name: label });
const choose = (flag: string, value: 'Yes' | 'No' | 'Depends' | 'Unknown') =>
  fireEvent.click(within(flagGroup(flag)).getByRole('radio', { name: value }));
const saveButton = () => screen.getByRole('button', { name: 'Save changes' });

afterEach(() => vi.restoreAllMocks());

describe('navigation', () => {
  it('reaches the ingredient list from Settings, not from the header', async () => {
    fakeApi({ 'GET /api/recipes': () => [200, []], 'GET /api/ingredients': () => [200, []] });
    const { router } = renderApp('/');
    const nav = await screen.findByRole('navigation', { name: 'Main' });
    expect(
      within(nav)
        .getAllByRole('link')
        .map((link) => link.textContent),
    ).toEqual(['Recipes', 'Search', 'Import', 'Shopping']);
    // Settings, from the header's gear (#388).
    fireEvent.click(screen.getByRole('button', { name: 'Settings' }));
    fireEvent.click(screen.getByRole('menuitem', { name: 'Settings' }));
    fireEvent.click(await screen.findByRole('link', { name: 'Open the ingredients' }));
    expect(await screen.findByRole('heading', { level: 1, name: 'Ingredients' })).toBeVisible();
    expect(router.state.location.pathname).toBe('/ingredients');
  });
});

describe('ingredient list', () => {
  it('lists every ingredient and finds one by name or other name', async () => {
    const butter: IngredientOut = { ...quailEgg(), id: 'i-butter', name: 'Butter', aliases: [] };
    const tahini: IngredientOut = {
      ...quailEgg(),
      id: 'i-tahini',
      name: 'Tahini',
      aliases: ['Sesame paste'],
    };
    fakeApi({ 'GET /api/ingredients': () => [200, [butter, tahini]] });
    renderApp('/ingredients');

    expect(await screen.findByRole('link', { name: 'Butter' })).toHaveAttribute(
      'href',
      '/ingredients/i-butter',
    );
    expect(screen.getByText('2 ingredients')).toBeInTheDocument();

    const search = screen.getByRole('searchbox', { name: 'Search ingredients' });
    fireEvent.change(search, { target: { value: 'SÉSAME' } });
    expect(screen.getByRole('link', { name: 'Tahini' })).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Butter' })).toBeNull();
    expect(screen.getByText('1 of 2 ingredients')).toBeInTheDocument();

    fireEvent.change(search, { target: { value: 'saffron' } });
    expect(screen.getByText('No ingredient matches “saffron”.')).toBeInTheDocument();
  });

  it('counts the flags each ingredient leaves unknown, and filters to those with any', async () => {
    // The guide lists six flags. Butter records all six; tahini records two of them, its soy as
    // Depends, which is recorded (#234) (and a flag the guide does not list, which counts for
    // nothing); the plain one records none.
    const butter: IngredientOut = {
      ...quailEgg(),
      id: 'i-butter',
      name: 'Butter',
      aliases: [],
      flags: {
        meat: false,
        animal_derived: true,
        dairy: true,
        egg: false,
        gluten: false,
        soy: false,
      },
    };
    const tahini: IngredientOut = {
      ...quailEgg(),
      id: 'i-tahini',
      name: 'Tahini',
      aliases: [],
      flags: { gluten: false, soy: false, legacy_flag: true },
      depends: ['soy'],
    };
    const plain: IngredientOut = {
      ...quailEgg(),
      id: 'i-plain',
      name: 'Plain',
      aliases: [],
      flags: {},
    };
    fakeApi({
      'GET /api/ingredients': () => [200, [butter, tahini, plain]],
      'GET /api/derived-tags': () => [200, GUIDE],
    });
    renderApp('/ingredients');

    const row = async (name: string) =>
      (await screen.findByRole('link', { name })).closest('li') as HTMLElement;
    expect(await within(await row('Tahini')).findByText('4 flags unknown')).toBeInTheDocument();
    expect(within(await row('Plain')).getByText('6 flags unknown')).toBeInTheDocument();
    expect(within(await row('Butter')).queryByText(/unknown/)).toBeNull();

    fireEvent.click(screen.getByRole('checkbox', { name: 'Only ingredients with unknown flags' }));
    expect(screen.queryByRole('link', { name: 'Butter' })).toBeNull();
    expect(screen.getByRole('link', { name: 'Tahini' })).toBeInTheDocument();
    expect(screen.getByText('2 of 3 ingredients')).toBeInTheDocument();
  });

  it('lists the ingredients without counts when the flag list cannot be loaded', async () => {
    const butter: IngredientOut = { ...quailEgg(), id: 'i-butter', name: 'Butter', flags: {} };
    fakeApi({ 'GET /api/ingredients': () => [200, [butter]] });
    renderApp('/ingredients');
    expect(await screen.findByRole('link', { name: 'Butter' })).toBeInTheDocument();
    expect(screen.queryByText(/unknown/)).toBeNull();
    expect(screen.queryByRole('checkbox')).toBeNull();
  });
});

describe('edit ingredient page', () => {
  it('saves a loaded ingredient back unchanged: nothing is lost on the full PUT', async () => {
    const stored = quailEgg();
    const calls = editApi(stored, {
      'PUT /api/ingredients/i-quail': () => [200, stored],
    });
    renderApp('/ingredients/i-quail');
    await screen.findByRole('group', { name: 'Animal-derived' });

    fireEvent.click(saveButton());

    expect(await screen.findByText('Saved.')).toBeInTheDocument();
    const put = calls.find((c) => c.method === 'PUT');
    // Written out by hand: the stored ingredient without its id.
    expect(put?.body).toEqual({
      name: 'Test quail egg',
      aliases: ['Quail egg (test)'],
      category_id: 'c-eggs',
      density_g_per_ml: 1.03,
      density_source: 'Weighed at home',
      default_item_size: 'm',
      item_weights: { each: { weight_g: 9, source: null } },
      regional_item_weights: {
        us: { m: { weight_g: 10, source: 'Carton' } },
        eu: { m: { weight_g: 11.5, source: '' } },
      },
      flags: { egg: true, animal_derived: true, gluten: false, legacy_flag: true },
      depends: [],
      leavening: false,
      measured_as: 'count',
      plural_name: 'test quail eggs',
    });
    expect(put?.body).toEqual(withoutId(stored));
  });

  it('saves how the ingredient is measured, as chosen under "Measured as"', async () => {
    const stored = quailEgg();
    const calls = editApi(stored, {
      'PUT /api/ingredients/i-quail': () => [200, { ...stored, measured_as: 'pour' }],
    });
    renderApp('/ingredients/i-quail');
    const control = await screen.findByLabelText('Measured as');
    expect(
      within(control)
        .getAllByRole('option')
        .map((option) => (option as HTMLOptionElement).value),
    ).toEqual(['weigh', 'pour', 'count']);

    fireEvent.change(control, { target: { value: 'pour' } });
    fireEvent.click(saveButton());

    expect(await screen.findByText('Saved.')).toBeInTheDocument();
    expect(calls.find((c) => c.method === 'PUT')?.body).toEqual({
      ...withoutId(stored),
      measured_as: 'pour',
    });
  });

  it('shows every field as stored', async () => {
    editApi(quailEgg());
    renderApp('/ingredients/i-quail');

    expect(await screen.findByLabelText('Name')).toHaveValue('Test quail egg');
    expect(screen.getByLabelText('Other name 1')).toHaveValue('Quail egg (test)');
    await waitFor(() => expect(screen.getByLabelText('Category')).toHaveValue('c-eggs'));
    expect(screen.getByLabelText('Density (g/ml)')).toHaveValue('1.03');
    expect(screen.getByLabelText('Size a line with no size means')).toHaveValue('m');
    expect(
      screen.getAllByLabelText('Grams').map((input) => (input as HTMLInputElement).value),
    ).toEqual(['9', '10', '11.5']);
    expect(
      screen.getAllByLabelText('Region').map((input) => (input as HTMLSelectElement).value),
    ).toEqual(['all', 'us', 'eu']);
    expect(screen.getByLabelText('Measured as')).toHaveValue('count');
    expect(screen.getByRole('checkbox', { name: /Leavening/ })).not.toBeChecked();
    expect(within(flagGroup('Egg')).getByRole('radio', { name: 'Yes' })).toBeChecked();
    expect(within(flagGroup('Gluten')).getByRole('radio', { name: 'No' })).toBeChecked();
    expect(within(flagGroup('Soy')).getByRole('radio', { name: 'Unknown' })).toBeChecked();
    // A stored flag the guide doesn't list is still shown.
    expect(within(flagGroup('legacy_flag')).getByRole('radio', { name: 'Yes' })).toBeChecked();
  });

  it('sends flags as yes, no or absent for unknown', async () => {
    const stored = quailEgg();
    const calls = editApi(stored, { 'PUT /api/ingredients/i-quail': () => [200, stored] });
    renderApp('/ingredients/i-quail');
    await screen.findByRole('group', { name: 'Soy' });

    choose('Soy', 'No');
    choose('Gluten', 'Unknown');
    fireEvent.click(saveButton());

    await screen.findByText('Saved.');
    expect(putBody(calls).flags).toEqual({
      egg: true,
      animal_derived: true,
      soy: false,
      legacy_flag: true,
    });
  });

  it('offers Depends beside yes, no and unknown, and sends it as no plus depends (#234)', async () => {
    const stored = quailEgg();
    const calls = editApi(stored, { 'PUT /api/ingredients/i-quail': () => [200, stored] });
    renderApp('/ingredients/i-quail');
    await screen.findByRole('group', { name: 'Soy' });
    expect(
      within(flagGroup('Soy'))
        .getAllByRole('radio')
        .map((radio) => radio.closest('label')?.textContent),
    ).toEqual(['Yes', 'No', 'Depends', 'Unknown']);

    choose('Soy', 'Depends');
    expect(flagGroup('Soy')).toHaveAccessibleDescription(
      'Counts as no; recipes using it may say to check the label.',
    );
    expect(screen.getByText(/Saving also updates every recipe/)).toHaveTextContent(
      'their diet and allergen tags are worked out again',
    );
    fireEvent.click(saveButton());

    await screen.findByText('Saved.');
    const body = putBody(calls);
    expect(body.flags).toEqual({
      egg: true,
      animal_derived: true,
      gluten: false,
      soy: false,
      legacy_flag: true,
    });
    expect(body.depends).toEqual(['soy']);
  });

  it('keeps a flag recorded Depends when the ingredient is saved again (#234)', async () => {
    // An invented dark chocolate: dairy and soy depend on the brand.
    const stored: IngredientOut = {
      ...quailEgg(),
      flags: { dairy: false, soy: false, gluten: false, animal_derived: false },
      depends: ['dairy', 'soy'],
    };
    const calls = editApi(stored, {
      'PUT /api/ingredients/i-quail': (body) => [200, { ...stored, ...(body as object) }],
    });
    renderApp('/ingredients/i-quail');
    await screen.findByRole('group', { name: 'Dairy' });
    expect(within(flagGroup('Dairy')).getByRole('radio', { name: 'Depends' })).toBeChecked();
    expect(within(flagGroup('Gluten')).getByRole('radio', { name: 'No' })).toBeChecked();

    // An unrelated edit: the Depends flags go back as they came.
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Test dark chocolate' } });
    fireEvent.click(saveButton());
    await screen.findByText('Saved.');
    expect(putBody(calls).flags).toEqual({
      dairy: false,
      soy: false,
      gluten: false,
      animal_derived: false,
    });
    expect(putBody(calls).depends).toEqual(['dairy', 'soy']);

    // Dairy set to a plain No is no longer Depends; soy stays.
    choose('Dairy', 'No');
    fireEvent.click(saveButton());
    await waitFor(() => expect(calls.filter((c) => c.method === 'PUT')).toHaveLength(2));
    const second = calls.filter((c) => c.method === 'PUT')[1]!.body as IngredientReplace;
    expect(second.depends).toEqual(['soy']);
    expect(second.flags.dairy).toBe(false);
  });

  it('explains that an animal flag fills in animal-derived, and says so after the save', async () => {
    const stored: IngredientOut = { ...quailEgg(), flags: {} };
    const calls = editApi(stored, {
      // The server applies the rule: dairy yes fills in animal_derived as yes.
      'PUT /api/ingredients/i-quail': (body) => [
        200,
        { ...stored, ...(body as object), flags: { dairy: true, animal_derived: true } },
      ],
    });
    renderApp('/ingredients/i-quail');
    await screen.findByRole('group', { name: 'Dairy' });

    choose('Dairy', 'Yes');
    expect(flagGroup('Animal-derived')).toHaveAccessibleDescription(
      'Saved as yes, because Dairy is yes.',
    );
    fireEvent.click(saveButton());

    expect(await screen.findByText('Saved. Animal-derived was recorded as yes.')).toBeVisible();
    expect(putBody(calls).flags).toEqual({
      dairy: true,
    });
    // The form now shows what was stored.
    expect(within(flagGroup('Animal-derived')).getByRole('radio', { name: 'Yes' })).toBeChecked();
  });

  it('places the refusal of animal-derived = no on that flag', async () => {
    const stored = quailEgg();
    editApi(stored, {
      'PUT /api/ingredients/i-quail': () => [
        422,
        {
          detail: [
            {
              type: 'value_error',
              loc: ['body', 'flags', 'animal_derived'],
              msg: 'animal_derived cannot be no while egg is yes',
            },
          ],
        },
      ],
    });
    renderApp('/ingredients/i-quail');
    await screen.findByRole('group', { name: 'Animal-derived' });

    choose('Animal-derived', 'No');
    expect(flagGroup('Animal-derived')).toHaveAccessibleDescription(
      'Saving will be refused: it cannot be no while Egg is yes.',
    );
    fireEvent.click(saveButton());

    const group = flagGroup('Animal-derived');
    await waitFor(() => expect(group).toHaveAttribute('aria-invalid', 'true'));
    expect(group).toHaveAccessibleDescription(
      'Saving will be refused: it cannot be no while Egg is yes. Animal derived cannot be no while egg is yes.',
    );
    // Changing an animal flag may settle it, so the error goes.
    choose('Egg', 'Unknown');
    expect(flagGroup('Animal-derived')).not.toHaveAttribute('aria-invalid');
  });

  it('places a weight error from the server on its row', async () => {
    const stored = quailEgg();
    editApi(stored, {
      'PUT /api/ingredients/i-quail': () => [
        422,
        {
          detail: [
            {
              type: 'greater_than',
              loc: ['body', 'regional_item_weights', 'eu', 'm', 'weight_g'],
              msg: 'Input should be greater than 0',
            },
          ],
        },
      ],
    });
    renderApp('/ingredients/i-quail');
    await screen.findAllByLabelText('Grams');

    fireEvent.click(saveButton());

    const eu = (await screen.findAllByLabelText('Grams'))[2]!;
    await waitFor(() => expect(eu).toHaveAttribute('aria-invalid', 'true'));
    expect(eu).toHaveAccessibleDescription('Input should be greater than 0.');
  });

  it('says what a save redoes in recipes only once something they use has changed', async () => {
    editApi(quailEgg());
    renderApp('/ingredients/i-quail');
    await screen.findAllByLabelText('Grams');
    expect(screen.queryByText(/Saving also updates/)).toBeNull();

    fireEvent.click(screen.getByRole('checkbox', { name: /Leavening/ }));
    expect(screen.queryByText(/Saving also updates/)).toBeNull();

    fireEvent.change(screen.getAllByLabelText('Grams')[0]!, { target: { value: '9.5' } });
    expect(saveButton()).toHaveAccessibleDescription(
      'Saving also updates every recipe that uses this ingredient: their grams are recalculated.',
    );
  });

  it('adds and removes weights and other names', async () => {
    const stored = quailEgg();
    const calls = editApi(stored, { 'PUT /api/ingredients/i-quail': () => [200, stored] });
    renderApp('/ingredients/i-quail');
    await screen.findAllByLabelText('Grams');

    // Each row is a group named by its size and region, so its inputs say which row they are in.
    expect(
      within(screen.getByRole('group', { name: 'Weight: Medium, EU and UK' })).getByLabelText(
        'Grams',
      ),
    ).toHaveValue('11.5');
    fireEvent.click(screen.getByRole('button', { name: 'Remove weight: Medium, US' }));
    fireEvent.click(screen.getByRole('button', { name: 'Add a weight' }));
    const region = screen.getAllByLabelText('Region').at(-1)!;
    expect(region).toHaveFocus();
    fireEvent.change(region, { target: { value: 'eu' } });
    fireEvent.change(screen.getAllByLabelText('Size').at(-1)!, { target: { value: 'l' } });
    fireEvent.change(screen.getAllByLabelText('Grams').at(-1)!, { target: { value: '13' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add another name' }));
    fireEvent.change(screen.getByLabelText('Other name 2'), {
      target: { value: 'Uova di quaglia' },
    });
    fireEvent.click(saveButton());

    await screen.findByText('Saved.');
    const body = calls.find((c) => c.method === 'PUT')?.body as IngredientOut;
    expect(body.aliases).toEqual(['Quail egg (test)', 'Uova di quaglia']);
    expect(body.item_weights).toEqual({ each: { weight_g: 9, source: null } });
    expect(body.regional_item_weights).toEqual({
      eu: { m: { weight_g: 11.5, source: '' }, l: { weight_g: 13, source: null } },
    });
  });

  it('focuses what the server refused as it says so, not a moment after', async () => {
    editApi(quailEgg(), {
      'PUT /api/ingredients/i-quail': () => [503, { detail: 'busy, try again' }],
    });
    renderApp('/ingredients/i-quail');
    await screen.findAllByLabelText('Grams');
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Test quail egg' } });
    fireEvent.click(saveButton());
    const focused = await justAfter(
      () => screen.queryByRole('alert') !== null,
      () => document.activeElement,
    );
    expect(focused).toBe(screen.getByRole('alert'));
  });

  it('checks the form before sending', async () => {
    const calls = editApi(quailEgg());
    renderApp('/ingredients/i-quail');
    await screen.findAllByLabelText('Grams');

    fireEvent.change(screen.getByLabelText('Name'), { target: { value: ' ' } });
    fireEvent.change(screen.getAllByLabelText('Region')[2]!, { target: { value: 'us' } });
    fireEvent.click(saveButton());

    expect(screen.getByLabelText('Name')).toHaveAccessibleDescription(
      'Give the ingredient a name.',
    );
    expect(screen.getByLabelText('Name')).toHaveFocus();
    expect(screen.getAllByLabelText('Size')[2]).toHaveAccessibleDescription(
      'Medium is already listed for the US.',
    );
    await settled();
    expect(calls.some((c) => c.method === 'PUT')).toBe(false);
    // Moving the other row out of the way settles it.
    fireEvent.change(screen.getAllByLabelText('Region')[1]!, { target: { value: 'all' } });
    expect(screen.getAllByLabelText('Size')[2]).not.toHaveAttribute('aria-invalid');
  });

  it('shows why the server refuses to delete an ingredient in use', async () => {
    editApi(quailEgg(), {
      'DELETE /api/ingredients/i-quail': () => [
        409,
        {
          detail:
            "ingredient 'Test quail egg' is used by 2 recipe line(s); remove it from them first",
        },
      ],
    });
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    renderApp('/ingredients/i-quail');

    fireEvent.click(await screen.findByRole('button', { name: 'Delete ingredient' }));

    expect(await screen.findByRole('alert')).toHaveTextContent(
      "Could not delete: Ingredient 'Test quail egg' is used by 2 recipe line(s); remove it from them first.",
    );
  });

  it('deletes an unused ingredient after asking, and goes back to the list', async () => {
    const calls = editApi(quailEgg(), { 'DELETE /api/ingredients/i-quail': () => [204, null] });
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true);
    const { router } = renderApp('/ingredients/i-quail');

    fireEvent.click(await screen.findByRole('button', { name: 'Delete ingredient' }));

    await waitFor(() => expect(router.state.location.pathname).toBe('/ingredients'));
    expect(confirm).toHaveBeenCalledWith('Delete Test quail egg? This cannot be undone.');
    expect(calls.some((c) => c.method === 'DELETE')).toBe(true);
  });

  it('keeps the form and what was typed when a background reload of the ingredient fails', async () => {
    let fail = false;
    const stored = quailEgg();
    editApi(stored, {
      'GET /api/ingredients/i-quail': () => (fail ? [500, { detail: 'down' }] : [200, stored]),
    });
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    renderApp('/ingredients/i-quail', queryClient);
    fireEvent.change(await screen.findByLabelText('Name'), { target: { value: 'Half-typed' } });

    fail = true;
    await queryClient.refetchQueries({ queryKey: getGetIngredientQueryKey('i-quail') });

    await waitFor(() =>
      expect(queryClient.getQueryState(getGetIngredientQueryKey('i-quail'))?.status).toBe('error'),
    );
    expect(screen.getByLabelText('Name')).toHaveValue('Half-typed');
    expect(screen.queryByText(/Could not load the ingredient/)).toBeNull();
  });

  it('locks the form while a save is in flight, so nothing typed then is lost', async () => {
    const stored = quailEgg();
    let answer: (value: [number, unknown]) => void = () => {};
    editApi(stored, {
      'PUT /api/ingredients/i-quail': () => new Promise((resolve) => (answer = resolve)),
    });
    renderApp('/ingredients/i-quail');
    fireEvent.change(await screen.findByLabelText('Name'), { target: { value: 'Quail egg' } });

    fireEvent.click(saveButton());

    await waitFor(() => expect(screen.getByLabelText('Name')).toBeDisabled());
    expect(screen.getAllByLabelText('Grams')[0]).toBeDisabled();
    expect(within(flagGroup('Soy')).getByRole('radio', { name: 'No' })).toBeDisabled();
    answer([200, { ...stored, name: 'Quail egg' }]);
    expect(await screen.findByText('Saved.')).toBeVisible();
    expect(screen.getByLabelText('Name')).toBeEnabled();
    expect(screen.getByLabelText('Name')).toHaveValue('Quail egg');
  });

  it('shows a not-found page for an unknown id', async () => {
    fakeApi({});
    renderApp('/ingredients/nope');
    expect(await screen.findByRole('heading', { name: 'Ingredient not found' })).toBeVisible();
  });
});

describe('new ingredient page', () => {
  it('creates the ingredient with POST and opens it', async () => {
    const created: IngredientOut = {
      ...quailEgg(),
      id: 'i-new',
      name: 'Test chestnut',
      aliases: [],
      category_id: 'c-nuts',
      density_g_per_ml: null,
      density_source: null,
      default_item_size: null,
      item_weights: { each: { weight_g: 12, source: null } },
      regional_item_weights: {},
      flags: { tree_nut: true },
      measured_as: 'weigh',
      display_as_count: false,
      plural_name: null,
    };
    const calls = fakeApi({
      'GET /api/derived-tags': () => [200, GUIDE],
      'GET /api/ingredient-categories': () => [200, CATEGORIES],
      'POST /api/ingredients': () => [201, created],
      'GET /api/ingredients/i-new': () => [200, created],
    });
    const { router } = renderApp('/ingredients/new');

    fireEvent.change(await screen.findByLabelText('Name'), { target: { value: 'Test chestnut' } });
    await screen.findByRole('option', { name: 'Nuts' });
    fireEvent.change(screen.getByLabelText('Category'), { target: { value: 'c-nuts' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add a weight' }));
    fireEvent.change(screen.getByLabelText('Grams'), { target: { value: '12' } });
    choose('Gluten', 'No');
    fireEvent.click(screen.getByRole('button', { name: 'Create ingredient' }));

    expect(await screen.findByText('Ingredient created.')).toBeVisible();
    expect(router.state.location.pathname).toBe('/ingredients/i-new');
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({
      name: 'Test chestnut',
      aliases: [],
      category_id: 'c-nuts',
      density_g_per_ml: null,
      density_source: null,
      default_item_size: null,
      item_weights: { each: { weight_g: 12, source: null } },
      regional_item_weights: {},
      flags: { gluten: false },
      depends: [],
      leavening: false,
      measured_as: 'weigh',
      plural_name: null,
    });
  });

  it('fills in what a picked category implies where unknown, and only replaces its own on a re-pick', async () => {
    const calls = fakeApi({
      'GET /api/derived-tags': () => [200, GUIDE],
      'GET /api/ingredient-categories': () => [200, CATEGORIES],
      'POST /api/ingredients': () => [201, { ...quailEgg(), id: 'i-new' }],
      'GET /api/ingredients/i-new': () => [200, { ...quailEgg(), id: 'i-new' }],
    });
    renderApp('/ingredients/new');
    fireEvent.change(await screen.findByLabelText('Name'), { target: { value: 'Test kefir' } });
    await screen.findByRole('option', { name: 'Dairy' });
    const value = (flag: string) =>
      (within(flagGroup(flag)).getByRole('radio', { checked: true }) as HTMLInputElement).value;

    // The cook records egg as yes first: the category never changes it.
    choose('Egg', 'Yes');
    expect(screen.queryByText(/Filled in from the category/)).toBeNull();
    fireEvent.change(screen.getByLabelText('Category'), { target: { value: 'c-dairy' } });
    expect(
      screen.getByText('Filled in from the category: check and change if needed.'),
    ).toBeVisible();
    expect(['Dairy', 'Animal-derived', 'Meat', 'Egg', 'Gluten'].map(value)).toEqual([
      'yes',
      'yes',
      'no',
      'yes',
      'unknown',
    ]);

    // The cook changes meat; a second pick replaces only the dairy pick's untouched values.
    choose('Meat', 'Unknown');
    fireEvent.change(screen.getByLabelText('Category'), { target: { value: 'c-meat' } });
    expect(['Dairy', 'Animal-derived', 'Meat', 'Egg'].map(value)).toEqual([
      'no',
      'yes',
      'unknown',
      'yes',
    ]);
    // Nothing is sent until the cook saves, and then exactly what the form shows.
    await settled();
    expect(calls.some((c) => c.method === 'POST')).toBe(false);
    fireEvent.click(screen.getByRole('button', { name: 'Create ingredient' }));
    expect(await screen.findByText('Ingredient created.')).toBeVisible();
    expect(calls.find((c) => c.method === 'POST')?.body).toMatchObject({
      category_id: 'c-meat',
      flags: { animal_derived: true, dairy: false, egg: true },
    });
  });

  it('clears only its own values when the category is taken away', async () => {
    fakeApi({
      'GET /api/derived-tags': () => [200, GUIDE],
      'GET /api/ingredient-categories': () => [200, CATEGORIES],
    });
    renderApp('/ingredients/new');
    await screen.findByRole('option', { name: 'Dairy' });
    choose('Gluten', 'No');
    fireEvent.change(screen.getByLabelText('Category'), { target: { value: 'c-dairy' } });
    fireEvent.change(screen.getByLabelText('Category'), { target: { value: '' } });
    const value = (flag: string) =>
      (within(flagGroup(flag)).getByRole('radio', { checked: true }) as HTMLInputElement).value;
    expect(['Dairy', 'Animal-derived', 'Meat', 'Egg', 'Gluten'].map(value)).toEqual([
      'unknown',
      'unknown',
      'unknown',
      'unknown',
      'no',
    ]);
    expect(screen.queryByText(/Filled in from the category/)).toBeNull();
  });

  it('shows the plural the rules would give as the placeholder, and sends a typed one', async () => {
    const calls = fakeApi({
      'GET /api/derived-tags': () => [200, GUIDE],
      'GET /api/ingredient-categories': () => [200, CATEGORIES],
      'POST /api/ingredients': () => [
        422,
        {
          detail: [
            {
              type: 'value_error',
              loc: ['body', 'plural_name'],
              msg: "'Test buns' is already the name of ingredient 'Test buns'",
            },
          ],
        },
      ],
    });
    renderApp('/ingredients/new');

    fireEvent.change(await screen.findByLabelText('Name'), { target: { value: 'Test bay leaf' } });
    const plural = screen.getByLabelText('Plural (optional)');
    expect(plural).toHaveAttribute('placeholder', 'test bay leaves');
    fireEvent.change(plural, { target: { value: 'Test buns' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create ingredient' }));

    // The server's refusal is shown beside the field it is about.
    expect(
      await screen.findByText("'Test buns' is already the name of ingredient 'Test buns'."),
    ).toBeVisible();
    expect(plural).toHaveAttribute('aria-invalid', 'true');
    expect(calls.find((c) => c.method === 'POST')?.body).toMatchObject({
      name: 'Test bay leaf',
      plural_name: 'Test buns',
    });
  });
});
