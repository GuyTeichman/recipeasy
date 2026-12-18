import { Link } from 'react-router';
import { backupBanner } from './banner';
import { useBackupStatus } from './useBackupStatus';

/** A warning on every page while backups are not ok, linking to their settings. */
export function BackupBanner() {
  const { data } = useBackupStatus();
  const text = backupBanner(data);
  if (text === null) return null;
  return (
    <aside aria-label="Backups" className="backup-banner">
      {text} <Link to="/settings#backups">Backup settings</Link>
    </aside>
  );
}
