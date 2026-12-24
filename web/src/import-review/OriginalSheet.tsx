import { type ReactNode, useEffect, useLayoutEffect, useRef } from 'react';
import { createPortal } from 'react-dom';

const FOCUSABLE = 'a[href], button:not(:disabled), [tabindex="0"]';

/**
 * The original over the page, as a sheet from the bottom of a phone's screen (#376). A modal dialog:
 * Escape, Close or a tap outside closes it, focus stays in it, the page behind is inert, and focus goes
 * back to what opened it.
 */
export function OriginalSheet({ onClose, children }: { onClose: () => void; children: ReactNode }) {
  const sheet = useRef<HTMLDivElement>(null);
  const closeButton = useRef<HTMLButtonElement>(null);
  const closeLatest = useRef(onClose);
  useEffect(() => {
    closeLatest.current = onClose;
  });
  useLayoutEffect(() => {
    const opener = document.activeElement;
    closeButton.current?.focus();
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        closeLatest.current();
      } else if (event.key === 'Tab') {
        const inside = [...(sheet.current?.querySelectorAll<HTMLElement>(FOCUSABLE) ?? [])];
        const at = inside.indexOf(document.activeElement as HTMLElement);
        // Round from the last to the first, and in again from anywhere outside.
        const to = event.shiftKey
          ? at <= 0
            ? inside.length - 1
            : null
          : at === -1 || at === inside.length - 1
            ? 0
            : null;
        if (to === null) return;
        event.preventDefault();
        inside[to]?.focus();
      }
    };
    document.addEventListener('keydown', onKeyDown);
    const page = document.getElementById('root');
    if (page !== null) page.inert = true;
    return () => {
      document.removeEventListener('keydown', onKeyDown);
      // Focus only once the page is no longer inert: before that, the browser refuses it.
      if (page !== null) page.inert = false;
      if (opener instanceof HTMLElement && opener.isConnected) opener.focus();
    };
  }, []);
  return createPortal(
    <div className="sheet-backdrop" onClick={onClose}>
      <div
        ref={sheet}
        role="dialog"
        aria-modal="true"
        aria-label="Original"
        className="sheet"
        onClick={(event) => event.stopPropagation()}
      >
        <button ref={closeButton} type="button" className="sheet-close" onClick={onClose}>
          Close
        </button>
        {children}
      </div>
    </div>,
    document.body,
  );
}
