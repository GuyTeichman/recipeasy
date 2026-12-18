import { onlineManager } from '@tanstack/react-query';
import { screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { reportReachable, resetConnection } from './offline/connection';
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
