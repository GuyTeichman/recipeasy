import { useQueryClient } from '@tanstack/react-query';
import { useId, useRef, useState } from 'react';
import {
  deleteImportPhoto,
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
 */
export function ImportPhoto({
  job,
  title,
  onBusyChange,
}: {
  job: ImportJobOut;
  title: string;
  /** Told when a change starts and ends, so the page can hold "Save recipe" until the photo is stored. */
  onBusyChange?: (busy: boolean) => void;
}) {
  const queryClient = useQueryClient();
  const headingId = useId();
  const headingRef = useRef<HTMLHeadingElement>(null);
  const [busy, setBusyState] = useState<'upload' | 'remove' | null>(null);
  const setBusy = (next: 'upload' | 'remove' | null) => {
    setBusyState(next);
    onBusyChange?.(next !== null);
  };
  const [error, setError] = useState<string | null>(null);
  const url = job.photo_url ?? null;

  const upload = async (file: File) => {
    setBusy('upload');
    setError(null);
    try {
      const out = await putImportPhoto(job.id, { file });
      queryClient.setQueryData(getGetImportQueryKey(job.id), out);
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
      queryClient.setQueryData<ImportJobOut>(getGetImportQueryKey(job.id), (was) =>
        was === undefined ? was : { ...was, photo_url: null },
      );
      // The Remove button that had focus is gone; keep focus here, not at the top of the page.
      headingRef.current?.focus();
    } catch (failure) {
      setError(photoErrorText('remove', failure));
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
      <div className="photo-actions">
        <PhotoPicker
          label={url !== null ? 'Replace photo' : 'Add a photo'}
          disabled={busy !== null}
          onPick={upload}
        />
        {url !== null && (
          <button type="button" onClick={() => void remove()} disabled={busy !== null}>
            Remove photo
          </button>
        )}
      </div>
      {/* Always mounted: a live region added together with its text is often not announced. */}
      <p role="status" className="live-status">
        {busy === 'upload'
          ? 'Uploading the photo…'
          : busy === 'remove'
            ? 'Removing the photo…'
            : ''}
      </p>
      <p className="muted hint">
        JPEG, PNG or WebP. Kept with this import and saved with the recipe; discarding the import
        deletes it.
      </p>
      {error !== null && (
        <p role="alert" className="inline-error">
          {error}
        </p>
      )}
    </section>
  );
}
