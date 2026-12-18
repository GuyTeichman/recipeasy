import '@testing-library/jest-dom/vitest';
import { cleanup } from '@testing-library/react';
import { afterEach, vi } from 'vitest';
import { resetConnection } from '../offline/connection';
import { reloadOfflineState } from '../offline/store';

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  // Each test starts online, with no pins or recent pages.
  resetConnection();
  localStorage.removeItem('recipeasy.offline');
  reloadOfflineState();
});
