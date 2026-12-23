import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef } from 'react';
import { useLocation } from 'react-router';
import { getGetBackupStatusQueryKey, useRunBackup } from '../api/generated/recipeasy';
import type { BackupStatusOutState, OffsiteStatusOut } from '../api/generated/recipeasy.schemas';
import { formatBytes, formatWhen } from './banner';
import { useBackupStatus } from './useBackupStatus';

const STATE_LABELS: Record<BackupStatusOutState, string> = {
  ok: 'Working',
  failing: 'Failing',
  stale: 'Out of date',
  incomplete: 'Incomplete',
  not_configured: 'Not set up',
};

/** The Settings section for backups: how they are doing, the last error, and "Back up now". */
export function BackupSettings() {
  const queryClient = useQueryClient();
  const query = useBackupStatus();
  const mutation = useRunBackup({
    mutation: {
      // A status read already on its way would otherwise land after the answer below with the old
      // `running: false`, and the page would stop following the backup.
      onMutate: () => queryClient.cancelQueries({ queryKey: getGetBackupStatusQueryKey() }),
      onSuccess: (status) => queryClient.setQueryData(getGetBackupStatusQueryKey(), status),
      onError: () => queryClient.invalidateQueries({ queryKey: getGetBackupStatusQueryKey() }),
    },
  });
  const status = query.data;
  const section = useRef<HTMLElement>(null);
  const { hash } = useLocation();
  const loaded = status !== undefined;
  // The banner links here (#backups); the router does not scroll to a hash by itself.
  useEffect(() => {
    if (hash === '#backups' && loaded) section.current?.scrollIntoView?.();
  }, [hash, loaded]);
  return (
    <section
      ref={section}
      id="backups"
      aria-labelledby="backups-heading"
      className="settings-section"
    >
      <h2 id="backups-heading">Backups</h2>
      <p className="muted">
        Every night Recipeasy copies its recipes, photos and imports to a folder on a second drive,
        and checks that the copy restores.
      </p>
      {query.isError && (
        <p role="alert" className="inline-error">
          Could not load the backup status. Check that the server is running, then reload.
        </p>
      )}
      {status && (
        <>
          <dl className="backup-facts">
            <dt>Status</dt>
            <dd>
              {/* Announced, so a screen reader hears a backup start and finish. */}
              <span role="status">
                {status.running ? 'Backing up now…' : STATE_LABELS[status.state]}
              </span>
            </dd>
            <dt>Backup folder</dt>
            <dd>{status.target ?? 'Not set'}</dd>
            <dt>Last backup</dt>
            <dd>{status.last_success_at ? formatWhen(status.last_success_at) : 'None yet'}</dd>
            {status.snapshots !== null && (
              <>
                <dt>Backups kept</dt>
                <dd>{status.snapshots}</dd>
              </>
            )}
            {status.files !== null && status.bytes !== null && (
              <>
                <dt>Last backup holds</dt>
                <dd>
                  {status.files} {status.files === 1 ? 'file' : 'files'} (photos and imports),{' '}
                  {formatBytes(status.bytes)} in all
                </dd>
              </>
            )}
            {status.warning && (
              <>
                <dt>Missing</dt>
                <dd className="backup-error">{status.warning}</dd>
              </>
            )}
            {status.last_error && (
              <>
                <dt>Last error</dt>
                <dd className="backup-error">
                  {status.last_error}
                  {status.failing_since && ` (failing since ${formatWhen(status.failing_since)})`}
                </dd>
              </>
            )}
          </dl>
          {status.offsite && <OffsiteFacts offsite={status.offsite} />}
          {status.state === 'not_configured' ? (
            <p>
              To turn backups on, set <code>RECIPEASY_BACKUP_DIR</code> to a folder on a second
              drive (for example <code>E:\recipeasy-backups</code>) in the server&rsquo;s{' '}
              <code>.env</code> file, then restart Recipeasy. See <code>docs/backup.md</code>.
            </p>
          ) : (
            <button
              type="button"
              className="button-link primary"
              disabled={status.running || mutation.isPending}
              onClick={() => mutation.mutate()}
            >
              {status.running ? 'Backing up…' : 'Back up now'}
            </button>
          )}
        </>
      )}
      {mutation.isError && (
        <p role="alert" className="inline-error">
          Could not start a backup. Check that the server is running, then try again.
        </p>
      )}
    </section>
  );
}

const OFFSITE_LABELS: Record<OffsiteStatusOut['state'], string> = {
  ok: 'Working',
  failing: 'Failing',
  stale: 'Out of date',
};

/** The off-site copy (restic, encrypted): its state, last upload, last check and last error. */
function OffsiteFacts({ offsite }: { offsite: OffsiteStatusOut }) {
  return (
    <>
      <h3>Off-site copy</h3>
      <p className="muted">
        After each backup, an encrypted copy goes to the cloud drive set up for it, so a fire or a
        theft at home does not take every copy.
      </p>
      <dl className="backup-facts" aria-label="Off-site copy">
        <dt>Status</dt>
        <dd>{OFFSITE_LABELS[offsite.state]}</dd>
        <dt>Last copy</dt>
        <dd>{offsite.last_success_at ? formatWhen(offsite.last_success_at) : 'None yet'}</dd>
        <dt>Last check</dt>
        <dd>{offsite.last_check_at ? formatWhen(offsite.last_check_at) : 'None yet'}</dd>
        {offsite.last_error && (
          <>
            <dt>Last error</dt>
            <dd className="backup-error">
              {offsite.last_error}
              {offsite.failing_since && ` (failing since ${formatWhen(offsite.failing_since)})`}
            </dd>
          </>
        )}
      </dl>
    </>
  );
}
