import { useGetBackupStatus } from '../api/generated/recipeasy';

// Often while a backup runs, so the page sees it finish; otherwise now and then, so a failure in the
// night shows up on a page left open.
const WHILE_RUNNING_MS = 2_000;
const OTHERWISE_MS = 10 * 60_000;

/** The backup status, shared by the banner and Settings, refreshed while a backup runs. */
export function useBackupStatus() {
  return useGetBackupStatus({
    query: {
      refetchInterval: (query) => (query.state.data?.running ? WHILE_RUNNING_MS : OTHERWISE_MS),
    },
  });
}
