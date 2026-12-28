import { type KeyboardEvent, useId, useLayoutEffect, useRef, useState } from 'react';
import { addStepPhoto, deleteStepPhoto, updateStepPhoto } from '../api/generated/recipeasy';
import type { RecipeOut, StepPhotoOut } from '../api/generated/recipeasy.schemas';
import { StepThumbnail } from '../recipe/StepPhotos';
import { PhotoPicker } from './PhotoEditor';
import { photoErrorText, useRecipePhotoChanged } from './photoChanges';

/** The server's limit; past it, the upload control is replaced by a note. */
const MAX_STEP_PHOTOS = 6;
/** The server's caption limit, so the field cannot take more than will be saved. */
const MAX_CAPTION = 300;

const REMOVE_QUESTION = 'Remove this step photo? It is deleted, not kept anywhere.';

type Busy = 'upload' | 'change' | 'remove' | null;
type Direction = 'earlier' | 'later';

const STATUS: Record<Exclude<Busy, null>, string> = {
  upload: 'Uploading the photo…',
  change: 'Moving the photo…',
  remove: 'Removing the photo…',
};

/**
 * Add, caption, reorder and remove the photos of one saved step. Like the recipe photo, each change
 * is saved at once, apart from the form's Save, and the cached recipe is updated from the answer.
 * It sits inside the recipe form, so Enter in a caption saves the caption instead of the recipe.
 */
export function StepPhotoEditor({
  recipeId,
  stepId,
  stepNumber,
  photos,
}: {
  recipeId: string;
  stepId: string;
  stepNumber: number;
  photos: StepPhotoOut[];
}) {
  const changed = useRecipePhotoChanged(recipeId);
  const labelId = useId();
  const idBase = useId();
  const labelRef = useRef<HTMLParagraphElement>(null);
  const [busy, setBusy] = useState<Busy>(null);
  const [error, setError] = useState<string | null>(null);
  // Captions as typed and not yet saved, by photo id; a saved one shows the server's value again.
  const [typed, setTyped] = useState<Record<string, string>>({});
  // Captions being saved, by photo id: the value sent. A ref, so Enter then blur (before the next
  // render) still sees the first save and does not send a second; `savingCaptions` drives the status.
  const captionsInFlight = useRef<Record<string, string>>({});
  const [savingCaptions, setSavingCaptions] = useState(0);
  // A moved photo whose button should get focus once the step shows it in its new place.
  const moved = useRef<{ id: string; to: number; direction: Direction } | null>(null);

  useLayoutEffect(() => {
    const target = moved.current;
    // Wait until the buttons are enabled again and the cached recipe shows the new order.
    if (target === null || busy !== null || photos[target.to]?.id !== target.id) return;
    moved.current = null;
    // The same button, or the other one if the photo has reached that end.
    const atEnd =
      target.direction === 'earlier' ? target.to === 0 : target.to === photos.length - 1;
    const direction = atEnd ? opposite(target.direction) : target.direction;
    document.getElementById(`${idBase}-${target.id}-${direction}`)?.focus();
  });

  /**
   * Record this step's photos from a reply. Only this step's photos are taken from it: a reply to
   * an earlier request for another step may arrive after a newer one and must not roll it back.
   */
  const savedPhotos = (saved: RecipeOut) => {
    const photosNow = saved.steps.find((step) => step.id === stepId)?.photos;
    if (photosNow !== undefined) changed((recipe) => withStepPhotos(recipe, stepId, photosNow));
    return photosNow ?? [];
  };

  const run = async (kind: Exclude<Busy, null>, action: () => Promise<void>) => {
    setBusy(kind);
    setError(null);
    try {
      await action();
    } catch (failure) {
      setError(photoErrorText(kind, failure));
      // The button that was pressed was disabled while busy, so focus has gone; keep it here.
      if (kind !== 'upload') labelRef.current?.focus();
    } finally {
      setBusy(null);
    }
  };

  const upload = (file: File) =>
    run('upload', async () => {
      const after = savedPhotos(await addStepPhoto(recipeId, stepId, { file }));
      // The picker that had focus is replaced by the note about the limit.
      if (after.length >= MAX_STEP_PHOTOS) labelRef.current?.focus();
    });

  /**
   * Save a caption, apart from `busy`: leaving the field happens on mousedown, so a busy state would
   * disable the button being clicked before its click lands.
   */
  const saveCaption = async (photo: StepPhotoOut) => {
    const value = typed[photo.id];
    if (value === undefined || value.trim() === (photo.caption ?? '')) return;
    if (captionsInFlight.current[photo.id] === value) return; // already on its way
    captionsInFlight.current[photo.id] = value;
    setSavingCaptions((count) => count + 1);
    setError(null);
    try {
      savedPhotos(await updateStepPhoto(recipeId, stepId, photo.id, { caption: value }));
      // Text typed while it was saving is newer than the reply: keep it.
      setTyped((current) => {
        if (current[photo.id] !== value) return current;
        const { [photo.id]: _saved, ...rest } = current;
        return rest;
      });
    } catch (failure) {
      setError(photoErrorText('change', failure));
    } finally {
      if (captionsInFlight.current[photo.id] === value) delete captionsInFlight.current[photo.id];
      setSavingCaptions((count) => count - 1);
    }
  };

  const move = (photo: StepPhotoOut, to: number, direction: Direction) =>
    run('change', async () => {
      savedPhotos(await updateStepPhoto(recipeId, stepId, photo.id, { position: to }));
      moved.current = { id: photo.id, to, direction };
    });

  const remove = (photo: StepPhotoOut) => {
    if (!window.confirm(REMOVE_QUESTION)) return;
    return run('remove', async () => {
      await deleteStepPhoto(recipeId, stepId, photo.id);
      changed((recipe) => withoutPhoto(recipe, stepId, photo.id));
      // The Remove button that had focus is gone; keep focus here, not at the top of the page.
      labelRef.current?.focus();
    });
  };

  const onCaptionKey = (event: KeyboardEvent<HTMLInputElement>, photo: StepPhotoOut) => {
    if (event.key !== 'Enter') return;
    event.preventDefault(); // not the recipe form's submit
    void saveCaption(photo);
  };

  return (
    <div className="step-photo-editor" role="group" aria-labelledby={labelId}>
      <p id={labelId} ref={labelRef} tabIndex={-1} className="step-photo-label">
        Photos for step {stepNumber}
      </p>
      {photos.length > 0 && (
        <ul className="step-photo-edit-list">
          {photos.map((photo, index) => {
            const which = `photo ${index + 1} of step ${stepNumber}`;
            return (
              <li key={photo.id} className="step-photo-edit">
                <StepThumbnail url={photo.url} alt={`Photo ${index + 1} of step ${stepNumber}`} />
                <input
                  type="text"
                  dir="auto"
                  aria-label={`Caption for ${which}`}
                  placeholder="Caption (optional)"
                  maxLength={MAX_CAPTION}
                  value={typed[photo.id] ?? photo.caption ?? ''}
                  onChange={(event) =>
                    setTyped((current) => ({ ...current, [photo.id]: event.target.value }))
                  }
                  onBlur={() => void saveCaption(photo)}
                  onKeyDown={(event) => onCaptionKey(event, photo)}
                />
                <span className="item-actions">
                  <button
                    type="button"
                    id={`${idBase}-${photo.id}-earlier`}
                    className="button icon-button"
                    aria-label={`Move ${which} earlier`}
                    disabled={busy !== null || index === 0}
                    onClick={() => void move(photo, index - 1, 'earlier')}
                  >
                    ←
                  </button>
                  <button
                    type="button"
                    id={`${idBase}-${photo.id}-later`}
                    className="button icon-button"
                    aria-label={`Move ${which} later`}
                    disabled={busy !== null || index === photos.length - 1}
                    onClick={() => void move(photo, index + 1, 'later')}
                  >
                    →
                  </button>
                  <button
                    type="button"
                    className="button icon-button remove"
                    aria-label={`Remove ${which}`}
                    disabled={busy !== null}
                    onClick={() => void remove(photo)}
                  >
                    ✕
                  </button>
                </span>
              </li>
            );
          })}
        </ul>
      )}
      {photos.length < MAX_STEP_PHOTOS ? (
        <PhotoPicker
          label={`Add a photo to step ${stepNumber}`}
          disabled={busy !== null}
          onPick={upload}
        />
      ) : (
        <p className="muted hint">A step can have up to {MAX_STEP_PHOTOS} photos.</p>
      )}
      {/* Always mounted: a live region added together with its text is often not announced. */}
      <p role="status" className="live-status">
        {busy !== null ? STATUS[busy] : savingCaptions > 0 ? 'Saving the caption…' : ''}
      </p>
      {error !== null && (
        <p role="alert" className="notice notice-error">
          {error}
        </p>
      )}
    </div>
  );
}

/** A step's photo area before the step is saved: there is nothing on the server to attach to yet. */
export function StepPhotosAfterSaving() {
  return <p className="muted hint">Save the recipe to add photos to this step.</p>;
}

function opposite(direction: Direction): Direction {
  return direction === 'earlier' ? 'later' : 'earlier';
}

/** The recipe with one step's photos replaced, the rest of it as cached. */
function withStepPhotos(recipe: RecipeOut, stepId: string, photos: StepPhotoOut[]): RecipeOut {
  return {
    ...recipe,
    steps: recipe.steps.map((step) => (step.id === stepId ? { ...step, photos } : step)),
  };
}

/** The recipe with one step photo gone, as the server now holds it after a delete (204, no body). */
function withoutPhoto(recipe: RecipeOut, stepId: string, photoId: string): RecipeOut {
  return {
    ...recipe,
    steps: recipe.steps.map((step) =>
      step.id === stepId ? { ...step, photos: step.photos.filter((p) => p.id !== photoId) } : step,
    ),
  };
}
