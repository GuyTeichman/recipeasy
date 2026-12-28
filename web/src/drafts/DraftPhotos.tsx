import { useId, useMemo, useState } from 'react';
import { PhotoPicker } from '../recipe-form/PhotoEditor';
import { photoTooLarge, useObjectUrl } from './localPhoto';
import {
  deleteDraftPhoto,
  type DraftPhoto,
  getDraft,
  putDraftPhoto,
  replaceRecipePhoto,
} from './store';

const NOT_KEPT = 'Could not keep the photo on this device: storage may be full.';
const ALREADY_SAVED =
  'This draft has been uploaded meanwhile: add the photo from the recipe page instead.';
/** As the server allows (MAX_STEP_PHOTOS in the step photo editor). */
const MAX_STEP_PHOTOS = 6;

/** A photo kept on the device, shown from its bytes. */
function DraftThumbnail({ photo, alt }: { photo: DraftPhoto; alt: string }) {
  const blob = useMemo(
    () => new Blob([photo.bytes], { type: photo.type }),
    // Keyed on the photo, not its bytes: a re-read gives new buffers of the same photo.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [photo.id],
  );
  const url = useObjectUrl(blob);
  return url === null ? null : <img src={url} alt={alt} className="draft-thumbnail" />;
}

/** Keep a picked file as a photo of the draft; returns why not, or null. */
async function keepPhoto(
  file: File,
  fields: Pick<DraftPhoto, 'draftId' | 'target' | 'position'>,
): Promise<string | null> {
  const tooLarge = photoTooLarge(file);
  if (tooLarge !== null) return tooLarge;
  try {
    // An upload (from another tab) may have saved the recipe since this editor opened: a photo
    // added now would go to a step the saved recipe may not have.
    const draft = await getDraft(fields.draftId);
    if (draft === undefined || draft.state === 'photos_pending') return ALREADY_SAVED;
    const write = fields.target.kind === 'recipe' ? replaceRecipePhoto : putDraftPhoto;
    await write({
      ...fields,
      id: crypto.randomUUID(),
      caption: null,
      bytes: await file.arrayBuffer(),
      type: file.type,
    });
    return null;
  } catch {
    return NOT_KEPT;
  }
}

/** The draft's own photo: one, replaced by a new pick. Uploaded after the recipe is saved. */
export function DraftRecipePhoto({
  draftId,
  keep,
  photos,
  onServer,
}: {
  draftId: string;
  /** Writes the draft to the device first if it is not there yet; false if it could not be. */
  keep: () => Promise<boolean>;
  photos: DraftPhoto[];
  /** An edit's recipe already has a photo on the server, which one added here replaces. */
  onServer: boolean;
}) {
  const headingId = useId();
  const [error, setError] = useState<string | null>(null);
  const current = photos.find((photo) => photo.target.kind === 'recipe');
  const pick = async (file: File) => {
    if (!(await keep())) return setError(NOT_KEPT);
    // Stored in place of any other, in one go: a failed pick never loses the photo there was.
    setError(await keepPhoto(file, { draftId, target: { kind: 'recipe' }, position: 0 }));
  };
  return (
    <section className="form-section photo-editor" aria-labelledby={headingId}>
      <h2 id={headingId}>Photo</h2>
      {current ? (
        <DraftThumbnail photo={current} alt="The recipe's photo, kept on this device" />
      ) : onServer ? (
        <p className="muted">The recipe has a photo on the server. One added here replaces it.</p>
      ) : (
        <p className="muted">No photo yet.</p>
      )}
      <div className="photo-actions">
        <PhotoPicker
          label={current || onServer ? 'Replace photo' : 'Add a photo'}
          disabled={false}
          onPick={pick}
        />
        {current && (
          <button
            className="button"
            type="button"
            onClick={() => void deleteDraftPhoto(current.id)}
          >
            Remove photo
          </button>
        )}
      </div>
      <p className="muted hint">
        JPEG, PNG or WebP, up to 10 MiB. Kept on this device, and uploaded after the recipe.
      </p>
      {error !== null && (
        <p role="alert" className="notice notice-error">
          {error}
        </p>
      )}
    </section>
  );
}

/** A step's photos in a draft, added and removed on the device. */
export function DraftStepPhotos({
  draftId,
  keep,
  stepKey,
  stepNumber,
  photos,
  onServer,
}: {
  draftId: string;
  /** Writes the draft to the device first if it is not there yet; false if it could not be. */
  keep: () => Promise<boolean>;
  stepKey: string;
  stepNumber: number;
  photos: DraftPhoto[];
  /** How many photos the step already has on the server: they count toward its limit. */
  onServer: number;
}) {
  const labelId = useId();
  const [error, setError] = useState<string | null>(null);
  const mine = photos.filter(
    (photo) => photo.target.kind === 'step' && photo.target.stepKey === stepKey,
  );
  const pick = async (file: File) => {
    if (!(await keep())) return setError(NOT_KEPT);
    const position = Math.max(-1, ...mine.map((photo) => photo.position)) + 1;
    setError(await keepPhoto(file, { draftId, target: { kind: 'step', stepKey }, position }));
  };
  return (
    <div className="step-photo-editor" role="group" aria-labelledby={labelId}>
      <p id={labelId} className="step-photo-label">
        Photos for step {stepNumber}
      </p>
      {mine.length > 0 && (
        <ul className="step-photo-edit-list">
          {mine.map((photo, index) => (
            <li key={photo.id} className="step-photo-edit">
              <DraftThumbnail photo={photo} alt={`Photo ${index + 1} of step ${stepNumber}`} />
              <button
                type="button"
                className="button icon-button remove"
                aria-label={`Remove photo ${index + 1} of step ${stepNumber}`}
                onClick={() => void deleteDraftPhoto(photo.id)}
              >
                ✕
              </button>
            </li>
          ))}
        </ul>
      )}
      {onServer > 0 && (
        <p className="muted hint">
          {onServer === 1 ? 'One photo' : `${onServer} photos`} already on the server.
        </p>
      )}
      {mine.length + onServer < MAX_STEP_PHOTOS && (
        <PhotoPicker label={`Add a photo to step ${stepNumber}`} disabled={false} onPick={pick} />
      )}
      {error !== null && (
        <p role="alert" className="notice notice-error">
          {error}
        </p>
      )}
    </div>
  );
}
