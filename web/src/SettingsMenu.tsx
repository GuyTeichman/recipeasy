import { useState } from 'react';
import { useLocation, useNavigate } from 'react-router';
import type { ConfirmSignOut } from './auth/AccountSettings';
import { useSignOutHere } from './auth/useSignOutHere';
import { useSession } from './auth/session';
import { MenuButton, type MenuItem } from './recipe/Menu';
import { useOffline } from './offline/connection';
import { offlineCopyKept, saveForOfflineNow } from './offline/controller';
import { savedAgo } from './offline/policy';
import { useOfflineState } from './offline/store';

const NEEDS_CONNECTION = 'Needs a connection';

/** The header's gear. */
function GearIcon() {
  return (
    <svg
      className="gear-icon"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      <circle cx="12" cy="12" r="3" />
      <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09a1.65 1.65 0 0 0-1.08-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09a1.65 1.65 0 0 0 1.51-1.08 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" />
    </svg>
  );
}

/**
 * The gear at the header's end (#388): a small menu of Settings, Save for offline (refresh this
 * device's offline copy now, where it keeps one) and Sign out (once accounts exist). Signing out
 * while drafts here are not uploaded goes to Settings' Account row, which asks first. What a choice
 * did is said under the gear, until the next page.
 */
export function SettingsMenu() {
  const session = useSession();
  const offline = useOffline();
  const { syncedAt } = useOfflineState();
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const signOut = useSignOutHere();
  // A save for offline: on which page it was asked, and how it went (null while it runs).
  // The time the menu was last opened, which the copy's age is told from, without ticking.
  const [openedAt, setOpenedAt] = useState(Date.now);
  const [save, setSave] = useState<{
    on: string;
    outcome: 'saved' | 'full' | 'failed' | null;
  } | null>(null);
  const saving = save !== null && save.outcome === null;
  // Said on the page it was asked on.
  const said = save !== null && save.on === pathname ? save : null;

  // A sign-out that failed says why on the page it was asked on.
  const [signedOutOn, setSignedOutOn] = useState<string | null>(null);

  const saveNow = async () => {
    const on = pathname;
    setSave({ on, outcome: null });
    setSave({ on, outcome: await saveForOfflineNow() });
  };

  const items: MenuItem[] = [{ key: 'settings', label: 'Settings', to: '/settings' }];
  if (offlineCopyKept()) {
    items.push({
      key: 'offline',
      label: 'Save for offline',
      disabled: offline || saving,
      hint: offline
        ? NEEDS_CONNECTION
        : saving
          ? 'Saving…'
          : syncedAt !== null
            ? `Last saved ${savedAgo(syncedAt, openedAt)}`
            : undefined,
      onSelect: () => void saveNow(),
    });
  }
  if (session.user !== null) {
    items.push({
      key: 'sign-out',
      label: 'Sign out',
      // Signing out needs the server (auth/device.ts): offline it could only fail.
      disabled: offline || signOut.busy,
      hint: offline ? NEEDS_CONNECTION : undefined,
      onSelect: () => {
        setSignedOutOn(pathname);
        void signOut.signOut().then((outcome) => {
          if (typeof outcome !== 'object') return;
          // Settings' Account row asks about them, and signs out from there.
          const state: ConfirmSignOut = { confirmSignOut: true, unsent: outcome.ask };
          void navigate('/settings', { state });
        });
      },
    });
  }

  return (
    <div
      className="app-settings"
      // Before the menu opens, by a tap or a key, so it says the age as it is then.
      onPointerDownCapture={() => setOpenedAt(Date.now())}
      onKeyDownCapture={() => setOpenedAt(Date.now())}
    >
      <MenuButton label="Settings" items={items} className="app-settings-button">
        <GearIcon />
        Settings
      </MenuButton>
      {/* Shown from the start of the save, so a screen reader hears its outcome come in. */}
      {said !== null && (
        <p role="status" className="menu-notice">
          {said.outcome === null
            ? 'Saving for offline…'
            : said.outcome === 'saved'
              ? 'Saved for offline.'
              : said.outcome === 'full'
                ? 'Storage ran out, so some recipes or photos are not saved for offline.'
                : 'Could not save for offline: check the connection, then try again.'}
        </p>
      )}
      {signOut.error !== null && signedOutOn === pathname && (
        <p role="alert" className="menu-notice">
          {signOut.error}
        </p>
      )}
    </div>
  );
}
