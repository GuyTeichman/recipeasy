import { useQueryClient } from '@tanstack/react-query';
import { useId, useRef, useState } from 'react';
import {
  deleteVariantPhoto,
  getGetVariantQueryKey,
  getListVariantsQueryKey,
  getViewVariantQueryKey,
  putVariantPhoto,
} from '../api/generated/recipeasy';
import type { VariantOut } from '../api/generated/recipeasy.schemas';
import { useOffline } from '../offline/connection';
import { PhotoPicker } from '../recipe-form/PhotoEditor';
import { photoErrorText } from '../recipe-form/photoChanges';
import { RecipePhoto } from '../recipe/RecipePhoto';

const REMOVE_QUESTION =
  'Remove this variant’s photo? It is deleted, not kept anywhere; the base recipe’s shows instead.';
const NO_PHOTO = 'No photo of its own: it shows the base recipe’s.';

/**
 * Add, replace or remove a saved variant's own photo of the finished dish (#176). The photo is its
 * own resource on the server, so each change is saved at once, apart from the form's Save, and it
 * never touches the variant's patch. Without one, the variant shows its base's photo. Offline the
 * buttons are off: the page's offline lock says why, and the photo needs the server anyway. `url`
 * comes from the cached variant, which every change updates, so a refetch shows what the server
 * now holds.
 */
export function VariantPhotoEditor({
  recipeId,
  variantId,
  title,
  url,
}: {
  recipeId: string;
  variantId: string;
  title: string;
  url: string | null;
}) {
  const queryClient = useQueryClient();
  const offline = useOffline();
  const headingId = useId();
  const headingRef = useRef<HTMLHeadingElement>(null);
  const [busy, setBusy] = useState<'upload' | 'remove' | null>(null);
  const [error, setError] = useState<string | null>(null);

  // The cached variant is updated in place: refetching it would rebuild the form's starting point
  // under the cook's edits, as the recipe's photo editor also avoids. Its listing and its views
  // read the photo too; an open one refetches, even when the change lands after leaving.
  const changed = (photoUrl: string | null) => {
    queryClient.setQueryData<VariantOut>(getGetVariantQueryKey(recipeId, variantId), (cached) =>
      cached === undefined ? cached : { ...cached, photo_url: photoUrl },
    );
    const views = getViewVariantQueryKey(recipeId, variantId)[0];
    void queryClient.invalidateQueries({
      predicate: ({ queryKey: [path] }) =>
        path === getListVariantsQueryKey(recipeId)[0] ||
        (typeof path === 'string' && path.startsWith(views)),
    });
  };

  const upload = async (file: File) => {
    setBusy('upload');
    setError(null);
    try {
      const saved = await putVariantPhoto(recipeId, variantId, { file });
      changed(saved.photo_url);
    } catch (failure) {
      setError(photoErrorText('upload', failure));
    } finally {
      setBusy(null);
    }
  };

  const remove = async () => {
    if (!window.confirm(REMOVE_QUESTION)) return;
    setBusy('remove');
    setError(null);
    try {
      await deleteVariantPhoto(recipeId, variantId);
      changed(null);
      // The Remove button that had focus is gone; keep focus here, not at the top of the page.
      headingRef.current?.focus();
    } catch (failure) {
      setError(photoErrorText('remove', failure));
    } finally {
      setBusy(null);
    }
  };

  const disabled = busy !== null || offline;
  return (
    <section className="form-section photo-editor" aria-labelledby={headingId}>
      <h2 id={headingId} ref={headingRef} tabIndex={-1}>
        Photo
      </h2>
      {url !== null ? <RecipePhoto url={url} title={title} /> : <p className="muted">{NO_PHOTO}</p>}
      <div className="photo-actions">
        <PhotoPicker
          label={url !== null ? 'Replace photo' : 'Add a photo'}
          disabled={disabled}
          onPick={upload}
        />
        {url !== null && (
          <button type="button" onClick={remove} disabled={disabled}>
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
        JPEG, PNG or WebP. Photo changes are saved straight away. The step photos are the base
        recipe’s.
      </p>
      {error !== null && (
        <p role="alert" className="inline-error">
          {error}
        </p>
      )}
    </section>
  );
}

/** The photo section of a variant not yet created: there is nothing to attach a photo to. */
export function VariantPhotoAfterSaving() {
  const headingId = useId();
  return (
    <section className="form-section photo-editor" aria-labelledby={headingId}>
      <h2 id={headingId}>Photo</h2>
      <p className="muted">
        Create the variant first, then give it a photo of its own from its edit page.
      </p>
      <p className="muted hint">Until then, and without one, it shows the base recipe’s.</p>
    </section>
  );
}
