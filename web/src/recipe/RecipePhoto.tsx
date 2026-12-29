import { useRef, useState } from 'react';
import { useOffline } from '../offline/connection';
import { Lightbox } from './Lightbox';
import { PhotoPlaceholder } from './PhotoPlaceholder';
import { useLoadable } from './useLoadable';

/**
 * A list card's photo, or the placeholder without one. Decorative (`alt=""`): it sits in the same
 * link as the recipe's title, so describing it would only make a screen reader say the title twice.
 */
export function RecipeThumbnail({ url }: { url: string | null }) {
  const [shown, fail] = useLoadable(url);
  if (shown === null) return <PhotoPlaceholder />;
  return (
    <img
      className="recipe-thumbnail"
      src={shown}
      alt=""
      // The box is fixed in CSS too; the attributes reserve it even before the stylesheet applies.
      width={72}
      height={72}
      loading="lazy"
      decoding="async"
      onError={fail}
    />
  );
}

/**
 * A recipe's photo in a fixed 4:3 frame, so the page does not jump when it loads; nothing without
 * one. `caption` says whose photo it is when that is not the page's own (a variant showing its
 * base's, #176).
 */
export function RecipePhoto({
  url,
  title,
  caption,
}: {
  url: string | null;
  title: string;
  caption?: string;
}) {
  const [shown, fail] = useLoadable(url);
  if (shown === null) return null;
  return (
    <figure className="recipe-photo">
      {/* The title alone: a screen reader already says it is an image. */}
      <img src={shown} alt={title} width={800} height={600} onError={fail} />
      {caption !== undefined && <figcaption className="muted">{caption}</figcaption>}
    </figure>
  );
}

/**
 * A recipe's photo as a small square beside its title; a tap shows it large. Nothing without one, or
 * when it fails to load online. Offline, a photo that fails to load is one this device did not keep:
 * the plate stands in its place and says so (#412), so the cook knows it is not lost. `caption` says
 * whose photo it is when that is not the page's own (#176).
 */
export function RecipePhotoButton({
  url,
  title,
  caption = null,
}: {
  url: string | null;
  title: string;
  caption?: string | null;
}) {
  const [shown, fail] = useLoadable(url);
  const [open, setOpen] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  const offline = useOffline();
  if (shown === null) {
    if (url === null || !offline) return null;
    return (
      <figure className="recipe-photo-missing">
        <PhotoPlaceholder />
        <figcaption className="muted">Photo not on this device</figcaption>
      </figure>
    );
  }
  // The dialog and the button say it is a photo; the image itself only whose, as a screen reader
  // already says it is an image.
  const name = `Photo of ${title}`;
  return (
    <>
      <button
        ref={button}
        type="button"
        className="recipe-photo-button"
        aria-label={`Enlarge: ${name}${caption === null ? '' : ` (${caption})`}`}
        onClick={() => setOpen(true)}
      >
        <img src={shown} alt={title} width={76} height={76} onError={fail} />
      </button>
      {open && (
        <Lightbox
          url={shown}
          label={name}
          alt={title}
          caption={caption}
          opener={button}
          onClose={() => setOpen(false)}
        />
      )}
    </>
  );
}
