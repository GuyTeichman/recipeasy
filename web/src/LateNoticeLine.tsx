import { useEffect, useRef } from 'react';
import { useLocation } from 'react-router';
import { dismissLate, forgetLate, useLateNotices } from './lateNotice';

/** Clear of the lines, for what is typed in to be seen with its label over it. */
const GAP_PX = 40;

/**
 * The lines for them, in the frame around every page: alerts, so each is read out as it appears. They
 * stay at the top of the screen however far the page is scrolled, and the page moves down by what they
 * would cover of the field being typed in.
 */
export function LateNoticeLine() {
  const notices = useLateNotices();
  const { pathname } = useLocation();
  const lines = useRef<HTMLDivElement>(null);
  // Where the keyboard was before it came here, to go back to.
  const cameFrom = useRef<HTMLElement | null>(null);
  useEffect(() => forgetLate, [pathname]);

  useEffect(() => {
    if (lines.current === null) return;
    const { bottom, height } = lines.current.getBoundingClientRect();
    // What is focused, or typed in, from now on is scrolled clear of the lines by the browser.
    const page = document.documentElement;
    page.style.scrollPaddingTop = `${height + GAP_PX}px`;
    const field = document.activeElement;
    if (field?.matches('input, textarea, select')) {
      const { top, bottom: end } = field.getBoundingClientRect();
      if (top < bottom && end > 0) window.scrollBy(0, Math.max(top, 0) - bottom - GAP_PX);
    }
    return () => {
      page.style.scrollPaddingTop = '';
    };
  }, [notices]);

  if (notices.length === 0) return null;
  const dismiss = (id: number) => {
    if (lines.current?.contains(document.activeElement) && cameFrom.current?.isConnected) {
      cameFrom.current.focus({ preventScroll: true });
    }
    dismissLate(id);
  };
  return (
    <div
      className="late-notices"
      ref={lines}
      onFocus={({ currentTarget, relatedTarget }) => {
        if (relatedTarget instanceof HTMLElement && !currentTarget.contains(relatedTarget)) {
          cameFrom.current = relatedTarget;
        }
      }}
    >
      {notices.map(({ id, message }) => (
        <div key={id} className="notice notice-warning">
          <p role="alert">{message}</p>
          <button
            type="button"
            className="text-button"
            aria-label={`Dismiss: ${message}`}
            onClick={() => dismiss(id)}
          >
            Dismiss
          </button>
        </div>
      ))}
    </div>
  );
}
