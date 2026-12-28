import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render } from '@testing-library/react';
import { createMemoryRouter } from 'react-router';
// The same RouterProvider as main.tsx, so a navigation's `flushSync` behaves as in the built app.
import { RouterProvider } from 'react-router/dom';
import { vi } from 'vitest';
import { routes } from '../routes';

/**
 * Render the app's routes at `path`. The default query client fails fast instead of retrying; pass
 * `createQueryClient()` (../queryClient) to test with the app's real defaults.
 */
export function renderApp(
  path = '/',
  queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } }),
) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  // The router too, for a test that reads its location or goes back.
  return Object.assign(
    render(
      <QueryClientProvider client={queryClient}>
        <RouterProvider router={router} />
      </QueryClientProvider>,
    ),
    { router },
  );
}

/** Stub `fetch` to answer every request with this status and JSON body; returns the mock to inspect calls. */
export function stubFetch(status: number, body: unknown) {
  const fetchMock = vi.fn<typeof fetch>(async () => Response.json(body, { status }));
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

/**
 * Stub `fetch` with a handler that answers by URL: it gets the parsed URL and returns [status, body].
 * Returns the mock; `requestedUrls(mock)` lists what was asked for.
 */
export function stubApi(answer: (url: URL) => [number, unknown]) {
  const fetchMock = vi.fn<typeof fetch>(async (input) => {
    const [status, body] = answer(new URL(String(input), 'http://app.test'));
    return Response.json(body, { status });
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

/**
 * An API handler that answers every recipe's variant list with none (the recipe page lists them in
 * its switcher), and passes everything else to `answer`.
 */
export function withoutVariants(answer: (url: URL) => [number, unknown]) {
  return (url: URL): [number, unknown] =>
    /^\/api\/recipes\/[^/]+\/variants$/.test(url.pathname) ? [200, []] : answer(url);
}

/**
 * The URLs a fetch mock was called with, parsed, leaving out the backup status that the layout's
 * banner asks for on every page: a page's own requests are what its tests check.
 */
export function requestedUrls(fetchMock: ReturnType<typeof stubApi>): URL[] {
  return fetchMock.mock.calls
    .map(([input]) => new URL(String(input), 'http://app.test'))
    .filter((url) => url.pathname !== BACKUP_STATUS);
}

const BACKUP_STATUS = '/api/backup/status';
