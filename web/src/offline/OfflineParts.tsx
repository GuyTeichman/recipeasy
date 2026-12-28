import { useCanWrite } from '../auth/session';
import { type ReactNode, useEffect, useState } from 'react';
import { Link } from 'react-router';
import { useOffline } from './connection';
import { savedAgo } from './policy';
import { useOfflineState } from './store';
import { editorOpened } from './update';

/** Shown under the header while the server is out of reach: what the cook sees and what is off. */
export function OfflineBanner() {
  return useOffline() ? <OfflineNotice /> : null;
}

function OfflineNotice() {
  const { syncedAt, storageFull } = useOfflineState();
  // The time the banner appeared: the copy's age then is what it says, without ticking.
  const [shownAt] = useState(Date.now);
  return (
    <p className="offline-banner" role="status">
      <strong>Offline.</strong>{' '}
      {syncedAt === null
        ? 'Nothing is saved on this device yet: only what is already open will show.'
        : `Showing the copy saved on this device ${savedAgo(syncedAt, shownAt)}.`}{' '}
      {storageFull && 'Storage ran out, so some recipes or photos are missing. '}A recipe written or
      edited now is kept as a draft on this device, to upload later.
    </p>
  );
}

/**
 * An editor, read-only while offline: every field and button inside is disabled (nothing could be
 * saved), but the page stays, so what the cook typed is still there when the connection is back.
 * An app update does not reload the page under it either.
 */
export function OfflineLock({ children }: { children: ReactNode }) {
  const offline = useOffline();
  // A new version waits for the editor to close before reloading the page (./update.ts).
  useEffect(() => editorOpened(), []);
  return (
    <>
      {offline && (
        <p className="offline-lock-note notice notice-info" role="status">
          Editing is off while offline: nothing can be saved until the connection is back.
        </p>
      )}
      <fieldset className="offline-lock" disabled={offline}>
        {children}
      </fieldset>
    </>
  );
}

/** A link into an editor; offline, the same text, greyed out and explained, going nowhere. */
export function EditLink({
  to,
  className,
  children,
  draftable = false,
}: {
  to: string;
  className?: string;
  children: ReactNode;
  /** Offline, it still goes: to a draft on this device (a recipe's own editors, #106). */
  draftable?: boolean;
}) {
  const offline = useOffline();
  const writable = useCanWrite();
  // A reader (#47) can't change anything: no link to an editor at all.
  if (!writable) return null;
  if (!offline || draftable) {
    return (
      <Link to={to} className={className}>
        {children}
      </Link>
    );
  }
  return (
    <span
      className={[className, 'link-disabled'].filter(Boolean).join(' ')}
      aria-disabled="true"
      title="Editing needs a connection"
    >
      {children}
    </span>
  );
}
