/** Which step each photo an import suggests is on (#310), in the review: pure steps, nothing here fetches. */
import type {
  ImportSaveIn,
  ImportStepPhotoOut,
  RecipeReplace,
} from '../api/generated/recipeasy.schemas';

/** The server's limit. */
export const MAX_STEP_PHOTOS = 6;

/**
 * The photos on each step, by the step's form key: their ids, in order. So a photo goes where its step
 * goes. An id the import has no photo of any more (dismissed) and a key that is gone (its step was
 * removed) count for nothing: `photosOn` and `onNoStep` say what holds now.
 */
export type Placement = Readonly<Record<string, readonly string[]>>;

/** A step's photos, in order. */
export function photosOn(
  placement: Placement,
  photos: readonly ImportStepPhotoOut[],
  stepKey: string,
): ImportStepPhotoOut[] {
  return (placement[stepKey] ?? []).flatMap((id) => photos.find((photo) => photo.id === id) ?? []);
}

/** The body that saves an import as a recipe: the form's, with each step's photos. */
export const importSaveBody = (
  body: RecipeReplace,
  steps: readonly { key: string }[],
  placement: Placement,
  photos: readonly ImportStepPhotoOut[],
): ImportSaveIn => ({
  ...body,
  steps: body.steps.map((step, index) => ({
    ...step,
    photos: photosOn(placement, photos, steps[index]?.key ?? '').map((photo) => photo.id),
  })),
});

/** The photos on none of these steps: for the cook to put on one, or dismiss. */
export function onNoStep(
  placement: Placement,
  photos: readonly ImportStepPhotoOut[],
  steps: readonly { key: string }[],
): ImportStepPhotoOut[] {
  const placed = new Set(steps.flatMap((step) => placement[step.key] ?? []));
  return photos.filter((photo) => !placed.has(photo.id));
}

/** The placement with one photo put last on a step, off any other; unchanged if the step is full. */
export function movePhoto(
  placement: Placement,
  photos: readonly ImportStepPhotoOut[],
  photoId: string,
  toStepKey: string,
): Placement {
  const there = photosOn(placement, photos, toStepKey).map((photo) => photo.id);
  if (there.length >= MAX_STEP_PHOTOS || there.includes(photoId)) return placement;
  const without = Object.entries(placement).map(([key, ids]) => [
    key,
    ids.filter((id) => id !== photoId),
  ]);
  return { ...Object.fromEntries(without), [toStepKey]: [...there, photoId] };
}

export const PLACE_BEFORE_SAVING =
  'Put it on a step, use it as the recipe’s photo, or remove it, before saving.';

/** What stands in the way of saving: photos the cook chose to use that are on no step. Null if none. */
export function unplacedText(unplaced: readonly ImportStepPhotoOut[]): string | null {
  const chosen = unplaced.filter((photo) => photo.accepted).length;
  if (chosen === 0) return null;
  return chosen === 1
    ? 'A photo you chose to use is on no step.'
    : `${chosen} photos you chose to use are on no step.`;
}

/** Said before an import is saved as a variant, whose steps can't hold photos. Null if none is chosen. */
export function notKeptText(photos: readonly ImportStepPhotoOut[] = []): string | null {
  const chosen = photos.filter((photo) => photo.accepted).length;
  if (chosen === 0) return null;
  return `A variant can’t hold step photos: ${
    chosen === 1 ? 'the one you chose to use is' : `the ${chosen} you chose to use are`
  } not kept.`;
}
