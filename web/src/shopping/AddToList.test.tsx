import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { RecipeView } from '../api/generated/recipeasy.schemas';
import { reportReachable } from '../offline/connection';
import { recipeView } from '../test/builders';
import { type Answer, fakeApi } from '../test/fakeApi';
import { pick } from '../test/menus';
import { renderApp } from '../test/render';
import { asInAnotherTab, combinedList, tellOfAnotherTab } from './fixtures';
import { loadChosen, saveChosen } from './lists';
import { encodeChosen, MAX_CHOSEN } from './selection';

const SCONES = '00000000-0000-4000-8000-000000000001';
const OTHER = '00000000-0000-4000-8000-000000000002';
const NUTTY = '00000000-0000-4000-8000-0000000000a1';

const scones = (fields: Partial<RecipeView> = {}) =>
  recipeView({ id: SCONES, title: 'Invented scones', lines: [], steps: [], ...fields });

function api(view: (query: URLSearchParams) => Answer = () => [200, scones()]) {
  return fakeApi({
    'GET /api/recipes': () => [200, [{ id: SCONES, title: 'Invented scones' }]],
    [`GET /api/recipes/${SCONES}/view`]: (_, query) => view(query),
    [`GET /api/recipes/${SCONES}/variants`]: () => [200, []],
    'POST /api/shopping-list': () => [200, combinedList()],
    [`GET /api/recipes/${SCONES}/variants/${NUTTY}/view`]: () => [
      200,
      {
        ...scones(),
        photo_is_base: false,
        stale_operations: [],
        base_changes: [],
        variant: { id: NUTTY, name: 'Nutty scones', status: 'ok', source: null },
      },
    ],
  });
}

const add = () => screen.findByRole('button', { name: 'Add to list' });
const undo = () => screen.getByRole('button', { name: 'Undo' });
const onList = () => loadChosen().map(encodeChosen);
/** The header's link, by its whole name. */
const header = () =>
  within(screen.getByRole('navigation', { name: 'Main' })).getByRole('link', { name: /^Shopping/ });

/** Another tab of the app leaves this list, and this one hears of it. */
function elsewhere(entries: string[]) {
  asInAnotherTab(entries);
  act(tellOfAnotherTab);
}

beforeEach(() => {
  localStorage.clear();
  saveChosen([]);
});

describe('"Add to list" on a recipe’s page (#390)', () => {
  it('adds to my list, never to a list from a link opened before, and leads to it (#472)', async () => {
    saveChosen([{ recipeId: OTHER, variantId: null, scale: null }]);
    api();
    const { router } = renderApp(`/shopping-list?r=${SCONES}_x3`);
    await screen.findByRole('region', { name: 'A list from a link' });
    await act(() => router.navigate(`/recipes/${SCONES}`));
    fireEvent.click(await add());
    expect(onList()).toEqual([OTHER, SCONES]);
    expect(screen.getByText('Added to your list, which now has 2 recipes.')).toHaveAttribute(
      'role',
      'status',
    );
    fireEvent.click(screen.getByRole('link', { name: 'Open your list' }));
    await waitFor(() => expect(router.state.location.search).toBe(`?r=${OTHER}&r=${SCONES}`));
  });

  it('adds it and stays there, and the header counts it, until it is undone', async () => {
    saveChosen([{ recipeId: OTHER, variantId: null, scale: null }]);
    api();
    const { router } = renderApp(`/recipes/${SCONES}`);
    const button = await add();
    expect(header()).toHaveAccessibleName('Shopping, 1 recipe on the list');

    fireEvent.click(button);
    expect(screen.getByText('Added to your list, which now has 2 recipes.')).toHaveAttribute(
      'role',
      'status',
    );
    expect(button).toHaveTextContent('Added');
    expect(router.state.location.pathname).toBe(`/recipes/${SCONES}`);
    expect(onList()).toEqual([OTHER, SCONES]);
    expect(header()).toHaveAccessibleName('Shopping, 2 recipes on the list');
    expect(within(header()).getByText('2')).toBeInTheDocument();

    fireEvent.click(undo());
    expect(onList()).toEqual([OTHER]);
    expect(screen.getByText('Taken off your list again.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Undo' })).not.toBeInTheDocument();
    expect(await add()).toHaveFocus(); // Undo, which had the focus, is gone
    expect(header()).toHaveAccessibleName('Shopping, 1 recipe on the list');
  });

  it('has a plain header link while nothing is on the list', async () => {
    api();
    renderApp(`/recipes/${SCONES}`);
    await add();
    expect(header()).toHaveAccessibleName('Shopping');
  });

  it('adds once however often it is pressed', async () => {
    api();
    renderApp(`/recipes/${SCONES}`);
    const button = await add();
    fireEvent.click(button);
    fireEvent.click(button);
    expect(onList()).toEqual([SCONES]);
    expect(button).toHaveAttribute('aria-disabled', 'true');
  });

  it('adds it at the scale shown, and can add it again at another', async () => {
    api((query) => [200, scones({ factor: Number(query.get('factor') ?? 1) })]);
    renderApp(`/recipes/${SCONES}?factor=2`);
    fireEvent.click(await add());
    expect(
      screen.getByText('Added to your list, scaled 2×, which now has 1 recipe.'),
    ).toBeInTheDocument();

    await pick('Scale', '3×');
    fireEvent.click(await add());
    expect(
      screen.getByText(
        'Added to your list, scaled 3×, which now has 2 recipes. It was on the list already, and both are added up.',
      ),
    ).toBeInTheDocument();
    expect(onList()).toEqual([`${SCONES}_x2`, `${SCONES}_x3`]);
    fireEvent.click(undo());
    expect(onList()).toEqual([`${SCONES}_x2`]);
  });

  it('keeps an extra yield’s target, and says it (#342)', async () => {
    api(() => [200, scones({ factor: 2, yield_unit: 'trays' })]);
    renderApp(`/recipes/${SCONES}?yield=36&yield_unit=minis`);
    fireEvent.click(await add());
    expect(onList()).toEqual([`${SCONES}_y36_uminis`]);
    expect(
      screen.getByText('Added to your list, scaled to 36 minis, which now has 1 recipe.'),
    ).toBeInTheDocument();
  });

  it('is not offered at a scale the server refused, as the list would refuse it too', async () => {
    api((query) => (query.has('factor') ? [422, { detail: 'too far off' }] : [200, scones()]));
    const { router } = renderApp(`/recipes/${SCONES}`);
    await add();
    await act(() => router.navigate(`/recipes/${SCONES}?factor=900`));
    await screen.findByText(/cannot be scaled that way/);
    expect(screen.queryByRole('button', { name: 'Add to list' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'More actions' })).toBeInTheDocument();
  });

  it('adds a variant beside its original, each its own entry', async () => {
    saveChosen([{ recipeId: SCONES, variantId: null, scale: null }]);
    api();
    const { router } = renderApp(`/recipes/${SCONES}/variants/${NUTTY}`);
    fireEvent.click(await add());
    expect(onList()).toEqual([SCONES, `${SCONES}_${NUTTY}`]);
    expect(screen.getByText('Added to your list, which now has 2 recipes.')).toBeInTheDocument();

    // The original's page, reached without leaving the component, has its own button and no notice.
    await act(() => router.navigate(`/recipes/${SCONES}`));
    expect(await add()).not.toHaveAttribute('aria-disabled');
    expect(screen.queryByText(/^Added to/)).not.toBeInTheDocument();
  });

  it('adds nothing to a full list, and says why', async () => {
    saveChosen(Array(MAX_CHOSEN).fill({ recipeId: OTHER, variantId: null, scale: null }));
    api();
    renderApp(`/recipes/${SCONES}`);
    fireEvent.click(await add());
    expect(
      screen.getByText(
        'Not added: your list holds at most 30 recipes. Remove one from it to make room.',
      ),
    ).toBeInTheDocument();
    expect(loadChosen()).toHaveLength(30);
    expect(screen.queryByRole('button', { name: 'Undo' })).not.toBeInTheDocument();
    expect(await add()).toBeInTheDocument();
  });

  it('works offline', async () => {
    api();
    renderApp(`/recipes/${SCONES}`);
    const button = await add();
    act(() => reportReachable(false));
    fireEvent.click(button);
    expect(onList()).toEqual([SCONES]);
  });

  describe('when the list changes in another tab meanwhile', () => {
    it('no longer offers to undo what is gone from it', async () => {
      api();
      renderApp(`/recipes/${SCONES}`);
      fireEvent.click(await add());
      elsewhere([`${SCONES}_x2`, OTHER]); // rescaled there, and another added
      expect(screen.queryByRole('button', { name: 'Undo' })).not.toBeInTheDocument();
      expect(await add()).not.toHaveAttribute('aria-disabled');
      expect(header()).toHaveAccessibleName('Shopping, 2 recipes on the list');
    });

    it('undoes only its own copy, wherever it is on the list by then', async () => {
      api();
      renderApp(`/recipes/${SCONES}`);
      fireEvent.click(await add());
      elsewhere([`${SCONES}_x2`, SCONES, OTHER]);
      fireEvent.click(undo());
      expect(onList()).toEqual([`${SCONES}_x2`, OTHER]);
    });

    it('leaves an earlier copy alone when its own went just before this tab heard of it', async () => {
      saveChosen([{ recipeId: SCONES, variantId: null, scale: null }]);
      api();
      renderApp(`/recipes/${SCONES}`);
      fireEvent.click(await add());
      expect(onList()).toEqual([SCONES, SCONES]);
      asInAnotherTab([SCONES]);
      fireEvent.click(undo());
      expect(onList()).toEqual([SCONES]);
    });
  });

  it('holds for the visit when the browser keeps nothing', async () => {
    api();
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new DOMException('full', 'QuotaExceededError');
    });
    try {
      const { router } = renderApp(`/recipes/${SCONES}`);
      fireEvent.click(await add());
      expect(header()).toHaveAccessibleName('Shopping, 1 recipe on the list');
      fireEvent.click(header());
      await waitFor(() => expect(router.state.location.search).toBe(`?r=${SCONES}`));
    } finally {
      vi.restoreAllMocks();
    }
  });
});
