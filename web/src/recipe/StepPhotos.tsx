import { type KeyboardEvent, useEffect, useId, useRef, useState } from 'react';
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
  const [open, setOpen] = useState<number | null>(null);
  // The thumbnail that opened the photo gets focus back when it closes.
  const opener = useRef<HTMLButtonElement | null>(null);
  if (photos.length === 0) return null;

  const close = () => {
    setOpen(null);
    opener.current?.focus();
  };
  const shown = open !== null ? photos[open] : undefined;

  return (
    <>
      <ul className="step-photos" aria-label={`Photos for step ${stepNumber}`}>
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
                setOpen(index);
              }}
            >
              <StepThumbnail url={photo.url} />
            </button>
            {photo.caption !== null && <span className="step-photo-caption">{photo.caption}</span>}
          </li>
        ))}
      </ul>
      {shown !== undefined && open !== null && (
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

  useEffect(() => {
    closeRef.current?.focus();
    const root = document.getElementById('root');
    if (root === null) return;
    root.inert = true;
    return () => {
      root.inert = false;
    };
  }, []);

  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key === 'Escape') {
      event.preventDefault();
      onClose();
    } else if (event.key === 'Tab') {
      event.preventDefault();
      closeRef.current?.focus();
    }
  };

  return createPortal(
    <div className="lightbox-backdrop" data-testid="lightbox-backdrop" onClick={onClose}>
      <div
        role="dialog"
        aria-modal="true"
        aria-label={label}
        aria-describedby={caption !== null ? captionId : undefined}
        className="lightbox"
        onKeyDown={onKeyDown}
        // A tap on the photo or its caption is not a tap outside.
        onClick={(event) => event.stopPropagation()}
      >
        <button ref={closeRef} type="button" className="lightbox-close" onClick={onClose}>
          Close
        </button>
        <img src={url} alt={alt} />
        {caption !== null && (
          <p id={captionId} className="lightbox-caption">
            {caption}
          </p>
        )}
      </div>
    </div>,
    document.body,
  );
}
