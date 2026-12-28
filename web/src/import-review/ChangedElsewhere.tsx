import { checkServer } from '../api/errors';
import { useState } from 'react';

/**
 * Said over a draft that another device or tab stored since it was opened here (#378): nothing more is
 * stored by itself, and what is typed stays on screen until the cook keeps it or lets it go.
 */
export function ChangedElsewhere({
  typed,
  read = false,
  onReload,
  onKeep,
}: {
  /** Something here is not stored. */
  typed: boolean;
  /** A model's reading changed it, perhaps one asked for here whose answer was lost. */
  read?: boolean;
  /** Start afresh from the draft as it is now; false if it could not be fetched. */
  onReload: () => Promise<boolean>;
  /** Store what is here over it; false if that was refused. */
  onKeep: () => Promise<boolean>;
}) {
  const [failed, setFailed] = useState(false);
  const run = async (action: () => Promise<boolean>) => {
    setFailed(false);
    if (!(await action())) setFailed(true);
  };
  return (
    <div role="alert" className="changed-elsewhere notice notice-warning">
      <p>
        {read
          ? 'A model has read this import since you opened it, and left a new draft.'
          : 'This draft was changed elsewhere, on another device or in another tab.'}{' '}
        {typed
          ? 'What you typed here is still on screen, but is not kept: reload to go on from the new one, or keep what is here in its place.'
          : 'Reload to go on from it.'}
      </p>
      {failed && <p>{checkServer('That did not work')}</p>}
      <div className="bundle-buttons">
        <button type="button" className="button-link" onClick={() => void run(onReload)}>
          Reload
        </button>
        {typed && (
          <button type="button" className="button-link" onClick={() => void run(onKeep)}>
            Keep what is here
          </button>
        )}
      </div>
    </div>
  );
}
