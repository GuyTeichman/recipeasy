import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';
import {
  acceptAllImportStepPhotos,
  acceptImportStepPhoto,
  dismissImportStepPhoto,
  getGetImportQueryKey,
} from '../api/generated/recipeasy';
import type { ImportJobOut, ImportStepPhotoOut } from '../api/generated/recipeasy.schemas';
import { photoErrorText } from '../recipe-form/photoChanges';
import { movePhoto, type Placement } from './stepPhotos';

export const REMOVE_STEP_PHOTO_QUESTION = 'Remove this photo? It is deleted, not kept anywhere.';

/** The place of the photos on no step, as a step's key is the place of its own. */
export const NO_STEP = 'none';
/** The id of the element round a place's photos: always there, empty too, so that focus has where to stay. */
export const photosId = (place: string) => `step-photos-${place}`;

const NO_PHOTOS: ImportStepPhotoOut[] = [];

/**
 * The photos suggested for an import's steps (#310). Using or dismissing one is stored at once, and only
 * `step_photos` is taken from the answer, so what the cook has typed stands. Which step a photo is on
 * is part of the review: stored with "Save progress" and "Save recipe".
 */
export function useStepPhotos(job: ImportJobOut, initial: Placement) {
  const queryClient = useQueryClient();
  const queryKey = getGetImportQueryKey(job.id);
  const photos = job.step_photos ?? NO_PHOTOS;
  const [placement, setPlacement] = useState(initial);
  /** What is being done now, in words, or null. */
  const [busy, setBusy] = useState<string | null>(null);
  const [failure, setFailure] = useState<{ place: string; text: string } | null>(null);

  // The button pressed is gone, or out of reach while busy: focus goes to
  // the place its photo was in, or is in now.
  const focusOn = useRef<string | null>(null);
  useEffect(() => {
    if (busy !== null || focusOn.current === null) return;
    const place = focusOn.current;
    focusOn.current = null;
    document.getElementById(photosId(place))?.focus();
  });

  const setPhotos = (change: (was: ImportStepPhotoOut[]) => ImportStepPhotoOut[]) =>
    queryClient.setQueryData<ImportJobOut>(queryKey, (was) =>
      was === undefined ? was : { ...was, step_photos: change(was.step_photos ?? NO_PHOTOS) },
    );

  const run = async (doing: string, place: string, action: () => Promise<void>) => {
    setBusy(doing);
    setFailure(null);
    try {
      await action();
    } catch (error) {
      setFailure({ place, text: photoErrorText('change', error) });
      // It may be gone, or the import saved, in another window: show what is so now.
      void queryClient.invalidateQueries({ queryKey });
    } finally {
      focusOn.current = place;
      setBusy(null);
    }
  };

  return {
    photos,
    placement,
    busy,
    failure,
    /** Whether the import itself put the photo on this step, so that its doubt about it still counts. */
    asImported: (photoId: string, stepKey: string) => initial[stepKey]?.includes(photoId) ?? false,
    accept: (photoId: string, place: string) =>
      run('Using the photo…', place, async () => {
        const out = await acceptImportStepPhoto(job.id, photoId);
        setPhotos(() => out.step_photos ?? []);
      }),
    acceptAll: () =>
      run('Using all the step photos…', NO_STEP, async () => {
        const out = await acceptAllImportStepPhotos(job.id);
        setPhotos(() => out.step_photos ?? []);
      }),
    /** Turn one down, or take back one used, which is asked first: it is deleted. */
    dismiss: async (photo: ImportStepPhotoOut, place: string) => {
      if (photo.accepted && !window.confirm(REMOVE_STEP_PHOTO_QUESTION)) return;
      await run('Removing the photo…', place, async () => {
        await dismissImportStepPhoto(job.id, photo.id);
        setPhotos((was) => was.filter((other) => other.id !== photo.id));
      });
    },
    move: (photoId: string, toStepKey: string) => {
      setPlacement((was) => movePhoto(was, photos, photoId, toStepKey));
      setFailure(null);
      focusOn.current = toStepKey;
    },
  };
}

export type StepPhotos = ReturnType<typeof useStepPhotos>;
