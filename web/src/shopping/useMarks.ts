import { useEffect, useRef, useState } from 'react';
import {
  carried,
  cleared,
  EMPTY,
  loadMarks,
  type Markable,
  type Marks,
  MARKS_KEY,
  saveMarks,
  sortOut,
  toggled,
  withHome,
} from './marks';

/** One list's marks, and what the cook can do to them. */
export interface ListMarks {
  sort: <T extends Markable>(items: readonly T[]) => ReturnType<typeof sortOut<T>>;
  toggle: (item: Markable) => void;
  clear: () => void;
  setHome: (item: Markable, atHome: boolean) => void;
}

/**
 * The marks of the list called `list`, for this selection of recipes (null while it is not settled:
 * nothing is then ticked, or forgotten). Kept in this browser, and followed from its other tabs.
 */
export function useMarks(list: string, recipes: string[] | null): ListMarks {
  const [marks, setMarks] = useState<Marks>(() => loadMarks() ?? EMPTY);
  // What this visit has, for when the browser keeps nothing.
  const unsaved = useRef<Marks | null>(null);

  const change = (edit: (marks: Marks) => Marks) => {
    // From what is stored, not what was drawn: another tab may have ticked something since.
    const before = unsaved.current ?? loadMarks() ?? marks;
    const next = edit(before);
    if (next === before) return;
    unsaved.current = saveMarks(next) ? null : next;
    setMarks(next);
  };

  const key = recipes?.join() ?? null;
  useEffect(() => {
    if (key !== null) change((before) => carried(before, list, key === '' ? [] : key.split(',')));
    // Only when the selection changes: `change` is new on every draw.
    // eslint-disable-next-line react/exhaustive-deps
  }, [list, key]);

  useEffect(() => {
    const follow = (event: StorageEvent) => {
      if (event.key === MARKS_KEY || event.key === null) setMarks(loadMarks() ?? EMPTY);
    };
    window.addEventListener('storage', follow);
    return () => window.removeEventListener('storage', follow);
  }, []);

  const chosen = recipes ?? [];
  return {
    sort: (items) => sortOut(items, marks, list, chosen),
    toggle: (item) => change((before) => toggled(before, list, chosen, item)),
    clear: () => change((before) => cleared(before, list)),
    setHome: (item, atHome) => change((before) => withHome(before, list, chosen, item, atHome)),
  };
}
