import { type ReactNode, useEffect, useLayoutEffect, useRef } from 'react';
import { createPortal } from 'react-dom';
import { useOutsideTap } from './outsideTap';

// Inputs too: the tag filter's boxes are in its sheet.
const FOCUSABLE = 'a[href], button:not(:disabled), input:not(:disabled), [tabindex="0"]';

/**
 * A sheet over the page, from the bottom of a phone's screen: the import's original (#376), the tag
 * filter (#388). A modal dialog named `label`, or by its heading (`labelledBy`, the heading's id): Escape, its close button (`closeLabel`) or a tap
 * outside closes it, focus stays in it, the page behind is inert and does not
 * scroll, and focus goes back to what opened it.
 */
export function Sheet({
  label,
  labelledBy,
  closeLabel = 'Close',
  className,
  onClose,
  children,
}: {
  label?: string;
  labelledBy?: string;
  closeLabel?: string;
  className?: string;
  onClose: () => void;
  children: ReactNode;
}) {
  const sheet = useRef<HTMLDivElement>(null);
  const closeButton = useRef<HTMLButtonElement>(null);
  const closeLatest = useRef(onClose);
  const outsideTap = useOutsideTap(onClose);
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
    // The page keeps its place, and its width where a scrollbar goes with the scrolling.
    const { style, clientWidth } = document.documentElement;
    const { overflow, paddingRight } = style;
    const scrollbar = window.innerWidth - clientWidth;
    style.overflow = 'hidden';
    if (scrollbar > 0) style.paddingRight = `${scrollbar}px`;
    return () => {
      document.removeEventListener('keydown', onKeyDown);
      // Only once the page is no longer inert: before that, the browser refuses it. Without scrolling, as the
      // button is in the bar at the screen's end, which the browser would try to scroll clear of.
      if (page !== null) page.inert = false;
      style.overflow = overflow;
      style.paddingRight = paddingRight;
      if (opener instanceof HTMLElement && opener.isConnected)
        opener.focus({ preventScroll: true });
    };
  }, []);
  return createPortal(
    // A tap outside the sheet (pressed and let go there) closes it, for a mouse or a finger; the
    // keyboard has Escape and the close button, so the backdrop needs no keys or role of its own.
    // oxlint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions
    <div
      className="sheet-backdrop"
      onPointerDown={outsideTap.onPointerDown}
      onClick={outsideTap.onClick}
    >
      <div
        ref={sheet}
        role="dialog"
        aria-modal="true"
        aria-label={labelledBy === undefined ? label : undefined}
        aria-labelledby={labelledBy}
        className={['sheet', className].filter(Boolean).join(' ')}
      >
        <button ref={closeButton} type="button" className="sheet-close" onClick={onClose}>
          {closeLabel}
        </button>
        {children}
      </div>
    </div>,
    document.body,
  );
}
