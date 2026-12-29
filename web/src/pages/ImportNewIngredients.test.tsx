import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type {
  CategoryOut,
  DerivedTagGuideOut,
  ImportJobOut,
  IngredientOut,
  RecipeOut,
} from '../api/generated/recipeasy.schemas';
import { QueryClient } from '@tanstack/react-query';
import { getListIngredientsNeedingDetailsQueryKey } from '../api/generated/recipeasy';
import { importJob, recipeOut } from '../test/builders';
import { type Answer, type Call, fakeApi, type Routes } from '../test/fakeApi';
import { renderApp } from '../test/render';
import { UNITS } from '../test/units';

/**
 * The import review's last, optional step (#532): after "Save recipe", a short form for each of the
 * recipe's ingredients that has no category and no recorded flag, saved as the ingredient page
 * saves one. Which they are is asked of the server.
 */

afterEach(() => vi.restoreAllMocks());

/** Let the answers already given be drawn. */
const settledFetches = () => act(() => new Promise<void>((resolve) => setTimeout(resolve, 50)));

/**
 * Move the faked clock on by `ms`. Under `shouldAdvanceTime` the clock also moves on with real time
 * every 20 ms, and each such tick moves the advance's end on with it, so on a busy machine (CI's
 * coverage run) the advance never ends: the clock stops following real time meanwhile (as in #596).
 */
const advance = async (ms: number) => {
  vi.setTimerTickMode('manual');
  try {
    await act(() => vi.advanceTimersByTimeAsync(ms));
  } finally {
    // fake-timers' own default, as `shouldAdvanceTime` set it.
    vi.setTimerTickMode('interval', 20);
  }
};

/** An ingredient the review created by name: nothing else known. */
function bare(id: string, name: string): IngredientOut {
  return {
    id,
    name,
    aliases: [],
    category_id: null,
    density_g_per_ml: null,
    density_source: null,
    default_item_size: null,
    item_weights: {},
    regional_item_weights: {},
    flags: {},
    depends: [],
    leavening: false,
    measured_as: 'weigh',
    display_as_count: false,
    plural_name: null,
  };
}

const PASTE = bare('i-paste', 'Test zorble paste');
const FLOUR = bare('i-flour', 'Test glimmer flour');

const CATEGORIES: CategoryOut[] = [
  { id: 'c-spreads', name: 'Spreads', parent_id: null, implied_flags: {} },
  // As the server sends a curated category (#233): the flags every member has, best case.
  {
    id: 'c-dairy',
    name: 'Dairy',
    parent_id: null,
    implied_flags: { dairy: true, animal_derived: true, meat: false, egg: false, gluten: false },
  },
  {
    id: 'c-seeds',
    name: 'Seeds',
    parent_id: null,
    implied_flags: { meat: false, animal_derived: false, dairy: false, egg: false, gluten: false },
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
    { key: 'sesame', label: 'Sesame' },
  ],
  disclaimer: '',
  sourcing_note: '',
};

const SAVED_JOB = importJob({ id: 'j1', status: 'saved', recipe_id: 'r-new' });

/** The step's API: the saved import, its recipe, the ingredients listed, and `extra`. */
function stepRoutes(needing: IngredientOut[], extra: Routes = {}): Routes {
  return {
    'GET /api/imports/j1': () => [200, SAVED_JOB],
    'GET /api/recipes/r-new': () => [
      200,
      recipeOut({ id: 'r-new', title: 'Invented zorble bars' }),
    ],
    'GET /api/recipes/r-new/ingredients-needing-details': () => [200, needing],
    'GET /api/derived-tags': () => [200, GUIDE],
    'GET /api/ingredient-categories': () => [200, CATEGORIES],
    'GET /api/recipes/r-new/view': () => [404, { detail: 'not in this test' }],
    // Each saved from a fresh copy (#545 review): as the server holds it now.
    'GET /api/ingredients/i-paste': () => [200, PASTE],
    'GET /api/ingredients/i-flour': () => [200, FLOUR],
    ...extra,
  };
}

/** A query client holding what an earlier visit left cached. */
function cachedWith(needing: IngredientOut[]) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  queryClient.setQueryData(getListIngredientsNeedingDetailsQueryKey('r-new'), needing);
  return queryClient;
}

/** Each PUT of an ingredient answered with what was sent, as the server stores it. */
const echo =
  (stored: IngredientOut) =>
  (body: unknown): [number, unknown] => [200, { ...stored, ...(body as object) }];

const card = (name: string) => screen.getByRole('listitem', { name: new RegExp(`^${name}`) });
const choose = (where: HTMLElement, flag: string, value: 'Yes' | 'No' | 'Depends' | 'Unknown') =>
  fireEvent.click(
    within(within(where).getByRole('group', { name: flag })).getByRole('radio', { name: value }),
  );
const puts = (calls: Call[]) => calls.filter((c) => c.method === 'PUT');
// As a PUT sends a stored ingredient: no id, and no display_as_count (#169).
const body = ({ id: _id, display_as_count: _count, ...rest }: IngredientOut) => rest;

describe('the New ingredients step', () => {
  it('lists what the server says needs details, category first, with the flags folded', async () => {
    fakeApi(stepRoutes([PASTE, FLOUR]));
    renderApp('/imports/j1/new-ingredients');

    expect(await screen.findByRole('heading', { level: 1 })).toHaveTextContent('New ingredients');
    expect(await screen.findByText(/^Saved as/)).toHaveTextContent(
      'Saved as Invented zorble bars. Filling these in is optional. Left empty, the recipe’s diet tags read “unknown”.',
    );
    // In the recipe's order, as the server lists them; nothing picked, so nothing shown but the category.
    const cards = screen.getAllByRole('listitem');
    expect(cards.map((c) => within(c).getByRole('heading').textContent)).toEqual([
      'Test zorble paste · choose a category',
      'Test glimmer flour · choose a category',
    ]);
    const paste = card('Test zorble paste');
    expect(within(paste).getByLabelText('Category')).toHaveValue('');
    expect(within(paste).getByText('Diet and allergen flags')).toBeInTheDocument();
    expect(within(paste).getByText('· 0 filled in, 6 unknown')).toBeInTheDocument();
  });

  it('fills the flags in from the category as the ingredient page does, the commonest shown', async () => {
    fakeApi(stepRoutes([PASTE]));
    renderApp('/imports/j1/new-ingredients');
    const paste = await screen.findByRole('listitem', { name: /^Test zorble paste/ });
    await within(paste).findByRole('option', { name: 'Dairy' });

    fireEvent.change(within(paste).getByLabelText('Category'), { target: { value: 'c-dairy' } });
    expect(within(paste).getByText(/^Filled in from the category/)).toBeInTheDocument();
    // Shown: every flag recorded yes and the commonest allergens, in the guide's order. Folded: the
    // other two, meat (filled in no) and sesame (which Dairy says nothing about).
    const shown = within(paste)
      .getAllByRole('group')
      .filter((group) => group.matches('.flag-choice') && group.closest('details') === null);
    expect(shown.map((g) => g.querySelector('legend')?.textContent)).toEqual([
      'Animal-derived',
      'Dairy',
      'Egg',
      'Gluten',
    ]);
    expect(within(paste).getByText('2 more flags')).toBeInTheDocument();
    expect(within(paste).getByText('· 1 filled in, 1 unknown')).toBeInTheDocument();
    expect(
      within(within(paste).getByRole('group', { name: 'Dairy' })).getByRole('radio', {
        name: 'Yes',
      }),
    ).toBeChecked();
    expect(
      within(within(paste).getByRole('group', { name: 'Egg' })).getByRole('radio', { name: 'No' }),
    ).toBeChecked();
    // The cook's own choice is never refilled by another pick: egg yes stays yes on Seeds.
    choose(paste, 'Egg', 'Yes');
    fireEvent.change(within(paste).getByLabelText('Category'), { target: { value: 'c-seeds' } });
    expect(
      within(within(paste).getByRole('group', { name: 'Egg' })).getByRole('radio', { name: 'Yes' }),
    ).toBeChecked();
    expect(
      within(within(paste).getByRole('group', { name: 'Dairy' })).getByRole('radio', {
        name: 'No',
      }),
    ).toBeChecked();
  });

  it('says what saving does to animal-derived, as the ingredient page does', async () => {
    fakeApi(stepRoutes([PASTE]));
    renderApp('/imports/j1/new-ingredients');
    const paste = await screen.findByRole('listitem', { name: /^Test zorble paste/ });
    await within(paste).findByRole('option', { name: 'Spreads' });
    fireEvent.change(within(paste).getByLabelText('Category'), { target: { value: 'c-spreads' } });

    // Spreads implies nothing: the commonest three shown, animal-derived folded until an animal flag is yes.
    expect(within(paste).queryByRole('group', { name: 'Animal-derived' })).not.toBeVisible();
    choose(paste, 'Dairy', 'Yes');
    const animal = within(paste).getByRole('group', { name: 'Animal-derived' });
    expect(animal.closest('details')).toBeNull();
    expect(animal).toHaveTextContent('Saved as yes, because Dairy is yes.');
    choose(paste, 'Animal-derived', 'No');
    expect(within(paste).getByRole('group', { name: 'Animal-derived' })).toHaveTextContent(
      'Saving will be refused: it cannot be no while Dairy is yes.',
    );
  });

  it('saves each changed ingredient by the ingredient page’s PUT, then opens the recipe', async () => {
    const calls = fakeApi(
      stepRoutes([PASTE, FLOUR], {
        'PUT /api/ingredients/i-paste': echo(PASTE),
        'PUT /api/ingredients/i-flour': echo(FLOUR),
      }),
    );
    const { router } = renderApp('/imports/j1/new-ingredients');
    const paste = await screen.findByRole('listitem', { name: /^Test zorble paste/ });
    await within(paste).findByRole('option', { name: 'Seeds' });

    fireEvent.change(within(paste).getByLabelText('Category'), { target: { value: 'c-seeds' } });
    choose(paste, 'Gluten', 'Yes');
    // The flour is left as it is: nothing to save for it.
    fireEvent.click(screen.getByRole('button', { name: 'Save details' }));

    await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/r-new'));
    // Only the paste, as the full body: what Seeds filled in, and the cook's gluten yes.
    expect(puts(calls).map((c) => c.path)).toEqual(['/api/ingredients/i-paste']);
    expect(puts(calls)[0]!.body).toEqual({
      ...body(PASTE),
      category_id: 'c-seeds',
      flags: { animal_derived: false, dairy: false, egg: false, gluten: true, meat: false },
    });
  });

  it('saves a flag chosen as Depends as the ingredient page does: no, and named in depends (#234)', async () => {
    const calls = fakeApi(stepRoutes([PASTE], { 'PUT /api/ingredients/i-paste': echo(PASTE) }));
    const { router } = renderApp('/imports/j1/new-ingredients');
    const paste = await screen.findByRole('listitem', { name: /^Test zorble paste/ });
    await within(paste).findByRole('option', { name: 'Spreads' });
    fireEvent.change(within(paste).getByLabelText('Category'), { target: { value: 'c-spreads' } });
    choose(paste, 'Dairy', 'Depends');
    expect(within(paste).getByRole('group', { name: 'Dairy' })).toHaveAccessibleDescription(
      'Counts as no; recipes using it may say to check the label.',
    );
    fireEvent.click(screen.getByRole('button', { name: 'Save details' }));

    await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/r-new'));
    expect(puts(calls)[0]!.body).toEqual({
      ...body(PASTE),
      category_id: 'c-spreads',
      flags: { dairy: false },
      depends: ['dairy'],
    });
  });

  it('keeps the ingredients saved when one is refused, its error on its card', async () => {
    let refuse = true;
    const calls = fakeApi(
      stepRoutes([PASTE, FLOUR], {
        'PUT /api/ingredients/i-paste': (sent) =>
          refuse
            ? [
                422,
                {
                  detail: [
                    {
                      loc: ['body', 'flags', 'animal_derived'],
                      msg: 'animal_derived cannot be no while dairy is yes',
                      type: 'value_error',
                    },
                  ],
                },
              ]
            : echo(PASTE)(sent),
        'PUT /api/ingredients/i-flour': echo(FLOUR),
      }),
    );
    const { router } = renderApp('/imports/j1/new-ingredients');
    const paste = await screen.findByRole('listitem', { name: /^Test zorble paste/ });
    await within(paste).findByRole('option', { name: 'Spreads' });
    fireEvent.change(within(paste).getByLabelText('Category'), { target: { value: 'c-spreads' } });
    choose(paste, 'Dairy', 'Yes');
    choose(paste, 'Animal-derived', 'No');
    const flour = card('Test glimmer flour');
    fireEvent.change(within(flour).getByLabelText('Category'), { target: { value: 'c-spreads' } });

    fireEvent.click(screen.getByRole('button', { name: 'Save details' }));

    // The flour is saved; the paste's refusal is said beside its flag, and the step stays open.
    expect(await within(flour).findByText('Saved.')).toBeInTheDocument();
    expect(within(paste).getByRole('group', { name: 'Animal-derived' })).toHaveTextContent(
      'Animal derived cannot be no while dairy is yes.',
    );
    expect(router.state.location.pathname).toBe('/imports/j1/new-ingredients');
    expect(within(flour).getByLabelText('Category')).toBeDisabled();

    // Fixed and saved again: only the paste is sent, and the recipe opens.
    refuse = false;
    choose(paste, 'Animal-derived', 'Unknown');
    fireEvent.click(screen.getByRole('button', { name: 'Save details' }));
    await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/r-new'));
    expect(puts(calls).map((c) => c.path)).toEqual([
      '/api/ingredients/i-paste',
      '/api/ingredients/i-flour',
      '/api/ingredients/i-paste',
    ]);
    expect(puts(calls)[2]!.body).toMatchObject({
      category_id: 'c-spreads',
      flags: { dairy: true },
    });
  });

  it('saves only the category and flags onto the ingredient as it is now, keeping what was changed elsewhere', async () => {
    // Since the step opened, another tab gave the paste another name, a density and a plural.
    const now = {
      ...PASTE,
      aliases: ['Zorble spread'],
      density_g_per_ml: 1.1,
      plural_name: 'zorbles',
    };
    const calls = fakeApi(
      stepRoutes([PASTE], {
        'GET /api/ingredients/i-paste': () => [200, now],
        'PUT /api/ingredients/i-paste': echo(now),
      }),
    );
    const { router } = renderApp('/imports/j1/new-ingredients');
    const paste = await screen.findByRole('listitem', { name: /^Test zorble paste/ });
    await within(paste).findByRole('option', { name: 'Seeds' });
    fireEvent.change(within(paste).getByLabelText('Category'), { target: { value: 'c-seeds' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save details' }));

    await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/r-new'));
    expect(puts(calls)[0]!.body).toEqual({
      ...body(now),
      category_id: 'c-seeds',
      flags: { animal_derived: false, dairy: false, egg: false, gluten: false, meat: false },
    });
  });

  it('leaves an ingredient filled in elsewhere meanwhile as it is, and says so on its card', async () => {
    const calls = fakeApi(
      stepRoutes([PASTE, FLOUR], {
        'GET /api/ingredients/i-paste': () => [200, { ...PASTE, flags: { sesame: true } }],
        'PUT /api/ingredients/i-flour': echo(FLOUR),
      }),
    );
    const { router } = renderApp('/imports/j1/new-ingredients');
    const paste = await screen.findByRole('listitem', { name: /^Test zorble paste/ });
    await within(paste).findByRole('option', { name: 'Seeds' });
    fireEvent.change(within(paste).getByLabelText('Category'), { target: { value: 'c-seeds' } });
    const flour = card('Test glimmer flour');
    fireEvent.change(within(flour).getByLabelText('Category'), { target: { value: 'c-spreads' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save details' }));

    expect(await within(paste).findByText('Already filled in elsewhere.')).toBeInTheDocument();
    expect(await within(flour).findByText('Saved.')).toBeInTheDocument();
    expect(within(paste).getByLabelText('Category')).toBeDisabled();
    // Only the flour is sent; the step stays, so the note is read.
    expect(puts(calls).map((c) => c.path)).toEqual(['/api/ingredients/i-flour']);
    expect(router.state.location.pathname).toBe('/imports/j1/new-ingredients');
  });

  it('lists what the server says now, never an earlier visit’s cached list', async () => {
    // Cached: both. Since then the paste was filled in elsewhere.
    fakeApi(stepRoutes([FLOUR]));
    renderApp('/imports/j1/new-ingredients', cachedWith([PASTE, FLOUR]));
    expect(
      await screen.findByRole('listitem', { name: /^Test glimmer flour/ }),
    ).toBeInTheDocument();
    expect(screen.queryByRole('listitem', { name: /^Test zorble paste/ })).toBeNull();
  });

  it('skips to the recipe, saving nothing', async () => {
    const calls = fakeApi(stepRoutes([PASTE]));
    const { router } = renderApp('/imports/j1/new-ingredients');
    fireEvent.click(await screen.findByRole('button', { name: 'Skip, open the recipe' }));
    await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/r-new'));
    expect(puts(calls)).toEqual([]);
  });

  it('opens the recipe at once when nothing needs details', async () => {
    fakeApi(stepRoutes([]));
    const { router } = renderApp('/imports/j1/new-ingredients');
    await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/r-new'));
  });

  it('goes back to the review for an import not saved yet', async () => {
    fakeApi(
      stepRoutes([PASTE], {
        'GET /api/imports/j1': () => [200, { ...SAVED_JOB, status: 'review', recipe_id: null }],
      }),
    );
    const { router } = renderApp('/imports/j1/new-ingredients');
    await waitFor(() => expect(router.state.location.pathname).toBe('/imports/j1'));
  });
});

describe('after Back from the step', () => {
  it('the saved import offers the step again while something still needs details', async () => {
    fakeApi({
      ...stepRoutes([PASTE]),
      'GET /api/units': () => [200, UNITS],
      'GET /api/ingredients': () => [200, []],
      'GET /api/recipes': () => [200, []],
      'GET /api/imports': () => [200, []],
    });
    renderApp('/imports/j1');
    expect(await screen.findByRole('heading', { name: 'Import saved' })).toBeInTheDocument();
    expect(await screen.findByRole('link', { name: 'Fill them in' })).toHaveAttribute(
      'href',
      '/imports/j1/new-ingredients',
    );
  });

  it('offers nothing once they were all filled in, whatever an earlier visit cached', async () => {
    let answered = false;
    fakeApi({
      ...stepRoutes([]),
      'GET /api/recipes/r-new/ingredients-needing-details': () => {
        answered = true;
        return [200, []];
      },
      'GET /api/units': () => [200, UNITS],
      'GET /api/ingredients': () => [200, []],
      'GET /api/recipes': () => [200, []],
      'GET /api/imports': () => [200, []],
    });
    renderApp('/imports/j1', cachedWith([PASTE]));
    expect(await screen.findByRole('heading', { name: 'Import saved' })).toBeInTheDocument();
    // Never offered from the cached list, before the answer or after it.
    expect(screen.queryByRole('link', { name: 'Fill them in' })).toBeNull();
    await waitFor(() => expect(answered).toBe(true));
    await settledFetches();
    expect(screen.queryByRole('link', { name: 'Fill them in' })).toBeNull();
  });
});

/** An invented import in review: one line, matched to an ingredient the review created. */
function reviewJob(): ImportJobOut {
  return importJob({
    id: 'j1',
    status: 'review',
    source_kind: 'text',
    draft: {
      title: 'Invented zorble bars',
      lines: [
        {
          text: '100 g zorble paste',
          quantity_text: '100 g',
          quantity: 100,
          unit: 'g',
          name: 'zorble paste',
          ingredient_id: 'i-paste',
        },
      ],
      steps: [{ text: 'Press into a tin.' }],
    },
  });
}

function reviewRoutes(extra: Routes): Routes {
  return {
    'GET /api/units': () => [200, UNITS],
    'GET /api/ingredients': () => [200, [PASTE]],
    'GET /api/recipes': () => [200, []],
    'GET /api/imports': () => [200, []],
    'GET /api/imports/j1': () => [200, reviewJob()],
    'GET /api/imports/j1/text': () => [200, '100 g zorble paste'],
    'GET /api/quantity-text': () => [200, { quantity: null, problem: null }],
    'POST /api/quantity-checks': () => [
      200,
      { flour_g: null, checked: [], not_checked_reason: null, hints: [], unweighed: [] },
    ],
    'POST /api/imports/j1/save': () => [201, { id: 'r-new', warnings: [] } as unknown as RecipeOut],
    'GET /api/recipes/r-new/view': () => [404, { detail: 'not in this test' }],
    ...extra,
  };
}

describe('Save recipe in the review', () => {
  it('goes on to the step when the server lists an ingredient needing details', async () => {
    let saved = false;
    let answer = () => {};
    const answered = new Promise<void>((resolve) => (answer = resolve));
    fakeApi({
      ...stepRoutes([PASTE]),
      ...reviewRoutes({
        'POST /api/imports/j1/save': () => {
          saved = true;
          return [201, { id: 'r-new', warnings: [] }];
        },
      }),
      // Once saved, the import is told as saved only when the test lets it.
      'GET /api/imports/j1': () =>
        saved ? answered.then(() => [200, SAVED_JOB] as Answer) : [200, reviewJob()],
    });
    const { router } = renderApp('/imports/j1');
    fireEvent.click(await screen.findByRole('button', { name: 'Save recipe' }));
    // The import cached is still the one in review: the step asks again rather than send it back.
    await waitFor(() => expect(router.state.location.pathname).toBe('/imports/j1/new-ingredients'));
    expect(await screen.findByText('Loading…')).toBeInTheDocument();
    answer();
    expect(await screen.findByRole('listitem', { name: /^Test zorble paste/ })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe('/imports/j1/new-ingredients');
  });

  it('opens the recipe when the server takes too long to say', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      fakeApi(
        reviewRoutes({
          'GET /api/recipes/r-new/ingredients-needing-details': () => new Promise(() => {}),
        }),
      );
      const { router } = renderApp('/imports/j1');
      fireEvent.click(await screen.findByRole('button', { name: 'Save recipe' }));
      await advance(4_000);
      expect(router.state.location.pathname).toBe('/imports/j1');
      await advance(1_500);
      await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/r-new'));
    } finally {
      vi.useRealTimers();
    }
  });

  it('goes straight to the recipe when none needs details, or the server cannot say', async () => {
    for (const answer of [
      [200, []],
      [500, { detail: 'down' }],
    ] as const) {
      fakeApi(
        reviewRoutes({ 'GET /api/recipes/r-new/ingredients-needing-details': () => [...answer] }),
      );
      const { router, unmount } = renderApp('/imports/j1');
      fireEvent.click(await screen.findByRole('button', { name: 'Save recipe' }));
      await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/r-new'));
      unmount();
    }
  });
});
