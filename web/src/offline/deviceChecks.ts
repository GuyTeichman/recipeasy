import { formatBytes } from '../backup/banner';
import { plural } from '../text';
import { getPhotoSetting } from './photoSetting';
import type { WaitReason } from './photos';

/**
 * What the device says about itself, for keeping every photo on it (#412): which connection it is
 * on, whether the browser asks to save data, and how much room is left. Browsers tell little: only
 * Chrome on Android (and ChromeOS) names the connection (`navigator.connection.type`); desktop
 * Chrome has Data Saver but no type, and Safari and Firefox have neither. What cannot be told
 * counts as allowed.
 */

/** Room the photos leave free, for drafts, whose photos matter more than the offline copy's. */
export const FREE_MARGIN_BYTES = 50_000_000;
/** How long to wait for the browser's storage estimate before going ahead without it. */
export const ESTIMATE_TIMEOUT_MS = 5_000;
/** Ask before keeping photos that would take more than this share of the free space. */
const LARGE_SHARE = 0.8;

/** The parts of the Network Information API read here; absent in most browsers. */
export interface NetworkInfo {
  type?: string;
  effectiveType?: string;
  saveData?: boolean;
}

export interface DeviceInfo {
  connection: () => NetworkInfo | undefined;
  estimate: (() => Promise<StorageEstimate>) | undefined;
  wifiOnly: () => boolean;
}

type Connection = NetworkInfo & EventTarget;

const browserConnection = (): Connection | undefined =>
  (navigator as Navigator & { connection?: Connection }).connection;

/** This browser, and the cook's Wi-Fi only choice. */
export function browserDevice(): DeviceInfo {
  const storage = typeof navigator === 'undefined' ? undefined : navigator.storage;
  return {
    connection: browserConnection,
    estimate: storage?.estimate === undefined ? undefined : () => storage.estimate(),
    wifiOnly: () => getPhotoSetting().wifiOnly,
  };
}

/** Whether the browser names the connection (Wi-Fi or mobile data), so Wi-Fi only can be followed. */
export function knowsConnectionType(connection: NetworkInfo | undefined): boolean {
  return typeof connection?.type === 'string';
}

export const onMobileData = (connection: NetworkInfo | undefined): boolean =>
  connection?.type === 'cellular';

/**
 * The free space the browser allows this app (its quota less what the app uses), or null when it
 * does not say, fails, or takes longer than ESTIMATE_TIMEOUT_MS: a check that never answered would
 * hold up turning the photos off and signing out, which wait for the fill to stop.
 */
export async function freeSpace(device: DeviceInfo): Promise<number | null> {
  if (device.estimate === undefined) return null;
  let timer: ReturnType<typeof setTimeout> | undefined;
  try {
    const estimate = await Promise.race([
      device.estimate(),
      new Promise<null>(
        (resolve) => (timer = setTimeout(() => resolve(null), ESTIMATE_TIMEOUT_MS)),
      ),
    ]);
    if (estimate?.quota === undefined || estimate.usage === undefined) return null;
    return estimate.quota - estimate.usage;
  } catch {
    return null;
  } finally {
    clearTimeout(timer);
  }
}

/**
 * Whether the photo store may download now, asked before every batch: null to go ahead, else why
 * it waits. On mobile data when the cook chose Wi-Fi only; while the browser asks to save data; and
 * with less than FREE_MARGIN_BYTES free.
 */
export async function mayDownloadPhotos(device: DeviceInfo): Promise<WaitReason | null> {
  const connection = device.connection();
  if (device.wifiOnly() && onMobileData(connection)) return 'mobile-data';
  if (connection?.saveData === true) return 'data-saver';
  const free = await freeSpace(device);
  if (free !== null && free < FREE_MARGIN_BYTES) return 'low-storage';
  return null;
}

/**
 * What to ask before turning the photos on, or null to start at once: only when they would take
 * more than 80% of the free space, or the device is on mobile data (and would download on it).
 */
export function questionBeforeKeeping(
  photos: { count: number; bytes: number },
  device: { free: number | null; mobileData: boolean },
): string | null {
  const reasons: string[] = [];
  if (device.free !== null && photos.bytes > device.free * LARGE_SHARE) {
    reasons.push(
      `They would take most of its free space (${formatBytes(device.free)}), which drafts need too.`,
    );
  }
  if (device.mobileData) {
    reasons.push('This device is on mobile data, and downloading them uses it.');
  }
  if (reasons.length === 0) return null;
  return [
    `Keep ${plural(photos.count, 'photo')} (${formatBytes(photos.bytes)}) on this device?`,
    ...reasons,
  ].join(' ');
}

/**
 * Call back when the network changes (the browser's `connection` change event, where there is
 * one); the caller adds the app's own reachability. Returns a function that stops it.
 */
export function onNetworkChange(changed: () => void): () => void {
  const connection = browserConnection();
  connection?.addEventListener?.('change', changed);
  return () => connection?.removeEventListener?.('change', changed);
}
