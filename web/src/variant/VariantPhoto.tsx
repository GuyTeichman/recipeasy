import { useQueryClient } from '@tanstack/react-query';
import { useId, useRef, useState } from 'react';
import {
  deleteVariantPhoto,
  getGetVariantQueryKey,
  getListAllVariantsQueryKey,
  getListVariantsQueryKey,
  getViewVariantQueryKey,
  putVariantPhoto,
} from '../api/generated/recipeasy';
import type { VariantOut } from '../api/generated/recipeasy.schemas';
import { useOffline } from '../offline/connection';
import { photoTooLarge, useObjectUrl } from '../drafts/localPhoto';
import { PhotoPicker } from '../recipe-form/PhotoEditor';
import { photoErrorText } from '../recipe-form/photoChanges';
import { RecipePhoto } from '../recipe/RecipePhoto';

const REMOVE_QUESTION =
  'Remove this variant’s photo? It is deleted, not kept anywhere; the base recipe’s shows instead.';
const NO_PHOTO = 'No photo of its own: it shows the base recipe’s.';

/**
 * Record a change of a variant's own photo. The cached variant is updated in place: refetching it
 * would rebuild the edit form's starting point under the cook's edits, as the recipe's photo editor
 * also avoids. Its listing and its views read the photo too; an open one refetches, even when the
 * change lands after leaving.
 */
function useVariantPhotoChanged(recipeId: string, variantId: string) {
  const queryClient = useQueryClient();
  return (photoUrl: string | null) => {
    queryClient.setQueryData<VariantOut>(getGetVariantQueryKey(recipeId, variantId), (cached) =>
      cached === undefined ? cached : { ...cached, photo_url: photoUrl },
    );
    const views = getViewVariantQueryKey(recipeId, variantId)[0];
    void queryClient.invalidateQueries({
      predicate: ({ queryKey: [path] }) =>
        path === getListVariantsQueryKey(recipeId)[0] ||
        path === getListAllVariantsQueryKey()[0] ||
        (typeof path === 'string' && path.startsWith(views)),
    });
  };
}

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
  const offline = useOffline();
  const headingId = useId();
  const headingRef = useRef<HTMLHeadingElement>(null);
  const [busy, setBusy] = useState<'upload' | 'remove' | null>(null);
  const [error, setError] = useState<string | null>(null);

  const changed = useVariantPhotoChanged(recipeId, variantId);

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

/**
 * The photo section of a variant not yet created (#277): a photo picked here stays on this page,
 * shown as the edit page shows a saved one, and is uploaded once the variant is created, as a
 * draft's photos are (#106). Variants have no local drafts, so like the edit page this needs the
 * server: offline the page's lock turns the picker off.
 */
export function NewVariantPhoto({
  title,
  file,
  onChange,
}: {
  title: string;
  file: File | null;
  onChange: (file: File | null) => void;
}) {
  const headingId = useId();
  const headingRef = useRef<HTMLHeadingElement>(null);
  const offline = useOffline();
  const [error, setError] = useState<string | null>(null);
  const url = useObjectUrl(file);
  const pick = async (picked: File) => {
    // Checked as it is picked, as a draft's photo is: the variant is created before its photo is
    // sent, so a photo found too large only then would leave it without one.
    const tooLarge = photoTooLarge(picked);
    setError(tooLarge);
    if (tooLarge === null) onChange(picked);
  };
  const remove = () => {
    setError(null);
    onChange(null);
    // The Remove button that had focus is gone; keep focus here, not at the top of the page.
    headingRef.current?.focus();
  };
  return (
    <section className="form-section photo-editor" aria-labelledby={headingId}>
      <h2 id={headingId} ref={headingRef} tabIndex={-1}>
        Photo
      </h2>
      {file !== null && url !== null ? (
        <RecipePhoto url={url} title={title} />
      ) : (
        <p className="muted">{NO_PHOTO}</p>
      )}
      <div className="photo-actions">
        <PhotoPicker
          label={file !== null ? 'Replace photo' : 'Add a photo'}
          disabled={offline}
          onPick={pick}
        />
        {file !== null && (
          <button type="button" onClick={remove} disabled={offline}>
            Remove photo
          </button>
        )}
      </div>
      <p className="muted hint">
        JPEG, PNG or WebP, up to 10 MiB. Uploaded once the variant is created; nothing is sent
        before.
      </p>
      {error !== null && (
        <p role="alert" className="inline-error">
          {error}
        </p>
      )}
    </section>
  );
}

/** What the new-variant page hands the variant's page when the variant is created and its photo is not. */
export interface PhotoNotSaved {
  variantId: string;
  file: File;
  /** Why, in the words the edit page would use. */
  reason: string;
}

/**
 * Said on a just-created variant's page when the photo picked with it could not be uploaded: the
 * variant is saved and keeps the base's photo, and the cook can send the same photo again from
 * here, or dismiss this and add one from the edit page.
 */
export function VariantPhotoNotSaved({
  recipeId,
  notSaved,
  onDone,
}: {
  recipeId: string;
  notSaved: PhotoNotSaved;
  /** The photo is saved now, or the cook dismissed this. */
  onDone: () => void;
}) {
  const changed = useVariantPhotoChanged(recipeId, notSaved.variantId);
  const offline = useOffline();
  const [busy, setBusy] = useState(false);
  const [reason, setReason] = useState(notSaved.reason);
  const retry = async () => {
    setBusy(true);
    try {
      const saved = await putVariantPhoto(recipeId, notSaved.variantId, { file: notSaved.file });
      changed(saved.photo_url);
      onDone();
    } catch (failure) {
      setReason(photoErrorText('upload', failure));
      setBusy(false);
    }
  };
  return (
    <div role="alert" className="photo-not-saved inline-error">
      <p>
        The variant was created, but its photo was not saved. {reason} Until it has one, it shows
        the base recipe’s.
      </p>
      <p className="photo-actions">
        <button type="button" onClick={() => void retry()} disabled={busy || offline}>
          Try again
        </button>
        <button type="button" onClick={onDone} disabled={busy}>
          Dismiss
        </button>
      </p>
      <p role="status" className="live-status">
        {busy ? 'Uploading the photo…' : ''}
      </p>
    </div>
  );
}
