import { useEffect, useRef, useState } from 'react';
import { sayLate } from '../lateNotice';

/**
 * One rule for a Settings choice while it saves (#477): the choice is shown at once (`wanted`), the
 * controls stay usable (disabling them drops the keyboard's focus), and a change made meanwhile is
 * kept and sent once the save before it is done, never lost. A failure shows the stored value again
 * and keeps the error until the next change. A failure that ends after Settings is gone is said on
 * whichever page the cook is on, naming the setting (`what`): they last saw the change as made.
 * `merge` folds a later change into one not sent yet: by default the later one wins; a partial
 * change (the readers) merges its fields.
 */
export function useQueuedSave<T>(
  what: string,
  save: (value: T) => Promise<unknown>,
  merge: (earlier: T, later: T) => T = (_earlier, later) => later,
) {
  // Boxed, so a value of `null` (an unset choice) is told apart from nothing wanted.
  const [wanted, setWanted] = useState<{ value: T } | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<unknown>(null);
  // Refs, not state: a change made in the same tick as the last must see that a save is running.
  const running = useRef(false);
  const queued = useRef<{ value: T } | null>(null);
  const here = useRef(true);
  useEffect(() => {
    here.current = true;
    return () => {
      here.current = false;
    };
  }, []);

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
      setWanted(null);
    } catch (failure) {
      queued.current = null;
      setWanted(null);
      setError(failure);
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
    setWanted((earlier) => ({ value: earlier === null ? value : merge(earlier.value, value) }));
    if (running.current) {
      const earlier = queued.current;
      queued.current = { value: earlier === null ? value : merge(earlier.value, value) };
      return;
    }
    void run(value);
  };

  return { wanted, saving, error, failed: error !== null, choose };
}
