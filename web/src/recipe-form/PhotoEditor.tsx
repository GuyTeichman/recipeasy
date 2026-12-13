import { useQueryClient } from '@tanstack/react-query';
import { type ChangeEvent, useId, useState } from 'react';
import { deleteRecipePhoto, putRecipePhoto } from '../api/generated/recipeasy';
import { RecipePhoto } from '../recipe/RecipePhoto';

/** What the file picker offers; the server still checks the content, whatever the picker allowed. */
const ACCEPTED_TYPES = 'image/jpeg,image/png,image/webp';

const REMOVE_PHOTO_QUESTION = 'Remove this photo? It is deleted, not kept anywhere.';

/**
 * Why a photo upload or remove failed, in the server's own words when it gave any, so its limits
 * are stated in one place. Over its body limit the server refuses with a plain-text 413 and no
 * detail, hence the fallback.
 */
function photoErrorText(action: 'upload' | 'remove', error: unknown): string {
  const { status, info } = (error ?? {}) as { status?: number; info?: { detail?: unknown } };
  const detail = info?.detail;
  const prefix = `Could not ${action} the photo`;
  if (typeof detail === 'string' && detail.trim() !== '') {
    return `${prefix}: ${detail.trim().replace(/\.$/, '')}.`;
  }
  if (status === 413) return `${prefix}: the file is too large.`;
  if (status === undefined) return `${prefix}. Check that the server is running, then try again.`;
  return `${prefix}. Try again.`;
}

/**
 * Add, replace or remove a saved recipe's photo. The photo is its own resource on the server, so
 * each change is saved at once, apart from the form's Save.
 */
export function PhotoEditor({
  recipeId,
  title,
  initialUrl,
}: {
  recipeId: string;
  title: string;
  initialUrl: string | null;
}) {
  const queryClient = useQueryClient();
  const headingId = useId();
  const inputId = useId();
  const [url, setUrl] = useState(initialUrl);
  const [busy, setBusy] = useState<'upload' | 'remove' | null>(null);
  const [error, setError] = useState<string | null>(null);

  const changed = async (next: string | null) => {
    setUrl(next);
    // The list and the view show the photo. Mark them stale without refetching this page's own
    // queries, which would only re-read the recipe under the form.
    await queryClient.invalidateQueries({ refetchType: 'none' });
  };

  const upload = async (event: ChangeEvent<HTMLInputElement>) => {
    const input = event.currentTarget;
    const file = input.files?.[0];
    if (file === undefined) return;
    setBusy('upload');
    setError(null);
    try {
      const saved = await putRecipePhoto(recipeId, { file });
      await changed(saved.photo_url);
    } catch (failure) {
      setError(photoErrorText('upload', failure));
    } finally {
      setBusy(null);
      // Picking the same file again after a failure should try again, not be ignored as "no change".
      input.value = '';
    }
  };

  const remove = async () => {
    if (!window.confirm(REMOVE_PHOTO_QUESTION)) return;
    setBusy('remove');
    setError(null);
    try {
      await deleteRecipePhoto(recipeId);
      await changed(null);
    } catch (failure) {
      setError(photoErrorText('remove', failure));
    } finally {
      setBusy(null);
    }
  };

  return (
    <section className="form-section photo-editor" aria-labelledby={headingId}>
      <h2 id={headingId}>Photo</h2>
      {url !== null ? (
        <RecipePhoto url={url} title={title} />
      ) : (
        <p className="muted">No photo yet.</p>
      )}
      <div className="photo-actions">
        {/* Visually hidden, but still the focusable control; its label is styled as the button. */}
        <input
          id={inputId}
          type="file"
          className="sr-only"
          accept={ACCEPTED_TYPES}
          disabled={busy !== null}
          onChange={upload}
        />
        <label htmlFor={inputId} className="button-link">
          {url !== null ? 'Replace photo' : 'Add a photo'}
        </label>
        {url !== null && (
          <button type="button" onClick={remove} disabled={busy !== null}>
            Remove photo
          </button>
        )}
      </div>
      {busy !== null && (
        <p role="status">{busy === 'upload' ? 'Uploading the photo…' : 'Removing the photo…'}</p>
      )}
      <p className="muted hint">JPEG, PNG or WebP. Photo changes are saved straight away.</p>
      {error !== null && (
        <p role="alert" className="inline-error">
          {error}
        </p>
      )}
    </section>
  );
}

/** The photo section of a recipe not yet saved: there is nothing to attach a photo to. */
export function PhotoAfterSaving() {
  const headingId = useId();
  return (
    <section className="form-section photo-editor" aria-labelledby={headingId}>
      <h2 id={headingId}>Photo</h2>
      <p className="muted">Save the recipe first, then add a photo from its edit page.</p>
    </section>
  );
}
