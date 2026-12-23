import { QueryClient } from '@tanstack/react-query';
import { apiError } from './api/errors';
import { isOffline, onConnectionChange } from './offline/connection';

/** Failed attempts retried after the first, for a server error or a network failure. */
export const MAX_RETRIES = 2;

/**
 * Whether to retry a failed query. A 4xx answer (not found, a refused scale) will not change on a
 * retry, so it fails at once; a 5xx or a network error (no status) may be passing, so it is retried,
 * unless the app is offline: what the offline copy lacks will not appear on a retry.
 */
export function shouldRetry(failureCount: number, error: unknown): boolean {
  const { status } = apiError(error);
  if (status !== undefined && status < 500) return false;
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

/** How long to leave between two rounds of reading everything again. */
export const RECONNECT_GAP_MS = 10_000;

/**
 * Read everything again once the server answers after being out of reach: what is on screen may be
 * the offline copy, and nothing else says so once the banner is gone. What is not on screen is read
 * when next shown. An open form keeps what is typed. At most every RECONNECT_GAP_MS: with one request
 * failing among others that are answered, each round would otherwise start the next at once. Returns
 * a function that stops it.
 */
export function refetchOnReconnect(client: QueryClient): () => void {
  let wasOffline = isOffline();
  let last = -Infinity;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const readAgain = () => {
    last = Date.now();
    void client.invalidateQueries();
  };
  const unsubscribe = onConnectionChange(() => {
    const offline = isOffline();
    if (offline) clearTimeout(timer);
    else if (wasOffline) {
      const wait = last + RECONNECT_GAP_MS - Date.now();
      if (wait <= 0) readAgain();
      else timer = setTimeout(readAgain, wait);
    }
    wasOffline = offline;
  });
  return () => {
    unsubscribe();
    clearTimeout(timer);
  };
}
