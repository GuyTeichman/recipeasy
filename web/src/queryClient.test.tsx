import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { createQueryClient, shouldRetry } from './queryClient';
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
    // The recipe once; the backup banner's status (also a 404 here) is a request of its own.
    const asked = requestedUrls(fetchMock).map((url) => url.pathname);
    expect(asked.filter((path) => path !== '/api/backup/status')).toEqual([
      '/api/recipes/missing/view',
    ]);
    expect(asked.filter((path) => path === '/api/backup/status')).toHaveLength(1);
  });
});
