import { useSyncExternalStore } from 'react';
import { isGatewayError, OFFLINE_HEADER } from './swFetch';

/**
 * Whether the app can reach its server. The browser's online flag is not enough: a phone away from
 * home has the internet but not the home server, so what counts is how the last API request went.
 */

let reachable = true;
const listeners = new Set<() => void>();

function emit() {
  for (const listener of listeners) listener();
}

const browserOnline = () => typeof navigator === 'undefined' || navigator.onLine !== false;

/** True when the server cannot be reached: the device is offline, or the last request failed. */
export function isOffline(): boolean {
  return !browserOnline() || !reachable;
}

/** Record how a request to the server went. */
export function reportReachable(ok: boolean) {
  if (ok === reachable) return;
  reachable = ok;
  emit();
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  window.addEventListener('online', listener);
  window.addEventListener('offline', listener);
  return () => {
    listeners.delete(listener);
    window.removeEventListener('online', listener);
    window.removeEventListener('offline', listener);
  };
}

/** Subscribe to changes of `isOffline()` (outside React). */
export function onConnectionChange(listener: () => void): () => void {
  return subscribe(listener);
}

/** Whether the app is offline, kept current. */
export function useOffline(): boolean {
  return useSyncExternalStore(subscribe, isOffline);
}

/** How often, while the server is out of reach, to ask whether it is back. */
export const PROBE_INTERVAL_MS = 30_000;

/**
 * While the app is offline, ask the server every PROBE_INTERVAL_MS whether it is back, and at once
 * when the browser comes back online. `probe` is a request whose answer the fetch observer reads.
 * Runs with or without a service worker: one failed request must not lock the editors for good.
 * Returns a function that stops it.
 */
export function watchReachability(probe: () => Promise<unknown>): () => void {
  let timer: ReturnType<typeof setInterval> | undefined;
  const ask = () => {
    if (browserOnline()) void probe().catch(() => undefined);
  };
  const changed = () => {
    const offline = isOffline();
    if (offline && timer === undefined) timer = setInterval(ask, PROBE_INTERVAL_MS);
    if (!offline && timer !== undefined) {
      clearInterval(timer);
      timer = undefined;
    }
  };
  const unsubscribe = subscribe(changed);
  window.addEventListener('online', ask);
  changed();
  return () => {
    unsubscribe();
    window.removeEventListener('online', ask);
    clearInterval(timer);
  };
}

/** Back to reachable, for tests. */
export function resetConnection() {
  reachable = true;
  emit();
}

interface FetchHooks {
  /** A change was saved to the server (a successful POST, PUT, PATCH or DELETE). */
  onChange: () => void;
}

/** Asks the server whether it is there; `observeFetch` reads the answer. */
export const askServer = (target: { fetch: typeof fetch }) =>
  target.fetch('/api/health', { cache: 'no-store' });

// Requests are numbered as they are sent; this is the last one sent of those that failed.
let sent = 0;
let lastFailed = 0;

const isApi = (url: URL) => url.origin === location.origin && /^\/api(\/|$)/.test(url.pathname);

/**
 * Wrap `fetch` so every API request tells the connection state how it went: an answer from the
 * offline copy (marked by the service worker), a network error or a proxy's word that the server is
 * down means offline, any other answer means the server was reached. But not an answer to a request
 * sent before one that failed: it may be from before the server went, so the server is asked anew.
 * A saved change is reported too, so the offline copy can follow it.
 */
export function observeFetch(target: { fetch: typeof fetch }, hooks: FetchHooks) {
  const original = target.fetch.bind(target);
  // The question late answers have asked and not had answered yet, by its number: they share it, unless
  // a request failed since it was sent, as its answer then says nothing new.
  let asked = 0;
  const askOnce = () => {
    if (asked > lastFailed) return;
    const answer = askServer(target);
    const number = (asked = sent);
    void answer
      .catch(() => undefined)
      .finally(() => {
        if (asked === number) asked = 0;
      });
  };
  target.fetch = async (input, init) => {
    // Not `new Request(input, init)`: that would take the body of a Request passed in.
    const url = new URL(input instanceof Request ? input.url : String(input), location.href);
    const method = (
      init?.method ?? (input instanceof Request ? input.method : 'GET')
    ).toUpperCase();
    if (!isApi(url)) return original(input, init);
    const number = ++sent;
    const failed = () => {
      lastFailed = Math.max(lastFailed, number);
      reportReachable(false);
    };
    try {
      const response = await original(input, init);
      const fromCopy = response.headers.has(OFFLINE_HEADER);
      if (fromCopy || isGatewayError(response)) failed();
      else if (number > lastFailed) reportReachable(true);
      else if (isOffline()) askOnce();
      if (!fromCopy && response.ok && method !== 'GET' && method !== 'HEAD') {
        hooks.onChange();
      }
      return response;
    } catch (error) {
      // An abort is the caller's choice, not a sign of the network.
      if (!(error instanceof DOMException && error.name === 'AbortError')) failed();
      throw error;
    }
  };
}
