/** A photo picked on this device and not yet on the server: a draft's (#106), or a new variant's (#277). */
import { useEffect, useState } from 'react';
import { MAX_PHOTO_BYTES } from './store';

const TOO_LARGE =
  'That photo is over 10 MiB, more than the server takes: choose a smaller one, or a lower camera resolution.';

/**
 * An object URL for a photo still on this device (a draft's, or one picked for a variant not yet
 * created), freed when the photo changes or the caller goes; null until made.
 */
export function useObjectUrl(blob: Blob | null): string | null {
  // Kept with the photo it was made for: a new photo's first render must not show the URL of the
  // one before, which the effect's cleanup revokes (a broken image the loader would then hide).
  const [made, setMade] = useState<{ blob: Blob; url: string } | null>(null);
  useEffect(() => {
    if (blob === null) return undefined;
    const url = URL.createObjectURL(blob);
    // An object URL is an outside resource made and freed with the photo: the effect is its owner.
    // oxlint-disable-next-line react/set-state-in-effect
    setMade({ blob, url });
    return () => URL.revokeObjectURL(url);
  }, [blob]);
  return made !== null && made.blob === blob ? made.url : null;
}

/** Why a picked photo cannot be kept to upload later, or null: the server would refuse it. */
export function photoTooLarge(file: File): string | null {
  return file.size > MAX_PHOTO_BYTES ? TOO_LARGE : null;
}
