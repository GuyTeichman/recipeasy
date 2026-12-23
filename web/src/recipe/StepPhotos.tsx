import { useEffect, useRef, useState } from 'react';
import type { StepPhotoOut } from '../api/generated/recipeasy.schemas';
import { Lightbox } from './Lightbox';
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
          opener={opener}
          onClose={() => setOpenId(null)}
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
