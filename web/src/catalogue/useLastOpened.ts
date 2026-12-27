import { type RefObject, useEffect, useRef, useState } from 'react';

/**
 * The tag or category whose page was last opened from an outline, kept once that page closes so the
 * way to its row stays open; and, as it closes (Back, or the breadcrumb on a phone), focus put back
 * on its row, or on the outline's search box if the row is gone.
 */
export function useLastOpened(
  current: string | null,
  outline: RefObject<HTMLElement | null>,
): string | null {
  const [last, setLast] = useState(current);
  if (current !== null && current !== last) setLast(current);
  const before = useRef(current);
  useEffect(() => {
    const was = before.current;
    before.current = current;
    if (was === null || current !== null) return;
    const row = outline.current?.querySelector<HTMLElement>(`[data-outline-id="${was}"]`);
    (row ?? outline.current?.querySelector<HTMLElement>('input[type="search"]'))?.focus();
  }, [current, outline]);
  return current ?? last;
}
