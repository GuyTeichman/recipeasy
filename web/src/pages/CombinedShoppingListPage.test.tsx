import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { CombinedShoppingListIn } from '../api/generated/recipeasy.schemas';
import { combinedList, source } from '../shopping/fixtures';
import { encodeChosen, loadChosen, MAX_CHOSEN, saveChosen } from '../shopping/selection';
import { type Answer, fakeApi } from '../test/fakeApi';
import { renderApp } from '../test/render';

const CAKE = '00000000-0000-4000-8000-000000000001';
const COOKIES = '00000000-0000-4000-8000-000000000002';
const TART = '00000000-0000-4000-8000-000000000003';
const VEGAN = '00000000-0000-4000-8000-0000000000a2';

const RECIPES = [
  { id: CAKE, title: 'Sample cake' },
  { id: COOKIES, title: 'Sample cookies' },
  { id: TART, title: 'Sample tart' },
];

/** The invented list, with the recipe ids above. */
function list() {
  const shown = combinedList();
  shown.sources = [
    { ...shown.sources[0]!, recipe_id: CAKE },
    {
      ...shown.sources[1]!,
      recipe_id: COOKIES,
      variant: { id: VEGAN, name: 'Vegan sample cookies', status: 'ok' },
    },
    { ...shown.sources[2]!, recipe_id: TART },
  ];
  return shown;
}

/** The list for whatever is asked: one source per chosen recipe, so the rows match it. */
function listFor(body: CombinedShoppingListIn) {
  const titles = new Map(RECIPES.map((r) => [r.id, r.title]));
  return {
    ...list(),
    sources: body.recipes.map((r) =>
      source({
        recipe_id: r.recipe_id,
        title: titles.get(r.recipe_id) ?? '?',
        // The cake weighs 1200 g: a target weight in kg is that many 1.2 kg cakes.
        factor: r.factor ?? (r.yield_unit === 'kg' ? r.yield_amount! / 1.2 : 1),
        measured_weight_g:
          r.recipe_id === CAKE
            ? 1200 * (r.factor ?? (r.yield_unit === 'kg' ? r.yield_amount! / 1.2 : 1))
            : null,
        targets_measured_weight: r.recipe_id === CAKE,
      }),
    ),
  };
}

function api(answer: (body: CombinedShoppingListIn) => Answer = (body) => [200, listFor(body)]) {
  return fakeApi({
    'GET /api/recipes': () => [200, RECIPES],
    [`GET /api/recipes/${CAKE}/variants`]: () => [200, []],
    [`GET /api/recipes/${COOKIES}/variants`]: () => [
      200,
      [{ id: VEGAN, name: 'Vegan sample cookies', status: 'ok', stale_operation_count: null }],
    ],
    [`GET /api/recipes/${TART}/variants`]: () => [200, []],
    'POST /api/shopping-list': (body) => answer(body as CombinedShoppingListIn),
  });
}

function asked(calls: ReturnType<typeof fakeApi>) {
  return calls
    .filter((c) => c.method === 'POST' && c.path === '/api/shopping-list')
    .map((c) => c.body as CombinedShoppingListIn);
}

const THREE = `/shopping-list?r=${CAKE}_x1.5&r=${COOKIES}_${VEGAN}_x2&r=${TART}`;

beforeEach(() => {
  localStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('shopping list across several recipes', () => {
  it('asks for every chosen recipe at its own scale, and shows where each total comes from', async () => {
    const calls = api(() => [200, list()]);
    renderApp(THREE);

    await screen.findByText('475 g');
    const items = screen.getAllByRole('listitem');
    const butter = items.find((li) => li.textContent?.startsWith('Sample butter'))!;
    expect(butter).toHaveTextContent('475 g');
    expect(butter).toHaveTextContent('Sample cake 375 g, Vegan sample cookies 100 g');
    // A summed count with no weight, and amount words, with each recipe's share.
    const lemon = items.find((li) => li.textContent?.startsWith('Sample lemon'))!;
    expect(lemon).toHaveTextContent('7½');
    expect(lemon).toHaveTextContent('Sample cake 3, Sample tart 4½');
    const salt = items.find((li) => li.textContent?.startsWith('Sample salt'))!;
    expect(salt).toHaveTextContent('2 pinches (not scaled)');
    expect(salt).toHaveTextContent('Sample cake 1 pinch, Sample tart 1 pinch');
    expect(asked(calls).at(-1)).toEqual({
      recipes: [
        { recipe_id: CAKE, variant_id: null, factor: 1.5 },
        { recipe_id: COOKIES, variant_id: VEGAN, factor: 2 },
        { recipe_id: TART, variant_id: null },
      ],
      units: 'metric_weight',
    });
    // A line not added up says which chosen recipe, and which sub-recipe of it, it is from.
    const tomatoes = items.find((li) => li.textContent?.startsWith('Sample tomatoes'))!;
    expect(within(tomatoes).getByRole('list', { name: 'Not added up' })).toHaveTextContent(
      '+ to taste (Sample cake › Sample sauce: no amount given)',
    );
    expect(screen.getByRole('region', { name: 'Needs checking' })).toHaveTextContent(
      'Sample tart › Sample mystery sauce',
    );
    // Each chosen recipe is a row, its scale and variant beside it.
    const rows = within(screen.getByRole('region', { name: 'Recipes on the list' }));
    expect(rows.getByRole('link', { name: 'Vegan sample cookies' })).toHaveAttribute(
      'href',
      `/recipes/${COOKIES}/variants/${VEGAN}`,
    );
    expect(rows.getByText('Scale: 1.5×')).toBeInTheDocument();
    expect(rows.getByText('Scale: 2×, makes 24 cookies')).toBeInTheDocument();
    // What is shown is remembered for the header link.
    expect(loadChosen()).toHaveLength(3);
  });

  it('groups the items under their category headings (#178)', async () => {
    const shown = list();
    const fruit = { id: 'c-fruit', name: 'Fruit' };
    const lemon = { ...shown.items.find((i) => i.name === 'Sample lemon')!, category: fruit };
    const rest = shown.items.filter((i) => i.name !== 'Sample lemon');
    api(() => [200, { ...shown, items: [lemon, ...rest] }]);
    renderApp(THREE);

    const group = await screen.findByRole('region', { name: 'Fruit' });
    expect(within(group).getAllByRole('listitem')[0]).toHaveTextContent(/^Sample lemon7½/);
    expect(screen.getByRole('region', { name: 'Other' })).toHaveTextContent('Sample butter');
  });

  it('reopens the remembered list from the header link', async () => {
    saveChosen([{ recipeId: TART, variantId: null, scale: null }]);
    const calls = api();
    const { router } = renderApp('/');

    fireEvent.click(await screen.findByRole('link', { name: 'Shopping' }));

    await waitFor(() => expect(router.state.location.search).toBe(`?r=${TART}`));
    await waitFor(() => expect(asked(calls)).toHaveLength(1));
    expect(asked(calls)[0]!.recipes).toEqual([{ recipe_id: TART, variant_id: null }]);
  });

  it('starts empty, and adds a recipe chosen on the page', async () => {
    const calls = api();
    const { router } = renderApp('/shopping-list');

    expect(await screen.findByText(/No recipes on the list yet/)).toBeInTheDocument();
    const picker = screen.getByRole('combobox', { name: 'Add a recipe' });
    await screen.findByRole('option', { name: 'Sample tart' });
    fireEvent.change(picker, { target: { value: TART } });
    fireEvent.click(screen.getByRole('button', { name: 'Add' }));

    await waitFor(() => expect(router.state.location.search).toBe(`?r=${TART}`));
    await waitFor(() => expect(asked(calls)).toHaveLength(1));
    expect(loadChosen()).toEqual([{ recipeId: TART, variantId: null, scale: null }]);
  });

  it("adds a recipe from its page's link to the list already chosen, and says so", async () => {
    saveChosen([{ recipeId: CAKE, variantId: null, scale: { kind: 'factor', value: 1.5 } }]);
    const calls = api();
    const { router } = renderApp(`/shopping-list?add=${COOKIES}_${VEGAN}_x2`);

    await waitFor(() =>
      expect(router.state.location.search).toBe(`?r=${CAKE}_x1.5&r=${COOKIES}_${VEGAN}_x2`),
    );
    expect(await screen.findByRole('status')).toHaveTextContent(
      'Added the recipe to the list: 2 recipes on it.',
    );
    await waitFor(() => expect(asked(calls).at(-1)!.recipes).toHaveLength(2));
  });

  it('says so when the recipe added is already on the list', async () => {
    saveChosen([{ recipeId: CAKE, variantId: null, scale: null }]);
    api();
    const { router } = renderApp(`/shopping-list?add=${CAKE}_x2`);

    await waitFor(() => expect(router.state.location.search).toBe(`?r=${CAKE}&r=${CAKE}_x2`));
    expect(await screen.findByRole('status')).toHaveTextContent(
      'The recipe was already on the list, so it is on it again at this scale, and both are added up.',
    );
  });

  it('adds nothing to a full list, and says why', async () => {
    saveChosen(Array(MAX_CHOSEN).fill({ recipeId: CAKE, variantId: null, scale: null }));
    api();
    const { router } = renderApp(`/shopping-list?add=${TART}`);

    expect(await screen.findByRole('status')).toHaveTextContent(
      `The recipe was not added: a list holds at most ${MAX_CHOSEN} recipes.`,
    );
    expect(router.state.location.search.split('&r=')).toHaveLength(MAX_CHOSEN);
    expect(router.state.location.search).not.toContain(TART);
  });

  it('removes a recipe, and switches one to a variant', async () => {
    const calls = api();
    renderApp(`/shopping-list?r=${CAKE}&r=${COOKIES}`);

    const rows = within(await screen.findByRole('region', { name: 'Recipes on the list' }));
    fireEvent.change(await rows.findByRole('combobox', { name: 'Variant of Sample cookies' }), {
      target: { value: VEGAN },
    });
    await waitFor(() =>
      expect(asked(calls).at(-1)!.recipes).toEqual([
        { recipe_id: CAKE, variant_id: null },
        { recipe_id: COOKIES, variant_id: VEGAN },
      ]),
    );

    fireEvent.click(rows.getByRole('button', { name: 'Remove Sample cake' }));
    await waitFor(() =>
      expect(asked(calls).at(-1)!.recipes).toEqual([{ recipe_id: COOKIES, variant_id: VEGAN }]),
    );
    expect(loadChosen()).toEqual([{ recipeId: COOKIES, variantId: VEGAN, scale: null }]);
  });

  it('scales one recipe without touching the others', async () => {
    const calls = api();
    renderApp(`/shopping-list?r=${CAKE}&r=${TART}`);

    const rows = within(await screen.findByRole('region', { name: 'Recipes on the list' }));
    const [cakeSummary] = await rows.findAllByText('Scale: 1×');
    fireEvent.click(cakeSummary!);
    const [cakeScale] = rows.getAllByRole('group', { name: 'Scale' });
    fireEvent.click(within(cakeScale!).getByRole('button', { name: '3×' }));

    await waitFor(() =>
      expect(asked(calls).at(-1)!.recipes).toEqual([
        { recipe_id: CAKE, variant_id: null, factor: 3 },
        { recipe_id: TART, variant_id: null },
      ]),
    );
  });

  // 1.5 kg of a cake weighed at 1.2 kg is 1.5 / 1.2 = 1.25 cakes (#175).
  it('scales one recipe to a target weight, kept in the URL', async () => {
    const calls = api();
    const { router } = renderApp(`/shopping-list?r=${CAKE}&r=${TART}`);

    const rows = within(await screen.findByRole('region', { name: 'Recipes on the list' }));
    const [cakeSummary] = await rows.findAllByText('Scale: 1×');
    fireEvent.click(cakeSummary!);
    const [cakeScale, tartScale] = rows.getAllByRole('group', { name: 'Scale' });
    // The tart was never weighed.
    expect(within(tartScale!).getByRole('radio', { name: 'To weight' })).toBeDisabled();
    fireEvent.click(within(cakeScale!).getByRole('radio', { name: 'To weight' }));
    const weighs = within(cakeScale!).getByRole('textbox', { name: /Weighs/ });
    expect(weighs).toHaveValue('1.2');
    expect(within(cakeScale!).getByRole('combobox', { name: 'Weight unit' })).toHaveValue('kg');
    fireEvent.change(weighs, { target: { value: '1.5' } });

    await waitFor(() =>
      expect(asked(calls).at(-1)!.recipes).toEqual([
        { recipe_id: CAKE, variant_id: null, yield_amount: 1.5, yield_unit: 'kg' },
        { recipe_id: TART, variant_id: null },
      ]),
    );
    expect(router.state.location.search).toContain(`r=${CAKE}_w1.5kg`);
    expect(await rows.findByText('Scale: weighs 1.5 kg (1.25×)')).toBeInTheDocument();
  });

  it('copies the list as plain text, and prints it', async () => {
    api(() => [200, list()]);
    const writeText = vi.fn<(text: string) => Promise<void>>(async () => {});
    vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText } });
    const print = vi.spyOn(window, 'print').mockImplementation(() => {});
    renderApp(THREE);

    fireEvent.click(await screen.findByRole('button', { name: 'Copy as text' }));

    expect(await screen.findByRole('status')).toHaveTextContent('Copied.');
    const [text] = writeText.mock.calls[0]!;
    expect(text.split('\n').slice(0, 3)).toEqual([
      'Shopping list: Sample cake 1.5×, Vegan sample cookies 2×, Sample tart',
      '',
      '- Sample butter: 475 g (Sample cake 375 g, Vegan sample cookies 100 g)',
    ]);
    fireEvent.click(screen.getByRole('button', { name: 'Print' }));
    expect(print).toHaveBeenCalledOnce();
  });

  it('keeps the rows when a recipe on the list is gone, so it can be removed', async () => {
    const gone = '00000000-0000-4000-8000-000000000099';
    api(() => [404, { detail: 'not found' }]);
    renderApp(`/shopping-list?r=${CAKE}&r=${gone}`);

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'A recipe or variant on the list was not found',
    );
    const remove = await screen.findByRole('button', {
      name: 'Remove A recipe that was not found',
    });
    expect(remove).toBeInTheDocument();
  });

  it('ignores an entry in the URL it cannot read', async () => {
    const calls = api();
    renderApp(`/shopping-list?r=${CAKE}&r=nonsense`);
    await waitFor(() => expect(asked(calls)).toHaveLength(1));
    expect(asked(calls)[0]!.recipes).toEqual([{ recipe_id: CAKE, variant_id: null }]);
    expect(encodeChosen(loadChosen()[0]!)).toBe(CAKE);
  });

  it('offers the recipe itself, by name, beside its variants', async () => {
    api();
    renderApp(`/shopping-list?r=${COOKIES}`);
    const select = await screen.findByRole('combobox', { name: 'Variant of Sample cookies' });
    await waitFor(() =>
      expect(
        within(select)
          .getAllByRole('option')
          .map((o) => o.textContent),
      ).toEqual(['Sample cookies itself', 'Vegan sample cookies']),
    );
  });

  it('says why a scale was refused, offers no copy of a stale list, and lets the scale be reset', async () => {
    const calls = api((body) =>
      body.recipes[0]!.factor === 900
        ? [409, { detail: 'a scaled amount is out of range' }]
        : [200, listFor(body)],
    );
    renderApp(`/shopping-list?r=${CAKE}_x900`);

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Could not make the list at these scales: a scaled amount is out of range. Try a smaller scale.',
    );
    expect(screen.queryByRole('button', { name: 'Copy as text' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Reset to 1×' }));
    await waitFor(() =>
      expect(asked(calls).at(-1)!.recipes).toEqual([{ recipe_id: CAKE, variant_id: null }]),
    );
    expect(await screen.findByRole('button', { name: 'Copy as text' })).toBeInTheDocument();
  });

  it('says so when an entry in the address, or a link to add one, cannot be read', async () => {
    api();
    renderApp(`/shopping-list?r=${CAKE}&r=nonsense`);
    expect(await screen.findByRole('status')).toHaveTextContent(
      'One recipe in this address was left out',
    );
  });

  it('says nothing was added when the link to add cannot be read', async () => {
    saveChosen([{ recipeId: CAKE, variantId: null, scale: null }]);
    api();
    renderApp('/shopping-list?add=nonsense');
    expect(await screen.findByRole('status')).toHaveTextContent(
      'Nothing was added: the link to add a recipe could not be read.',
    );
  });
});
