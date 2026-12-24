import { useQueryClient } from '@tanstack/react-query';
import { useLayoutEffect, useRef, useState } from 'react';
import {
  acceptImportStepPhoto,
  acceptImportStepPhotos,
  dismissImportStepPhoto,
  getGetImportQueryKey,
  makeStepPhotoImportPhoto,
} from '../api/generated/recipeasy';
import type { ImportJobOut, ImportStepPhotoOut } from '../api/generated/recipeasy.schemas';
import { sentence } from '../recipe-form/draft';
import { photoErrorText } from '../recipe-form/photoChanges';
import { movePhoto, type Placement } from './stepPhotos';

export const REMOVE_STEP_PHOTO_QUESTION = 'Remove this photo? It is deleted, not kept anywhere.';

/** What is asked before a step photo becomes the recipe's (#437), or null if that deletes nothing. */
function replaceMainQuestion(job: ImportJobOut): string | null {
  const suggested = Boolean(job.suggested_photo_url);
  if (job.photo_url) {
    return suggested
      ? 'Replace the recipe’s photo? The one it has and the one suggested for it are deleted, not kept anywhere.'
      : 'Replace the recipe’s photo? The one it has is deleted, not kept anywhere.';
  }
  return suggested
    ? 'Use this as the recipe’s photo? The one suggested for it is deleted, not kept anywhere.'
    : null;
}

/** The place of the photos on no step, as a step's key is the place of its own. */
export const NO_STEP = 'none';
/** The id of the named group round a place's photos: always there, empty too, so that focus has where to go. */
export const photosId = (place: string) => `step-photos-${place}`;

const NO_PHOTOS: ImportStepPhotoOut[] = [];

/**
 * The photos suggested for an import's steps (#310). Using or dismissing one, or making it the recipe's
 * own (#437), is stored at once, and only the photos are taken from the answer, so what the cook has
 * typed stands. Which step a photo is on is part of the review: stored with "Keep for later" and "Save
 * recipe". The id of one that is gone may stay in the placement, where it counts for nothing (`photosOn`):
 * taken out, it would read as an edit not yet saved.
 */
export function useStepPhotos(job: ImportJobOut, initial: Placement) {
  const queryClient = useQueryClient();
  const queryKey = getGetImportQueryKey(job.id);
  const photos = job.step_photos ?? NO_PHOTOS;
  const [placement, setPlacement] = useState(initial);
  /** What is being done now, in words, or null. */
  const [busy, setBusy] = useState<string | null>(null);
  /** What was last done, in words, for a screen reader. */
  const [done, setDone] = useState<string | null>(null);
  const [failure, setFailure] = useState<{ place: string; text: string } | null>(null);

  // The button pressed is gone, or out of reach while busy: focus goes to
  // the place its photo was in, or is in now.
  const focusOn = useRef<string | null>(null);
  useLayoutEffect(() => {
    if (busy !== null || focusOn.current === null) return;
    const place = focusOn.current;
    focusOn.current = null;
    document.getElementById(photosId(place))?.focus();
  });

  const store = async (change: (was: ImportJobOut) => Partial<ImportJobOut>) => {
    // A reload of the import already on its way must not put the photos back as they were.
    await queryClient.cancelQueries({ queryKey });
    queryClient.setQueryData<ImportJobOut>(queryKey, (was) =>
      was === undefined ? was : { ...was, ...change(was) },
    );
  };
  const setPhotos = (change: (was: ImportStepPhotoOut[]) => ImportStepPhotoOut[]) =>
    store((was) => ({ step_photos: change(was.step_photos ?? NO_PHOTOS) }));

  const run = async (doing: string, did: string, place: string, action: () => Promise<void>) => {
    setBusy(doing);
    setDone(null);
    setFailure(null);
    try {
      await action();
      setDone(did);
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
    done,
    failure,
    /** Whether the import itself put the photo on this step, so that its doubt about it still counts. */
    asImported: (photoId: string, stepKey: string) => initial[stepKey]?.includes(photoId) ?? false,
    /** `which` names the photo by its place: "photo 1 of step 2". */
    accept: (photoId: string, which: string, place: string) =>
      run('Using the photo…', sentence(`${which} used`), place, async () => {
        const out = await acceptImportStepPhoto(job.id, photoId);
        await setPhotos(() => out.step_photos ?? []);
      }),
    acceptAll: (photoIds: string[]) =>
      run(
        'Using all the step photos…',
        `${photoIds.length} step photos used.`,
        NO_STEP,
        async () => {
          const out = await acceptImportStepPhotos(job.id, { photo_ids: photoIds });
          await setPhotos(() => out.step_photos ?? []);
        },
      ),
    /** Turn one down, or take back one used, which is asked first: it is deleted. */
    dismiss: async (photo: ImportStepPhotoOut, which: string, place: string) => {
      if (photo.accepted && !window.confirm(REMOVE_STEP_PHOTO_QUESTION)) return;
      await run('Removing the photo…', sentence(`${which} removed`), place, async () => {
        await dismissImportStepPhoto(job.id, photo.id);
        await setPhotos((was) => was.filter((other) => other.id !== photo.id));
      });
    },
    /** Make one the recipe's own photo, on no step (#437), asking first when that deletes another. */
    makeMain: async (photoId: string, which: string, place: string) => {
      const question = replaceMainQuestion(job);
      if (question !== null && !window.confirm(question)) return;
      await run(
        'Using the photo as the recipe’s…',
        sentence(`${which} is now the recipe’s photo`),
        place,
        async () => {
          const out = await makeStepPhotoImportPhoto(job.id, photoId);
          await store(() => ({
            photo_url: out.photo_url,
            suggested_photo_url: out.suggested_photo_url,
            suggested_photo_note: out.suggested_photo_note,
            step_photos: out.step_photos,
          }));
        },
      );
    },
    move: (photoId: string, which: string, toStepKey: string, toStepNumber: number) => {
      setPlacement((was) => movePhoto(was, photos, photoId, toStepKey));
      setFailure(null);
      setDone(sentence(`${which} moved to step ${toStepNumber}`));
      focusOn.current = toStepKey;
    },
  };
}

export type StepPhotos = ReturnType<typeof useStepPhotos>;
