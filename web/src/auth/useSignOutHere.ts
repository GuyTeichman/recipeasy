import { useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { useDrafts } from '../drafts/start';
import { deleteVisibleDrafts } from '../drafts/store';
import { signOutHere } from './device';

/**
 * Signing out on this device, from Settings or the header's menu (#388): how many drafts here are
 * not uploaded (which signing out would delete), and the sign-out itself, saying why it failed.
 */
export function useSignOutHere() {
  const queryClient = useQueryClient();
  const drafts = useDrafts();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const signOut = async () => {
    setBusy(true);
    setError(null);
    try {
      await signOutHere({
        clearQueries: () => queryClient.clear(),
        deleteDrafts: deleteVisibleDrafts,
      });
    } catch {
      setError('Signing out needs the server: check the connection, then try again.');
      setBusy(false);
    }
  };
  return { signOut, busy, error, unsent: drafts?.length ?? 0 };
}
