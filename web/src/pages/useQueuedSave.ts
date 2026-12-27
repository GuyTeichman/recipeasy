import { useEffect, useRef, useState } from 'react';
import { sayLate } from '../lateNotice';

/**
 * What the server holds of a setting, so a failure it did not really have is not reported: the
 * stored value in the hook's own terms (`undefined` while unread), when it was last read (the
 * query's `dataUpdatedAt`), and how to read it again.
 */
export interface StoredSetting<T> {
  stored: T | undefined;
  updatedAt: number;
  refetch: () => unknown;
}

/**
 * One rule for a Settings choice while it saves (#477): the choice is shown at once (`wanted`), the
 * controls stay usable (disabling them drops the keyboard's focus), and a change made meanwhile is
 * kept and sent once the save before it is done, never lost. A failure shows the stored value again
 * and keeps the error until the next change. A failure that ends after Settings is gone is said on
 * whichever page the cook is on, naming the setting (`what`): they last saw the change as made.
 * `merge` folds a later change into one not sent yet: by default the later one wins; a partial
 * change (the readers) merges its fields.
 *
 * Given `check`, a failure reads the setting again: a save can reach the server and its answer be
 * lost on the way back. Once a read made after the failure shows the server holding the cook's last
 * choice, the error is cleared, since nothing is left unsaved. What was read before cannot say so: a
 * change back that was dropped would match it while the server holds the change sent.
 */
export function useQueuedSave<T>(
  what: string,
  save: (value: T) => Promise<unknown>,
  merge: (earlier: T, later: T) => T = (_earlier, later) => later,
  check?: StoredSetting<T>,
) {
  // Boxed, so a value of `null` (an unset choice) is told apart from nothing wanted.
  const [wanted, setWanted] = useState<{ value: T } | null>(null);
  const [saving, setSaving] = useState(false);
  // With the cook's last choice, which the failure may have left unsaved.
  // and when the setting had last been read as it failed.
  const [error, setError] = useState<{ failure: unknown; unsaved: T; readAt: number } | null>(null);
  // Refs, not state: a change made in the same tick as the last must see that a save is running.
  const running = useRef(false);
  const queued = useRef<{ value: T } | null>(null);
  // `wanted`, readable when the save ends.
  const latest = useRef<{ value: T } | null>(null);
  const here = useRef(true);
  // `check.updatedAt`, readable when the save ends.
  const readAt = useRef(check?.updatedAt ?? 0);
  useEffect(() => {
    readAt.current = check?.updatedAt ?? 0;
  });
  useEffect(() => {
    here.current = true;
    return () => {
      here.current = false;
    };
  }, []);

  // Set while rendering, as React allows for a component's own state: no render shows it stale.
  if (
    error !== null &&
    check?.stored !== undefined &&
    check.updatedAt > error.readAt &&
    Object.is(check.stored, error.unsaved)
  ) {
    setError(null);
  }

  const run = async (first: T) => {
    running.current = true;
    setSaving(true);
    try {
      let next: { value: T } | null = { value: first };
      while (next !== null) {
        queued.current = null;
        await save(next.value);
        next = queued.current;
      }
      // Saved: what the server answered (put in the query cache by the save) is shown now.
      latest.current = null;
      setWanted(null);
    } catch (failure) {
      queued.current = null;
      const unsaved = latest.current === null ? first : latest.current.value;
      latest.current = null;
      setWanted(null);
      setError({ failure, unsaved, readAt: readAt.current });
      void check?.refetch();
      if (!here.current) {
        sayLate(
          `Your change to “${what}” was not saved. Open Settings to see what is saved, and try again.`,
        );
      }
    } finally {
      running.current = false;
      setSaving(false);
    }
  };

  const choose = (value: T) => {
    setError(null);
    const earlier = latest.current;
    latest.current = { value: earlier === null ? value : merge(earlier.value, value) };
    setWanted(latest.current);
    if (running.current) {
      const waiting = queued.current;
      queued.current = { value: waiting === null ? value : merge(waiting.value, value) };
      return;
    }
    void run(value);
  };

  return { wanted, saving, error: error?.failure ?? null, failed: error !== null, choose };
}
