import { useState } from 'react';
import { Link, useLocation } from 'react-router';
import { useOffline } from '../offline/connection';
import { backupBanner, backupBannerShort } from './banner';
import { canHide, hideForAWeek, isHidden, kind } from './hide';
import { useBackupStatus } from './useBackupStatus';

/** The pages it shows on (#382): the Recipes page, where the cook starts, and Settings, where it is fixed. */
const SHOWN_ON = new Set(['/', '/settings']);

/**
 * A warning while backups are not ok, linking to their settings: on the Recipes page and Settings
 * only, and not while offline, when nothing can be done about it.
 */
export function BackupBanner() {
  const { pathname } = useLocation();
  const offline = useOffline();
  const path = pathname.length > 1 ? pathname.replace(/\/+$/, '') : pathname;
  if (offline || !SHOWN_ON.has(path)) return null;
  return <BackupNotice />;
}

function BackupNotice() {
  const { data } = useBackupStatus();
  // Hidden on this visit at once, even where storage is off and the week can't be remembered: the
  // warning hidden, so a different one (a failure that starts meanwhile) still shows.
  const [hiddenKind, setHiddenKind] = useState<string | null>(null);
  // The week is checked as of the page's opening: a page left open does not change under the cook.
  const [openedAt] = useState(Date.now);
  const text = backupBanner(data);
  if (text === null || data === undefined) return null;
  const hiddenNow = canHide(data) && hiddenKind === kind(data);
  if (hiddenNow || isHidden(data, openedAt)) return null;
  const short = backupBannerShort(data);
  const hide = () => {
    hideForAWeek(data, Date.now());
    setHiddenKind(kind(data));
    // The button goes with the notice: the page's heading takes the focus rather than the page itself.
    const heading = document.querySelector<HTMLElement>('main h1');
    if (heading !== null) {
      if (!heading.hasAttribute('tabindex')) heading.tabIndex = -1;
      heading.focus();
    }
  };
  const full = (
    <>
      {text} <Link to="/settings#backups">Backup settings</Link>
    </>
  );
  return (
    <aside aria-label="Backups" className="backup-banner notice notice-error">
      {short === null ? (
        <p>{full}</p>
      ) : (
        <>
          {/* One of the two shows, by the screen's width (settings.css). */}
          <p className="backup-banner-wide">{full}</p>
          <p className="backup-banner-short">
            {short} <Link to="/settings#backups">Set up</Link>
          </p>
        </>
      )}
      {/* A failure (or no backup for two days) is never put off: it matters most. */}
      {canHide(data) && (
        <button type="button" className="backup-banner-hide" onClick={hide}>
          Hide for a week
        </button>
      )}
    </aside>
  );
}
