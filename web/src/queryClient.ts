import { QueryClient } from '@tanstack/react-query';

/** Failed attempts retried after the first, for a server error or a network failure. */
export const MAX_RETRIES = 2;

/**
 * Whether to retry a failed query. A 4xx answer (not found, a refused scale) will not change on a
 * retry, so it fails at once; a 5xx or a network error (no status) may be passing, so it is retried.
 */
export function shouldRetry(failureCount: number, error: unknown): boolean {
  const status = (error as { status?: unknown } | null)?.status;
  if (typeof status === 'number' && status < 500) return false;
  return failureCount < MAX_RETRIES;
}

/** The app's query client and its defaults; tests use it to check what the app really does. */
export function createQueryClient(): QueryClient {
  return new QueryClient({ defaultOptions: { queries: { retry: shouldRetry } } });
}
