import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cakeList, total } from '../shopping/fixtures';
import { renderApp, requestedUrls, stubApi } from '../test/render';

beforeEach(() => {
  localStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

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

  it('lists every item with its totals, and what was not added up beside them', async () => {
    stubApi(() => [200, cakeList()]);
    renderApp('/recipes/r1/shopping-list');

    const items = await screen.findAllByRole('listitem');
    const egg = items.find((li) => li.textContent?.startsWith('Egg'))!;
    expect(egg).toHaveTextContent('up to 6 large (300 g)');
    const milk = items.find((li) => li.textContent?.startsWith('Sample milk'))!;
    expect(milk).toHaveTextContent('100 g + 3 tbsp No density recorded: shown as entered');
    const lemon = items.find((li) => li.textContent?.startsWith('Sample lemon'))!;
    expect(lemon).toHaveTextContent('2 No weight per item recorded: shown as entered');
    expect(within(lemon).queryByRole('list', { name: 'Not added up' })).toBeNull();
    const salt = items.find((li) => li.textContent?.startsWith('Sample salt'))!;
    expect(salt).toHaveTextContent('2 pinches (not scaled) + 1 dash (not scaled)');
    expect(within(salt).getByRole('list', { name: 'Not added up' })).toHaveTextContent(
      '+ to taste (Sample tart: no amount given)',
    );
    const nuts = items.find((li) => li.textContent?.startsWith('Sample hazelnuts'))!;
    expect(nuts).toHaveTextContent('40 g');
    expect(nuts).toHaveTextContent('Optional: 100 g+ 150 g (Sample praline');
    expect(screen.getByRole('region', { name: 'Needs checking' })).toHaveTextContent(
      'Sample mystery sauce: it has no ingredients listed, so what it needs is unknown',
    );
  });

  it('groups the items under their category headings, the uncategorised last under Other (#178)', async () => {
    const list = cakeList();
    const dairy = { id: 'c-dairy', name: 'Dairy' };
    const butter = { ...list.items.find((i) => i.name === 'Sample butter')!, category: dairy };
    const rest = list.items.filter((i) => i.name !== 'Sample butter');
    stubApi(() => [200, { ...list, items: [butter, ...rest] }]);
    renderApp('/recipes/r1/shopping-list');

    const group = await screen.findByRole('region', { name: 'Dairy' });
    expect(within(group).getByRole('heading', { name: 'Dairy' })).toBeInTheDocument();
    expect(
      within(group)
        .getAllByRole('listitem')
        .map((li) => li.textContent),
    ).toEqual(['Sample butter563 g']);
    const other = screen.getByRole('region', { name: 'Other' });
    expect(within(other).getAllByRole('listitem')[0]).toHaveTextContent(/^Egg/);
  });

  it('shows a list with no categories as one list, with no headings', async () => {
    stubApi(() => [200, cakeList()]);
    renderApp('/recipes/r1/shopping-list');
    await screen.findAllByRole('listitem');
    expect(screen.queryByRole('heading', { name: 'Other' })).toBeNull();
  });

  it("shows eggs merged into the kitchen's own as a fraction, saying which were assumed", async () => {
    const list = cakeList();
    list.items[0] = {
      ...list.items[0]!,
      required: {
        totals: [
          total({
            text: '220 g',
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

    const items = await screen.findAllByRole('listitem');
    const egg = items.find((li) => li.textContent?.startsWith('Egg'))!;
    expect(egg).toHaveTextContent('≈ 3½ large (220 g) (2 assumed to be EU/UK sizes)');
    expect(within(egg).getByText('≈ 3½ large (220 g)')).toHaveAttribute(
      'title',
      'Recipe says: 220 g',
    );
  });

  it("lists a variant's own list, titled with its name", async () => {
    const fetchMock = stubApi(() => [
      200,
      { ...cakeList(), variant: { id: 'v1', name: 'Vegan', status: 'ok' } },
    ]);
    renderApp('/recipes/r1/variants/v1/shopping-list');

    expect(
      await screen.findByRole('heading', { name: 'Shopping list: Sample layer cake · Vegan' }),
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
      'Could not update the list. Showing it as last loaded.',
    );
    expect(screen.getByText('563 g')).toBeInTheDocument();
    expect(screen.getByRole('group', { name: 'Scale' })).toBeInTheDocument();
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
      '- Egg: up to 6 large (300 g)',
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
