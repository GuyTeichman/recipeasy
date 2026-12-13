import { useState } from 'react';
import { PhotoPlaceholder } from './PhotoPlaceholder';

/**
 * The URL to show, or null when there is none or it failed to load. Remembering which URL failed,
 * not just that one did, lets a new upload (a new `?v=`) try again.
 */
function useLoadable(url: string | null): [string | null, () => void] {
  const [failed, setFailed] = useState<string | null>(null);
  return [url !== null && url !== failed ? url : null, () => setFailed(url)];
}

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

/** A recipe's photo in a fixed 4:3 frame, so the page does not jump when it loads; nothing without one. */
export function RecipePhoto({ url, title }: { url: string | null; title: string }) {
  const [shown, fail] = useLoadable(url);
  if (shown === null) return null;
  return (
    <figure className="recipe-photo">
      <img src={shown} alt={`Photo of ${title}`} width={800} height={600} onError={fail} />
    </figure>
  );
}
