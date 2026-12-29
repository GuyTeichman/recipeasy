import { QueryClientProvider } from '@tanstack/react-query';
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { createBrowserRouter } from 'react-router';
import { RouterProvider } from 'react-router/dom';
import { registerSW } from 'virtual:pwa-register';
import { getSession } from './api/generated/recipeasy';
import { handleSessionChanges } from './auth/device';
import { followOtherTabs, setSession } from './auth/session';
import './index.css';
import { askToBeClaimed } from './offline/claim';
import {
  askServer,
  onConnectionChange,
  observeFetch,
  watchReachability,
} from './offline/connection';
import { mayFill, noteChanged, refreshOfflineNow, startOffline } from './offline/controller';
import {
  browserDevice,
  mayDownloadPhotos,
  onNetworkChange,
  waitMayHaveCleared,
} from './offline/deviceChecks';
import { followPhotoSettingInOtherTabs } from './offline/photoSetting';
import { resumeWhenAble, startPhotoStore } from './offline/photoStore';
import { OFFLINE_CACHE, PHOTO_CACHE } from './offline/swFetch';
import { reloadWhenSafe } from './offline/update';
import { createQueryClient, refetchOnReconnect } from './queryClient';
import { readUnitPreference } from './recipe/useUnitPreference';
import { routes } from './routes';

// Every API request reports whether the server answered; a saved change refreshes the offline copy.
observeFetch(window, { onChange: noteChanged });
// While the server is out of reach, ask now and then whether it is back (with or without a worker).
watchReachability(() => askServer(window));

// The service worker (src/sw.ts) holds the app shell and answers the API from the offline copy.
// "autoUpdate": a new version takes over at once and the page reloads into it, so no old version
// lingers; but not under an open editor, which would lose what was typed: it waits until it closes. Without service workers (plain http on the home network) there is no offline copy, and
// the dev server has no worker either.
if (import.meta.env.PROD && 'serviceWorker' in navigator && 'caches' in window) {
  registerSW({
    immediate: true,
    onNeedReload: () => reloadWhenSafe(() => window.location.reload()),
    // Only once registered: a page claimed before that would take a first install for an update,
    // and reload.
    onRegisteredSW: () => void askToBeClaimed(navigator.serviceWorker),
  });
  // Ask the browser not to clear the copy under storage pressure; it may still say no.
  void navigator.storage?.persist?.();
  // Every photo of the library, when the cook chose to keep them on this device (#412; off by default).
  const photos = startPhotoStore({
    fetch: (url, init) => fetch(url, init),
    openCache: () => caches.open(PHOTO_CACHE),
    deleteCache: () => caches.delete(PHOTO_CACHE),
    mayFill,
    // Wi-Fi only (where the browser tells), Data Saver, and 50 MB left free for drafts.
    mayDownload: (batchBytes) => mayDownloadPhotos(browserDevice(), batchBytes),
  });
  // Waiting for Wi-Fi, or stopped with the server out of reach: carry on once that changes.
  resumeWhenAble(
    photos,
    (changed) => {
      const stopNetwork = onNetworkChange(changed);
      const stopReach = onConnectionChange(changed);
      return () => {
        stopNetwork();
        stopReach();
      };
    },
    (reason) => waitMayHaveCleared(browserDevice(), reason),
  );
  // Turned off in another tab: stop here too, so this tab does not fill what that one deleted.
  followPhotoSettingInOtherTabs(() => {
    photos.changedElsewhere().catch((error: unknown) => console.error('Offline photos:', error));
  });
  startOffline({
    fetch: (url, init) => fetch(url, init),
    openCache: () => caches.open(OFFLINE_CACHE),
    units: readUnitPreference,
    now: Date.now,
    photos,
  });
}

const queryClient = createQueryClient();
refetchOnReconnect(queryClient);
// The RouterProvider from react-router/dom: only it honours a navigation's `flushSync`, which the
// shopping list relies on to remember a change before the next keypress (the plain one renders
// every navigation as a transition, and a quick second Remove was undone).
const router = createBrowserRouter(routes);

// Signing in or out, here or by the server's say-so (a 401), clears what the device holds of the
// server's data (#47, auth/device.ts). Then ask who is signed in; offline, the device keeps what it
// last knew, and the server still decides every request once it answers.
handleSessionChanges({
  clearQueries: () => queryClient.clear(),
  refreshOffline: refreshOfflineNow,
});
getSession().then(setSession, () => undefined);
followOtherTabs(() => void getSession().then(setSession, () => undefined));

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  </StrictMode>,
);
