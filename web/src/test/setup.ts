import '@testing-library/jest-dom/vitest';
import 'fake-indexeddb/auto';
import { cleanup, configure } from '@testing-library/react';
import { afterEach, vi } from 'vitest';
import { resetSession } from '../auth/session';
import { closeDrafts, DRAFTS_DB } from '../drafts/store';
import { resetConnection } from '../offline/connection';
import { forgetChoices } from '../import-review/choices';
import { reloadOfflineState } from '../offline/store';

// How long findBy… and waitFor wait: the default second is short for a page that refetches and navigates on a busy
// machine. Under Vitest's own 5 s limit, so a real miss still says what it was waiting for.
configure({ asyncUtilTimeout: 3000 });

afterEach(async () => {
  cleanup();
  // Each test starts with no drafts on the device.
  await closeDrafts();
  await new Promise((done) => {
    const request = indexedDB.deleteDatabase(DRAFTS_DB);
    request.onsuccess = request.onerror = request.onblocked = done;
  });
  vi.unstubAllGlobals();
  // Each test starts online, with no recent pages.
  resetConnection();
  localStorage.removeItem('recipeasy.offline');
  // Each test starts in the default view, with no recent lucky picks (#285).
  localStorage.removeItem('recipeasy.recipesView');
  localStorage.removeItem('recipeasy.luckyRecent');
  // Each test starts with the backup notice not hidden (#382).
  localStorage.removeItem('recipeasy.backupNoticeHidden');
  // Nor any recently opened recipes (#392).
  localStorage.removeItem('recipeasy.recentlyOpened');
  reloadOfflineState();
  // Nor any choices made for a variant in review (#323).
  forgetChoices();
  // Each test starts on a device that never signed in: no accounts, as before #47.
  resetSession();
});
