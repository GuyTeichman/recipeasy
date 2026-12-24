import { QueryClient } from '@tanstack/react-query';
import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cakeList, total } from '../shopping/fixtures';
import { renderApp, requestedUrls, stubApi } from '../test/render';

beforeEach(() => {
  localStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

const settings = () => screen.getByText('Scale and units').closest('details')!;

describe('shopping list', () => {
  it('asks for the list at the scale in the URL and the remembered units', async () => {
    const fetchMock = stubApi(() => [200, cakeList()]);
    renderApp('/recipes/r1/shopping-list?factor=1.5');

    expect(
      await screen.findByRole('heading', { name: 'Shopping list: Sample layer cake', level: 1 }),
    ).toBeInTheDocument();
    const [url] = requestedUrls(fetchMock);
    expect(url!.pathname).toBe('/api/recipes/r1/shopping-list');
    expect(Object.fromEntries(url!.searchParams)).toEqual({
      factor: '1.5',
      units: 'metric_weight',
    });
    expect(screen.getByRole('link', { name: 'Back to the recipe' })).toHaveAttribute(
      'href',
      '/recipes/r1?factor=1.5',
    );
  });

  it('asks for the list at a target weight bookmarked in the URL (#175)', async () => {
    const fetchMock = stubApi(() => [
      200,
      { ...cakeList(), measured_weight_g: 1500, targets_measured_weight: true },
    ]);
    renderApp('/recipes/r1/shopping-list?weight=1.5&weight_unit=kg');

    expect(await screen.findByRole('radio', { name: 'To weight' })).toBeChecked();
    const [url] = requestedUrls(fetchMock);
    expect(Object.fromEntries(url!.searchParams)).toEqual({
      yield_amount: '1.5',
      yield_unit: 'kg',
      units: 'metric_weight',
    });
    expect(screen.getByRole('link', { name: 'Back to the recipe' })).toHaveAttribute(
      'href',
      '/recipes/r1?weight=1.5&weight_unit=kg',
    );
  });

  // A batter that makes 2 layers, or 18 cupcakes: 36 cupcakes is 2×, so 4 layers; 45 is 2.5×.
  it('scales the list to an extra yield, as the recipe page does (#342)', async () => {
    const fetchMock = stubApi(() => [
      200,
      {
        ...cakeList(),
        factor: 2,
        yield_quantity: 4,
        yield_unit: 'layers',
        extra_yields: [{ quantity: 36, unit: 'cupcakes' }],
      },
    ]);
    const { router } = renderApp('/recipes/r1/shopping-list?yield=36&yield_unit=cupcakes');

    expect(await screen.findByRole('radio', { name: 'To yield' })).toBeChecked();
    const unit = screen.getByRole('combobox', { name: 'Yield unit' });
    expect(
      within(unit)
        .getAllByRole('option')
        .map((o) => o.textContent),
    ).toEqual(['layers', 'cupcakes']);
    expect(unit).toHaveDisplayValue('cupcakes');
    const makes = screen.getByRole('textbox', { name: /Makes/ });
    expect(makes).toHaveValue('36');
    fireEvent.change(makes, { target: { value: '45' } });
    await waitFor(() => expect(router.state.location.search).toBe('?yield=45&yield_unit=cupcakes'));
    await waitFor(() =>
      expect(Object.fromEntries(requestedUrls(fetchMock).at(-1)!.searchParams)).toEqual({
        yield_amount: '45',
        yield_unit: 'cupcakes',
        units: 'metric_weight',
      }),
    );
  });

  it('gives each item a row: what to buy, and its notes beside it', async () => {
    stubApi(() => [200, cakeList()]);
    renderApp('/recipes/r1/shopping-list?factor=1.5');

    expect(await screen.findByText(/left to buy/)).toHaveTextContent('Scaled 1.5× · 7 left to buy');
    const rows = screen.getAllByRole('checkbox').map((box) => box.closest('label')!.textContent);
    expect(rows).toEqual([
      'Egg 6 large 300 g · the most needed, from a range',
      'Sample butter 563 g',
      'Sample hazelnuts 40 g optional: 100 g (+ an unknown amount; 150 g as written)',
      'Sample lemon 2',
      'Sample milk 100 g + 3 tbsp',
      'Sample salt 2 pinches + 1 dash not scaled · + to taste',
      'Sample vanilla to taste',
    ]);
    // Why some amounts are as entered: once, naming them.
    expect(
      screen.getByText('Shown as entered, with no density recorded: Sample milk.'),
    ).toBeInTheDocument();
    // Where what could not be added up is, and why: in the row's details.
    fireEvent.click(screen.getByRole('button', { name: 'More: Sample salt' }));
    const salt = screen.getByRole('checkbox', { name: /^Sample salt/ }).closest('li')!;
    expect(within(salt).getByText('Sample tart: to taste (no amount given)')).toBeVisible();
    expect(screen.getByRole('region', { name: 'Needs checking' })).toHaveTextContent(
      'Sample mystery sauce: it has no ingredients listed, so what it needs is unknown',
    );
  });

  it('groups the items by aisle when asked, the uncategorised last under Other (#178)', async () => {
    const list = cakeList();
    const dairy = { id: 'c-dairy', name: 'Dairy' };
    const butter = { ...list.items.find((i) => i.name === 'Sample butter')!, category: dairy };
    const rest = list.items.filter((i) => i.name !== 'Sample butter');
    stubApi(() => [200, { ...list, items: [butter, ...rest] }]);
    renderApp('/recipes/r1/shopping-list');
    await screen.findByRole('checkbox', { name: /^Sample butter/ });
    expect(screen.queryByRole('heading', { name: /Dairy/ })).toBeNull(); // one list to start with

    fireEvent.click(screen.getByRole('radio', { name: 'By aisle' }));
    const group = screen.getByRole('region', { name: 'Dairy' });
    expect(within(group).getByRole('heading')).toHaveTextContent('Dairy1 left');
    expect(within(group).getAllByRole('checkbox')).toHaveLength(1);
    const other = screen.getByRole('region', { name: 'Other' });
    expect(within(other).getAllByRole('checkbox')[0]).toHaveAccessibleName(/^Egg/);
  });

  it("shows eggs merged into the kitchen's own as whole ones to buy, saying which were assumed", async () => {
    const list = cakeList();
    list.items[0] = {
      ...list.items[0]!,
      required: {
        totals: [
          total({
            text: '220 g',
            buy_text: '4',
            translation: {
              count: 3.5,
              count_text: '3½',
              item_size: 'l',
              display_name: 'eggs',
              weight_text: '220 g',
            },
            assumed: { count: 2, text: '2', region: 'eu' },
          }),
        ],
        others: [],
      },
    };
    stubApi(() => [200, list]);
    renderApp('/recipes/r1/shopping-list');

    const egg = await screen.findByRole('checkbox', { name: /^Egg/ });
    expect(egg.closest('label')).toHaveTextContent(
      'Egg 4 large needs ≈ 3½ large (220 g) · 2 assumed to be EU/UK sizes',
    );
    fireEvent.click(screen.getByRole('button', { name: 'More: Egg' }));
    expect(screen.getByText('Added up as the recipes have it: 220 g')).toBeVisible();
    expect(
      screen.getByText(
        'Some amounts are rounded up to whole items, with what is needed beside them.',
      ),
    ).toBeInTheDocument();
  });

  it("lists a variant's own list, titled with its name", async () => {
    const fetchMock = stubApi(() => [
      200,
      { ...cakeList(), variant: { id: 'v1', name: 'Vegan', status: 'ok' } },
    ]);
    renderApp('/recipes/r1/variants/v1/shopping-list');

    expect(
      await screen.findByRole('heading', { name: 'Shopping list: Vegan' }),
    ).toBeInTheDocument();
    expect(requestedUrls(fetchMock).map((url) => url.pathname)).toEqual([
      '/api/recipes/r1/variants/v1/shopping-list',
    ]);
    expect(screen.getByRole('link', { name: 'Back to the recipe' })).toHaveAttribute(
      'href',
      '/recipes/r1/variants/v1',
    );
  });

  it('warns about every variant in the tree that needs review, linking to each', async () => {
    stubApi(() => [
      200,
      {
        ...cakeList(),
        needs_review: [
          {
            variant_id: 'v2',
            variant_name: 'Oily',
            recipe_id: 'r2',
            recipe_title: 'Sample sponge',
          },
        ],
      },
    ]);
    renderApp('/recipes/r1/shopping-list');

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent(
      'Sample sponge · Oily needs review: some of its changes no longer apply',
    );
    expect(within(alert).getByRole('link', { name: 'Fix Sample sponge · Oily' })).toHaveAttribute(
      'href',
      '/recipes/r2/variants/v2/edit',
    );
  });

  it('keeps the last list on screen when a new scale is refused', async () => {
    stubApi((url) =>
      url.searchParams.get('factor') === '3'
        ? [422, { detail: [{ msg: 'too far off' }] }]
        : [200, cakeList()],
    );
    renderApp('/recipes/r1/shopping-list?factor=1.5');
    expect(await screen.findByText('563 g')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '3×' }));

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Could not update the list; showing it as last loaded.',
    );
    expect(screen.getByText('563 g')).toBeInTheDocument();
    expect(screen.getByRole('group', { name: 'Scale' })).toBeInTheDocument();
    expect(settings()).toHaveAttribute('open'); // to choose another
  });

  it('stays as it is, ticks and all, when reading it again gets no answer', async () => {
    let down = false;
    stubApi(() => (down ? [502, null] : [200, cakeList()]));
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    renderApp('/recipes/r1/shopping-list', client);
    await screen.findByText('563 g');
    down = true;
    await act(() => client.invalidateQueries());

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Could not update the list; showing it as last loaded.',
    );
    expect(settings()).not.toHaveAttribute('open');
    expect(screen.getByRole('button', { name: 'Copy as text' })).toBeInTheDocument();
    const butter = () => screen.getByRole('checkbox', { name: /^Sample butter/ });
    fireEvent.click(butter());
    expect(butter()).toBeChecked();
  });

  it('never says there is nothing to buy when a sub-recipe is unknown', async () => {
    stubApi(() => [200, { ...cakeList(), items: [] }]);
    renderApp('/recipes/r1/shopping-list');

    expect(await screen.findByRole('region', { name: 'Needs checking' })).toBeInTheDocument();
    expect(screen.queryByText(/nothing to buy/i)).toBeNull();
  });

  it('says there is nothing to buy for a recipe with no ingredients', async () => {
    stubApi(() => [200, { ...cakeList(), items: [], flagged: [] }]);
    renderApp('/recipes/r1/shopping-list');

    expect(await screen.findByText(/nothing to buy/i)).toBeInTheDocument();
  });

  it('copies the list as plain text, and prints it', async () => {
    stubApi(() => [200, cakeList()]);
    const writeText = vi.fn<(text: string) => Promise<void>>(async () => {});
    vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText } });
    const print = vi.spyOn(window, 'print').mockImplementation(() => {});
    renderApp('/recipes/r1/shopping-list?factor=1.5');

    fireEvent.click(await screen.findByRole('button', { name: 'Copy as text' }));

    expect(await screen.findByRole('status')).toHaveTextContent('Copied.');
    const [text] = writeText.mock.calls[0]!;
    expect(text.split('\n').slice(0, 4)).toEqual([
      'Shopping list: Sample layer cake (1.5×)',
      '',
      '- Egg: 6 large (300 g; the most needed, from a range)',
      '- Sample butter: 563 g',
    ]);

    fireEvent.click(screen.getByRole('button', { name: 'Print' }));
    expect(print).toHaveBeenCalledOnce();
  });

  it('says so when copying is refused', async () => {
    stubApi(() => [200, cakeList()]);
    const writeText = vi.fn<(text: string) => Promise<void>>(async () => {
      throw new Error('denied');
    });
    vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText } });
    renderApp('/recipes/r1/shopping-list');

    fireEvent.click(await screen.findByRole('button', { name: 'Copy as text' }));

    expect(await screen.findByRole('status')).toHaveTextContent(/could not copy/i);
  });

  it('asks again in other units', async () => {
    const fetchMock = stubApi(() => [200, cakeList()]);
    renderApp('/recipes/r1/shopping-list');

    fireEvent.click(await screen.findByRole('radio', { name: 'As entered' }));

    await waitFor(() =>
      expect(requestedUrls(fetchMock).at(-1)!.searchParams.get('units')).toBe('as_entered'),
    );
  });

  it('says when the recipe does not exist', async () => {
    stubApi(() => [404, { detail: 'not found' }]);
    renderApp('/recipes/nope/shopping-list');
    expect(await screen.findByRole('alert')).toHaveTextContent('Recipe not found.');
  });
});
