import { useQueryClient } from '@tanstack/react-query';
import { useId, useRef, useState } from 'react';
import {
  acceptImportSuggestedPhoto,
  deleteImportPhoto,
  dismissImportSuggestedPhoto,
  getGetImportQueryKey,
  putImportPhoto,
} from '../api/generated/recipeasy';
import type { ImportJobOut } from '../api/generated/recipeasy.schemas';
import { RecipePhoto } from '../recipe/RecipePhoto';
import { PhotoPicker } from '../recipe-form/PhotoEditor';
import { photoErrorText } from '../recipe-form/photoChanges';

export const REMOVE_IMPORT_PHOTO_QUESTION = 'Remove this photo? It is deleted, not kept anywhere.';

/**
 * The photo of a recipe still in review (#220): added, replaced or removed at once, like a recipe's
 * photo, and kept by the import until "Save recipe" gives it to the recipe. Saving progress keeps
 * it; discarding the import deletes it. Each change puts the import the server returns in the cache,
 * so the review form, built once from the draft, keeps what the cook has typed.
 *
 * A photo the import found (the dish cut from a photo or a PDF page, or the page's own photo) is
 * only offered: "Use this photo?" — nothing applies it until the cook says yes.
 */
type Busy = 'upload' | 'remove' | 'accept' | 'dismiss';

const BUSY_TEXT: Record<Busy, string> = {
  upload: 'Uploading the photo…',
  remove: 'Removing the photo…',
  accept: 'Using the suggested photo…',
  dismiss: 'Turning down the suggested photo…',
};

export function ImportPhoto({
  job,
  title,
  held,
  onBusyChange,
}: {
  job: ImportJobOut;
  title: string;
  /** Whether something else is changing or saving the import: its answer and this one's would cross. */
  held: boolean;
  /** Told when a change starts and ends, so the page can hold "Save recipe" until the photo is stored. */
  onBusyChange?: (busy: boolean) => void;
}) {
  const queryClient = useQueryClient();
  const headingId = useId();
  const headingRef = useRef<HTMLHeadingElement>(null);
  const [busy, setBusyState] = useState<Busy | null>(null);
  const setBusy = (next: Busy | null) => {
    setBusyState(next);
    onBusyChange?.(next !== null);
  };
  const [error, setError] = useState<string | null>(null);
  const disabled = held || busy !== null;
  /** Put what the server said in the cache, once a reload already on its way can no longer undo it. */
  const store = async (change: (was: ImportJobOut | undefined) => ImportJobOut | undefined) => {
    const queryKey = getGetImportQueryKey(job.id);
    await queryClient.cancelQueries({ queryKey });
    queryClient.setQueryData<ImportJobOut>(queryKey, change);
  };
  const url = job.photo_url ?? null;
  const suggested = job.suggested_photo_url ?? null;
  const note = job.suggested_photo_note ?? null;
  // Changed from here or from a step (#437): what an earlier try failed with is about a photo that is gone.
  const [shown, setShown] = useState(url);
  if (shown !== url) {
    setShown(url);
    setError(null);
  }

  const upload = async (file: File) => {
    setBusy('upload');
    setError(null);
    try {
      const out = await putImportPhoto(job.id, { file });
      await store(() => out);
    } catch (failure) {
      setError(photoErrorText('upload', failure));
    } finally {
      setBusy(null);
    }
  };

  const remove = async () => {
    if (!window.confirm(REMOVE_IMPORT_PHOTO_QUESTION)) return;
    setBusy('remove');
    setError(null);
    try {
      await deleteImportPhoto(job.id);
      await store((was) => was && { ...was, photo_url: null });
      // The Remove button that had focus is gone; keep focus here, not at the top of the page.
      headingRef.current?.focus();
    } catch (failure) {
      setError(photoErrorText('remove', failure));
    } finally {
      setBusy(null);
    }
  };

  const accept = async () => {
    setBusy('accept');
    setError(null);
    try {
      const out = await acceptImportSuggestedPhoto(job.id);
      await store(() => out);
      headingRef.current?.focus(); // the buttons that had focus are gone
    } catch (failure) {
      setError(photoErrorText('change', failure));
    } finally {
      setBusy(null);
    }
  };

  const dismiss = async () => {
    setBusy('dismiss');
    setError(null);
    try {
      await dismissImportSuggestedPhoto(job.id);
      await store(
        (was) => was && { ...was, suggested_photo_url: null, suggested_photo_note: null },
      );
      headingRef.current?.focus();
    } catch (failure) {
      setError(photoErrorText('change', failure));
    } finally {
      setBusy(null);
    }
  };

  return (
    <section className="form-section photo-editor" aria-labelledby={headingId}>
      <h2 id={headingId} ref={headingRef} tabIndex={-1}>
        Photo
      </h2>
      {url !== null ? (
        <RecipePhoto url={url} title={title} />
      ) : (
        <p className="muted">No photo yet.</p>
      )}
      {suggested !== null && (
        <div className="photo-suggestion" role="group" aria-label="Suggested photo">
          <p>
            <strong>Use this photo?</strong>{' '}
            <span className="muted">
              Found in what was imported.{url !== null ? ' It would replace the photo above.' : ''}
            </span>
          </p>
          <RecipePhoto url={suggested} title={title} caption="Suggested photo" />
          <div className="photo-actions">
            <button
              className="button"
              type="button"
              onClick={() => void accept()}
              disabled={disabled}
            >
              Use this photo
            </button>
            <button
              className="button"
              type="button"
              onClick={() => void dismiss()}
              disabled={disabled}
            >
              No thanks
            </button>
          </div>
        </div>
      )}
      {suggested === null && note !== null && <p className="muted hint">{note}</p>}
      <div className="photo-actions">
        <PhotoPicker
          label={url !== null ? 'Replace photo' : 'Add a photo'}
          disabled={disabled}
          onPick={upload}
        />
        {url !== null && (
          <button
            className="button"
            type="button"
            onClick={() => void remove()}
            disabled={disabled}
          >
            Remove photo
          </button>
        )}
      </div>
      {/* Always mounted: a live region added together with its text is often not announced. */}
      <p role="status" className="live-status">
        {busy === null ? '' : BUSY_TEXT[busy]}
      </p>
      <p className="muted hint">
        JPEG, PNG or WebP. Kept with this import and saved with the recipe; discarding the import
        deletes it.
      </p>
      {error !== null && (
        <p role="alert" className="notice notice-error">
          {error}
        </p>
      )}
    </section>
  );
}
