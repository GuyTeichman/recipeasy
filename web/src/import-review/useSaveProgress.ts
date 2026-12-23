import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useEffectEvent, useRef, useState } from 'react';
import { apiError, checkServer } from '../api/errors';
import {
  getGetImportQueryKey,
  getListImportsQueryKey,
  updateImportDraft,
} from '../api/generated/recipeasy';
import type { ImportJobOut } from '../api/generated/recipeasy.schemas';
import { isOffline, onConnectionChange } from '../offline/connection';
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

/** How long after the last change the progress is stored by itself. */
export const AUTOSAVE_MS = 800;

/**
 * "Save progress" (#220): whether anything is unsaved, storing it, and what came of that. With `auto`
 * (#378) each change is stored by itself once settled, one save at a time; what was refused is tried
 * again at the next change, when the connection is back, or when asked.
 */
export function useSaveProgress(
  jobId: string,
  { review, initial, current, checked, suggestions, photos }: Standing,
  { tags }: KnownTags,
  {
    auto = false,
    held = false,
    onStored,
  }: {
    auto?: boolean;
    /** Not now: a model reads the import, or a photo change is on its way. */
    held?: boolean;
    /** Told the import as stored, and the form's draft it was stored from, before the page draws it. */
    onStored?: (job: ImportJobOut, sent: RecipeDraft) => void;
  } = {},
) {
  const queryClient = useQueryClient();
  // What "Save progress" last stored (#220): leaving asks only about what came after it. Checked
  // marks and the photos' steps count too, since they are stored with the draft.
  const snapshot = (draft: RecipeDraft, marks: ReadonlySet<string>, placement: Placement) =>
    JSON.stringify([draft, [...marks].sort(), placement]);
  const [stored, setStored] = useState(() => snapshot(initial, new Set(), review.photos));
  const storedNow = useRef(stored);
  const now = snapshot(current, checked, photos);
  const unsaved = now !== stored;
  /** What was last refused: not tried again by itself while it stands. */
  const [refused, setRefused] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [note, setNote] = useState<{ text: string; failed: boolean } | null>(null);

  /**
   * Store the review as it stands in the import's draft, edits and checked marks with it (#220): the
   * import stays in review, and coming back to it brings both back. Nothing is saved as a recipe.
   * Whether it was stored.
   */
  const store = async (): Promise<boolean> => {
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
      setRefused(now);
      return false;
    }
    setSaving(true);
    setNote(null);
    try {
      const out = await updateImportDraft(jobId, built.draft);
      // A reload already on its way must not put the old draft back.
      await queryClient.cancelQueries({ queryKey: getGetImportQueryKey(jobId) });
      onStored?.(out, current);
      // The form keeps its state; the cache holds what is stored, for the next visit.
      queryClient.setQueryData(getGetImportQueryKey(jobId), out);
      void queryClient.invalidateQueries({ queryKey: getListImportsQueryKey() });
      storedNow.current = now;
      setStored(now);
      setRefused(null);
      setNote({ text: 'Progress saved. The import stays in review.', failed: false });
      return true;
    } catch (error) {
      const { status, reason, problems } = apiError(error);
      const place = progressPlace(problems?.[0]?.loc);
      setNote({
        text:
          reason !== null
            ? `Progress not saved: ${place}${place ? reason : sentence(reason)}`
            : checkServer('Progress not saved'),
        failed: true,
      });
      // Saved as a recipe meanwhile (another tab): show that rather than a form that cannot save.
      if (status === 409) {
        void queryClient.invalidateQueries({ queryKey: getGetImportQueryKey(jobId) });
      }
      setRefused(now);
      return false;
    } finally {
      setSaving(false);
    }
  };

  // The page as last drawn, for what goes on after a wait.
  const latest = useRef({ now, store });
  useEffect(() => {
    latest.current = { now, store };
  });
  const running = useRef<Promise<boolean> | null>(null);
  const save = (): Promise<boolean> => {
    running.current ??= latest.current.store().finally(() => {
      running.current = null;
    });
    return running.current;
  };
  /** Store what is unsaved before leaving, after any save already on its way; false if it was refused. */
  const flush = async (): Promise<boolean> => {
    if (running.current !== null) await running.current;
    return latest.current.now === storedNow.current || save();
  };

  const autosave = useEffectEvent(() => void save());
  useEffect(() => {
    if (!auto || held || saving || !unsaved || now === refused) return;
    const timer = setTimeout(autosave, AUTOSAVE_MS);
    return () => clearTimeout(timer);
  }, [auto, held, saving, unsaved, now, refused]);
  useEffect(() => {
    if (!auto || refused === null) return;
    return onConnectionChange(() => {
      if (!isOffline()) setRefused(null);
    });
  }, [auto, refused]);

  return { unsaved, saving, note, save, flush };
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
