import { useEffect, useRef, useState } from 'react';
import type { NeedView } from '../api/generated/recipeasy.schemas';
import {
  carried,
  cleared,
  EMPTY,
  type Entry,
  loadMarks,
  type Markable,
  type Marks,
  MARKS_KEY,
  saveMarks,
  sortOut,
  type Ticks,
  toggled,
  withHome,
  withTicksBack,
} from './marks';

/**
 * Bring back a list's ticks from before, as Undo does with the list (#472), keeping those made since;
 * every tab hears of it.
 */
export function restoreTicks(list: string, ticks: Ticks | undefined): void {
  if (!saveMarks(withTicksBack(loadMarks() ?? EMPTY, list, ticks))) return;
  // Another tab is told by the browser; this one is told here.
  window.dispatchEvent(new StorageEvent('storage', { key: MARKS_KEY }));
}

/** One list's marks, and what the cook can do to them. */
export interface ListMarks {
  sort: <T extends Markable>(items: readonly T[]) => ReturnType<typeof sortOut<T>>;
  /** Tick an item, with what each recipe on the list needs of it, in their order, or untick it. */
  toggle: (item: Markable, needed: NeedView[][]) => void;
  clear: () => void;
  setHome: (item: Markable, atHome: boolean) => void;
}

/**
 * The marks of the list called `list`, for the recipes of the list on screen (null while there is none:
 * nothing is then ticked, or forgotten). Kept in this browser, and followed from its other tabs.
 */
export function useMarks(list: string, recipes: Entry[] | null): ListMarks {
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

  const key = recipes === null ? null : JSON.stringify(recipes);
  useEffect(() => {
    if (key !== null) change((before) => carried(before, list, JSON.parse(key) as Entry[]));
    // Only when the recipes change: `change` is new on every draw.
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
    toggle: (item, needed) => change((before) => toggled(before, list, chosen, item, needed)),
    clear: () => change((before) => cleared(before, list)),
    setHome: (item, atHome) => change((before) => withHome(before, list, item, atHome)),
  };
}
