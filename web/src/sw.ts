/// <reference lib="webworker" />
import { clientsClaim } from 'workbox-core';
import {
  cleanupOutdatedCaches,
  createHandlerBoundToURL,
  precacheAndRoute,
  type PrecacheEntry,
} from 'workbox-precaching';
import { NavigationRoute, registerRoute } from 'workbox-routing';
import { CLAIM_PAGES } from './offline/claim';
import { deleteOldCaches, isOfflinePath, networkThenCache, OFFLINE_CACHE } from './offline/swFetch';

declare const self: ServiceWorkerGlobalScope & {
  __WB_MANIFEST: (PrecacheEntry | string)[];
};

// A new version takes over at once (the page reloads into it, see main.tsx), so an old one never
// keeps serving a stale shell; outdated precaches are deleted.
void self.skipWaiting();
clientsClaim();
// A page that opened just as it did so was missed, and asks (offline/claim.ts).
self.addEventListener('message', (event) => {
  if (event.data === CLAIM_PAGES) event.waitUntil(self.clients.claim());
});
precacheAndRoute(self.__WB_MANIFEST);
cleanupOutdatedCaches();

// The app shell for every page, offline too. Backend paths (the API and FastAPI's schema and docs
// pages) never get the shell.
registerRoute(
  new NavigationRoute(createHandlerBoundToURL('index.html'), {
    denylist: [/^\/api(\/|$)/, /^\/(docs|redoc|openapi\.json)(\/|$)/],
  }),
);

// Recipes read from the server, or from the offline copy when it cannot be reached. Everything
// else (saves, imports, search, settings) goes straight to the network, untouched.
registerRoute(
  ({ url, request, sameOrigin }) =>
    sameOrigin && request.method === 'GET' && isOfflinePath(url.pathname),
  ({ request, event }) =>
    networkThenCache(request, {
      fetch: (r) => fetch(r),
      cache: () => caches.open(OFFLINE_CACHE),
      waitUntil: (work) => event.waitUntil(work),
    }),
);

// An offline copy of another version (swFetch.ts) goes once this worker takes over.
self.addEventListener('activate', (event) => event.waitUntil(deleteOldCaches(caches)));
