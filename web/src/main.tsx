import { QueryClientProvider } from '@tanstack/react-query';
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { createBrowserRouter, RouterProvider } from 'react-router';
import { registerSW } from 'virtual:pwa-register';
import './index.css';
import { observeFetch } from './offline/connection';
import { noteChanged, startOffline } from './offline/controller';
import { OFFLINE_CACHE } from './offline/swFetch';
import { createQueryClient } from './queryClient';
import { readUnitPreference } from './recipe/useUnitPreference';
import { routes } from './routes';

// Every API request reports whether the server answered; a saved change refreshes the offline copy.
observeFetch(window, { onChange: noteChanged });

// The service worker (src/sw.ts) holds the app shell and answers the API from the offline copy.
// "autoUpdate": a new version takes over at once and the page reloads into it, so no old version
// lingers. Without service workers (plain http on the home network) there is no offline copy, and
// the dev server has no worker either.
if (import.meta.env.PROD && 'serviceWorker' in navigator && 'caches' in window) {
  registerSW({ immediate: true });
  // Ask the browser not to clear the copy under storage pressure; it may still say no.
  void navigator.storage?.persist?.();
  startOffline({
    fetch: (url) => fetch(url),
    openCache: () => caches.open(OFFLINE_CACHE),
    units: readUnitPreference,
    now: Date.now,
  });
}

const queryClient = createQueryClient();
const router = createBrowserRouter(routes);

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  </StrictMode>,
);
