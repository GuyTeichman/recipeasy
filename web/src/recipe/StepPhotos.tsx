import { useEffect, useId, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import type { StepPhotoOut } from '../api/generated/recipeasy.schemas';
import { PhotoPlaceholder } from './PhotoPlaceholder';
import { useLoadable } from './useLoadable';

/** How a step photo is named on its own: its caption, else its place ("Step 2, photo 1"). */
function photoName(stepNumber: number, index: number, caption: string | null): string {
  return caption ?? `Step ${stepNumber}, photo ${index + 1}`;
}

/**
 * A step's photos as thumbnails under its text; tapping one shows it large. Nothing for a step
 * without photos.
 */
export function StepPhotos({ photos, stepNumber }: { photos: StepPhotoOut[]; stepNumber: number }) {
  // The open photo by id, not by place: a refetch may reorder or remove photos while it is open.
  const [openId, setOpenId] = useState<string | null>(null);
  // The thumbnail that opened the photo gets focus back when it closes.
  const opener = useRef<HTMLButtonElement | null>(null);
  const listRef = useRef<HTMLUListElement>(null);
  const open = openId === null ? -1 : photos.findIndex((photo) => photo.id === openId);
  const vanished = openId !== null && open === -1;

  // Each time the open photo vanished; the effect below moves focus after such a close.
  const [vanishedCount, setVanishedCount] = useState(0);

  // The open photo is gone (deleted elsewhere, then refetched): close it, adjusting state during
  // render as React recommends for state derived from props. Forgetting the id means a photo that
  // comes back at some later refetch never reopens by itself.
  if (vanished) {
    setOpenId(null);
    setVanishedCount((count) => count + 1);
  }

  // Keep focus in the list rather than on the body, where closing would otherwise leave it.
  useEffect(() => {
    if (vanishedCount === 0) return;
    const list = listRef.current;
    (list?.querySelector('button') ?? list)?.focus();
  }, [vanishedCount]);

  if (photos.length === 0) return null;

  const close = () => {
    setOpenId(null);
    opener.current?.focus();
  };
  const shown = open === -1 ? undefined : photos[open];

  return (
    <>
      <ul
        ref={listRef}
        tabIndex={-1}
        className="step-photos"
        aria-label={`Photos for step ${stepNumber}`}
      >
        {photos.map((photo, index) => (
          <li key={photo.id}>
            <button
              type="button"
              className="step-photo-button"
              aria-label={`Enlarge photo ${index + 1} of step ${stepNumber}${
                photo.caption !== null ? `: ${photo.caption}` : ''
              }`}
              onClick={(event) => {
                opener.current = event.currentTarget;
                setOpenId(photo.id);
              }}
            >
              <StepThumbnail url={photo.url} />
            </button>
            {photo.caption !== null && (
              <span className="step-photo-caption" dir="auto">
                {photo.caption}
              </span>
            )}
          </li>
        ))}
      </ul>
      {shown !== undefined && (
        <Lightbox
          url={shown.url}
          label={
            shown.caption !== null
              ? `Step ${stepNumber}, photo ${open + 1}: ${shown.caption}`
              : photoName(stepNumber, open, null)
          }
          alt={photoName(stepNumber, open, shown.caption)}
          caption={shown.caption}
          onClose={close}
        />
      )}
    </>
  );
}

/**
 * A small square photo, or the placeholder if it fails to load. Decorative by default, for when a
 * control around it carries the name.
 */
export function StepThumbnail({ url, alt = '' }: { url: string; alt?: string }) {
  const [shown, fail] = useLoadable(url);
  if (shown === null) return <PhotoPlaceholder />;
  return (
    <img
      className="step-thumbnail"
      src={shown}
      alt={alt}
      width={72}
      height={72}
      loading="lazy"
      decoding="async"
      onError={fail}
    />
  );
}

/**
 * One photo shown large over the page: a modal dialog that Escape, Close or a tap outside the photo
 * closes. Focus starts on Close and stays inside (Close is its only control); the page behind is
 * made inert while it is open, so neither a pointer nor a screen reader reaches it.
 */
function Lightbox({
  url,
  label,
  alt,
  caption,
  onClose,
}: {
  url: string;
  label: string;
  alt: string;
  caption: string | null;
  onClose: () => void;
}) {
  const closeRef = useRef<HTMLButtonElement>(null);
  const captionId = useId();
  // The latest onClose, for the key listener set up once below.
  const closeLatest = useRef(onClose);
  useEffect(() => {
    closeLatest.current = onClose;
  });

  useEffect(() => {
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
      if (root !== null) root.inert = false;
    };
  }, []);

  return createPortal(
    <div className="lightbox-backdrop" data-testid="lightbox-backdrop" onClick={onClose}>
      <div
        role="dialog"
        aria-modal="true"
        aria-label={label}
        aria-describedby={caption !== null ? captionId : undefined}
        className="lightbox"
        // A tap on the photo or its caption is not a tap outside.
        onClick={(event) => event.stopPropagation()}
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
