import { QueryClient } from '@tanstack/react-query';
import { isOffline } from './offline/connection';

/** Failed attempts retried after the first, for a server error or a network failure. */
export const MAX_RETRIES = 2;

/**
 * Whether to retry a failed query. A 4xx answer (not found, a refused scale) will not change on a
 * retry, so it fails at once; a 5xx or a network error (no status) may be passing, so it is retried,
 * unless the app is offline: what the offline copy lacks will not appear on a retry.
 */
export function shouldRetry(failureCount: number, error: unknown): boolean {
  const status = (error as { status?: unknown } | null)?.status;
  if (typeof status === 'number' && status < 500) return false;
  if (isOffline()) return false;
  return failureCount < MAX_RETRIES;
}

/** The app's query client and its defaults; tests use it to check what the app really does. */
export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      // "always": ask even when the browser says it is offline, since the service worker answers
      // from the offline copy. TanStack's default would pause the request and show "Loading" forever.
      queries: { retry: shouldRetry, networkMode: 'always' },
      // A save attempted offline fails with its usual message instead of waiting unseen.
      mutations: { networkMode: 'always' },
    },
  });
}
