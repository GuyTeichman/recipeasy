import { useQueryClient } from '@tanstack/react-query';
import { type ChangeEvent, useId, useRef, useState } from 'react';
import {
  deleteRecipePhoto,
  getGetRecipeQueryKey,
  getListRecipesQueryKey,
  putRecipePhoto,
} from '../api/generated/recipeasy';
import type { RecipeOut } from '../api/generated/recipeasy.schemas';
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
 * each change is saved at once, apart from the form's Save. `url` comes from the cached recipe,
 * which every change updates, so leaving and coming back shows what the server now holds.
 */
export function PhotoEditor({
  recipeId,
  title,
  url,
}: {
  recipeId: string;
  title: string;
  url: string | null;
}) {
  const queryClient = useQueryClient();
  const headingId = useId();
  const inputId = useId();
  const headingRef = useRef<HTMLHeadingElement>(null);
  const [busy, setBusy] = useState<'upload' | 'remove' | null>(null);
  const [error, setError] = useState<string | null>(null);

  /**
   * Record a photo change. The cached recipe is updated in place (re-reading it would refetch the
   * recipe under the form); the list and this recipe's views are invalidated, so an open one
   * refetches even when the change lands after the editor has been left.
   */
  const changed = (update: (recipe: RecipeOut) => RecipeOut) => {
    queryClient.setQueryData(getGetRecipeQueryKey(recipeId), (cached) =>
      cached === undefined ? cached : update(cached),
    );
    void queryClient.invalidateQueries({
      predicate: ({ queryKey: [path] }) =>
        typeof path === 'string' &&
        (path === getListRecipesQueryKey()[0] || path.startsWith(`/api/recipes/${recipeId}/`)),
    });
  };

  const upload = async (event: ChangeEvent<HTMLInputElement>) => {
    const input = event.currentTarget;
    const file = input.files?.[0];
    if (file === undefined) return;
    setBusy('upload');
    setError(null);
    try {
      const saved = await putRecipePhoto(recipeId, { file });
      changed(() => saved);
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
      changed((recipe) => ({ ...recipe, photo_url: null }));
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
      {/* Always mounted: a live region added together with its text is often not announced. */}
      <p role="status" className="photo-status">
        {busy === 'upload'
          ? 'Uploading the photo…'
          : busy === 'remove'
            ? 'Removing the photo…'
            : ''}
      </p>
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
