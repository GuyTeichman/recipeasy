import { QueryClient } from '@tanstack/react-query';
import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { renderApp, stubFetch } from '../test/render';

describe('home page server status', () => {
  it('asks the backend health endpoint and reports connected when it says ok', async () => {
    const fetchMock = stubFetch(200, { status: 'ok' });
    renderApp('/');
    expect(await screen.findByText('Server: connected')).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/health',
      expect.objectContaining({ method: 'GET' }),
    );
  });

  it('reports unreachable when the request fails, e.g. the dev proxy cannot reach the backend', async () => {
    stubFetch(502, { detail: 'Bad Gateway' });
    renderApp('/');
    expect(await screen.findByText('Server: unreachable')).toBeInTheDocument();
  });

  it('treats any non-2xx answer as a failure, whatever its body says', async () => {
    // The generated client must throw on an error status rather than hand the body back as data.
    stubFetch(500, { status: 'ok' });
    renderApp('/');
    expect(await screen.findByText('Server: unreachable')).toBeInTheDocument();
  });

  it('reports unreachable when the server answers but not with ok', async () => {
    stubFetch(200, { status: 'starting' });
    renderApp('/');
    expect(await screen.findByText('Server: unreachable')).toBeInTheDocument();
  });

  it('gives up on the first failure instead of retrying, even with retries on by default', async () => {
    // The app's client retries failed queries 3 times with backoff (~7 s); a status badge should not wait that long.
    const fetchMock = stubFetch(502, { detail: 'Bad Gateway' });
    renderApp('/', new QueryClient());
    expect(await screen.findByText('Server: unreachable')).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it('shows checking while the request is in flight', () => {
    stubFetch(200, { status: 'ok' });
    renderApp('/');
    expect(screen.getByText('Server: checking…')).toBeInTheDocument();
  });
});
