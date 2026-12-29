import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { QueryClient } from '@tanstack/react-query';
import { describe, expect, it, vi } from 'vitest';
import type {
  DerivedTagGuideOut,
  DerivedTagsOut,
  SearchHitOut,
} from '../api/generated/recipeasy.schemas';
import { reportReachable } from '../offline/connection';
import { justAfter } from '../test/justAfter';
import { renderApp, requestedUrls, stubApi } from '../test/render';
import { recipeSummary, tagOut, variantListEntry } from '../test/builders';
import { OPENED_KEY } from '../search/recent';
import { getListAllVariantsQueryKey, getListRecipesQueryKey } from '../api/generated/recipeasy';

// Invented ids, in the lowercase uuid form the app mints.
const CAKE_TAG = '0b6c1d2e-0000-4000-8000-0000000000a1';
const TREE_NUTS = '0b6c1d2e-0000-4000-8000-0000000000c2';
const HAZELNUT = '0b6c1d2e-0000-4000-8000-0000000000b1';

const FREE = {
  gluten_free: 'Gluten free',
  dairy_free: 'Dairy free',
  egg_free: 'Egg free',
  tree_nut_free: 'Tree-nut free',
  peanut_free: 'Peanut free',
  soy_free: 'Soy free',
  sesame_free: 'Sesame free',
  fish_free: 'Fish free',
  shellfish_free: 'Shellfish free',
  alcohol_free: 'Alcohol free',
};

const GUIDE: DerivedTagGuideOut = {
  tags: [
    { key: 'vegan', label: 'Vegan', reads: ['animal_derived'], assumes_sourcing: false },
    ...Object.entries(FREE).map(([key, label]) => ({
      key,
      label,
      reads: [key.replace('_free', '')],
      assumes_sourcing: false,
    })),
    { key: 'kosher', label: 'Kosher', reads: ['not_kosher'], assumes_sourcing: true },
  ],
  flags: [],
  disclaimer: 'Tags are worked out from how each ingredient is classified.',
  sourcing_note: 'Assumes suitably sourced ingredients.',
};

const BEST_CASE = 'Best case, with suitable products: check brands and traces.';

type Value = 'yes' | 'no' | 'unknown';

/** Every tag `rest`, but these. */
function derived(rest: Value, but: Record<string, Value> = {}): DerivedTagsOut {
  return {
    tags: GUIDE.tags.map(({ key }) => ({
      key,
      value: but[key] ?? rest,
      optional_only: false,
      implied: false,
    })),
    kosher_label: 'unknown',
  };
}

function hit(fields: Partial<SearchHitOut>): SearchHitOut {
  return {
    recipe_id: 'pound',
    variant_id: null,
    title: 'Pound cake',
    variant_name: null,
    work_time_s: null,
    total_time_s: null,
    complexity: null,
    problem: null,
    tags: [],
    derived_tags: null,
    matched_alias: null,
    ...fields,
  };
}

const POUND = hit({
  work_time_s: 1200,
  total_time_s: 4500,
  complexity: 3,
  tags: [tagOut({ id: CAKE_TAG, name: 'Cake', kind: 'type' })],
});
const LEMON = hit({ variant_id: 'lemon', variant_name: 'Lemon drizzle' });
const SOUP = hit({ recipe_id: 'soup', title: 'Leek soup' });

/** Answer the search with `hits` (or a status and body), and the lists the filters need. */
function stubSearch(
  hits: SearchHitOut[] | [number, unknown],
  guide: [number, unknown] = [200, GUIDE],
  variants: [number, unknown] = [200, []],
  more: Record<string, [number, unknown]> = {},
) {
  return stubApi((url) => {
    const answer = more[url.pathname];
    if (answer !== undefined) return answer;
    switch (url.pathname) {
      case '/api/search':
        return Array.isArray(hits) && typeof hits[0] === 'number'
          ? (hits as [number, unknown])
          : [200, hits];
      case '/api/derived-tags':
        return guide;
      case '/api/variants':
        return variants;
      case '/api/recipes':
        return [200, []];
      case '/api/search/suggestion':
        return [200, { query: null }];
      case '/api/tags':
        return [200, [tagOut({ id: CAKE_TAG, name: 'Cake', kind: 'type' })]];
      case '/api/ingredient-categories':
        return [
          200,
          [
            { id: 'nuts', name: 'Nuts', parent_id: null },
            { id: TREE_NUTS, name: 'Tree nuts', parent_id: 'nuts' },
          ],
        ];
      case '/api/ingredients':
        return [200, [{ id: HAZELNUT, name: 'Hazelnut', aliases: ['filbert'] }]];
      default:
        return [404, { detail: 'not found' }];
    }
  });
}

function searches(fetchMock: ReturnType<typeof stubApi>): URL[] {
  return requestedUrls(fetchMock).filter((url) => url.pathname === '/api/search');
}

describe('search page', () => {
  it('is reachable from the main navigation', async () => {
    stubSearch([]);
    const { router } = renderApp('/');
    fireEvent.click(
      within(screen.getByRole('navigation', { name: 'Main' })).getByRole('link', {
        name: 'Search',
      }),
    );
    expect(await screen.findByRole('heading', { level: 1, name: 'Search' })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe('/search');
  });

  it('lists every recipe and variant with its names, times and tags', async () => {
    const fetchMock = stubSearch([POUND, LEMON]);
    renderApp('/search?q=cake');

    const pound = (await screen.findByRole('heading', { name: 'Pound cake' })).closest('article')!;
    expect(
      within(pound).getByText('Work 20 min · Total 1 h 15 min · Complexity 3/10'),
    ).toBeVisible();
    expect(
      within(within(pound).getByRole('list', { name: 'Tags' })).getByText('Cake'),
    ).toBeVisible();
    expect(within(pound).getByRole('link', { name: 'Pound cake' })).toHaveAttribute(
      'href',
      '/recipes/pound',
    );

    const lemon = screen.getByRole('link', { name: 'Lemon drizzle' });
    expect(lemon).toHaveAttribute('href', '/recipes/pound/variants/lemon');
    const card = lemon.closest('article')!;
    expect(within(card).getByText(/Variant of/)).toBeVisible();
    expect(within(card).getByRole('link', { name: 'Pound cake' })).toHaveAttribute(
      'href',
      '/recipes/pound',
    );
    expect(screen.getByRole('heading', { level: 2, name: '2 results' })).toBeVisible();
    expect(searches(fetchMock)[0]!.search).toBe('?q=cake');
  });

  it('says which other name a recipe was found by (#268)', async () => {
    stubSearch([
      hit({ recipe_id: 'cake', title: 'Vegan chocolate cake', matched_alias: 'Wacky cake' }),
    ]);
    renderApp('/search?q=wacky');
    const card = (await screen.findByRole('heading', { name: 'Vegan chocolate cake' })).closest(
      'article',
    )!;
    expect(within(card).getByText('Also known as Wacky cake')).toBeVisible();
  });

  it('sends the words and filters in the address to the API', async () => {
    const fetchMock = stubSearch([POUND]);
    renderApp(
      `/search?q=cake&tag=${CAKE_TAG}&derived=vegan&exclude_ingredient=${HAZELNUT}` +
        '&max_work=30&max_complexity=4',
    );
    await screen.findByRole('link', { name: 'Pound cake' });
    const url = searches(fetchMock)[0]!;
    expect(url.searchParams.get('q')).toBe('cake');
    expect(url.searchParams.getAll('tag')).toEqual([CAKE_TAG]);
    expect(url.searchParams.getAll('derived')).toEqual(['vegan']);
    expect(url.searchParams.getAll('exclude_ingredient')).toEqual([HAZELNUT]);
    expect(url.searchParams.get('max_work_time_s')).toBe('1800');
    expect(url.searchParams.get('max_complexity')).toBe('4');
    expect(screen.getByRole('searchbox', { name: 'Search recipes' })).toHaveValue('cake');
    await waitFor(() =>
      expect(filters()).toEqual([
        'Can be Vegan',
        'Tagged Cake',
        'Without Hazelnut',
        'Work time at most 30 min',
        'Complexity at most 4 of 10',
      ]),
    );
  });

  it('searches once typing pauses, not on every keystroke, and keeps the words in the address', async () => {
    const fetchMock = stubSearch([POUND]);
    const { router } = renderApp('/search');
    const box = await screen.findByRole('searchbox', { name: 'Search recipes' });
    fireEvent.change(box, { target: { value: 'p' } });
    fireEvent.change(box, { target: { value: 'po' } });
    fireEvent.change(box, { target: { value: 'pound' } });
    expect(router.state.location.search).toBe('');

    await waitFor(() => expect(router.state.location.search).toBe('?q=pound'));
    await waitFor(() =>
      // Nothing is searched until there are words (#392): the empty page shows recent recipes instead.
      expect(searches(fetchMock).map((url) => url.searchParams.get('q'))).toEqual(['pound']),
    );
  });

  it('adds a history entry for each filter, so back undoes it', async () => {
    stubSearch([POUND]);
    const { router } = renderApp('/search?q=cake');
    await screen.findByRole('link', { name: 'Pound cake' });
    await addFilter('Diet: vegan, gluten free…', 'veg', 'Vegan');
    await waitFor(() => expect(router.state.location.search).toBe('?q=cake&derived=vegan'));
    expect(filters()).toEqual(['Can be Vegan']);

    await act(() => router.navigate(-1));
    expect(router.state.location.search).toBe('?q=cake');
    expect(filters()).toEqual([]);
  });

  it('puts the words back in the box when the address changes', async () => {
    stubSearch([POUND]);
    const { router } = renderApp('/search?q=tart');
    await screen.findByRole('link', { name: 'Pound cake' });
    await act(() => router.navigate('/search?q=pie'));
    expect(screen.getByRole('searchbox', { name: 'Search recipes' })).toHaveValue('pie');
    await act(() => router.navigate(-1));
    expect(screen.getByRole('searchbox', { name: 'Search recipes' })).toHaveValue('tart');
  });

  it('adds every kind of filter one at a time, each a row, and offers nothing twice', async () => {
    stubSearch([POUND]);
    const { router } = renderApp('/search?q=cake');
    await screen.findByRole('link', { name: 'Pound cake' });
    const param = (name: string) => new URLSearchParams(router.state.location.search).getAll(name);

    fireEvent.click(screen.getByRole('button', { name: 'Add a filter' }));
    expect(screen.getAllByRole('menuitem').map((item) => item.textContent)).toEqual([
      'Diet: vegan, gluten free…',
      'Tagged…',
      'Not tagged…',
      'With ingredient…',
      'Without ingredient…',
      'With a kind of ingredient…',
      'Without a kind of ingredient…',
      'Work time at most…',
      'Total time at most…',
      'Complexity at most…',
    ]);
    fireEvent.keyDown(document.activeElement!, { key: 'Escape' });

    await addFilter('Not tagged…', 'ca', 'Cake');
    await waitFor(() => expect(param('exclude_tag')).toEqual([CAKE_TAG]));
    // Excluded, so not offered for inclusion.
    openPicker('Tagged…');
    expect(await screen.findByText('Nothing left to choose.')).toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));

    // An alias finds the ingredient; the row shows its name.
    await addFilter('With ingredient…', 'filb', 'Hazelnut (filbert)');
    await waitFor(() => expect(param('ingredient')).toEqual([HAZELNUT]));
    await addFilter('Without a kind of ingredient…', 'tree', 'Nuts / Tree nuts');
    await waitFor(() => expect(param('exclude_category')).toEqual([TREE_NUTS]));
    await addFilter('Total time at most…', '90', '1 h 30 min (90 min)');
    await waitFor(() => expect(param('max_total')).toEqual(['90']));
    expect(filters()).toEqual([
      'Not tagged Cake',
      'With Hazelnut',
      'Without any Nuts / Tree nuts',
      'Total time at most 1 h 30 min',
    ]);

    // A limit has one value: another replaces it.
    await addFilter('Total time at most…', '', '30 min');
    await waitFor(() => expect(param('max_total')).toEqual(['30']));
    fireEvent.click(screen.getByRole('button', { name: 'Remove filter: With Hazelnut' }));
    await waitFor(() => expect(param('ingredient')).toEqual([]));
    expect(param('exclude_tag')).toEqual([CAKE_TAG]);
  });

  it('keeps focus where the next step is as filters come and go, and says what changed', async () => {
    stubSearch([POUND]);
    renderApp(`/search?tag=${CAKE_TAG}&ingredient=${HAZELNUT}`);
    const remove = (name: string) =>
      screen.findByRole('button', { name: `Remove filter: ${name}` });
    await remove('Tagged Cake');
    await remove('With Hazelnut');

    // As each appears, not after a paint: a key typed right then must not be lost.
    const focused = () => document.activeElement;
    fireEvent.click(screen.getByRole('button', { name: 'Add a filter' }));
    setTimeout(() => screen.getByRole('menuitem', { name: /^Diet/ }).click());
    const box = await justAfter(() => screen.queryByRole('combobox') !== null, focused);
    expect(box).toBe(screen.getByRole('combobox', { name: 'Diet' }));
    setTimeout(() => screen.getByRole('button', { name: 'Cancel' }).click());
    const button = await justAfter(() => screen.queryByRole('combobox') === null, focused);
    expect(button).toBe(screen.getByRole('button', { name: 'Add a filter' }));

    await addFilter('Diet: vegan, gluten free…', '', 'Vegan');
    expect(screen.getByRole('button', { name: 'Add a filter' })).toHaveFocus();
    expect(screen.getByText('Added: Can be Vegan.')).toBeInTheDocument();
    await waitFor(() => expect(filters()).toHaveLength(3));

    // To the next row, the one before once there is none, and the button once no row is left.
    fireEvent.click(await remove('Tagged Cake'));
    expect(await remove('With Hazelnut')).toHaveFocus();
    expect(screen.getByText('Removed: Tagged Cake.')).toBeInTheDocument();
    await waitFor(() => expect(filters()).toHaveLength(2));
    fireEvent.click(await remove('With Hazelnut'));
    expect(await remove('Can be Vegan')).toHaveFocus();
    await waitFor(() => expect(filters()).toHaveLength(1));
    fireEvent.click(await remove('Can be Vegan'));
    expect(screen.getByRole('button', { name: 'Add a filter' })).toHaveFocus();
    await waitFor(() => expect(filters()).toEqual([]));
  });

  it('names a filter for something deleted, or whose name could not be loaded, plainly', async () => {
    stubApi((url) =>
      url.pathname === '/api/search'
        ? [200, [POUND]]
        : url.pathname === '/api/tags'
          ? [200, []]
          : [500, { detail: 'boom' }],
    );
    renderApp(`/search?exclude_tag=${CAKE_TAG}&ingredient=${HAZELNUT}&derived=vegan`);
    await waitFor(() =>
      expect(filters()).toEqual([
        'Can be (name not loaded)',
        'Not tagged A deleted tag',
        'With (name not loaded)',
      ]),
    );
    openPicker('With ingredient…');
    expect(await screen.findByText('Could not load ingredients.')).toBeVisible();
  });

  it('tells filters apart by their place while their names load', async () => {
    const other = '0b6c1d2e-0000-4000-8000-0000000000a2';
    let answerTags = () => {};
    const tags = new Promise<void>((resolve) => (answerTags = resolve));
    const answer = stubSearch([POUND]).getMockImplementation()!;
    vi.stubGlobal(
      'fetch',
      vi.fn(async (...args: Parameters<typeof answer>) => {
        if (String(args[0] instanceof Request ? args[0].url : args[0]).includes('/api/tags'))
          await tags;
        return answer(...args);
      }),
    );
    renderApp(`/search?tag=${CAKE_TAG}&tag=${other}&max_work=30`);
    const names = () =>
      within(screen.getByRole('list', { name: 'Filters' }))
        .getAllByRole('button')
        .map((button) => button.getAttribute('aria-label'));
    await screen.findByRole('link', { name: 'Pound cake' });
    expect(names()).toEqual([
      'Remove filter 1 of 3: Tagged (name loading)',
      'Remove filter 2 of 3: Tagged (name loading)',
      'Remove filter: Work time at most 30 min',
    ]);
    answerTags();
    await waitFor(() =>
      expect(names()).toEqual([
        'Remove filter: Tagged Cake',
        'Remove filter 2 of 3: Tagged A deleted tag',
        'Remove filter: Work time at most 30 min',
      ]),
    );
  });

  describe('derived tags', () => {
    it('says only what a result contains, under a one-line caveat', async () => {
      stubSearch([
        {
          ...POUND,
          derived_tags: derived('yes', { vegan: 'no', gluten_free: 'no', egg_free: 'no' }),
        },
      ]);
      renderApp('/search?q=cake');
      const card = (await screen.findByRole('link', { name: 'Pound cake' })).closest('article')!;
      expect(await within(card).findByText('Contains: gluten, egg')).toBeVisible();
      expect(within(card).queryByText(/free|Vegan|Kosher/)).not.toBeInTheDocument();
      expect(screen.getByText(BEST_CASE)).toBeVisible();
    });

    it('never passes an unknown off as absent', async () => {
      stubSearch([
        { ...POUND, derived_tags: derived('yes', { gluten_free: 'no', soy_free: 'unknown' }) },
        { ...SOUP, derived_tags: derived('unknown') },
      ]);
      renderApp('/search?q=cake');
      expect(await screen.findByText('Contains: gluten · Not known: soy')).toBeVisible();
      expect(screen.getByText('Contains: not known')).toBeVisible();
    });

    it('says a result whose tags are hidden is not known, unlike one known to contain none', async () => {
      stubSearch([
        { ...LEMON, derived_tags: null }, // its patch needs review
        hit({ variant_id: 'v9', variant_name: 'Future', problem: 'unreadable' }),
        { ...SOUP, derived_tags: derived('yes') },
      ]);
      renderApp('/search?q=cake');
      await screen.findByText(BEST_CASE);
      const card = (name: string) => within(screen.getByRole('link', { name }).closest('article')!);
      expect(card('Lemon drizzle').getByText('Contains: not known')).toBeVisible();
      expect(card('Future').getByText('Contains: not known')).toBeVisible();
      expect(card('Leek soup').queryByText(/Contains|Not known/)).not.toBeInTheDocument();
    });

    it('says hidden tags are not known even without the tag guide: it claims nothing', async () => {
      stubSearch([POUND], [500, { detail: 'boom' }]);
      renderApp('/search?q=cake');
      expect(await screen.findByText('Contains: not known')).toBeVisible();
      // Nothing on the page is a best case, so no caveat.
      expect(screen.queryByText(BEST_CASE)).not.toBeInTheDocument();
    });

    it('qualifies a diet filter as the best case whatever it finds, and once', async () => {
      stubSearch([]);
      renderApp('/search?derived=dairy_free');
      await screen.findByText('No recipe matches. Try fewer words or filters.');
      expect(screen.getByText(BEST_CASE)).toBeVisible();
      await waitFor(() => expect(filters()).toEqual(['Can be Dairy free']));
      fireEvent.click(screen.getByRole('button', { name: 'Remove filter: Can be Dairy free' }));
      await waitFor(() => expect(screen.queryByText(BEST_CASE)).not.toBeInTheDocument());
    });

    it('says the caveat once when a diet filter finds results with tags', async () => {
      stubSearch([{ ...POUND, derived_tags: derived('yes', { egg_free: 'no' }) }]);
      renderApp('/search?derived=dairy_free');
      await screen.findByText('Contains: egg');
      expect(screen.getAllByText(BEST_CASE)).toHaveLength(1);
    });

    it('names what a diet filter’s yes rests on, only while the filter is on (#234)', async () => {
      // Invented brownies: dark chocolate and margarine recorded dairy Depends; soy too for the chocolate.
      const chocolate = { ingredient_id: 'i-dc', name: 'dark chocolate', optional: false };
      const margarine = {
        ingredient_id: 'i-mg',
        name: 'margarine',
        flags: ['dairy'],
        optional: false,
      };
      const tags = derived('yes', { gluten_free: 'no' }).tags.map((tag) => ({
        ...tag,
        check:
          tag.key === 'dairy_free' || tag.key === 'vegan'
            ? [{ ...chocolate, flags: ['dairy'] }, margarine]
            : tag.key === 'soy_free'
              ? [{ ...chocolate, flags: ['soy'] }]
              : [],
      }));
      const brownies = hit({
        recipe_id: 'brownies',
        title: 'Olive-oil brownies',
        derived_tags: { tags, kosher_label: 'parve' },
      });
      // A Hebrew-named one: its name is isolated, so it keeps its own direction.
      const hebrew = hit({
        recipe_id: 'he',
        title: 'עוגת שוקולד',
        derived_tags: {
          tags: derived('yes').tags.map((tag) => ({
            ...tag,
            check:
              tag.key === 'dairy_free'
                ? [
                    {
                      ingredient_id: 'i-he',
                      name: 'שוקולד מריר',
                      flags: ['dairy'],
                      optional: true, // only on an optional line: said, as the recipe card says it
                    },
                  ]
                : [],
          })),
          kosher_label: 'parve',
        },
      });
      stubSearch([brownies, hebrew, { ...SOUP, derived_tags: derived('yes') }]);
      const { router } = renderApp('/search?derived=dairy_free');
      const card = (name: string) =>
        screen.getByRole('link', { name }).closest('article')! as HTMLElement;
      await screen.findByText('Contains: gluten');
      expect(card('Olive-oil brownies').querySelector('.result-check')).toHaveTextContent(
        'Dairy free · check: dark chocolate, margarine',
      );
      const he = card('עוגת שוקולד').querySelector('.result-check')!;
      expect(he).toHaveTextContent('Dairy free · check: optional שוקולד מריר');
      expect(within(he as HTMLElement).getByText('שוקולד מריר').tagName).toBe('BDI');
      // Nothing rests on a check for the soup: no line.
      expect(card('Leek soup').querySelector('.result-check')).toBeNull();

      // Two diet filters: a line for each that has something to check.
      await act(() => router.navigate('/search?derived=dairy_free&derived=soy_free'));
      await waitFor(() =>
        expect(
          [...card('Olive-oil brownies').querySelectorAll('.result-check')].map(
            (p) => p.textContent,
          ),
        ).toEqual([
          'Dairy free · check: dark chocolate, margarine',
          'Soy free · check: dark chocolate',
        ]),
      );

      // Without a diet filter a card names no yes tag, so no check line either.
      await act(() => router.navigate('/search?q=brownies'));
      await waitFor(() => expect(document.querySelector('.result-check')).toBeNull());
      expect(screen.queryByText(/check:/)).not.toBeInTheDocument();
    });

    it('hides every derived tag, and says so, when the tag guide cannot be loaded', async () => {
      stubSearch([{ ...POUND, derived_tags: derived('no') }], [500, { detail: 'boom' }]);
      renderApp('/search?q=cake');
      expect(
        await screen.findByText(
          'Diet and allergen tags could not be loaded, so they are not shown.',
        ),
      ).toBeInTheDocument();
      expect(screen.queryByText(/Contains/)).not.toBeInTheDocument();
    });

    it('hides the tags again when the guide later fails to refresh, never showing them without the disclaimer', async () => {
      let guideAnswer: [number, unknown] = [200, GUIDE];
      stubApi((url) =>
        url.pathname === '/api/derived-tags'
          ? guideAnswer
          : [200, [{ ...POUND, derived_tags: derived('no') }]],
      );
      const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      renderApp('/search?q=cake', queryClient);
      await screen.findByText(BEST_CASE);
      expect(screen.getByText(/^Contains: gluten/)).toBeInTheDocument();

      guideAnswer = [500, { detail: 'boom' }];
      await act(() => queryClient.refetchQueries({ queryKey: ['/api/derived-tags'] }));
      expect(
        await screen.findByText(
          'Diet and allergen tags could not be loaded, so they are not shown.',
        ),
      ).toBeInTheDocument();
      expect(screen.queryByText(/^Contains/)).not.toBeInTheDocument();
      expect(screen.queryByText(BEST_CASE)).not.toBeInTheDocument();
    });

    it('says what a diet filter leaves out, and the sourcing note beside one that needs it', async () => {
      stubSearch([POUND]);
      renderApp('/search?q=cake');
      await screen.findByRole('link', { name: 'Pound cake' });
      expect(screen.queryByText(/suitably sourced/)).not.toBeInTheDocument();
      openPicker('Diet: vegan, gluten free…');
      expect(screen.getByRole('combobox', { name: 'Diet' })).toHaveAccessibleDescription(
        'What a recipe can be with suitable products. One not known to be is left out. ' +
          '* Assumes suitably sourced ingredients.',
      );
      fireEvent.click(await screen.findByRole('option', { name: 'Kosher*' }));
      await waitFor(() => expect(filters()).toEqual(['Can be Kosher*']));
      const note = '* Assumes suitably sourced ingredients.';
      expect(screen.getByText(note)).toBeVisible();
      // Still there while another filter is chosen, as the row's asterisk is.
      openPicker('Tagged…');
      expect(screen.getByText(note)).toBeVisible();
      // While a diet is chosen its box says it, once.
      fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
      openPicker('Diet: vegan, gluten free…');
      expect(screen.getAllByText(/Assumes suitably sourced/)).toHaveLength(1);
    });
  });

  it('marks a result that could not be resolved', async () => {
    stubSearch([hit({ variant_id: 'v9', variant_name: 'Future', problem: 'unreadable' })]);
    renderApp('/search?q=cake');
    expect(
      await screen.findByText(
        'Saved by a newer version of Recipeasy, so only its name is searched.',
      ),
    ).toBeInTheDocument();
  });

  it('shows recipe text as text, never as markup', async () => {
    const title = '<img src=x onerror="alert(1)">Fudge';
    stubSearch([
      hit({ title, tags: [tagOut({ id: CAKE_TAG, name: '<b>bold</b>', kind: 'type' })] }),
    ]);
    const { container } = renderApp('/search?q=cake');
    expect(await screen.findByRole('link', { name: title })).toBeInTheDocument();
    expect(screen.getByText('<b>bold</b>')).toBeInTheDocument();
    expect(container.querySelector('img, b')).toBeNull();
  });

  it('groups variants under their recipe, naming a recipe that did not match itself', async () => {
    const orange = hit({ variant_id: 'orange', variant_name: 'Orange' });
    stubSearch([LEMON, SOUP, orange]);
    renderApp('/search?q=cake&group=1');
    const variants = await screen.findByRole('list', { name: 'Matching variants of Pound cake' });
    expect(
      within(variants)
        .getAllByRole('heading')
        .map((heading) => heading.textContent),
    ).toEqual(['Lemon drizzle', 'Orange']);
    expect(screen.getByText('(the recipe itself doesn’t match)')).toBeInTheDocument();
    expect(
      screen.getByRole('checkbox', { name: 'Group variants under their recipe' }),
    ).toBeChecked();
  });

  describe('grouped, with the variants that did not match behind "N more"', () => {
    // Pound cake has three variants; the search found only Lemon drizzle. Leek soup has none.
    const VARIANTS = [
      variantListEntry({ id: 'dairy', recipe_id: 'pound', name: 'Dairy free' }),
      variantListEntry({ id: 'lemon', recipe_id: 'pound', name: 'Lemon drizzle' }),
      variantListEntry({ id: 'small', recipe_id: 'pound', name: 'Two small loaves' }),
    ];

    it('counts recipes, and opens and closes the others', async () => {
      stubSearch([LEMON, SOUP], [200, GUIDE], [200, VARIANTS]);
      renderApp('/search?q=lemon&group=1');
      // One hit in each of two recipes.
      expect(await screen.findByText('2 recipes')).toBeInTheDocument();
      const more = await screen.findByRole('button', {
        name: 'Pound cake: 2 more variants that don’t match',
      });
      expect(more).toHaveAttribute('aria-expanded', 'false');
      expect(screen.queryByRole('list', { name: 'Other variants of Pound cake' })).toBeNull();

      fireEvent.click(more);
      const others = screen.getByRole('list', { name: 'Other variants of Pound cake' });
      expect(more).toHaveAttribute('aria-expanded', 'true');
      expect(more).toHaveAccessibleName('Pound cake: Hide the other variants');
      expect(more).toHaveAttribute('aria-controls', others.id);
      expect(
        within(others)
          .getAllByRole('link')
          .map((link) => [link.textContent, link.getAttribute('href')]),
      ).toEqual([
        ['Dairy free', '/recipes/pound/variants/dairy'],
        ['Two small loaves', '/recipes/pound/variants/small'],
      ]);
      // The match stays a full card, above them.
      expect(
        within(screen.getByRole('list', { name: 'Matching variants of Pound cake' }))
          .getAllByRole('heading')
          .map((heading) => heading.textContent),
      ).toEqual(['Lemon drizzle']);

      fireEvent.click(more);
      expect(more).toHaveAttribute('aria-expanded', 'false');
      expect(screen.queryByRole('list', { name: 'Other variants of Pound cake' })).toBeNull();
    });

    it('offers every variant when only the recipe itself matched, one in the singular', async () => {
      stubSearch([POUND], [200, GUIDE], [200, VARIANTS.slice(0, 1)]);
      renderApp('/search?q=cake&group=1');
      expect(await screen.findByText('1 recipe')).toBeInTheDocument();
      fireEvent.click(
        await screen.findByRole('button', {
          name: 'Pound cake: 1 more variant that doesn’t match',
        }),
      );
      expect(
        within(screen.getByRole('list', { name: 'Other variants of Pound cake' })).getByRole(
          'link',
        ),
      ).toHaveTextContent('Dairy free');
    });

    it('offers nothing more when every variant matched, or there are none', async () => {
      // Soda bread's one variant did not match, so its button shows the list is in.
      const bread = hit({ recipe_id: 'bread', title: 'Soda bread' });
      const seeded = variantListEntry({ id: 'seeded', recipe_id: 'bread', name: 'Seeded' });
      stubSearch([LEMON, SOUP, bread], [200, GUIDE], [200, [VARIANTS[1], seeded]]);
      renderApp('/search?q=cake&group=1');
      const more = await screen.findByRole('button', {
        name: 'Soda bread: 1 more variant that doesn’t match',
      });
      expect(screen.getAllByRole('button', { name: /more variant/ })).toEqual([more]);
    });

    it('counts a recipe once when it and its variant both matched', async () => {
      // Two hits, one recipe.
      stubSearch([POUND, LEMON], [200, GUIDE], [200, VARIANTS]);
      renderApp('/search?q=cake&group=1');
      expect(await screen.findByText('1 recipe')).toBeInTheDocument();
    });

    it('names each recipe on its button, so two read apart', async () => {
      const bread = hit({ recipe_id: 'bread', title: 'Soda bread' });
      const seeded = variantListEntry({ id: 'seeded', recipe_id: 'bread', name: 'Seeded' });
      stubSearch([LEMON, bread], [200, GUIDE], [200, [...VARIANTS, seeded]]);
      renderApp('/search?q=cake&group=1');
      await screen.findByRole('button', { name: 'Soda bread: 1 more variant that doesn’t match' });
      expect(
        screen.getAllByRole('button', { name: /more variant/ }).map((b) => b.textContent),
      ).toEqual([
        'Pound cake: 2 more variants that don’t match',
        'Soda bread: 1 more variant that doesn’t match',
      ]);
    });

    it('never says a variant it could not read does not match (rule 7)', async () => {
      // Found by its name only, so whether its contents match is not known.
      const future = variantListEntry({
        id: 'future',
        recipe_id: 'pound',
        name: 'From a newer version',
        problem: 'unreadable',
      });
      stubSearch([LEMON], [200, GUIDE], [200, [...VARIANTS, future]]);
      renderApp('/search?q=cake&group=1');
      const more = await screen.findByRole('button', {
        name: 'Pound cake: 3 more variants: 2 don’t match, 1 couldn’t be read',
      });
      fireEvent.click(more);
      const others = screen.getByRole('list', { name: 'Other variants of Pound cake' });
      expect(
        within(others)
          .getAllByRole('listitem')
          .map((item) => item.textContent),
        // In the order the variant list sends them.
      ).toEqual(['Dairy free', 'Two small loaves', 'From a newer version (couldn’t be read)']);
    });

    it('says only what it knows when no other variant could be read', async () => {
      const future = variantListEntry({
        id: 'future',
        recipe_id: 'pound',
        name: 'From a newer version',
        problem: 'unresolvable',
      });
      stubSearch([POUND], [200, GUIDE], [200, [future]]);
      renderApp('/search?q=cake&group=1');
      expect(
        await screen.findByRole('button', {
          name: 'Pound cake: 1 more variant that couldn’t be read',
        }),
      ).toBeInTheDocument();
    });

    it('still shows the matches when the variants cannot be loaded', async () => {
      stubSearch([LEMON], [200, GUIDE], [500, { detail: 'boom' }]);
      renderApp('/search?q=cake&group=1');
      expect(
        await screen.findByRole('list', { name: 'Matching variants of Pound cake' }),
      ).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: /more variant/ })).toBeNull();
      expect(
        await screen.findByText('The other variants of these recipes could not be loaded.'),
      ).toBeInTheDocument();
    });

    it('leaves the ungrouped list as it is, and does not ask for the variants', async () => {
      const fetchMock = stubSearch([LEMON, SOUP], [200, GUIDE], [200, VARIANTS]);
      renderApp('/search?q=lemon');
      expect(await screen.findByText('2 results')).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: /more variant/ })).toBeNull();
      expect(requestedUrls(fetchMock).map((url) => url.pathname)).not.toContain('/api/variants');
    });
  });

  it('says when nothing matches, and offers to clear the filters', async () => {
    stubSearch([]);
    const { router } = renderApp(`/search?q=cake&tag=${CAKE_TAG}`);
    expect(
      await screen.findByText('No recipe matches. Try fewer words or filters.'),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Clear filters' }));
    expect(screen.getByRole('button', { name: 'Add a filter' })).toHaveFocus();
    await waitFor(() => expect(router.state.location.search).toBe('?q=cake'));
    expect(screen.queryByRole('button', { name: 'Clear filters' })).not.toBeInTheDocument();
  });

  it('says when there are no recipes at all', async () => {
    stubSearch([]);
    renderApp('/search');
    expect(await screen.findByText(/No recipes yet/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Add one' })).toHaveAttribute('href', '/recipes/new');
  });

  it('explains a filter that names something deleted', async () => {
    stubSearch([422, { detail: [] }]);
    renderApp(`/search?tag=${CAKE_TAG}`);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'A filter names a tag, ingredient or category that no longer exists.',
    );
  });

  it('offers to try again when the server cannot be reached', async () => {
    const fetchMock = stubSearch([500, { detail: 'boom' }]);
    renderApp('/search?q=cake');
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not search.');
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    await waitFor(() => expect(searches(fetchMock)).toHaveLength(2));
  });

  describe('did you mean (#392)', () => {
    it('offers the words put right when nothing matches, and searches them in one tap', async () => {
      const fetchMock = stubSearch([], [200, GUIDE], [200, []], {
        '/api/search/suggestion': [200, { query: 'chocolate cake' }],
      });
      const { router } = renderApp('/search?q=choclate+cake');
      expect(
        await screen.findByText('No recipe matches. Try fewer words or filters.'),
      ).toBeInTheDocument();
      const offer = await screen.findByRole('button', { name: 'chocolate cake' });
      expect(offer.closest('p')).toHaveTextContent('Did you mean chocolate cake?');
      // Asked with the same words and filters as the search.
      const asked = requestedUrls(fetchMock).find(
        (url) => url.pathname === '/api/search/suggestion',
      )!;
      expect(asked.searchParams.get('q')).toBe('choclate cake');

      fireEvent.click(offer);
      await waitFor(() => expect(router.state.location.search).toBe('?q=chocolate+cake'));
      expect(screen.getByRole('searchbox', { name: 'Search recipes' })).toHaveValue(
        'chocolate cake',
      );
      await waitFor(() =>
        expect(searches(fetchMock).map((url) => url.searchParams.get('q'))).toContain(
          'chocolate cake',
        ),
      );
    });

    it('offers nothing when no word is close, and asks only when nothing matches', async () => {
      const fetchMock = stubSearch([]);
      renderApp('/search?q=pineapple');
      expect(
        await screen.findByText('No recipe matches. Try fewer words or filters.'),
      ).toBeInTheDocument();
      await waitFor(() =>
        expect(requestedUrls(fetchMock).map((url) => url.pathname)).toContain(
          '/api/search/suggestion',
        ),
      );
      expect(screen.queryByText(/Did you mean/)).toBeNull();
    });

    it('does not ask when the search found something', async () => {
      const fetchMock = stubSearch([POUND]);
      renderApp('/search?q=pound');
      await screen.findByRole('link', { name: 'Pound cake' });
      expect(requestedUrls(fetchMock).map((url) => url.pathname)).not.toContain(
        '/api/search/suggestion',
      );
    });
  });

  describe('before anything is typed (#392)', () => {
    const SOUP_ENTRY = recipeSummary({
      id: 'soup',
      title: 'Leek soup',
      updated_at: '2026-12-20T10:00:00Z',
    });
    const POUND_ENTRY = recipeSummary({
      id: 'pound',
      title: 'Pound cake',
      updated_at: '2026-12-01T10:00:00Z',
    });
    const LEMON_ENTRY = variantListEntry({
      id: 'lemon',
      recipe_id: 'pound',
      name: 'Lemon drizzle',
      base_title: 'Pound cake',
      updated_at: '2026-12-24T09:00:00Z',
    });
    const library = () =>
      stubSearch([POUND], [200, GUIDE], [200, [LEMON_ENTRY]], {
        '/api/recipes': [200, [POUND_ENTRY, SOUP_ENTRY]],
      });
    const names = (section: string) =>
      within(screen.getByRole('region', { name: section }))
        .getAllByRole('link')
        .map((link) => [link.textContent, link.getAttribute('href')]);

    it('shows the recipes opened here and those changed last, and searches nothing', async () => {
      localStorage.setItem(OPENED_KEY, JSON.stringify(['pound/lemon', 'gone', 'soup']));
      const fetchMock = library();
      renderApp('/search');
      await screen.findByRole('region', { name: 'Recently opened' });
      expect(names('Recently opened')).toEqual([
        ['Lemon drizzle', '/recipes/pound/variants/lemon'],
        ['Leek soup', '/recipes/soup'],
      ]);
      const opened = within(screen.getByRole('region', { name: 'Recently opened' }));
      expect(opened.getByRole('link', { name: 'Lemon drizzle' }).closest('li')).toHaveTextContent(
        'Lemon drizzle · Variant of Pound cake',
      );
      // Newest first by the server's dates, a variant by its own.
      expect(names('Recently changed')).toEqual([
        ['Lemon drizzle', '/recipes/pound/variants/lemon'],
        ['Leek soup', '/recipes/soup'],
        ['Pound cake', '/recipes/pound'],
      ]);
      expect(searches(fetchMock)).toEqual([]);
      // A recipe that is gone is forgotten on the device too.
      await waitFor(() =>
        expect(JSON.parse(localStorage.getItem(OPENED_KEY)!)).toEqual(['pound/lemon', 'soup']),
      );
    });

    it('leaves out what was opened when nothing was, and searches once words are typed', async () => {
      const fetchMock = library();
      renderApp('/search');
      await screen.findByRole('region', { name: 'Recently changed' });
      expect(screen.queryByRole('region', { name: 'Recently opened' })).toBeNull();
      fireEvent.change(screen.getByRole('searchbox', { name: 'Search recipes' }), {
        target: { value: 'pound' },
      });
      expect(await screen.findByRole('heading', { level: 2, name: '1 result' })).toBeVisible();
      expect(screen.queryByRole('region', { name: 'Recently changed' })).toBeNull();
      expect(searches(fetchMock)).toHaveLength(1);
    });

    it('lists the filtered recipes as before once a filter is chosen, words or not', async () => {
      const fetchMock = library();
      renderApp(`/search?tag=${CAKE_TAG}`);
      expect(await screen.findByRole('heading', { level: 2, name: '1 result' })).toBeVisible();
      expect(screen.queryByRole('region', { name: 'Recently changed' })).toBeNull();
      expect(searches(fetchMock)[0]!.searchParams.get('tag')).toBe(CAKE_TAG);
    });

    it('forgets nothing on lists cached before the page opened: a new variant stays', async () => {
      // Lists cached a minute ago, from before the variant was made; the refetch on opening has it.
      const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      const before = Date.now() - 60_000;
      queryClient.setQueryData(getListRecipesQueryKey(), [POUND_ENTRY, SOUP_ENTRY], {
        updatedAt: before,
      });
      queryClient.setQueryData(getListAllVariantsQueryKey(), [], { updatedAt: before });
      localStorage.setItem(OPENED_KEY, JSON.stringify(['pound/lemon', 'soup']));
      library();
      renderApp('/search', queryClient);
      const opened = await screen.findByRole('region', { name: 'Recently opened' });
      await within(opened).findByRole('link', { name: 'Lemon drizzle' });
      expect(JSON.parse(localStorage.getItem(OPENED_KEY)!)).toEqual(['pound/lemon', 'soup']);
    });

    it('shows the start, not the whole library, for a query with no word in it', async () => {
      const fetchMock = library();
      renderApp('/search?q=%22*%22');
      await screen.findByRole('region', { name: 'Recently changed' });
      expect(searches(fetchMock)).toEqual([]);
    });

    it('says when the recent recipes cannot be loaded', async () => {
      stubSearch([POUND], [200, GUIDE], [200, []], { '/api/recipes': [500, { detail: 'boom' }] });
      renderApp('/search');
      expect(await screen.findByRole('alert')).toHaveTextContent(
        'Could not load the recent recipes.',
      );
    });
  });

  it('says it needs a connection while the app is offline, not to check the server', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Promise.reject(new TypeError('Failed to fetch'))),
    );
    reportReachable(false);
    renderApp('/search?q=cake');
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Search needs a connection.');
    expect(alert).not.toHaveTextContent('server is running');
    expect(within(alert).getByRole('button', { name: 'Try again' })).toBeEnabled();
  });
});

/** Open "Add a filter" and choose what kind. */
function openPicker(kind: string) {
  fireEvent.click(screen.getByRole('button', { name: 'Add a filter' }));
  fireEvent.click(screen.getByRole('menuitem', { name: kind }));
}

/** Add a filter as the cook does: its kind, some text, then the named option once the list has loaded. */
async function addFilter(kind: string, text: string, option: string) {
  openPicker(kind);
  fireEvent.change(screen.getByRole('combobox'), { target: { value: text } });
  fireEvent.click(await screen.findByRole('option', { name: option }));
}

/** The filters in force, each as its row reads. */
function filters(): string[] {
  const list = screen.queryByRole('list', { name: 'Filters' });
  return list === null
    ? []
    : within(list)
        .getAllByRole('listitem')
        .map((item) => item.querySelector('.filter-text')?.textContent ?? '');
}
