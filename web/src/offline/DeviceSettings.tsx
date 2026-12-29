import { type ReactNode, type RefObject, useEffect, useId, useRef, useState } from 'react';
import { useListOfflinePhotos } from '../api/generated/recipeasy';
import { formatBytes } from '../backup/banner';
import { SettingsGroup, SettingsRow } from '../pages/SettingsParts';
import { plural } from '../text';
import { useOffline } from './connection';
import { offlineCopyKept, saveForOfflineNow } from './controller';
import {
  browserDevice,
  FREE_MARGIN_BYTES,
  freeSpace,
  knowsConnectionType,
  onMobileData,
  questionBeforeKeeping,
} from './deviceChecks';
import { RECENT_LIMIT, savedAgo } from './policy';
import type { WaitReason } from './photos';
import {
  keepPhotosOffline,
  pausePhotos,
  type PhotoProgress,
  photosOnWifiOnly,
  photoStoreStarted,
  resumePhotos,
  retryPhotos,
  useKeptPhotos,
} from './photoStore';
import { useOfflineState } from './store';

/**
 * Settings' *This device* group (#412): what this device keeps for reading offline. Per device,
 * never saved to the server, so owners and readers alike choose for their own phone or computer.
 */
export function ThisDevice() {
  return (
    <SettingsGroup id="device" title="This device">
      {/* Without a service worker (plain http) there is no store to keep photos in. */}
      {photoStoreStarted() && <KeptPhotosRow />}
      <OfflineCopyRow />
    </SettingsGroup>
  );
}

/** The offline copy's age, and Save for offline now, as in the header's gear menu (#388). */
function OfflineCopyRow() {
  const offline = useOffline();
  const { syncedAt } = useOfflineState();
  // The age as it is when the page opened or the copy was last saved here, without ticking.
  const [now, setNow] = useState(Date.now);
  const [save, setSave] = useState<'saving' | 'saved' | 'full' | 'failed' | null>(null);
  const kept = offlineCopyKept();

  const saveNow = async () => {
    setSave('saving');
    const outcome = await saveForOfflineNow();
    setNow(Date.now());
    setSave(outcome);
  };

  return (
    <SettingsRow
      headingId="offline-copy-heading"
      name="Offline copy"
      line={
        <p className="muted">
          {!kept
            ? 'Not kept on this device: a browser keeps one only when the app is opened over https.'
            : `Every recipe is kept on this device for reading offline. ${
                syncedAt === null ? 'Not saved yet.' : `Last saved ${savedAgo(syncedAt, now)}.`
              }`}
        </p>
      }
      control={
        kept ? (
          <>
            <button
              type="button"
              className="button"
              disabled={offline || save === 'saving'}
              onClick={() => void saveNow()}
            >
              Save for offline now
            </button>
            {offline && <p className="muted">Needs a connection</p>}
          </>
        ) : undefined
      }
    >
      {/* Always mounted: a live region added together with its text is often not announced. */}
      <p role="status" className="live-status">
        {save === 'saving'
          ? 'Saving for offline…'
          : save === 'saved'
            ? 'Saved for offline.'
            : save === 'full'
              ? 'Storage ran out, so some recipes or photos are not saved for offline.'
              : save === 'failed'
                ? 'Could not save for offline: check the connection, then try again.'
                : ''}
      </p>
    </SettingsRow>
  );
}

/** "131 of 342 photos (82 of 214 MB)". */
const ofTotal = ({ kept, total, keptBytes, totalBytes }: PhotoProgress) =>
  `${kept} of ${plural(total, 'photo')} (${formatBytes(keptBytes)} of ${formatBytes(totalBytes)})`;

const WAITING: Record<WaitReason, string> = {
  'mobile-data': 'Waiting for Wi-Fi',
  'data-saver': 'Waiting: Data Saver is on in this browser',
  'low-storage': `Waiting: this device has less than ${formatBytes(FREE_MARGIN_BYTES)} free, kept for drafts`,
  'copy-full': 'Waiting: storage ran out for the recipes themselves, which come first',
};

/** How the photo store stands, in words, while the setting is on. */
function statusText(progress: PhotoProgress, offline: boolean): string {
  const { status, kept, total, keptBytes } = progress;
  switch (status) {
    case 'off':
      return '';
    case 'idle':
      return offline
        ? 'The photos kept here are checked again once the server can be reached.'
        : 'Checking the photos…';
    case 'filling':
      return total === 0 ? 'Checking the photos…' : `Downloading ${ofTotal(progress)}…`;
    case 'done':
      return kept === total
        ? `All ${plural(total, 'photo')} are on this device (${formatBytes(keptBytes)}).`
        : `${ofTotal(progress)} are on this device. The others could not be downloaded; ` +
            'the next refresh tries again.';
    case 'paused':
      return `Paused at ${ofTotal(progress)}.`;
    case 'waiting': {
      const reason = WAITING[progress.waiting ?? 'mobile-data'];
      const left = total - kept;
      return left > 0 ? `${reason} (${plural(left, 'new photo')}).` : `${reason}.`;
    }
    case 'full':
      return (
        `This device ran out of room after ${ofTotal(progress)}. Free some space and try ` +
        'again, or turn this off to free what it took.'
      );
    case 'failed':
      // Neutral: the server out of reach, signed out, an answer that was not a photo all end here.
      return total === 0
        ? 'Stopped: the photos could not be checked. Try again later.'
        : `Stopped at ${ofTotal(progress)}: some photos could not be downloaded. Try again later.`;
  }
}

/**
 * Photos offline (#412): keep every dish and step photo of the library on this device. The size is
 * in view before the switch is turned on; it asks first only when they would take most of the free
 * space, or the device is on mobile data. Then how far the download has got, with Pause or Try
 * again, and what turning it off frees.
 */
function KeptPhotosRow() {
  const { setting, progress } = useKeptPhotos();
  const offline = useOffline();
  // The size before turning on; once on, the store's own count says it.
  const list = useListOfflinePhotos({ query: { enabled: !setting.on && !offline } });
  const [device] = useState(browserDevice);
  const hintId = useId();
  const [free, setFree] = useState<number | null>(null);
  // What turning off did.
  const [said, setSaid] = useState<string | null>(null);
  // Where focus goes once a button the cook pressed goes away with the state it belonged to.
  const statusRef = useRef<HTMLParagraphElement>(null);

  useEffect(() => {
    let live = true;
    void freeSpace(device).then((bytes) => {
      if (live) setFree(bytes);
    });
    return () => {
      live = false;
    };
  }, [device, progress.status]);

  const connection = device.connection();
  const turnOn = () => {
    setSaid(null);
    // Unknown while the list loads, failed or offline: then only mobile data is asked about, and
    // the download's own checks (free space, Wi-Fi only) do the rest.
    const size =
      list.data === undefined
        ? null
        : { count: list.data.photos.length, bytes: list.data.total_bytes };
    const question = questionBeforeKeeping(size, {
      free,
      // With Wi-Fi only, nothing downloads on mobile data: nothing to ask.
      mobileData: onMobileData(connection) && !setting.wifiOnly,
    });
    if (question !== null && !window.confirm(question)) return;
    // Ask the browser not to clear what the app keeps under storage pressure; it may say no.
    void Promise.resolve(navigator.storage?.persist?.()).catch(() => undefined);
    // Not waited for: it settles only once the whole download ends; the row follows its progress.
    void keepPhotosOffline(true).catch((error: unknown) => console.error('Offline photos:', error));
  };
  const turnOff = async () => {
    setSaid(null);
    try {
      const freed = await keepPhotosOffline(false);
      setSaid(
        typeof freed === 'number' && freed > 0
          ? `Turned off: deleted the photos, freeing ${formatBytes(freed)}.`
          : 'Turned off.',
      );
    } catch {
      // Counting what they weighed failed; the store is deleted and the setting off all the same.
      setSaid('Turned off.');
    }
  };

  const on = setting.on;
  const status = statusText(progress, offline);
  const full = progress.status === 'full';
  let line: ReactNode;
  if (!on) {
    const dish = list.data?.photos.filter((photo) => photo.kind === 'dish').length ?? 0;
    const size =
      list.data !== undefined
        ? ` ${plural(list.data.photos.length, 'photo')} (${dish} dish, ` +
          `${list.data.photos.length - dish} step), ${formatBytes(list.data.total_bytes)}` +
          (free === null ? '.' : `; ${formatBytes(free)} free for this app.`)
        : offline
          ? ' Their size shows once the server can be reached.'
          : '';
    line = (
      <>
        <p className="muted">
          Keep every recipe&rsquo;s photos and step photos on this device, so they show with no
          connection.{size}
        </p>
        <p className="muted">
          While this is off, photos show offline only for the {RECENT_LIMIT} recipes opened last.
        </p>
      </>
    );
  } else {
    line = (
      <p className="muted">
        Every recipe&rsquo;s photos and step photos are kept on this device, so they show with no
        connection.
        {progress.keptBytes > 0 &&
          ` Turning this off deletes them and frees ${formatBytes(progress.keptBytes)}.`}
      </p>
    );
  }

  return (
    <SettingsRow
      headingId="kept-photos-heading"
      name="Photos offline"
      line={line}
      control={
        <>
          <label className="settings-choice">
            <input
              type="checkbox"
              checked={on}
              onChange={(event) => {
                if (event.currentTarget.checked) turnOn();
                else void turnOff();
              }}
            />{' '}
            Keep every photo on this device
          </label>
          <label className="settings-choice">
            <input
              type="checkbox"
              checked={setting.wifiOnly}
              aria-describedby={hintId}
              onChange={(event) => void photosOnWifiOnly(event.currentTarget.checked)}
            />{' '}
            Download on Wi-Fi only
          </label>
          <p id={hintId} className="muted kept-photos-hint">
            {knowsConnectionType(connection)
              ? 'With this on, photos wait while this device is on mobile data.'
              : 'This browser can’t tell Wi-Fi from mobile data, so photos download on any connection.'}
          </p>
        </>
      }
    >
      {on && progress.status === 'filling' && progress.totalBytes > 0 && (
        <progress
          className="kept-photos-progress"
          aria-label="Photos downloaded"
          max={progress.totalBytes}
          value={progress.keptBytes}
        />
      )}
      {/* Always mounted: a live region added together with its text is often not announced. */}
      <p
        ref={statusRef}
        // Focus lands here once Try again or Turn off and free goes away with its state.
        tabIndex={-1}
        role="status"
        className={full ? 'live-status notice notice-warning' : 'live-status'}
      >
        {on ? status : (said ?? '')}
      </p>
      {on && (
        <KeptPhotosActions
          progress={progress}
          paused={setting.paused}
          offline={offline}
          statusRef={statusRef}
          onTurnOff={() => void turnOff()}
        />
      )}
    </SettingsRow>
  );
}

/**
 * Pause or Resume (one button, so focus stays on it as its label changes), and Try again or Turn
 * off and free, as the store stands. Those two go away with the state they answer: focus moves to
 * the status line, which then says what happened.
 */
function KeptPhotosActions({
  progress,
  paused,
  offline,
  statusRef,
  onTurnOff,
}: {
  progress: PhotoProgress;
  paused: boolean;
  offline: boolean;
  statusRef: RefObject<HTMLParagraphElement | null>;
  onTurnOff: () => void;
}) {
  const { status } = progress;
  const then = (action: () => void) => () => {
    action();
    statusRef.current?.focus();
  };
  const pauseOrResume = status === 'filling' || status === 'paused';
  const retry = status === 'full' || status === 'failed';
  if (!pauseOrResume && !retry) return null;
  return (
    <div className="kept-photos-actions">
      {pauseOrResume && (
        <button
          type="button"
          className="button"
          // Resuming needs the server; pausing never does.
          disabled={paused && offline}
          onClick={paused ? () => void resumePhotos() : pausePhotos}
        >
          {paused ? 'Resume' : 'Pause'}
        </button>
      )}
      {retry && (
        <button
          type="button"
          className="button"
          disabled={offline}
          onClick={then(() => void retryPhotos())}
        >
          Try again
        </button>
      )}
      {status === 'full' && (
        <button type="button" className="button danger" onClick={then(onTurnOff)}>
          Turn off and free {formatBytes(progress.keptBytes)}
        </button>
      )}
    </div>
  );
}
