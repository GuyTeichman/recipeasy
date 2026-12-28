import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef } from 'react';
import { useLocation } from 'react-router';
import { checkServer } from '../api/errors';
import { LoadError } from '../api/LoadError';
import { getGetBackupStatusQueryKey, useRunBackup } from '../api/generated/recipeasy';
import type { BackupStatusOutState, OffsiteStatusOut } from '../api/generated/recipeasy.schemas';
import { formatBytes, formatWhen } from './banner';
import { SettingsRow } from '../pages/SettingsParts';
import { useBackupStatus } from './useBackupStatus';

/** What only whoever runs the server needs: a setting, a command, a docs path. */
const SERVER_WORDS = /RECIPEASY_|`|docs\/|\.env/;

const STATE_LABELS: Record<BackupStatusOutState, string> = {
  ok: 'Working',
  failing: 'Failing',
  stale: 'Out of date',
  incomplete: 'Incomplete',
  not_configured: 'Not set up',
};

/**
 * The Settings row for backups: how they stand in plain words, the facts, and "Back up now". How to
 * set them up is in `BackupServerDetails`, folded away for whoever runs the server (#389).
 */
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
  const section = useRef<HTMLDivElement>(null);
  const { hash } = useLocation();
  const loaded = status !== undefined;
  // The banner links here (#backups); the router does not scroll to a hash by itself.
  useEffect(() => {
    if (hash === '#backups' && loaded) section.current?.scrollIntoView?.();
  }, [hash, loaded]);
  const off = status?.state === 'not_configured';
  // While off, an error stored by a version that named settings in it (before #477) is left out:
  // the page's main text names none, and the server log has it.
  const lastError =
    off && status.last_error && !SERVER_WORDS.test(status.last_error) ? status.last_error : null;
  return (
    <SettingsRow
      sectionRef={section}
      id="backups"
      headingId="backups-heading"
      name="Backups"
      line={
        <>
          {status && (
            <p>
              {/* Announced, so a screen reader hears a backup start and finish. */}
              <strong role="status">
                {status.running ? 'Backing up now…' : STATE_LABELS[status.state]}
              </strong>
              {!status.running &&
                (off
                  ? '. Your recipes are not being backed up. Whoever runs the server can turn backups on.'
                  : `. Last backup: ${status.last_success_at ? formatWhen(status.last_success_at) : 'none yet'}.`)}
            </p>
          )}
          {off && (
            <p className="muted">
              Every night Recipeasy copies its recipes, photos and imports to a folder on a second
              drive, and checks that the copy restores.
            </p>
          )}
        </>
      }
      control={
        status && !off ? (
          <button
            type="button"
            className="button-link primary"
            disabled={status.running || mutation.isPending}
            onClick={() => mutation.mutate()}
          >
            {status.running ? 'Backing up…' : 'Back up now'}
          </button>
        ) : undefined
      }
    >
      {query.isError && <LoadError what="the backup status" inline />}
      {/* Set up once, then turned off: the status still says when the last one was, and why it failed. */}
      {status && off && (status.last_success_at || lastError) && (
        <dl className="backup-facts">
          {status.last_success_at && (
            <>
              <dt>Last backup</dt>
              <dd>{formatWhen(status.last_success_at)}</dd>
            </>
          )}
          {lastError && (
            <>
              <dt>Last error, when backups were on</dt>
              <dd className="backup-error">{lastError}</dd>
            </>
          )}
        </dl>
      )}
      {status && !off && (
        <>
          <dl className="backup-facts">
            <dt>Backup folder</dt>
            <dd>{status.target ?? 'Not set'}</dd>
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
        </>
      )}
      {mutation.isError && (
        <p role="alert" className="notice notice-error">
          {checkServer('Could not start a backup')}
        </p>
      )}
    </SettingsRow>
  );
}

/** For the server's fold: how to turn backups on, or once they are on, where to look when they fail. */
export function BackupServerDetails() {
  const status = useBackupStatus().data;
  if (status === undefined) return null;
  if (status.state === 'not_configured') {
    return (
      <p>
        <strong>Backups.</strong> To turn them on, set <code>RECIPEASY_BACKUP_DIR</code> to a folder
        on a second drive (for example <code>E:\recipeasy-backups</code>) in the server&rsquo;s{' '}
        <code>.env</code> file, then restart Recipeasy. See <code>docs/backup.md</code>.
      </p>
    );
  }
  return (
    <>
      <p>
        <strong>Backups.</strong> They go to the folder set in <code>RECIPEASY_BACKUP_DIR</code>.
        When they fail or fall behind, the table under &ldquo;The banner&rdquo; in{' '}
        <code>docs/backup.md</code> says what each state means and what to do.
      </p>
      <p>
        <strong>Off-site copy.</strong>{' '}
        {status.offsite ? 'It is set with ' : 'An encrypted copy in the cloud can be added with '}
        <code>RECIPEASY_OFFSITE_REPO</code> and <code>RECIPEASY_OFFSITE_PASSWORD_FILE</code> (both
        are needed); see &ldquo;The off-site copy&rdquo; in <code>docs/backup.md</code>.
      </p>
    </>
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
      <h4>Off-site copy</h4>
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
