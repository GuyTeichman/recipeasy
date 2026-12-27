import { useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { useDrafts } from '../drafts/start';
import { deleteVisibleDrafts, listDrafts } from '../drafts/store';
import { signOutHere } from './device';

/**
 * How a sign-out went: done, failed (it says why), or stopped to ask about the unsent drafts it
 * found (`ask`: how many, null when they could not be read).
 */
export type SignOutOutcome = 'signed_out' | 'failed' | { ask: number | null };

/**
 * Signing out on this device, from Settings or the header's menu (#388). Signing out deletes the
 * drafts here, so unless the cook has agreed to that (`deleting`), it reads them afresh first:
 * another tab may have saved one this page has not heard of. With any there, or none readable, it
 * stops to ask, `unsent` then saying how many (null: they could not be read).
 */
export function useSignOutHere() {
  const queryClient = useQueryClient();
  const drafts = useDrafts();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // What the last check found, until the cook answers; undefined for none made.
  const [checked, setChecked] = useState<number | null | undefined>(undefined);

  const signOut = async ({ deleting = false } = {}): Promise<SignOutOutcome> => {
    setBusy(true);
    setError(null);
    if (!deleting) {
      let count: number | null;
      try {
        count = (await listDrafts()).length;
      } catch {
        count = null;
      }
      if (count !== 0) {
        setChecked(count);
        setBusy(false);
        return { ask: count };
      }
    }
    try {
      await signOutHere({
        clearQueries: () => queryClient.clear(),
        deleteDrafts: deleteVisibleDrafts,
      });
      return 'signed_out';
    } catch {
      setError('Signing out needs the server: check the connection, then try again.');
      setBusy(false);
      return 'failed';
    }
  };

  return {
    signOut,
    busy,
    error,
    /** The drafts here not uploaded: null if they could not be read, undefined while being read. */
    unsent:
      checked !== undefined ? checked : drafts === undefined ? undefined : (drafts?.length ?? null),
    /** What another page's check found (the header's Sign out), to ask about here. */
    found: (count: number | null) => setChecked(count),
    /** The cook answered: back to what the page lists. */
    forget: () => setChecked(undefined),
  };
}
