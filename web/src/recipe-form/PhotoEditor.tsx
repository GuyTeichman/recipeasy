import { type ChangeEvent, useId, useRef, useState } from 'react';
import { deleteRecipePhoto, putRecipePhoto } from '../api/generated/recipeasy';
import { RecipePhoto } from '../recipe/RecipePhoto';
import { ACCEPTED_TYPES, photoErrorText, useRecipePhotoChanged } from './photoChanges';

const REMOVE_PHOTO_QUESTION = 'Remove this photo? It is deleted, not kept anywhere.';

/**
 * A file picker for one image, styled as a button: the input is visually hidden but stays the
 * focusable control, and its label is what shows. Its value is cleared after each pick, so picking
 * the same file again after a failure tries again instead of being ignored as "no change".
 */
export function PhotoPicker({
  label,
  disabled,
  onPick,
}: {
  label: string;
  disabled: boolean;
  onPick: (file: File) => Promise<void>;
}) {
  const inputId = useId();
  const pick = async (event: ChangeEvent<HTMLInputElement>) => {
    const input = event.currentTarget;
    const file = input.files?.[0];
    if (file === undefined) return;
    try {
      await onPick(file);
    } finally {
      input.value = '';
    }
  };
  return (
    <>
      <input
        id={inputId}
        type="file"
        className="sr-only file-input"
        accept={ACCEPTED_TYPES}
        disabled={disabled}
        onChange={pick}
      />
      <label htmlFor={inputId} className="button">
        {label}
      </label>
    </>
  );
}

/**
 * The photo section of a saved recipe or variant: add, replace or remove its photo, each saved at
 * once by `save` and `remove`, apart from the form's Save.
 */
export function SavedPhotoEditor({
  title,
  url,
  noPhoto,
  hint,
  removeQuestion,
  offline = false,
  save,
  remove: removeSaved,
}: {
  title: string;
  url: string | null;
  /** Said in place of a photo when it has none. */
  noPhoto: string;
  hint: string;
  removeQuestion: string;
  /** The buttons are off: a photo change needs the server. */
  offline?: boolean;
  /** Send the photo and record the change; rejects with the API's error. */
  save: (file: File) => Promise<void>;
  remove: () => Promise<void>;
}) {
  const headingId = useId();
  const headingRef = useRef<HTMLHeadingElement>(null);
  const [busy, setBusy] = useState<'upload' | 'remove' | null>(null);
  const [error, setError] = useState<string | null>(null);

  const upload = async (file: File) => {
    setBusy('upload');
    setError(null);
    try {
      await save(file);
    } catch (failure) {
      setError(photoErrorText('upload', failure));
    } finally {
      setBusy(null);
    }
  };

  const remove = async () => {
    if (!window.confirm(removeQuestion)) return;
    setBusy('remove');
    setError(null);
    try {
      await removeSaved();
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
      {url !== null ? <RecipePhoto url={url} title={title} /> : <p className="muted">{noPhoto}</p>}
      <div className="photo-actions">
        <PhotoPicker
          label={url !== null ? 'Replace photo' : 'Add a photo'}
          disabled={disabled}
          onPick={upload}
        />
        {url !== null && (
          <button className="button" type="button" onClick={remove} disabled={disabled}>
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
      <p className="muted hint">{hint}</p>
      {error !== null && (
        <p role="alert" className="notice notice-error">
          {error}
        </p>
      )}
    </section>
  );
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
  const changed = useRecipePhotoChanged(recipeId);
  return (
    <SavedPhotoEditor
      title={title}
      url={url}
      noPhoto="No photo yet."
      hint="JPEG, PNG or WebP. Photo changes are saved straight away."
      removeQuestion={REMOVE_PHOTO_QUESTION}
      save={async (file) => {
        const saved = await putRecipePhoto(recipeId, { file });
        changed(() => saved);
      }}
      remove={async () => {
        await deleteRecipePhoto(recipeId);
        changed((recipe) => ({ ...recipe, photo_url: null }));
      }}
    />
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
