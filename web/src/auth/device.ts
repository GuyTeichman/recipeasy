/**
 * What signing in and out does to the data on this device (#47).
 *
 * - The offline copy is the server's data, held for whoever is signed in. It goes whenever nobody
 *   is: signed out here, or the session ended or was revoked on the server (the first answer that
 *   says so clears it). A different account signing in starts from an empty copy too. A device that
 *   stays offline keeps its copy until it next reaches the server.
 * - Local drafts belong to the account that wrote them (`userId`). Only that account sees or
 *   uploads them; drafts from before there were accounts belong to the owners. Signing out here
 *   deletes the signed-in account's drafts, after a warning when any is not uploaded. A session that
 *   ends on its own keeps them, hidden, for when the same account signs in again: losing typed work
 *   to an expiry would be worse than keeping it behind the sign-in page.
 */
import { signOut } from '../api/generated/recipeasy';
import { clearOfflineCopy } from '../offline/controller';
import { onSessionChange, sessionEnded } from './session';

export interface DeviceEnv {
  /** Forget every cached query (the app's in-memory copy of the server's answers). */
  clearQueries: () => void;
  /** Start filling the offline copy for whoever just signed in. */
  refreshOffline: () => void;
}

/** Clear the device's copies of the server's data whenever a sign-in or sign-out changes whose it is. */
export function handleSessionChanges(env: DeviceEnv): () => void {
  return onSessionChange((change) => {
    env.clearQueries();
    void clearOfflineCopy().then(() => {
      if (change === 'signed_in') env.refreshOffline();
    });
  });
}

/**
 * Sign out on this device: end the session on the server, then delete what the device holds for
 * it (the signed-in account's drafts, the offline copy, the cached queries). Needs the server: a
 * sign-out that can't reach it changes nothing and throws, since the cookie would still sign in.
 */
export async function signOutHere({
  clearQueries,
  deleteDrafts,
}: {
  clearQueries: () => void;
  deleteDrafts: () => Promise<void>;
}): Promise<void> {
  try {
    await signOut();
  } catch (error) {
    // Already ended on the server (expired, revoked): signed out all the same.
    if ((error as { status?: number }).status !== 401) throw error;
  }
  await deleteDrafts();
  await clearOfflineCopy();
  clearQueries();
  sessionEnded();
}
