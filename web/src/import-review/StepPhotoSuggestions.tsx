import { type ReactNode, useState } from 'react';
import type { ImportStepPhotoOut } from '../api/generated/recipeasy.schemas';
import { StepThumbnail } from '../recipe/StepPhotos';
import type { StepDraft } from '../recipe-form/draft';
import { MAX_STEP_PHOTOS, onNoStep, photosOn } from './stepPhotos';
import { NO_STEP, photosId, type StepPhotos } from './useStepPhotos';

interface Shared {
  stepPhotos: StepPhotos;
  /** The steps as they stand in the form, to move a photo to. */
  steps: readonly StepDraft[];
  disabled: boolean;
}

/** The photos an import suggests for one step (#310): each is only offered until the cook uses it. */
export function StepPhotoSuggestions({
  stepKey,
  stepNumber,
  ...shared
}: { stepKey: string; stepNumber: number } & Shared) {
  const photos = photosOn(shared.stepPhotos.placement, shared.stepPhotos.photos, stepKey);
  const offered = photos.filter((photo) => !photo.accepted).length;
  return (
    <div
      id={photosId(stepKey)}
      tabIndex={-1}
      role="group"
      aria-label={`Photos for step ${stepNumber}`}
    >
      <PhotoGroup place={stepKey} photos={photos} where={`step ${stepNumber}`} {...shared}>
        {offered > 0 ? (
          <>
            <strong>{offered === 1 ? 'Use this photo?' : 'Use these photos?'}</strong>{' '}
            <span className="muted">Found in what was imported.</span>
          </>
        ) : (
          <strong>Photos for step {stepNumber}</strong>
        )}
      </PhotoGroup>
    </div>
  );
}

/** Above the steps: "Use all step photos", and the photos that are on no step. */
export function StepPhotosNote({ stepPhotos, steps, disabled }: Shared) {
  const { photos, placement } = stepPhotos;
  const unplaced = onNoStep(placement, photos, steps);
  // One on no step is left as it is: used, it would only stand in the way of saving.
  const offered = photos.filter((photo) => !photo.accepted && !unplaced.includes(photo));
  return (
    <div id={photosId(NO_STEP)} tabIndex={-1} role="group" aria-label="Step photos">
      {offered.length >= 2 && (
        <div className="photo-suggestion">
          <p>{offered.length} photos were found for the steps. None is kept unless you use it.</p>
          <button
            className="button"
            type="button"
            disabled={disabled}
            onClick={() => void stepPhotos.acceptAll(offered.map((photo) => photo.id))}
          >
            Use all step photos
          </button>
        </div>
      )}
      <PhotoGroup
        place={NO_STEP}
        photos={unplaced}
        where="those on no step"
        stepPhotos={stepPhotos}
        steps={steps}
        disabled={disabled}
      >
        <strong>Photos on no step</strong>{' '}
        <span className="muted">
          Their step was removed, or the recipe was read again.{' '}
          {steps.length > 0
            ? 'Move each to the step it shows, or use it as the recipe’s photo.'
            : 'Add a step to put them on, or use one as the recipe’s photo.'}
        </span>
      </PhotoGroup>
    </div>
  );
}

/** A place's photos, each with what can be done with it; only why the last change failed when it has none. */
function PhotoGroup({
  place,
  photos,
  where,
  children,
  stepPhotos,
  steps,
  disabled,
}: {
  place: string;
  photos: readonly ImportStepPhotoOut[];
  /** "step 2": named with each photo's place, on its controls. */
  where: string;
  children: ReactNode;
} & Shared) {
  const failure = stepPhotos.failure?.place === place ? stepPhotos.failure.text : null;
  if (photos.length === 0) return failure === null ? null : <Failure text={failure} />;
  return (
    <div className="photo-suggestion">
      <p>{children}</p>
      <ul className="step-photo-edit-list">
        {photos.map((photo, index) => {
          const which = `photo ${index + 1} of ${where}`;
          return (
            <li key={photo.id} className="step-photo-suggestion">
              <StepThumbnail url={photo.url} alt={`Suggested ${which}`} />
              <div>
                {photo.accepted && place !== NO_STEP && (
                  <p className="muted small">Used: saved with this step.</p>
                )}
                {photo.best_guess && !photo.accepted && stepPhotos.asImported(photo.id, place) && (
                  <p className="best-guess">
                    Best guess: matched by how it looks. Check that it shows this step.
                  </p>
                )}
                <div className="photo-actions">
                  {!photo.accepted && place !== NO_STEP && (
                    <button
                      className="button"
                      type="button"
                      aria-label={`Use ${which}`}
                      disabled={disabled}
                      onClick={() => void stepPhotos.accept(photo.id, which, place)}
                    >
                      Use
                    </button>
                  )}
                  <button
                    className="button"
                    type="button"
                    aria-label={`${photo.accepted ? 'Remove' : 'No thanks to'} ${which}`}
                    disabled={disabled}
                    onClick={() => void stepPhotos.dismiss(photo, which, place)}
                  >
                    {photo.accepted ? 'Remove' : 'No thanks'}
                  </button>
                </div>
                <MovePhoto
                  photoId={photo.id}
                  which={which}
                  place={place}
                  stepPhotos={stepPhotos}
                  steps={steps}
                  disabled={disabled}
                />
              </div>
            </li>
          );
        })}
      </ul>
      {failure !== null && <Failure text={failure} />}
    </div>
  );
}

/** The choice in "Move to…" that is no step: the recipe's own photo (#437). */
const AS_MAIN = 'recipe-photo';

/** Choosing a place and moving there are two acts: with a keyboard, a select changes on each arrow press. */
function MovePhoto({
  photoId,
  which,
  place,
  stepPhotos,
  steps,
  disabled,
}: { photoId: string; which: string; place: string } & Shared) {
  const [chosen, setChosen] = useState('');
  const options = steps.map((step, index) => ({
    key: step.key,
    number: index + 1,
    full: photosOn(stepPhotos.placement, stepPhotos.photos, step.key).length >= MAX_STEP_PHOTOS,
  }));
  // The step chosen may have been removed or filled since.
  const target = options.find((step) => step.key === chosen && !step.full);
  const asMain = chosen === AS_MAIN;
  const move = () => {
    if (asMain) void stepPhotos.makeMain(photoId, which, place);
    else if (target) stepPhotos.move(photoId, which, target.key, target.number);
  };
  return (
    <div className="photo-actions">
      <select
        aria-label={`Where to move ${which}`}
        disabled={disabled}
        value={asMain ? AS_MAIN : (target?.key ?? '')}
        onChange={(event) => setChosen(event.target.value)}
      >
        <option value="">Move to…</option>
        <option value={AS_MAIN}>Use as the recipe’s photo</option>
        {options
          .filter((step) => step.key !== place)
          .map((step) => (
            <option key={step.key} value={step.key} disabled={step.full}>
              Step {step.number}
              {step.full ? ' (full)' : ''}
            </option>
          ))}
      </select>
      <button
        className="button"
        type="button"
        aria-label={`Move ${which}`}
        disabled={disabled || (!asMain && target === undefined)}
        onClick={move}
      >
        Move
      </button>
    </div>
  );
}

function Failure({ text }: { text: string }) {
  return (
    <p role="alert" className="notice notice-error">
      {text}
    </p>
  );
}
