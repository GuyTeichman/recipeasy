import { QueryClient } from '@tanstack/react-query';
import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { CombinedShoppingListIn } from '../api/generated/recipeasy.schemas';
import {
  asInAnotherTab,
  combinedList,
  source,
  tellOfAnotherTab,
  total,
} from '../shopping/fixtures';
import { addToList, loadChosen, saveChosen } from '../shopping/lists';
import { chosenFromParams, encodeChosen, MAX_CHOSEN } from '../shopping/selection';
import { MARKS_KEY } from '../shopping/marks';
import { VIEW_KEY } from '../shopping/useListView';
import { type Answer, fakeApi } from '../test/fakeApi';
import { justAfter } from '../test/justAfter';
import { renderApp } from '../test/render';

// While set, the page's changes are drawn as ordinary transitions, as when `flushSync` is not honoured (#550).
// Dropping `flushSync` from `useSearchParams`' setter is what reaches the race in the #550 test: if the page
// moves its changes to `navigate()`, move this with it, or that test stops testing anything.
let changesAsTransitions = false;
vi.mock('react-router', async (original) => {
  const router = await original<typeof import('react-router')>();
  return {
    ...router,
    useSearchParams: (...args: Parameters<typeof router.useSearchParams>) => {
      const [params, setParams] = router.useSearchParams(...args);
      const set: typeof setParams = (next, options) =>
        setParams(next, changesAsTransitions ? { ...options, flushSync: false } : options);
      return [params, set] as const;
    },
  };
});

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
        variant: r.variant_id
          ? { id: r.variant_id, name: 'Vegan sample cookies', status: 'ok' }
          : null,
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

function api(
  answer: (body: CombinedShoppingListIn) => Answer | Promise<Answer> = (body) => [
    200,
    listFor(body),
  ],
) {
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

const chosenAt = (path: string) => chosenFromParams(new URL(path, 'http://localhost').searchParams);

/** Open my list at its address: what the address holds is what my list holds. */
function openMine(path: string, client?: QueryClient) {
  saveChosen(chosenAt(path));
  return renderApp(path, client);
}

/** Go to my list once it holds what this address does, as after a change made to it elsewhere. */
function goMine(router: ReturnType<typeof renderApp>['router'], path: string) {
  saveChosen(chosenAt(path));
  return router.navigate(path);
}

const tick = (name: string) => screen.getByRole('checkbox', { name: new RegExp(`^${name}`) });
const row = (name: string) => tick(name).closest('label')!;
const settings = () => screen.getByText('Recipes, scales and units').closest('details')!;
const left = () => screen.getByText(/left to buy/).textContent;
/** The very same elements, not ones drawn in their place. */
const theSame = (now: HTMLElement[], before: (HTMLElement | undefined)[]) =>
  now.length === before.length && now.every((element, i) => element === before[i]);

/** The invented list with its butter scaled: 475 g at 1, and as much needed. */
function butterAt(factor: number) {
  const shown = list();
  const butter = shown.items[0]!;
  const [cake, other] = butter.by_source;
  shown.items[0] = {
    ...butter,
    by_source: [
      { ...cake!, needs: [{ what: 'g', amount: 475 * factor - 100 }] },
      { ...other!, needs: [{ what: 'g', amount: 100 }] },
    ],
    required: { ...butter.required, totals: [total({ text: `${475 * factor} g` })] },
    needs: [{ what: 'g', amount: 475 * factor }],
  };
  return shown;
}

/** A list of 475 g of butter alone, needed by every recipe asked for, in equal parts. */
function butterFor(body: CombinedShoppingListIn) {
  const shown = listFor(body);
  const butter = shown.items[0]!;
  const needs = [{ what: 'g', amount: 475 / shown.sources.length }];
  const share = { ...butter.by_source[0]!, needs };
  return {
    ...shown,
    items: [{ ...butter, by_source: shown.sources.map((_, i) => ({ ...share, source: i })) }],
  };
}

beforeEach(() => {
  localStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
  changesAsTransitions = false;
});

describe('shopping list across several recipes', () => {
  it('asks for every chosen recipe at its own scale, and shows where each total comes from', async () => {
    const calls = api(() => [200, list()]);
    openMine(THREE);

    await screen.findByText('475 g');
    expect(screen.getByText(/left to buy/)).toHaveTextContent('For 3 recipes · 5 left to buy');
    expect(row('Sample lemon')).toHaveTextContent('Sample lemon 8 needs 7½');
    const from = (name: string) => {
      const button = screen.getByRole('button', { name });
      expect(button).toHaveAttribute('aria-expanded', 'false');
      fireEvent.click(button);
      expect(button).toHaveAttribute('aria-expanded', 'true');
      const details = document.getElementById(button.getAttribute('aria-controls')!)!;
      return within(details)
        .getAllByRole('listitem')
        .map((li) => li.textContent);
    };
    expect(from('For 2 recipes: Sample butter')).toEqual([
      'Sample cake: 375 g',
      'Vegan sample cookies: 100 g',
    ]);
    // A summed count with no weight, and amount words, with each recipe's share.
    expect(from('For 2 recipes: Sample lemon')).toEqual(['Sample cake: 3', 'Sample tart: 4½']);
    expect(from('For 2 recipes: Sample salt')).toEqual([
      'Sample cake: 1 pinch (not scaled)',
      'Sample tart: 1 pinch (not scaled)',
    ]);
    expect(from('For 1 recipe: Sample hazelnuts')).toEqual(['Sample tart: optional 50 g']);
    // A line not added up says which chosen recipe, and which sub-recipe of it, it is from.
    expect(from('For 2 recipes: Sample tomatoes')).toEqual([
      'Sample cake: 400 g + to taste (no amount given, in Sample sauce)',
      'Sample tart: 2 cans',
    ]);
    expect(asked(calls).at(-1)).toEqual({
      recipes: [
        { recipe_id: CAKE, variant_id: null, factor: 1.5 },
        { recipe_id: COOKIES, variant_id: VEGAN, factor: 2 },
        { recipe_id: TART, variant_id: null },
      ],
      units: 'metric_weight',
    });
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
    localStorage.setItem(VIEW_KEY, 'aisles');
    openMine(THREE);

    const group = await screen.findByRole('region', { name: 'Fruit' });
    expect(within(group).getAllByRole('checkbox')).toHaveLength(1);
    expect(within(group).getByRole('checkbox')).toHaveAccessibleName(/^Sample lemon/);
    expect(screen.getByRole('region', { name: 'Other' })).toHaveTextContent('Sample butter');
  });

  it('reopens the remembered list from the header link', async () => {
    saveChosen([{ recipeId: TART, variantId: null, scale: null }]);
    const calls = api();
    const { router } = renderApp('/');

    fireEvent.click(await screen.findByRole('link', { name: 'Shopping, 1 recipe on the list' }));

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

  describe('when a recipe was added from its own page since the list was shown (#390)', () => {
    /** The list of the cake alone, left for a page from which the tart is added. */
    async function addedSince() {
      const calls = api();
      const app = openMine(`/shopping-list?r=${CAKE}`);
      await screen.findByText(/left to buy/);
      await act(() => app.router.navigate('/search'));
      act(() => void addToList({ recipeId: TART, variantId: null, scale: null }));
      return { ...app, calls };
    }

    it('shows it on Back too, rather than the list as it was', async () => {
      const { router } = await addedSince();
      await act(() => router.navigate(-1));
      await waitFor(() => expect(router.state.location.search).toBe(`?r=${CAKE}&r=${TART}`));
      expect(loadChosen()).toHaveLength(2);
    });

    it('still steps back through the changes made on the list itself', async () => {
      const { router } = await addedSince();
      await act(() => router.navigate('/shopping-list'));
      const rows = within(await screen.findByRole('region', { name: 'Recipes on the list' }));
      fireEvent.click(await rows.findByRole('button', { name: 'Remove Sample cake' }));
      await waitFor(() => expect(router.state.location.search).toBe(`?r=${TART}`));
      await act(() => router.navigate(-1));
      await waitFor(() => expect(router.state.location.search).toBe(`?r=${CAKE}&r=${TART}`));
      expect(loadChosen()).toHaveLength(2);
    });

    it('follows one added in another tab while the list is open', async () => {
      const calls = api();
      const { router } = openMine(`/shopping-list?r=${CAKE}`);
      await screen.findByText(/left to buy/);
      asInAnotherTab([CAKE, TART]);
      act(tellOfAnotherTab);
      await waitFor(() => expect(router.state.location.search).toBe(`?r=${CAKE}&r=${TART}`));
      await waitFor(() => expect(asked(calls).at(-1)!.recipes).toHaveLength(2));
    });
  });

  describe('a list from a link (#472)', () => {
    const one = (recipeId: string) => ({ recipeId, variantId: null, scale: null });
    const LINK = `/shopping-list?r=${CAKE}&r=${COOKIES}`;
    const banner = () => screen.getByRole('region', { name: 'A list from a link' });
    // What taking the link's list did, with its Undo.
    const status = () => document.querySelector<HTMLElement>('.taken-notice')!;
    const header = () =>
      within(screen.getByRole('navigation', { name: 'Main' })).getByRole('link', {
        name: /^Shopping/,
      });

    it('is shown beside my list, which it leaves as it is, with its ticks off', async () => {
      saveChosen([one(TART)]);
      const calls = api();
      const { router } = renderApp(LINK);
      await screen.findByText(/left to buy/);

      expect(banner()).toHaveTextContent(
        'This is a list from a link. Your own list (1 recipe) is kept as it is.',
      );
      expect(
        asked(calls)
          .at(-1)!
          .recipes.map((r) => r.recipe_id),
      ).toEqual([CAKE, COOKIES]);
      expect(router.state.location.search).toBe(`?r=${CAKE}&r=${COOKIES}`);
      expect(loadChosen()).toEqual([one(TART)]);
      expect(header()).toHaveAccessibleName('Shopping, 1 recipe on the list');
      expect(tick('Sample butter')).toBeDisabled();
      expect(tick('Sample butter')).toHaveAccessibleDescription(
        'Make it your list to tick things off.',
      );
      // Copy and Print are for any list.
      expect(screen.getByRole('button', { name: 'Copy as text' })).toBeInTheDocument();
      fireEvent.click(screen.getByRole('link', { name: 'Open my list' }));
      await waitFor(() => expect(router.state.location.search).toBe(`?r=${TART}`));
      expect(screen.queryByRole('region', { name: 'A list from a link' })).not.toBeInTheDocument();
    });

    it('says so when my list is empty, and is then all of it either way', async () => {
      api();
      renderApp(LINK);
      await screen.findByText(/left to buy/);
      expect(banner()).toHaveTextContent('This is a list from a link. Your own list is empty.');
      fireEvent.click(within(banner()).getByRole('button', { name: 'Add to my list' }));
      expect(loadChosen()).toEqual([one(CAKE), one(COOKIES)]);
      expect(await screen.findByText('Added 2 recipes. Your list has 2.')).toBeInTheDocument();
    });

    it('is made my list at once, with ticks on, and Undo brings mine back', async () => {
      saveChosen([one(TART)]);
      api();
      const { router } = renderApp(LINK);
      await screen.findByText(/left to buy/);

      fireEvent.click(within(banner()).getByRole('button', { name: 'Make it my list' }));
      expect(loadChosen()).toEqual([one(CAKE), one(COOKIES)]);
      expect(status()).toHaveTextContent('This is your list now.');
      expect(screen.queryByRole('region', { name: 'A list from a link' })).not.toBeInTheDocument();
      expect(header()).toHaveAccessibleName('Shopping, 2 recipes on the list');
      expect(router.state.location.search).toBe(`?r=${CAKE}&r=${COOKIES}`);
      fireEvent.click(tick('Sample butter'));
      expect(tick('Sample butter')).toBeChecked();

      fireEvent.click(within(status()).getByRole('button', { name: 'Undo' }));
      expect(loadChosen()).toEqual([one(TART)]);
      expect(status()).toHaveTextContent('Your list is back as it was.');
      expect(await screen.findByRole('region', { name: 'A list from a link' })).toBeInTheDocument();
      expect(within(banner()).getByRole('button', { name: 'Make it my list' })).toHaveFocus();
      expect(tick('Sample butter')).toBeDisabled();
    });

    it('is added after my list, which then opens, and Undo goes back to the link', async () => {
      saveChosen([one(TART), one(CAKE)]);
      const calls = api();
      const { router } = renderApp(LINK);
      await screen.findByText(/left to buy/);

      fireEvent.click(within(banner()).getByRole('button', { name: 'Add to my list' }));
      // The cake is on both, so on mine twice, both added up.
      expect(loadChosen()).toEqual([one(TART), one(CAKE), one(CAKE), one(COOKIES)]);
      await waitFor(() =>
        expect(router.state.location.search).toBe(`?r=${TART}&r=${CAKE}&r=${CAKE}&r=${COOKIES}`),
      );
      expect(status()).toHaveTextContent('Added 2 recipes. Your list has 4.');
      await waitFor(() => expect(asked(calls).at(-1)!.recipes).toHaveLength(4));
      expect(header()).toHaveAccessibleName('Shopping, 4 recipes on the list');

      fireEvent.click(within(status()).getByRole('button', { name: 'Undo' }));
      expect(loadChosen()).toEqual([one(TART), one(CAKE)]);
      await waitFor(() => expect(router.state.location.search).toBe(`?r=${CAKE}&r=${COOKIES}`));
      expect(banner()).toHaveTextContent('Your own list (2 recipes)');
    });

    it('adds what there is room for to a list nearly full, and says how many were not', async () => {
      saveChosen(Array(MAX_CHOSEN - 1).fill(one(TART)));
      api();
      renderApp(LINK);
      await screen.findByText(/left to buy/);
      fireEvent.click(within(banner()).getByRole('button', { name: 'Add to my list' }));
      expect(loadChosen().at(-1)).toEqual(one(CAKE));
      expect(status()).toHaveTextContent(
        'Added 1 recipe. Your list has 30. 1 was not added: a list holds at most 30 recipes.',
      );
    });

    it('adds nothing to a full list, and offers nothing to undo', async () => {
      saveChosen(Array(MAX_CHOSEN).fill(one(TART)));
      api();
      const { router } = renderApp(LINK);
      await screen.findByText(/left to buy/);
      fireEvent.click(within(banner()).getByRole('button', { name: 'Add to my list' }));
      expect(loadChosen()).toHaveLength(MAX_CHOSEN);
      expect(status()).toHaveTextContent(
        'Not added: your list holds at most 30 recipes. Remove some from it to make room.',
      );
      expect(within(status()).queryByRole('button', { name: 'Undo' })).not.toBeInTheDocument();
      expect(router.state.location.search).toBe(`?r=${CAKE}&r=${COOKIES}`);
    });

    it('gives my ticks back with my list on Undo', async () => {
      const calls = api();
      const { router } = openMine(`/shopping-list?r=${CAKE}`);
      await screen.findByText(/left to buy/);
      fireEvent.click(tick('Sample butter'));
      await act(() => router.navigate(`/shopping-list?r=${TART}`));
      fireEvent.click(within(banner()).getByRole('button', { name: 'Make it my list' }));
      // Ticks for the cake go once the tart's list is shown as mine.
      await waitFor(() =>
        expect(asked(calls).at(-1)!.recipes).toEqual([{ recipe_id: TART, variant_id: null }]),
      );
      await waitFor(() => expect(tick('Sample butter')).not.toBeChecked());

      fireEvent.click(within(status()).getByRole('button', { name: 'Undo' }));
      fireEvent.click(await screen.findByRole('link', { name: 'Open my list' }));
      await waitFor(() => expect(router.state.location.search).toBe(`?r=${CAKE}`));
      await waitFor(() => expect(tick('Sample butter')).toBeChecked());
    });

    it('offers no Undo once my list changed since, in another tab', async () => {
      saveChosen([one(TART)]);
      api();
      renderApp(LINK);
      await screen.findByText(/left to buy/);
      fireEvent.click(within(banner()).getByRole('button', { name: 'Make it my list' }));
      asInAnotherTab([CAKE, COOKIES, TART]);
      act(tellOfAnotherTab);
      await waitFor(() =>
        expect(within(status()).queryByRole('button', { name: 'Undo' })).not.toBeInTheDocument(),
      );
      expect(loadChosen()).toHaveLength(3);
    });

    it('says when a link holds nothing it can read, and offers only my list', async () => {
      saveChosen([one(TART)]);
      api();
      const { router } = renderApp('/shopping-list?r=garbage');
      const region = await screen.findByRole('region', { name: 'A list from a link' });
      expect(region).toHaveTextContent('This link holds no recipes this app can read.');
      expect(within(region).queryByRole('button')).not.toBeInTheDocument();
      expect(loadChosen()).toEqual([one(TART)]);
      fireEvent.click(within(region).getByRole('link', { name: 'Open my list' }));
      await waitFor(() => expect(router.state.location.search).toBe(`?r=${TART}`));
      expect(loadChosen()).toEqual([one(TART)]);
    });

    it('leaves the keyboard on Undo once the banner has gone', async () => {
      saveChosen([one(TART)]);
      api();
      renderApp(LINK);
      await screen.findByText(/left to buy/);
      fireEvent.click(within(banner()).getByRole('button', { name: 'Make it my list' }));
      await waitFor(() =>
        expect(within(status()).getByRole('button', { name: 'Undo' })).toHaveFocus(),
      );
      fireEvent.click(within(status()).getByRole('button', { name: 'Undo' }));
      fireEvent.click(await within(banner()).findByRole('button', { name: 'Add to my list' }));
      await waitFor(() =>
        expect(within(status()).getByRole('button', { name: 'Undo' })).toHaveFocus(),
      );
    });

    it('is my list when it holds the same recipes in another order', async () => {
      saveChosen([one(TART), one(CAKE)]);
      api();
      renderApp(`/shopping-list?r=${CAKE}&r=${TART}`);
      await screen.findByText(/left to buy/);
      expect(screen.queryByRole('region', { name: 'A list from a link' })).not.toBeInTheDocument();
      expect(tick('Sample butter')).toBeEnabled();
    });

    it('adds its recipes with their own variant and scale', async () => {
      saveChosen([one(TART)]);
      api();
      renderApp(`/shopping-list?r=${CAKE}_x1.5&r=${COOKIES}_${VEGAN}_x2`);
      await screen.findByText(/left to buy/);
      fireEvent.click(within(banner()).getByRole('button', { name: 'Add to my list' }));
      expect(loadChosen()).toEqual([
        one(TART),
        { recipeId: CAKE, variantId: null, scale: { kind: 'factor', value: 1.5 } },
        { recipeId: COOKIES, variantId: VEGAN, scale: { kind: 'factor', value: 2 } },
      ]);
    });

    it('keeps on Undo what was ticked since, and brings back what my list had ticked', async () => {
      const calls = api();
      const { router } = openMine(`/shopping-list?r=${CAKE}`);
      await screen.findByText(/left to buy/);
      fireEvent.click(tick('Sample butter'));
      await act(() => router.navigate(`/shopping-list?r=${CAKE}&r=${TART}`));
      fireEvent.click(within(banner()).getByRole('button', { name: 'Make it my list' }));
      await waitFor(() => expect(asked(calls).at(-1)!.recipes).toHaveLength(2));
      // Ticked on the list made mine, for the cake, which my list had too.
      fireEvent.click(tick('Sample lemon'));
      fireEvent.click(within(status()).getByRole('button', { name: 'Undo' }));
      fireEvent.click(await screen.findByRole('link', { name: 'Open my list' }));
      await waitFor(() => expect(router.state.location.search).toBe(`?r=${CAKE}`));
      await waitFor(() => expect(tick('Sample butter')).toBeChecked());
      expect(tick('Sample lemon')).toBeChecked();
    });

    it('stays one from a link while it is changed, until it holds what mine does', async () => {
      saveChosen([one(CAKE)]);
      api();
      const { router } = renderApp(LINK);
      const rows = within(await screen.findByRole('region', { name: 'Recipes on the list' }));
      fireEvent.click(await rows.findByRole('button', { name: 'Remove Sample cookies' }));
      await waitFor(() => expect(router.state.location.search).toBe(`?r=${CAKE}`));
      expect(screen.queryByRole('region', { name: 'A list from a link' })).not.toBeInTheDocument();
      expect(loadChosen()).toEqual([one(CAKE)]);
      // Now mine: a change here is a change to my list.
      fireEvent.click(await rows.findByRole('button', { name: 'Remove Sample cake' }));
      await waitFor(() => expect(loadChosen()).toEqual([]));
    });
  });

  it('removes a recipe, and switches one to a variant', async () => {
    const calls = api();
    openMine(`/shopping-list?r=${CAKE}&r=${COOKIES}`);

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
    openMine(`/shopping-list?r=${CAKE}&r=${TART}`);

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
    const { router } = openMine(`/shopping-list?r=${CAKE}&r=${TART}`);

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

  // A cake that makes 2 layers, or 18 cupcakes: 36 cupcakes is 36 / 18 = 2 cakes.
  it('scales one recipe to an extra yield, kept in the URL (#342)', async () => {
    const calls = api((body) => {
      const shown = listFor(body);
      const factor = body.recipes[0]!.yield_unit === 'cupcakes' ? 2 : 1;
      shown.sources[0] = {
        ...shown.sources[0]!,
        factor,
        yield_quantity: 2 * factor,
        yield_unit: 'layers',
        yield_text: `${2 * factor} layers`,
        extra_yields: [{ quantity: 18 * factor, unit: 'cupcakes' }],
      };
      return [200, shown];
    });
    const { router, unmount } = openMine(`/shopping-list?r=${CAKE}&r=${TART}`);

    const rows = within(await screen.findByRole('region', { name: 'Recipes on the list' }));
    fireEvent.click(await rows.findByText('Scale: 1×, makes 2 layers'));
    const [cakeScale] = rows.getAllByRole('group', { name: 'Scale' });
    fireEvent.click(within(cakeScale!).getByRole('radio', { name: 'To yield' }));
    fireEvent.change(within(cakeScale!).getByRole('combobox', { name: 'Yield unit' }), {
      target: { value: '1' },
    });
    const makes = within(cakeScale!).getByRole('textbox', { name: /Makes/ });
    expect(makes).toHaveValue('18');
    fireEvent.change(makes, { target: { value: '36' } });

    await waitFor(() =>
      expect(asked(calls).at(-1)!.recipes).toEqual([
        { recipe_id: CAKE, variant_id: null, yield_amount: 36, yield_unit: 'cupcakes' },
        { recipe_id: TART, variant_id: null },
      ]),
    );
    expect(router.state.location.search).toContain(`r=${CAKE}_y36_ucupcakes`);
    expect(await rows.findByText('Scale: makes 36 cupcakes (2×)')).toBeInTheDocument();

    // Opened again from the header, the control is on the yield it was left at.
    unmount();
    renderApp('/shopping-list');
    fireEvent.click(await screen.findByText('Scale: makes 36 cupcakes (2×)'));
    expect(screen.getByRole('combobox', { name: 'Yield unit' })).toHaveDisplayValue('cupcakes');
  });

  it('copies the list as plain text, and prints it', async () => {
    api(() => [200, list()]);
    const writeText = vi.fn<(text: string) => Promise<void>>(async () => {});
    vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText } });
    const print = vi.spyOn(window, 'print').mockImplementation(() => {});
    openMine(THREE);

    fireEvent.click(await screen.findByRole('button', { name: 'Copy as text' }));

    expect(await screen.findByText('Copied.')).toHaveAttribute('role', 'status');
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
    openMine(`/shopping-list?r=${CAKE}&r=${gone}`);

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
    openMine(`/shopping-list?r=${CAKE}&r=nonsense`);
    await waitFor(() => expect(asked(calls)).toHaveLength(1));
    expect(asked(calls)[0]!.recipes).toEqual([{ recipe_id: CAKE, variant_id: null }]);
    expect(encodeChosen(loadChosen()[0]!)).toBe(CAKE);
  });

  it('offers the recipe itself, by name, beside its variants', async () => {
    api();
    openMine(`/shopping-list?r=${COOKIES}`);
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
    openMine(`/shopping-list?r=${CAKE}_x900`);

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

  it('says so when an entry in the address cannot be read', async () => {
    api();
    openMine(`/shopping-list?r=${CAKE}&r=nonsense`);
    expect(await screen.findByText(/^One recipe in this address was left out/)).toHaveAttribute(
      'role',
      'status',
    );
  });

  it('leaves the keyboard where the cook put it while the list loads (#530)', async () => {
    // Held open, as on a slow connection, until the cook has the keyboard somewhere.
    let release = () => {};
    api(
      (body) => new Promise<Answer>((resolve) => (release = () => resolve([200, listFor(body)]))),
    );
    openMine(`/shopping-list?r=${CAKE}&r=${COOKIES}`);
    expect(await screen.findByText('Loading shopping list…')).toBeInTheDocument();
    fireEvent.click(screen.getByText('Recipes, scales and units'));
    const select = await screen.findByRole('combobox', { name: 'Variant of Sample cookies' });
    select.focus();

    await act(async () => release());
    expect(await screen.findByText(/left to buy/)).toBeInTheDocument();
    expect(document.activeElement).toBe(select);
  });

  it('leaves the keyboard on the next Remove, else the one before, else Add, as rows go (#530)', async () => {
    api();
    openMine(`/shopping-list?r=${CAKE}&r=${COOKIES}&r=${TART}`);
    expect(await screen.findByText(/left to buy/)).toBeInTheDocument();
    fireEvent.click(screen.getByText('Recipes, scales and units'));
    const rows = within(screen.getByRole('region', { name: 'Recipes on the list' }));
    const remove = (name: string) => rows.getByRole('button', { name: `Remove ${name}` });
    await waitFor(() => expect(remove('Sample cookies')).toBeInTheDocument());
    const [, cookies, tart] = rows.getAllByRole('listitem');

    // The first of three: on to the next, which is the row it was, not one drawn in its place.
    remove('Sample cake').focus();
    fireEvent.click(remove('Sample cake'));
    await waitFor(() => expect(rows.getAllByRole('listitem')).toHaveLength(2));
    expect(theSame(rows.getAllByRole('listitem'), [cookies, tart])).toBe(true);
    expect(document.activeElement).toBe(remove('Sample cookies'));

    // The last: back to the one before it.
    fireEvent.click(remove('Sample tart'));
    await waitFor(() => expect(rows.getAllByRole('listitem')).toHaveLength(1));
    expect(theSame(rows.getAllByRole('listitem'), [cookies])).toBe(true);
    expect(document.activeElement).toBe(remove('Sample cookies'));

    // The only one: to adding another.
    fireEvent.click(remove('Sample cookies'));
    await waitFor(() => expect(rows.queryAllByRole('listitem')).toHaveLength(0));
    expect(document.activeElement).toBe(rows.getByRole('combobox', { name: 'Add a recipe' }));
  });

  it('keeps the other copy of a recipe as it was when one copy is removed (#530)', async () => {
    const calls = api();
    openMine(`/shopping-list?r=${CAKE}_x2&r=${CAKE}&r=${TART}`);
    expect(await screen.findByText(/left to buy/)).toBeInTheDocument();
    fireEvent.click(screen.getByText('Recipes, scales and units'));
    const rows = within(screen.getByRole('region', { name: 'Recipes on the list' }));
    await waitFor(() => expect(rows.getAllByRole('listitem')).toHaveLength(3));
    const [doubled, once, tart] = rows.getAllByRole('listitem');

    fireEvent.click(within(doubled!).getByRole('button', { name: /^Remove / }));
    await waitFor(() =>
      expect(asked(calls).at(-1)!.recipes).toEqual([
        { recipe_id: CAKE, variant_id: null },
        { recipe_id: TART, variant_id: null },
      ]),
    );
    expect(theSame(rows.getAllByRole('listitem'), [once, tart])).toBe(true);
    expect(document.activeElement).toBe(within(once!).getByRole('button', { name: /^Remove / }));
  });

  describe('going Back after removing a copy of a recipe listed more than once (#530)', () => {
    const removeIn = (row: HTMLElement) => within(row).getByRole('button', { name: /^Remove / });

    it('keeps the rows that stayed, and the keyboard on the one it was on', async () => {
      api();
      const { router } = openMine(`/shopping-list?r=${CAKE}_x2&r=${CAKE}&r=${TART}&r=${CAKE}`);
      expect(await screen.findByText(/left to buy/)).toBeInTheDocument();
      fireEvent.click(screen.getByText('Recipes, scales and units'));
      const rows = within(screen.getByRole('region', { name: 'Recipes on the list' }));
      await waitFor(() => expect(rows.getAllByRole('listitem')).toHaveLength(4));
      const [doubled, , tart, last] = rows.getAllByRole('listitem');

      fireEvent.click(removeIn(rows.getAllByRole('listitem')[1]!));
      await waitFor(() => expect(rows.getAllByRole('listitem')).toHaveLength(3));
      expect(document.activeElement).toBe(removeIn(tart!));

      await act(() => router.navigate(-1));
      await waitFor(() => expect(rows.getAllByRole('listitem')).toHaveLength(4));
      const back = rows.getAllByRole('listitem');
      // The plain cake comes back as a row of its own, between rows that never moved.
      expect(theSame([back[0]!, back[2]!, back[3]!], [doubled, tart, last])).toBe(true);
      expect(document.activeElement).toBe(removeIn(tart!));
    });

    it("gives the copy that comes back its own scale, not the other copy's", async () => {
      api();
      const { router } = openMine(`/shopping-list?r=${CAKE}_x2&r=${CAKE}`);
      expect(await screen.findByText(/left to buy/)).toBeInTheDocument();
      fireEvent.click(screen.getByText('Recipes, scales and units'));
      const rows = within(screen.getByRole('region', { name: 'Recipes on the list' }));
      await waitFor(() => expect(rows.getAllByRole('listitem')).toHaveLength(2));
      const [, plain] = rows.getAllByRole('listitem');

      fireEvent.click(removeIn(rows.getAllByRole('listitem')[0]!));
      await waitFor(() => expect(rows.getAllByRole('listitem')).toHaveLength(1));
      await act(() => router.navigate(-1));
      await waitFor(() => expect(rows.getAllByRole('listitem')).toHaveLength(2));
      const [doubled, again] = rows.getAllByRole('listitem');
      expect(again).toBe(plain);
      for (const summary of rows.getAllByText(/^Scale: /)) fireEvent.click(summary);
      await waitFor(() =>
        expect(within(doubled!).getByRole('textbox', { name: 'Factor' })).toHaveValue('2'),
      );
      expect(within(again!).getByRole('textbox', { name: 'Factor' })).toHaveValue('1');
    });
  });

  it('keeps a change made before the one ahead of it was remembered (#550)', async () => {
    api();
    const { router } = openMine(`/shopping-list?r=${CAKE}&r=${COOKIES}&r=${TART}`);
    expect(await screen.findByText(/left to buy/)).toBeInTheDocument();
    fireEvent.click(screen.getByText('Recipes, scales and units'));
    const rows = within(screen.getByRole('region', { name: 'Recipes on the list' }));
    await waitFor(() => expect(rows.getAllByRole('listitem')).toHaveLength(3));

    // Each change drawn as an ordinary transition, so the effect that remembers it waits for a paint;
    // the cookies are removed before the cake's removal is remembered, as on a busy machine.
    changesAsTransitions = true;
    rows.getByRole('button', { name: 'Remove Sample cake' }).click();
    await justAfter(
      () => rows.queryAllByRole('listitem').length === 2,
      () => rows.getByRole('button', { name: 'Remove Sample cookies' }).click(),
    );
    changesAsTransitions = false;

    await waitFor(() => expect(loadChosen()).toHaveLength(1));
    expect(loadChosen()).toEqual([{ recipeId: TART, variantId: null, scale: null }]);
    await waitFor(() => expect(router.state.location.search).toBe(`?r=${TART}`));
    expect(rows.getAllByRole('listitem')).toHaveLength(1);
    // Back steps through both changes: the cookies, then the cake, come back.
    await act(() => router.navigate(-1));
    await waitFor(() => expect(router.state.location.search).toBe(`?r=${COOKIES}&r=${TART}`));
    expect(loadChosen()).toHaveLength(2);
    await act(() => router.navigate(-1));
    await waitFor(() =>
      expect(router.state.location.search).toBe(`?r=${CAKE}&r=${COOKIES}&r=${TART}`),
    );
    expect(loadChosen()).toHaveLength(3);
  });

  it('keeps the keyboard on the variant chosen, and leaves it alone when nothing has it (#530)', async () => {
    const calls = api();
    openMine(`/shopping-list?r=${CAKE}&r=${COOKIES}`);
    expect(await screen.findByText(/left to buy/)).toBeInTheDocument();
    // Nobody has put the keyboard anywhere on a page opened first: it stays where the browser has it.
    expect(document.activeElement).toBe(document.body);

    fireEvent.click(screen.getByText('Recipes, scales and units'));
    const select = await screen.findByRole('combobox', { name: 'Variant of Sample cookies' });
    select.focus();
    fireEvent.change(select, { target: { value: VEGAN } });
    await waitFor(() =>
      expect(asked(calls).at(-1)!.recipes).toEqual([
        { recipe_id: CAKE, variant_id: null },
        { recipe_id: COOKIES, variant_id: VEGAN },
      ]),
    );
    await waitFor(() => expect(screen.getAllByText('Scale: 1×')).toHaveLength(2));
    // The same control, not one drawn in its place: the cook's next Tab carries on from it.
    expect(select).toBeInTheDocument();
    expect(document.activeElement).toBe(select);
    expect(select).toHaveValue(VEGAN);
  });
});

describe('shopping with the list (#380)', () => {
  it("shows what the recipes say of eggs given in the kitchen's own, behind a button (#345)", async () => {
    const shown = list();
    // Six US large eggs (300 g), given as five of the kitchen's large: 300 g / 60 g.
    shown.items[0] = {
      ...shown.items[0]!,
      ingredient_id: 'egg',
      name: 'Sample egg',
      required: {
        totals: [
          total({
            text: '6',
            item_size: 'l',
            region_tag: 'us',
            weight_text: '300 g',
            translation: {
              count: 5,
              count_text: '5',
              item_size: 'l',
              display_name: 'eggs',
              weight_text: '300 g',
            },
          }),
        ],
        others: [],
      },
    };
    api(() => [200, shown]);
    openMine(THREE);
    await screen.findByText('≈ 5 large');

    // Not a hover title: a button, so a tap and the keyboard reach it, and its details say it.
    const more = screen.getByRole('button', { name: 'For 2 recipes: Sample egg' });
    const details = document.getElementById(more.getAttribute('aria-controls')!)!;
    expect(details).not.toBeVisible();
    fireEvent.click(more);
    expect(more).toHaveAttribute('aria-expanded', 'true');
    expect(within(details).getByText(/^Added up as the recipes have it/)).toHaveTextContent(
      'Added up as the recipes have it: 6 large (US) (300 g)',
    );
  });

  it('moves a ticked row to the basket, counts what is left, and remembers it', async () => {
    api(() => [200, list()]);
    const { unmount } = openMine(THREE);
    await screen.findByText('475 g');
    expect(screen.queryByRole('region', { name: 'In the basket' })).toBeNull();

    // The whole row is the label: a tap on the amount ticks it too.
    fireEvent.click(screen.getByText('475 g'));
    fireEvent.click(tick('Sample lemon'));

    expect(left()).toBe('For 3 recipes · 3 left to buy');
    expect(screen.getByText(/left to buy/)).toHaveAttribute('aria-live', 'polite');
    const basket = within(screen.getByRole('region', { name: 'In the basket' }));
    expect(basket.getAllByRole('checkbox', { checked: true })).toHaveLength(2);

    unmount();
    openMine(THREE);
    await screen.findByText('475 g');
    expect(tick('Sample butter')).toBeChecked();
    expect(left()).toBe('For 3 recipes · 3 left to buy');
    fireEvent.click(tick('Sample butter'));
    expect(tick('Sample butter')).not.toBeChecked();
    expect(left()).toBe('For 3 recipes · 4 left to buy');
  });

  it('leaves the keyboard on the next row when the ticked one moves away', async () => {
    api(() => [200, list()]);
    openMine(THREE);
    await screen.findByText('475 g');
    tick('Sample butter').focus();
    fireEvent.click(tick('Sample butter'));
    expect(tick('Sample tomatoes')).toHaveFocus();
  });

  it('leaves the keyboard on the list when the last thing at home is put back as another tab ticks', async () => {
    const shown = list();
    shown.items = [shown.items[0]!, { ...shown.items[1]!, staple: true }];
    api(() => [200, shown]);
    openMine(THREE);
    await screen.findByText('475 g');
    fireEvent.click(tick('Sample butter'));
    const ticked = localStorage.getItem(MARKS_KEY)!;
    fireEvent.click(tick('Sample butter'));
    const home = within(screen.getByRole('region', { name: 'Probably at home' }));
    fireEvent.click(home.getByRole('button', { name: 'Show' }));
    const back = home.getByRole('button', { name: /^Put .* on the list$/ });
    back.focus();

    localStorage.setItem(MARKS_KEY, ticked);
    setTimeout(() => window.dispatchEvent(new StorageEvent('storage', { key: MARKS_KEY })));
    await justAfter(
      () => (tick('Sample butter') as HTMLInputElement).checked,
      () => back.click(),
    );
    await waitFor(() => expect(back).not.toBeInTheDocument());
    expect(screen.getByText(/left to buy/).parentElement).toHaveFocus();
  });

  it('brings a ticked row back when a change needs more of it, and not when it needs less', async () => {
    api((body) => [200, butterAt(body.recipes[0]!.factor ?? 1)]);
    const { router } = openMine(`/shopping-list?r=${CAKE}&r=${TART}`);
    await screen.findByText('475 g');
    fireEvent.click(tick('Sample butter'));

    await act(() => goMine(router, `/shopping-list?r=${CAKE}_x2&r=${TART}`));
    await waitFor(() => expect(tick('Sample butter')).not.toBeChecked());
    expect(row('Sample butter')).toHaveTextContent('more than when you ticked it');
    expect(left()).toContain('5 left to buy');

    await act(() => goMine(router, `/shopping-list?r=${CAKE}_x0.5&r=${TART}`));
    await waitFor(() => expect(tick('Sample butter')).toBeChecked());
    expect(row('Sample butter')).not.toHaveTextContent('more than when you ticked it');
  });

  it('unticks what was ticked for a recipe that has left the list, though another needs it', async () => {
    api((body) => [200, butterFor(body)]);
    const { router } = openMine(`/shopping-list?r=${CAKE}`);
    await screen.findByText('475 g');
    fireEvent.click(tick('Sample butter'));
    // Next week: the tart is added, then the cake removed. The tart's butter was never bought.
    await act(() => goMine(router, `/shopping-list?r=${CAKE}&r=${TART}`));
    await waitFor(() => expect(left()).toBe('For 2 recipes · 0 left to buy'));
    await act(() => goMine(router, `/shopping-list?r=${TART}`));
    await waitFor(() => expect(left()).toBe('For 1 recipe · 1 left to buy'));
    expect(tick('Sample butter')).not.toBeChecked();
    expect(row('Sample butter')).not.toHaveTextContent('when you ticked it');
    await act(() => goMine(router, `/shopping-list?r=${CAKE}`));
    await waitFor(() => expect(left()).toBe('For 1 recipe · 1 left to buy'));
  });

  it('unticks what was ticked for a recipe when its variant takes its place', async () => {
    api((body) => [200, butterFor(body)]);
    const { router } = openMine(`/shopping-list?r=${COOKIES}`);
    await screen.findByText('475 g');
    fireEvent.click(tick('Sample butter'));
    expect(left()).toBe('For 1 recipe · 0 left to buy');
    await act(() => goMine(router, `/shopping-list?r=${COOKIES}_${VEGAN}`));
    await waitFor(() => expect(left()).toBe('For 1 recipe · 1 left to buy'));
    expect(tick('Sample butter')).not.toBeChecked();
  });

  it('stays as it is when reading it again gets no answer, and says so', async () => {
    let down = false;
    api((body) => (down ? [502, null] : [200, listFor(body)]));
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    openMine(THREE, client);
    await screen.findByText('475 g');
    down = true;
    await act(() => client.invalidateQueries());

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent(/^Could not update the list; showing it as last loaded\.$/);
    expect(settings()).not.toHaveAttribute('open');
    expect(screen.getByRole('button', { name: 'Copy as text' })).toBeInTheDocument();
    fireEvent.click(tick('Sample butter'));
    expect(left()).toBe('For 3 recipes · 4 left to buy');

    down = false;
    await act(() => client.invalidateQueries());
    await waitFor(() => expect(screen.queryByRole('alert')).toBeNull());
    expect(settings()).not.toHaveAttribute('open');
    expect(tick('Sample butter')).toBeChecked();
  });

  it('goes to a row in an open aisle, else to the list, when a row is put at home', async () => {
    const shown = list();
    const fruit = { id: 'f', name: 'Fruit' };
    shown.items = [shown.items[0]!, { ...shown.items[3]!, category: fruit }];
    api(() => [200, shown]);
    openMine(THREE);
    await screen.findByText('475 g');
    fireEvent.click(screen.getByRole('radio', { name: 'By aisle' }));
    fireEvent.click(screen.getByRole('button', { name: /^Fruit/ }));
    fireEvent.click(screen.getByRole('button', { name: 'For 2 recipes: Sample butter' }));
    const home = screen.getByRole('button', { name: 'I have this at home' });
    expect(home).toHaveClass('no-print');
    fireEvent.click(home);
    // The lemon's row is folded away, so it cannot take the keyboard.
    expect(screen.getByText(/left to buy/).parentElement).toHaveFocus();
  });

  it('keeps ticked rows in their aisle, folds aisles, and clears the ticks', async () => {
    api(() => [200, list()]);
    openMine(THREE);
    await screen.findByText('475 g');
    fireEvent.click(screen.getByRole('radio', { name: 'By aisle' }));
    fireEvent.click(tick('Sample butter'));

    const aisle = screen.getByRole('button', { name: /Other/ });
    expect(aisle).toHaveTextContent('Other4 left');
    expect(screen.queryByRole('region', { name: 'In the basket' })).toBeNull();
    expect(aisle).toHaveAttribute('aria-expanded', 'true');
    fireEvent.click(aisle);
    expect(aisle).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryAllByRole('checkbox')).toEqual([]);
    fireEvent.click(aisle);

    fireEvent.click(screen.getByRole('button', { name: 'Clear ticks' }));
    expect(screen.queryAllByRole('checkbox', { checked: true })).toEqual([]);
    expect(screen.queryByRole('button', { name: 'Clear ticks' })).toBeNull();
    expect(left()).toContain('5 left to buy');
    expect(localStorage.getItem(VIEW_KEY)).toBe('aisles');
  });

  it('folds away what is probably at home: the staples, and what the cook puts there', async () => {
    const shown = list();
    shown.items = shown.items.map((i) => (i.name === 'Sample salt' ? { ...i, staple: true } : i));
    api(() => [200, shown]);
    openMine(THREE);
    await screen.findByText('475 g');
    expect(left()).toContain('4 left to buy');
    const home = within(screen.getByRole('region', { name: 'Probably at home' }));
    expect(home.getByText('Sample salt', { selector: 'p' })).toBeVisible();

    fireEvent.click(screen.getByRole('button', { name: 'For 2 recipes: Sample butter' }));
    fireEvent.click(screen.getByRole('button', { name: 'I have this at home' }));
    expect(left()).toContain('3 left to buy');
    expect(home.getByText('Sample butter, Sample salt')).toBeVisible();

    fireEvent.click(home.getByRole('button', { name: 'Show' }));
    fireEvent.click(home.getByRole('button', { name: 'Put Sample salt on the list' }));
    expect(left()).toContain('4 left to buy');
    expect(tick('Sample salt')).not.toBeChecked();
  });

  it('copies what is left to buy, without what is ticked or at home', async () => {
    const shown = list();
    shown.items = shown.items.map((i) => (i.name === 'Sample salt' ? { ...i, staple: true } : i));
    api(() => [200, { ...shown, flagged: [] }]);
    const writeText = vi.fn<(text: string) => Promise<void>>(async () => {});
    vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText } });
    openMine(THREE);
    await screen.findByText('475 g');
    fireEvent.click(tick('Sample butter'));
    fireEvent.click(screen.getByRole('button', { name: 'Copy as text' }));

    await waitFor(() => expect(writeText).toHaveBeenCalledOnce());
    expect(writeText.mock.calls[0]![0].split('\n').slice(2)).toEqual([
      '- Sample tomatoes: 400 g + 2 cans (+ to taste; Sample cake 400 g, Sample tart 2 cans)',
      '- Sample hazelnuts: 50 g (optional)',
      '- Sample lemon: 8 (needs 7½; Sample cake 3, Sample tart 4½)',
      '',
      'Some amounts are rounded up to whole items, with what is needed beside them.',
      '',
      'Not listed, probably at home: Sample salt',
    ]);
  });

  it('works for the visit with stored marks it cannot read, or no storage at all', async () => {
    localStorage.setItem(MARKS_KEY, '{"lists":');
    api(() => [200, list()]);
    const { unmount } = openMine(THREE);
    await screen.findByText('475 g');
    fireEvent.click(tick('Sample butter'));
    expect(tick('Sample butter')).toBeChecked();
    unmount();

    const off = () => {
      throw new Error('denied');
    };
    vi.stubGlobal('localStorage', { getItem: off, setItem: off, removeItem: off });
    openMine(THREE);
    await screen.findByText('475 g');
    fireEvent.click(tick('Sample butter'));
    fireEvent.click(tick('Sample lemon'));
    expect(left()).toContain('3 left to buy');
  });

  it('follows a tick made in another tab', async () => {
    api(() => [200, list()]);
    openMine(THREE);
    await screen.findByText('475 g');
    const butter = list().items[0]!;
    const needs = Object.fromEntries(butter.needs.map((need) => [need.what, need.amount]));
    const bought = [{ id: CAKE, factor: 1.5, needs }];
    const other = {
      lists: { chosen: { [butter.ingredient_id]: { bought, buy: '' } } },
      home: {},
    };
    localStorage.setItem(MARKS_KEY, JSON.stringify(other));
    act(() => void window.dispatchEvent(new StorageEvent('storage', { key: MARKS_KEY })));
    expect(tick('Sample butter')).toBeChecked();
  });

  it('puts the list first, its recipes and scales folded above it until they are needed', async () => {
    api((body) => (body.recipes.length > 1 ? [404, { detail: 'gone' }] : [200, listFor(body)]));
    const { router } = openMine(`/shopping-list?r=${CAKE}`);
    await screen.findByText('475 g');
    expect(settings()).not.toHaveAttribute('open');
    await act(() => goMine(router, `/shopping-list?r=${CAKE}&r=${TART}`));
    await screen.findByRole('alert');
    expect(settings()).toHaveAttribute('open'); // what is missing is taken off there
    // Opened by the page, not the cook: the browser says so all the same, and it folds again once put right.
    fireEvent(settings(), new Event('toggle'));
    await act(() => goMine(router, `/shopping-list?r=${CAKE}`));
    await waitFor(() => expect(settings()).not.toHaveAttribute('open'));
  });
});
