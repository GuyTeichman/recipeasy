import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useEffectEvent, useRef, useState } from 'react';
import { apiError, checkServer } from '../api/errors';
import {
  getGetImportQueryKey,
  getImport,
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

/** The server's word for a draft stored since the version a write goes on from. */
export const IMPORT_CHANGED = 'import_changed';

/** How long after the last change the progress is stored by itself. */
export const AUTOSAVE_MS = 800;

/**
 * "Save progress" (#220): whether anything is unsaved, storing it, and what came of that. With `auto`
 * (#378) each change is stored by itself once settled, one save at a time; what was refused is tried
 * again at the next change, when the connection is back, or when asked.
 *
 * Each save names the version of the draft it goes on from, so another device's is never written over: once
 * one is seen (`changed`), nothing more is stored until the page starts afresh or the cook keeps this one.
 */
export function useSaveProgress(
  job: Pick<ImportJobOut, 'id' | 'updated_at' | 'draft'>,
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
  const jobId = job.id;
  const queryClient = useQueryClient();
  // The versions this form was opened on or stored, and the draft of the last of them.
  const [own, setOwn] = useState(() => ({
    versions: new Set([job.updated_at]),
    draft: JSON.stringify(job.draft),
  }));
  /** The version the next save goes on from, for saves that follow one another between two renders. */
  const version = useRef(job.updated_at);
  const take = (out: ImportJobOut) => {
    version.current = out.updated_at;
    setOwn((was) => ({
      versions: new Set([...was.versions, out.updated_at]),
      draft: JSON.stringify(out.draft),
    }));
  };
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
  const [outdated, setOutdated] = useState(false);
  const foreign = !own.versions.has(job.updated_at);
  // A reading that left the draft as it was gives it a new version, and is no change of it.
  const sameAs = foreign && JSON.stringify(job.draft) === own.draft ? job.updated_at : null;
  useEffect(() => {
    if (sameAs !== null) version.current = sameAs;
  }, [sameAs]);
  // Our own save may be seen before its answer.
  const changed = outdated || (foreign && sameAs === null && !saving);
  const changedRef = useRef(changed);
  useEffect(() => {
    changedRef.current = changed;
  }, [changed]);

  /** After a refusal of an old version: whether the draft is in fact as it was here, to go on from. */
  const recheck = async (): Promise<boolean> => {
    try {
      const out = await getImport(jobId);
      if (out.status === 'review' && JSON.stringify(out.draft) === own.draft) {
        take(out);
        return true;
      }
      queryClient.setQueryData(getGetImportQueryKey(jobId), out);
    } catch {
      // Not to be told: held until the cook says.
    }
    changedRef.current = true;
    setOutdated(true);
    return false;
  };

  /**
   * Store the review as it stands in the import's draft, edits and checked marks with it (#220): the
   * import stays in review, and coming back to it brings both back. Nothing is saved as a recipe.
   * Whether it was stored.
   */
  const store = async (keepalive = false): Promise<boolean> => {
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
      const send = () =>
        updateImportDraft(
          jobId,
          built.draft,
          { updated_at: version.current },
          // A page put away may be dropped with its requests; the browser takes at most 64 KB so.
          { keepalive: keepalive && JSON.stringify(built.draft).length < 20_000 },
        );
      const out = await send().catch(async (error: unknown) => {
        if (apiError(error).code === IMPORT_CHANGED && (await recheck())) return send();
        throw error;
      });
      // A reload already on its way must not put the old draft back.
      await queryClient.cancelQueries({ queryKey: getGetImportQueryKey(jobId) });
      take(out);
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
      const { status, code, reason, problems } = apiError(error);
      setRefused(now);
      if (code === IMPORT_CHANGED) return false; // said by `changed`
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
  const save = async (keepalive = false): Promise<boolean> => {
    if (changedRef.current) return false;
    running.current ??= latest.current.store(keepalive).finally(() => {
      running.current = null;
    });
    return running.current;
  };
  /** Store what is unsaved before leaving, after any save already on its way; false if it was refused. */
  const flush = async (keepalive = false): Promise<boolean> => {
    if (running.current !== null) await running.current;
    return latest.current.now === storedNow.current || save(keepalive);
  };
  /** Store what is here over the draft another device stored, as the cook asked. */
  const keep = async (): Promise<boolean> => {
    try {
      const out = await getImport(jobId);
      if (out.status !== 'review') {
        queryClient.setQueryData(getGetImportQueryKey(jobId), out);
        return true;
      }
      take(out);
    } catch {
      return false;
    }
    changedRef.current = false;
    setOutdated(false);
    return save();
  };
  /** The version a save of the whole recipe goes on from, once any save on its way is in. */
  const settled = async (): Promise<string> => {
    await running.current;
    return version.current;
  };

  const autosave = useEffectEvent(() => void save());
  useEffect(() => {
    if (!auto || held || saving || changed || !unsaved || now === refused) return;
    const timer = setTimeout(autosave, AUTOSAVE_MS);
    return () => clearTimeout(timer);
  }, [auto, held, saving, changed, unsaved, now, refused]);
  useEffect(() => {
    if (!auto || refused === null) return;
    return onConnectionChange(() => {
      if (!isOffline()) setRefused(null);
    });
  }, [auto, refused]);

  // A phone puts a page away without asking it: the last change is stored then, not a moment later.
  const putAway = useEffectEvent(() => {
    if (!held && unsaved) void flush(true);
  });
  useEffect(() => {
    if (!auto) return;
    const hidden = () => {
      if (document.visibilityState === 'hidden') putAway();
    };
    const gone = () => putAway();
    document.addEventListener('visibilitychange', hidden);
    window.addEventListener('pagehide', gone);
    return () => {
      document.removeEventListener('visibilitychange', hidden);
      window.removeEventListener('pagehide', gone);
    };
  }, [auto]);

  return { unsaved, saving, note, changed, sameAs, save, flush, keep, settled, recheck };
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
