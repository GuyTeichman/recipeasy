import { useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import {
  getGetImportQueryKey,
  getListImportsQueryKey,
  updateImportDraft,
} from '../api/generated/recipeasy';
import { type RecipeDraft, sentence } from '../recipe-form/draft';
import { withTagKinds } from '../recipe-form/tagChoices';
import type { KnownTags } from '../recipe-form/useKnownTags';
import { progressDraft, type Review, type StepSuggestion } from './review';
import type { Placement } from './stepPhotos';

/** The review as it stands, to store. */
interface Standing {
  review: Review;
  initial: RecipeDraft;
  current: RecipeDraft;
  checked: ReadonlySet<string>;
  suggestions: Readonly<Record<string, StepSuggestion[]>>;
  /** Which step each suggested photo is on (#310). */
  photos: Placement;
}

/** "Save progress" (#220): whether anything is unsaved, storing it, and what came of that. */
export function useSaveProgress(
  jobId: string,
  { review, initial, current, checked, suggestions, photos }: Standing,
  { tags }: KnownTags,
) {
  const queryClient = useQueryClient();
  // What "Save progress" last stored (#220): leaving asks only about what came after it. Checked
  // marks and the photos' steps count too, since they are stored with the draft.
  const snapshot = (draft: RecipeDraft, marks: ReadonlySet<string>, placement: Placement) =>
    JSON.stringify([draft, [...marks].sort(), placement]);
  const [stored, setStored] = useState(() => snapshot(initial, new Set(), review.photos));
  const unsaved = snapshot(current, checked, photos) !== stored;
  const [saving, setSaving] = useState(false);
  const [note, setNote] = useState<{ text: string; failed: boolean } | null>(null);

  /**
   * Store the review as it stands in the import's draft, edits and checked marks with it (#220): the
   * import stays in review, and coming back to it brings both back. Nothing is saved as a recipe.
   */
  const save = async () => {
    const built = progressDraft(
      review,
      initial,
      withTagKinds(current, tags),
      checked,
      suggestions,
      photos,
    );
    if ('problem' in built) {
      setNote({ text: built.problem, failed: true });
      return;
    }
    const sent = snapshot(current, checked, photos);
    setSaving(true);
    setNote(null);
    try {
      const out = await updateImportDraft(jobId, built.draft);
      // A reload already on its way must not put the old draft back.
      await queryClient.cancelQueries({ queryKey: getGetImportQueryKey(jobId) });
      // The form keeps its state; the cache holds what is stored, for the next visit.
      queryClient.setQueryData(getGetImportQueryKey(jobId), out);
      void queryClient.invalidateQueries({ queryKey: getListImportsQueryKey() });
      setStored(sent);
      setNote({ text: 'Progress saved. The import stays in review.', failed: false });
    } catch (error) {
      const status = (error as { status?: number }).status;
      const detail = (error as { info?: { detail?: unknown } }).info?.detail;
      const first = Array.isArray(detail)
        ? (detail[0] as { msg?: unknown; loc?: unknown } | undefined)
        : { msg: detail };
      const place = progressPlace(first?.loc);
      setNote({
        text:
          typeof first?.msg === 'string'
            ? `Progress not saved: ${place}${place ? first.msg : sentence(first.msg)}`
            : 'Progress not saved. Check that the server is running, then try again.',
        failed: true,
      });
      // Saved as a recipe meanwhile (another tab): show that rather than a form that cannot save.
      if (status === 409) {
        void queryClient.invalidateQueries({ queryKey: getGetImportQueryKey(jobId) });
      }
    } finally {
      setSaving(false);
    }
  };

  return { unsaved, saving, note, save };
}

const PROGRESS_PARTS: Record<string, string> = { lines: 'ingredient', steps: 'step' };

/**
 * Where in the draft the server refused it, in the cook's words ("ingredient 2, prep note: "), from
 * a 422's `loc` (`['body', 'lines', 1, 'prep_note']`); empty when it names no line or step.
 */
function progressPlace(loc: unknown): string {
  if (!Array.isArray(loc)) return '';
  const [, list, index, field] = loc as unknown[];
  const part = typeof list === 'string' ? PROGRESS_PARTS[list] : undefined;
  if (part === undefined || typeof index !== 'number') return '';
  const name = typeof field === 'string' ? `, ${field.replaceAll('_', ' ')}` : '';
  return `${part} ${index + 1}${name}: `;
}
