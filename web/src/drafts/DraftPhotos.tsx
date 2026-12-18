import { useEffect, useId, useState } from 'react';
import { PhotoPicker } from '../recipe-form/PhotoEditor';
import { deleteDraftPhoto, type DraftPhoto, MAX_PHOTO_BYTES, putDraftPhoto } from './store';

const TOO_LARGE =
  'That photo is over 10 MiB, more than the server takes: choose a smaller one, or a lower camera resolution.';
const NOT_KEPT = 'Could not keep the photo on this device: storage may be full.';
/** As the server allows (MAX_STEP_PHOTOS in the step photo editor). */
const MAX_STEP_PHOTOS = 6;

/** A photo kept on the device, shown from its bytes. */
function DraftThumbnail({ photo, alt }: { photo: DraftPhoto; alt: string }) {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    const made = URL.createObjectURL(new Blob([photo.bytes], { type: photo.type }));
    // An object URL is an outside resource made and freed with the photo: the effect is its owner.
    // oxlint-disable-next-line react/set-state-in-effect
    setUrl(made);
    return () => URL.revokeObjectURL(made);
  }, [photo.bytes, photo.type]);
  return url === null ? null : <img src={url} alt={alt} className="draft-thumbnail" />;
}

/** Keep a picked file as a photo of the draft; returns why not, or null. */
async function keepPhoto(
  file: File,
  fields: Pick<DraftPhoto, 'draftId' | 'target' | 'position'>,
): Promise<string | null> {
  if (file.size > MAX_PHOTO_BYTES) return TOO_LARGE;
  try {
    await putDraftPhoto({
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
export function DraftRecipePhoto({ draftId, photos }: { draftId: string; photos: DraftPhoto[] }) {
  const headingId = useId();
  const [error, setError] = useState<string | null>(null);
  const current = photos.find((photo) => photo.target.kind === 'recipe');
  const pick = async (file: File) => {
    const problem = await keepPhoto(file, { draftId, target: { kind: 'recipe' }, position: 0 });
    setError(problem);
    // The new one in, then the old one out: a failed pick never loses the photo there was.
    if (problem === null && current) await deleteDraftPhoto(current.id);
  };
  return (
    <section className="form-section photo-editor" aria-labelledby={headingId}>
      <h2 id={headingId}>Photo</h2>
      {current ? (
        <DraftThumbnail photo={current} alt="The recipe's photo, kept on this device" />
      ) : (
        <p className="muted">No photo yet.</p>
      )}
      <div className="photo-actions">
        <PhotoPicker
          label={current ? 'Replace photo' : 'Add a photo'}
          disabled={false}
          onPick={pick}
        />
        {current && (
          <button type="button" onClick={() => void deleteDraftPhoto(current.id)}>
            Remove photo
          </button>
        )}
      </div>
      <p className="muted hint">
        JPEG, PNG or WebP, up to 10 MiB. Kept on this device, and uploaded after the recipe.
      </p>
      {error !== null && (
        <p role="alert" className="inline-error">
          {error}
        </p>
      )}
    </section>
  );
}

/** A step's photos in a draft, added and removed on the device. */
export function DraftStepPhotos({
  draftId,
  stepKey,
  stepNumber,
  photos,
}: {
  draftId: string;
  stepKey: string;
  stepNumber: number;
  photos: DraftPhoto[];
}) {
  const labelId = useId();
  const [error, setError] = useState<string | null>(null);
  const mine = photos.filter(
    (photo) => photo.target.kind === 'step' && photo.target.stepKey === stepKey,
  );
  const pick = async (file: File) => {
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
                className="icon-button remove"
                aria-label={`Remove photo ${index + 1} of step ${stepNumber}`}
                onClick={() => void deleteDraftPhoto(photo.id)}
              >
                ✕
              </button>
            </li>
          ))}
        </ul>
      )}
      {mine.length < MAX_STEP_PHOTOS && (
        <PhotoPicker label={`Add a photo to step ${stepNumber}`} disabled={false} onPick={pick} />
      )}
      {error !== null && (
        <p role="alert" className="inline-error">
          {error}
        </p>
      )}
    </div>
  );
}
