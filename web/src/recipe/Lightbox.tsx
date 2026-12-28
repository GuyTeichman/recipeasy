import { type RefObject, useEffect, useId, useRef } from 'react';
import { createPortal } from 'react-dom';
import { useOutsideTap } from '../outsideTap';

/**
 * One photo shown large over the page: a modal dialog that Escape, Close or a tap outside the photo
 * closes. Focus starts on Close and stays inside (Close is its only control); the page behind is
 * made inert while it is open, so neither a pointer nor a screen reader reaches it. Once closed, focus
 * goes back to `opener`, if it is still on the page.
 */
export function Lightbox({
  url,
  label,
  alt,
  caption,
  opener,
  onClose,
}: {
  url: string;
  label: string;
  alt: string;
  caption: string | null;
  /** The thumbnail that opened it. */
  opener: RefObject<HTMLElement | null>;
  onClose: () => void;
}) {
  const closeRef = useRef<HTMLButtonElement>(null);
  const captionId = useId();
  // The latest onClose, for the key listener set up once below.
  const closeLatest = useRef(onClose);
  const outsideTap = useOutsideTap(onClose);
  useEffect(() => {
    closeLatest.current = onClose;
  });

  useEffect(() => {
    const openedBy = opener.current;
    closeRef.current?.focus();
    // On the document, not the dialog: tapping the photo moves focus to the body, and Escape and
    // the Tab trap must still work then.
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        closeLatest.current();
      } else if (event.key === 'Tab') {
        event.preventDefault();
        closeRef.current?.focus();
      }
    };
    document.addEventListener('keydown', onKeyDown);
    const root = document.getElementById('root');
    if (root !== null) root.inert = true;
    return () => {
      document.removeEventListener('keydown', onKeyDown);
      // Focus only once the page is no longer inert: before that, the browser refuses it.
      if (root !== null) root.inert = false;
      if (openedBy?.isConnected) openedBy.focus();
    };
  }, [opener]);

  return createPortal(
    // A tap outside the photo (pressed and let go there) closes it, for a mouse or a finger; the
    // keyboard has Escape and the close button, so the backdrop needs no keys or role of its own.
    // oxlint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions
    <div
      className="lightbox-backdrop"
      data-testid="lightbox-backdrop"
      onPointerDown={outsideTap.onPointerDown}
      onClick={outsideTap.onClick}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label={label}
        aria-describedby={caption !== null ? captionId : undefined}
        className="lightbox"
      >
        <button ref={closeRef} type="button" className="lightbox-close" onClick={onClose}>
          Close
        </button>
        <img src={url} alt={alt} />
        {caption !== null && (
          <p id={captionId} className="lightbox-caption" dir="auto">
            {caption}
          </p>
        )}
      </div>
    </div>,
    document.body,
  );
}
