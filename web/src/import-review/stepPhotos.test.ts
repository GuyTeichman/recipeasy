import { describe, expect, it } from 'vitest';
import { insertStep, moveItem, removeStep } from '../recipe-form/draft';
import { movePhoto, notKeptText, onNoStep, photosOn, unplacedText } from './stepPhotos';
import { progressDraft, reviewFromImport } from './review';

const photo = (id: string, accepted = false) => ({
  id,
  url: `/${id}`,
  best_guess: false,
  accepted,
});
const PHOTOS = [photo('a'), photo('b'), photo('c')];

/** An import of three steps: a and b on the first, c on the last. */
function imported() {
  const { draft, review } = reviewFromImport(
    {
      title: 'Test loaf',
      steps: [
        { text: 'Whisk.', photos: ['a', 'b'] },
        { text: 'Rest.', photos: [] },
        { text: 'Bake.', photos: ['c'] },
      ],
    },
    new Map(),
  );
  const [whisk, rest, bake] = draft.steps.map((step) => step.key) as [string, string, string];
  return { draft, review, whisk, rest, bake };
}

const ids = (photos: { id: string }[]) => photos.map(({ id }) => id);

/** What "Keep for later" sends of each step's photos. */
function sent(draft: ReturnType<typeof imported>['draft'], from = imported(), photos = {}) {
  const result = progressDraft(from.review, from.draft, draft, new Set(), {}, photos);
  if ('problem' in result) throw new Error(result.problem);
  return result.draft.steps?.map((step) => [step.text, step.photos]);
}

describe('which step a suggested photo is on', () => {
  it('goes with its step when steps are moved or inserted, and is freed when its step is removed', () => {
    const start = imported();
    const { draft, review, whisk } = start;
    const swapped = { ...draft, steps: moveItem(draft.steps, 0, 1) };
    const inserted = insertStep(swapped, 0);

    expect(sent(inserted, start, review.photos)).toEqual([
      ['', []],
      ['Rest.', []],
      ['Whisk.', ['a', 'b']],
      ['Bake.', ['c']],
    ]);
    expect(onNoStep(review.photos, PHOTOS, inserted.steps)).toEqual([]);

    const removed = removeStep(inserted, whisk);
    expect(ids(onNoStep(review.photos, PHOTOS, removed.steps))).toEqual(['a', 'b']);
  });

  it('moves a photo to the end of another step, and off its own', () => {
    const { review, whisk, rest, bake } = imported();
    const moved = movePhoto(review.photos, PHOTOS, 'a', bake);
    expect(ids(photosOn(moved, PHOTOS, whisk))).toEqual(['b']);
    expect(ids(photosOn(moved, PHOTOS, bake))).toEqual(['c', 'a']);
    expect(ids(photosOn(movePhoto(moved, PHOTOS, 'b', rest), PHOTOS, rest))).toEqual(['b']);
  });

  it('takes at most six on a step, not counting any dismissed', () => {
    const seven = [1, 2, 3, 4, 5, 6, 7].map((n) => photo(`p${n}`));
    const placement = { full: ['p1', 'p2', 'p3', 'p4', 'p5', 'p6'], other: ['p7'] };
    expect(movePhoto(placement, seven, 'p7', 'full')).toBe(placement);
    const left = seven.filter(({ id }) => id !== 'p2'); // dismissed since
    expect(movePhoto(placement, left, 'p7', 'full')).toEqual({
      full: ['p1', 'p3', 'p4', 'p5', 'p6', 'p7'],
      other: [],
    });
  });

  it('counts only the photos the cook chose to use as in the way of saving, or not kept', () => {
    expect(unplacedText(PHOTOS)).toBeNull();
    expect(unplacedText([photo('a', true), photo('b')])).toBe(
      'A photo you chose to use is on no step.',
    );
    expect(notKeptText(PHOTOS)).toBeNull();
    expect(notKeptText([photo('a', true), photo('b', true)])).toBe(
      'A variant can’t hold step photos: the 2 you chose to use are not kept.',
    );
  });
});
