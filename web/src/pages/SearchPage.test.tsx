import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { QueryClient } from '@tanstack/react-query';
import { describe, expect, it, vi } from 'vitest';
import type {
  DerivedTagGuideOut,
  DerivedTagsOut,
  SearchHitOut,
} from '../api/generated/recipeasy.schemas';
import { reportReachable } from '../offline/connection';
import { renderApp, requestedUrls, stubApi } from '../test/render';
import { tagOut } from '../test/builders';

// Invented ids, in the lowercase uuid form the app mints.
const CAKE_TAG = '0b6c1d2e-0000-4000-8000-0000000000a1';
const HAZELNUT = '0b6c1d2e-0000-4000-8000-0000000000b1';

const GUIDE: DerivedTagGuideOut = {
  tags: [
    { key: 'vegan', label: 'Vegan', reads: ['animal_derived'], assumes_sourcing: false },
    { key: 'tree_nut_free', label: 'Tree-nut free', reads: ['tree_nut'], assumes_sourcing: false },
    { key: 'gluten_free', label: 'Gluten free', reads: ['gluten'], assumes_sourcing: false },
    { key: 'kosher', label: 'Kosher', reads: ['not_kosher'], assumes_sourcing: true },
  ],
  flags: [],
  disclaimer: 'Tags are worked out from how each ingredient is classified.',
  sourcing_note: 'Assumes suitably sourced ingredients.',
};

const DERIVED: DerivedTagsOut = {
  tags: [
    { key: 'vegan', value: 'yes', optional_only: false, implied: false },
    { key: 'tree_nut_free', value: 'no', optional_only: true, implied: false },
    { key: 'gluten_free', value: 'no', optional_only: false, implied: false },
    { key: 'kosher', value: 'unknown', optional_only: false, implied: false },
  ],
  kosher_label: 'parve',
};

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
) {
  return stubApi((url) => {
    switch (url.pathname) {
      case '/api/search':
        return Array.isArray(hits) && typeof hits[0] === 'number'
          ? (hits as [number, unknown])
          : [200, hits];
      case '/api/derived-tags':
        return guide;
      case '/api/tags':
        return [200, [tagOut({ id: CAKE_TAG, name: 'Cake', kind: 'type' })]];
      case '/api/categories':
        return [200, []];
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
    renderApp('/search');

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
    expect(screen.getByRole('status')).toHaveTextContent('2 matches');
    // No words and no filters: the whole library.
    expect(searches(fetchMock)[0]!.search).toBe('');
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
    expect(screen.getByRole('button', { name: 'Filters (5)' })).toBeInTheDocument();
  });

  it('searches once typing pauses, not on every keystroke, and keeps the words in the address', async () => {
    const fetchMock = stubSearch([POUND]);
    const { router } = renderApp('/search');
    await screen.findByRole('link', { name: 'Pound cake' });
    const box = screen.getByRole('searchbox', { name: 'Search recipes' });
    fireEvent.change(box, { target: { value: 'p' } });
    fireEvent.change(box, { target: { value: 'po' } });
    fireEvent.change(box, { target: { value: 'pound' } });
    expect(router.state.location.search).toBe('');

    await waitFor(() => expect(router.state.location.search).toBe('?q=pound'));
    await waitFor(() =>
      expect(searches(fetchMock).map((url) => url.searchParams.get('q'))).toEqual([null, 'pound']),
    );
  });

  it('adds a history entry for each filter, so back undoes it', async () => {
    stubSearch([POUND]);
    const { router } = renderApp('/search?q=cake');
    await screen.findByRole('link', { name: 'Pound cake' });
    fireEvent.click(screen.getByRole('button', { name: 'Filters' }));
    await pick(await screen.findByRole('combobox', { name: 'Must read yes' }), 'veg', 'Vegan');
    await waitFor(() => expect(router.state.location.search).toBe('?q=cake&derived=vegan'));
    expect(chosen('Must read yes')).toEqual(['Vegan']);

    await act(() => router.navigate(-1));
    expect(router.state.location.search).toBe('?q=cake');
    expect(chosen('Must read yes')).toEqual([]);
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

  it('includes and excludes tags and ingredients from the filter panel', async () => {
    stubSearch([POUND]);
    const { router } = renderApp('/search');
    await screen.findByRole('link', { name: 'Pound cake' });
    fireEvent.click(screen.getByRole('button', { name: 'Filters' }));
    const param = (name: string) => new URLSearchParams(router.state.location.search).getAll(name);

    const without = await screen.findByRole('combobox', { name: 'Without tags' });
    await pick(without, 'ca', 'Cake');
    await waitFor(() => expect(param('exclude_tag')).toEqual([CAKE_TAG]));
    // Excluded, so not offered for inclusion.
    const has = screen.getByRole('combobox', { name: 'Has tags' });
    fireEvent.focus(has);
    expect(
      within(has.closest('.combo') as HTMLElement).getByText('Nothing left to choose.'),
    ).toBeInTheDocument();
    fireEvent.blur(has);

    // An alias finds the ingredient; the chip shows its name.
    const uses = screen.getByRole('combobox', { name: 'Uses ingredients' });

    await pick(uses, 'filb', 'Hazelnut (filbert)');
    await waitFor(() => expect(param('ingredient')).toEqual([HAZELNUT]));
    expect(chosen('Uses ingredients')).toEqual(['Hazelnut']);
    fireEvent.keyDown(uses, { key: 'Backspace' });
    await waitFor(() => expect(param('ingredient')).toEqual([]));

    fireEvent.change(screen.getByRole('combobox', { name: 'Total time' }), {
      target: { value: '90' },
    });
    await waitFor(() => expect(param('max_total')).toEqual(['90']));
  });

  describe('derived tags', () => {
    it('shows each tag once as a chip, its value in words, the optional-only no marked', async () => {
      stubSearch([{ ...POUND, derived_tags: DERIVED }]);
      renderApp('/search');
      const card = (await screen.findByRole('link', { name: 'Pound cake' })).closest('article')!;
      expect(await screen.findByText(GUIDE.disclaimer)).toBeVisible();

      // Closed: only the yes tags are named; the rest are counted.
      const summary = card.querySelector('summary')!;
      expect(summary).toHaveTextContent('✓ Vegan · 2 no · 1 unknown');

      // Open: the line keeps only counts, so each tag appears once, in the chips.
      fireEvent.click(summary);
      await waitFor(() =>
        expect(summary).toHaveTextContent('Diet and allergens · 1 yes · 2 no · 1 unknown'),
      );
      expect(within(card).getAllByText(/Vegan/)).toHaveLength(1);

      const items = within(
        within(card).getByRole('list', { name: 'Diet and allergen tags' }),
      ).getAllByRole('listitem');
      // What a screen reader hears: the name and the value in words.
      expect(items.map(heard)).toEqual([
        'Vegan: yes',
        'Tree-nut free: no, optional ingredients only',
        'Gluten free: no',
        'Kosher*: unknown',
      ]);
      // What is seen: symbol and name, an optional-only no saying so; the legend gives the words.
      expect(items.map(seen)).toEqual([
        '✓ Vegan',
        '✗ Tree-nut free (optional only)',
        '✗ Gluten free',
        '? Kosher*',
      ]);
      expect(within(card).getByText('✓ yes · ✗ no · ? unknown')).toBeInTheDocument();
      expect(within(card).getByText('Meat, dairy or parve: parve')).toBeInTheDocument();
      expect(within(card).getByText('* Assumes suitably sourced ingredients.')).toBeInTheDocument();
    });

    it('never names an unknown tag as confirmed', async () => {
      const allUnknown: DerivedTagsOut = {
        tags: GUIDE.tags.map((tag) => ({
          key: tag.key,
          value: 'unknown',
          optional_only: false,
          implied: false,
        })),
        kosher_label: 'unknown',
      };
      stubSearch([{ ...POUND, derived_tags: allUnknown }]);
      renderApp('/search');
      const card = (await screen.findByRole('link', { name: 'Pound cake' })).closest('article')!;
      await screen.findByText(GUIDE.disclaimer);
      expect(card.querySelector('summary')).toHaveTextContent(
        'No diet tag confirmed · 0 no · 4 unknown',
      );
      expect(within(card).queryByText(/: yes$/)).not.toBeInTheDocument();
      expect(within(card).getByText('Meat, dairy or parve: unknown')).toBeInTheDocument();
    });

    it('shows nothing for a result whose derived tags are hidden', async () => {
      stubSearch([POUND]);
      renderApp('/search');
      const card = (await screen.findByRole('link', { name: 'Pound cake' })).closest('article')!;
      expect(card.querySelector('details')).toBeNull();
      // No derived tags on the page, so no disclaimer either.
      expect(screen.queryByText(GUIDE.disclaimer)).not.toBeInTheDocument();
    });

    it('hides every derived tag, and says so, when the tag guide cannot be loaded', async () => {
      stubSearch([{ ...POUND, derived_tags: DERIVED }], [500, { detail: 'boom' }]);
      renderApp('/search');
      expect(
        await screen.findByText(
          'Diet and allergen tags could not be loaded, so they are not shown.',
        ),
      ).toBeInTheDocument();
      expect(screen.queryByText(/Vegan/)).not.toBeInTheDocument();
    });

    it('hides the tags again when the guide later fails to refresh, never showing them without the disclaimer', async () => {
      let guideAnswer: [number, unknown] = [200, GUIDE];
      stubApi((url) =>
        url.pathname === '/api/derived-tags'
          ? guideAnswer
          : [200, [{ ...POUND, derived_tags: DERIVED }]],
      );
      const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      renderApp('/search', queryClient);
      await screen.findByText(GUIDE.disclaimer);
      expect(screen.getByText(/✓ Vegan/)).toBeInTheDocument();

      guideAnswer = [500, { detail: 'boom' }];
      await act(() => queryClient.refetchQueries({ queryKey: ['/api/derived-tags'] }));
      expect(
        await screen.findByText(
          'Diet and allergen tags could not be loaded, so they are not shown.',
        ),
      ).toBeInTheDocument();
      expect(screen.queryByText(/✓ Vegan/)).not.toBeInTheDocument();
      expect(screen.queryByText(GUIDE.disclaimer)).not.toBeInTheDocument();
    });

    it('marks a yes that assumes sourcing on the closed card, with the note above the results', async () => {
      const kosher: DerivedTagsOut = {
        tags: [{ key: 'kosher', value: 'yes', optional_only: false, implied: false }],
        kosher_label: 'parve',
      };
      stubSearch([{ ...POUND, derived_tags: kosher }]);
      renderApp('/search');
      const card = (await screen.findByRole('link', { name: 'Pound cake' })).closest('article')!;
      await screen.findByText(GUIDE.disclaimer, { exact: false });
      expect(card.querySelector('summary')).toHaveTextContent('✓ Kosher* · 0 no · 0 unknown');
      expect(
        card.querySelector('summary')?.closest('.result-list')?.previousElementSibling,
      ).toHaveTextContent(`${GUIDE.disclaimer}* ${GUIDE.sourcing_note}`);
    });

    it('shows the disclaimer and sourcing note with the derived-tag filter', async () => {
      stubSearch([POUND]);
      renderApp('/search');
      await screen.findByRole('link', { name: 'Pound cake' });
      fireEvent.click(screen.getByRole('button', { name: 'Filters' }));
      const section = (await screen.findByRole('group', { name: 'Diet and allergens' }))!;
      expect(within(section).getByText(GUIDE.disclaimer)).toBeVisible();
      expect(within(section).getByText('* Assumes suitably sourced ingredients.')).toBeVisible();
      fireEvent.focus(within(section).getByRole('combobox', { name: 'Must read yes' }));
      expect(within(section).getByRole('option', { name: 'Kosher*' })).toBeInTheDocument();
    });
  });

  it('marks a result that could not be resolved', async () => {
    stubSearch([hit({ variant_id: 'v9', variant_name: 'Future', problem: 'unreadable' })]);
    renderApp('/search');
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
    const { container } = renderApp('/search');
    expect(await screen.findByRole('link', { name: title })).toBeInTheDocument();
    expect(screen.getByText('<b>bold</b>')).toBeInTheDocument();
    expect(container.querySelector('img, b')).toBeNull();
  });

  it('groups variants under their recipe, naming a recipe that did not match itself', async () => {
    const orange = hit({ variant_id: 'orange', variant_name: 'Orange' });
    stubSearch([LEMON, SOUP, orange]);
    renderApp('/search?group=1');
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

  it('says when nothing matches, and offers to clear the filters', async () => {
    stubSearch([]);
    const { router } = renderApp(`/search?q=cake&tag=${CAKE_TAG}`);
    expect(
      await screen.findByText('No recipe matches. Try fewer words or filters.'),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Clear filters' }));
    await waitFor(() => expect(router.state.location.search).toBe('?q=cake'));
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
    renderApp('/search');
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not search.');
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    await waitFor(() => expect(searches(fetchMock)).toHaveLength(2));
  });

  it('says it needs a connection while the app is offline, not to check the server', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Promise.reject(new TypeError('Failed to fetch'))),
    );
    reportReachable(false);
    renderApp('/search');
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Search needs a connection.');
    expect(alert).not.toHaveTextContent('server is running');
    expect(within(alert).getByRole('button', { name: 'Try again' })).toBeEnabled();
  });
});

/** Type into a combo box and pick the named option, once the list has loaded. */
async function pick(box: HTMLElement, text: string, option: string) {
  fireEvent.change(box, { target: { value: text } });
  fireEvent.click(await screen.findByRole('option', { name: option }));
}

/** The chips a combo box holds. */
function chosen(label: string): string[] {
  const list = screen.queryByRole('list', { name: `${label}, chosen` });
  return list === null
    ? []
    : within(list)
        .getAllByRole('listitem')
        .map((item) => item.firstChild?.textContent ?? '');
}

/** An element's text without what is hidden from assistive technology. */
function heard(element: HTMLElement): string {
  const copy = element.cloneNode(true) as HTMLElement;
  copy.querySelectorAll('[aria-hidden="true"]').forEach((node) => node.remove());
  return copy.textContent ?? '';
}

/** An element's text without what only a screen reader gets. */
function seen(element: HTMLElement): string {
  const copy = element.cloneNode(true) as HTMLElement;
  copy.querySelectorAll('.sr-only').forEach((node) => node.remove());
  return copy.textContent ?? '';
}
