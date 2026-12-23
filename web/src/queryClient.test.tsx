import { onlineManager } from '@tanstack/react-query';
import { act, fireEvent, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, onTestFinished, vi } from 'vitest';
import { reportReachable, resetConnection } from './offline/connection';
import {
  createQueryClient,
  RECONNECT_GAP_MS,
  refetchOnReconnect,
  shouldRetry,
} from './queryClient';
import { importJob, recipeOut, recipeSummary } from './test/builders';
import { fakeApi, type Routes } from './test/fakeApi';
import { UNITS } from './test/units';
import { renderApp, requestedUrls, stubFetch } from './test/render';

describe('shouldRetry', () => {
  it('never retries a 4xx answer', () => {
    for (const status of [400, 404, 409, 422]) {
      expect(shouldRetry(0, Object.assign(new Error(), { status }))).toBe(false);
    }
  });

  it('retries a server error or a network failure at most twice', () => {
    const serverError = Object.assign(new Error(), { status: 502 });
    const networkError = new TypeError('Failed to fetch');
    expect([0, 1, 2].map((n) => shouldRetry(n, serverError))).toEqual([true, true, false]);
    expect([0, 1, 2].map((n) => shouldRetry(n, networkError))).toEqual([true, true, false]);
  });
});

describe('the app query client', () => {
  it('shows a 404 at once, asking only once', async () => {
    const fetchMock = stubFetch(404, { detail: 'no recipe' });
    renderApp('/recipes/missing', createQueryClient());

    expect(await screen.findByRole('heading', { name: 'Recipe not found' })).toBeInTheDocument();
    // The recipe once (requestedUrls leaves out the backup banner's own request).
    expect(requestedUrls(fetchMock).map((url) => url.pathname)).toEqual([
      '/api/recipes/missing/view',
    ]);
  });
});

describe('offline', () => {
  afterEach(() => {
    resetConnection();
    onlineManager.setOnline(true);
  });

  it('does not retry a network failure while offline', () => {
    reportReachable(false);
    expect(shouldRetry(0, new TypeError('Failed to fetch'))).toBe(false);
  });

  it('still asks for a page when the browser says it is offline, so the offline copy can answer', async () => {
    onlineManager.setOnline(false);
    const fetchMock = stubFetch(404, { detail: 'no recipe' });
    renderApp('/recipes/missing', createQueryClient());
    expect(await screen.findByRole('heading', { name: 'Recipe not found' })).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalled();
  });
});

describe('when the server answers again', () => {
  it('leaves a gap between rounds while the connection comes and goes, and misses none', () => {
    vi.useFakeTimers();
    const queryClient = createQueryClient();
    const invalidate = vi.spyOn(queryClient, 'invalidateQueries');
    onTestFinished(refetchOnReconnect(queryClient));
    const flicker = () => {
      reportReachable(false);
      reportReachable(true);
    };
    flicker();
    expect(invalidate).toHaveBeenCalledTimes(1);
    flicker();
    flicker();
    expect(invalidate).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(RECONNECT_GAP_MS);
    expect(invalidate).toHaveBeenCalledTimes(2);
    vi.advanceTimersByTime(3 * RECONNECT_GAP_MS);
    expect(invalidate).toHaveBeenCalledTimes(2);
    vi.useRealTimers();
  });

  /** The app at `path`, reading what `routes` give at the time; `reconnect` goes offline and back. */
  function open(path: string, routes: Routes) {
    const calls = fakeApi(routes);
    const queryClient = createQueryClient();
    onTestFinished(refetchOnReconnect(queryClient));
    renderApp(path, queryClient);
    return {
      calls,
      reconnect: () => {
        act(() => reportReachable(false));
        act(() => reportReachable(true));
      },
    };
  }

  it('reads what is on screen again, in place of the saved copy', async () => {
    let title = 'Rye crackers as saved';
    const { reconnect } = open('/?view=list', {
      'GET /api/recipes': () => [200, [recipeSummary({ id: 'r1', title })]],
      'GET /api/variants': () => [200, []],
      'GET /api/tags': () => [200, []],
      'GET /api/settings/shelves': () => [200, { order: [], hidden: [] }],
    });
    expect(await screen.findByText('Rye crackers as saved')).toBeInTheDocument();
    title = 'Rye crackers as they are now';
    reconnect();
    expect(await screen.findByText('Rye crackers as they are now')).toBeInTheDocument();
  });

  it('leaves what is typed in the recipe form', async () => {
    let recipe = recipeOut({ id: 'r1', title: 'Rye crackers', revision: 1 });
    const { calls, reconnect } = open('/recipes/r1/edit', {
      'GET /api/recipes/r1': () => [200, recipe],
      'GET /api/recipes': () => [200, []],
      'GET /api/units': () => [200, UNITS],
    });
    const title = await screen.findByLabelText('Title');
    fireEvent.change(title, { target: { value: 'Half-typed' } });
    recipe = { ...recipe, title: 'Saved elsewhere', revision: 2 };
    const reads = () => calls.filter((call) => call.path === '/api/recipes/r1').length;
    const before = reads();
    reconnect();
    await waitFor(() => expect(reads()).toBe(before + 1));
    expect(
      await screen.findByRole('heading', { name: 'Edit Saved elsewhere' }),
    ).toBeInTheDocument();
    expect(screen.getByLabelText('Title')).toHaveValue('Half-typed');
  });

  it('leaves what is typed in an import review', async () => {
    let updated = '2026-12-01T10:00:00Z';
    const { calls, reconnect } = open('/imports/j1', {
      'GET /api/imports/j1': () => [
        200,
        importJob({ id: 'j1', draft: { title: 'Rye crackers' }, updated_at: updated }),
      ],
      'GET /api/imports': () => [200, []],
      'GET /api/recipes': () => [200, []],
      'GET /api/ingredients': () => [200, []],
      'GET /api/units': () => [200, UNITS],
    });
    fireEvent.change(await screen.findByLabelText('Title'), { target: { value: 'Half-typed' } });
    updated = '2026-12-02T10:00:00Z';
    const reads = () => calls.filter((call) => call.path === '/api/imports/j1').length;
    const before = reads();
    reconnect();
    await waitFor(() => expect(reads()).toBe(before + 1));
    await act(async () => undefined);
    expect(screen.getByLabelText('Title')).toHaveValue('Half-typed');
  });

  it('asks for nothing more while it keeps answering', async () => {
    const { calls } = open('/?view=list', {
      'GET /api/recipes': () => [200, []],
      'GET /api/variants': () => [200, []],
      'GET /api/tags': () => [200, []],
      'GET /api/settings/shelves': () => [200, { order: [], hidden: [] }],
    });
    await screen.findByText('No recipes yet.');
    const before = calls.length;
    act(() => reportReachable(true));
    await act(async () => undefined);
    expect(calls).toHaveLength(before);
  });
});
