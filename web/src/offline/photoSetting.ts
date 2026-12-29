import { useSyncExternalStore } from 'react';

/**
 * Whether this device keeps every photo of the library for offline use (#412), and where its photo
 * store stands: paused by the cook, or out of storage; and whether it downloads on Wi-Fi only. Kept on this device only, under its own key,
 * apart from the offline copy's bookkeeping: signing out deletes the photos but not this choice, so
 * they download again after the next sign-in.
 */
export const PHOTO_SETTING_KEY = 'recipeasy.offlinePhotos';
const FORMAT = 1;

export interface PhotoSetting {
  on: boolean;
  /** The cook paused the download; it stays paused across visits until resumed. */
  paused: boolean;
  /**
   * The library's size in bytes when storage ran out, or null. No automatic refresh tries again
   * until the library is smaller than that, or the cook asks: else every visit would hit the wall.
   */
  fullAtBytes: number | null;
  /**
   * Download only off mobile data. Followed only where the browser says which connection it is on
   * (Chrome on Android); elsewhere photos download on any connection. Absent from a value stored
   * before it: off.
   */
  wifiOnly: boolean;
}

export const PHOTOS_OFF: PhotoSetting = {
  on: false,
  paused: false,
  fullAtBytes: null,
  wifiOnly: false,
};

/** The stored setting; anything unreadable, or from a newer format, means off. */
export function parsePhotoSetting(raw: string | null): PhotoSetting {
  let value: unknown;
  try {
    value = raw === null ? null : JSON.parse(raw);
  } catch {
    return PHOTOS_OFF;
  }
  if (typeof value !== 'object' || value === null) return PHOTOS_OFF;
  const stored = value as Record<string, unknown>;
  if (stored.format !== FORMAT || typeof stored.on !== 'boolean') return PHOTOS_OFF;
  const full = stored.fullAtBytes;
  return {
    on: stored.on,
    paused: stored.paused === true,
    fullAtBytes: typeof full === 'number' && Number.isFinite(full) && full >= 0 ? full : null,
    wifiOnly: stored.wifiOnly === true,
  };
}

/** The stored setting; null when storage cannot be read (disabled, private mode). */
function read(): PhotoSetting | null {
  try {
    return parsePhotoSetting(localStorage.getItem(PHOTO_SETTING_KEY));
  } catch {
    return null;
  }
}

let current = read() ?? PHOTOS_OFF;
const listeners = new Set<() => void>();

export function getPhotoSetting(): PhotoSetting {
  return current;
}

/** Apply a change, store it and tell the subscribers. */
export function updatePhotoSetting(change: (setting: PhotoSetting) => PhotoSetting) {
  const next = change(current);
  if (next === current) return;
  current = next;
  try {
    localStorage.setItem(PHOTO_SETTING_KEY, JSON.stringify({ format: FORMAT, ...next }));
  } catch {
    // Not remembered across visits, but still applied for this one.
  }
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function usePhotoSetting(): PhotoSetting {
  return useSyncExternalStore(subscribe, getPhotoSetting);
}

/**
 * Read the stored setting again: another tab may have changed it unseen (this one was frozen in the
 * back/forward cache), and tests set localStorage first. Unreadable storage keeps what this tab has.
 */
export function reloadPhotoSetting() {
  const stored = read();
  if (stored === null || JSON.stringify(stored) === JSON.stringify(current)) return;
  current = stored;
  for (const listener of listeners) listener();
}

/**
 * Follow the setting as this app's other tabs and windows change it (they share localStorage):
 * this tab's copy is read again, then `changed` is told, so a store turned off there stops here.
 */
export function followPhotoSettingInOtherTabs(changed: () => void): () => void {
  const listener = (event: StorageEvent) => {
    // A null key: the other tab cleared all of storage.
    if (event.key !== PHOTO_SETTING_KEY && event.key !== null) return;
    reloadPhotoSetting();
    changed();
  };
  window.addEventListener('storage', listener);
  return () => window.removeEventListener('storage', listener);
}
