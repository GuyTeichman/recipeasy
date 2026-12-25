import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useEffectEvent, useRef, useState } from 'react';
import { apiError, checkServer } from '../api/errors';
import {
  getGetImportQueryKey,
  getImport,
  getListImportsQueryKey,
  updateImportDraft,
} from '../api/generated/recipeasy';
import type { Draft, ImportJobOut } from '../api/generated/recipeasy.schemas';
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

/** A draft as it was sent, and what of the page it held. */
interface Sent {
  draft: Draft;
  /** The version it goes on from. */
  version: string;
  /** The reading it goes on from: when that ended, null for none. */
  reading: string | null;
  current: RecipeDraft;
  now: string;
}

/** The server's word for a draft stored since the version a write goes on from. */
export const IMPORT_CHANGED = 'import_changed';

/** How long after the last change the progress is stored by itself. */
export const AUTOSAVE_MS = 800;

/**
 * "Keep for later" (#220): whether anything is unsaved, storing it, and what came of that. With `auto`
 * (#378) each change is stored by itself once settled, one save at a time; what was refused is tried
 * again at the next change, when the connection is back, or when asked.
 *
 * Each save names the version of the draft it goes on from, so another device's is never written over: once
 * one is seen (`changed`), nothing more is stored until the page starts afresh or the cook keeps this one.
 * A save whose answer was lost may have been stored: it is sent again, which the server takes as the same.
 */
export function useSaveProgress(
  job: Pick<ImportJobOut, 'id' | 'updated_at' | 'model_read_at' | 'draft'>,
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
  const ownDraft = useRef(own.draft);
  /**
   * The reading what is here goes on from, and that of the server's draft: apart once the cook kept this over
   * a newer one, until it is stored, so that it is not given that model's name (#465).
   */
  const reading = useRef(job.model_read_at);
  const theirReading = useRef(job.model_read_at);
  /** The server's draft was read again, and is still the one gone on from. */
  const readAgain = (at: string | null) => {
    if (reading.current === theirReading.current) reading.current = at;
    theirReading.current = at;
  };
  const take = (out: ImportJobOut) => {
    version.current = out.updated_at;
    ownDraft.current = JSON.stringify(out.draft);
    setOwn((was) => ({
      versions: new Set([...was.versions, out.updated_at]),
      draft: JSON.stringify(out.draft),
    }));
  };
  // What "Keep for later" last stored (#220): leaving asks only about what came after it. Checked
  // marks and the photos' steps count too, since they are stored with the draft.
  const snapshot = (draft: RecipeDraft, marks: ReadonlySet<string>, placement: Placement) =>
    JSON.stringify([draft, [...marks].sort(), placement]);
  const [stored, setStored] = useState(() => snapshot(initial, new Set(), review.photos));
  const storedNow = useRef(stored);
  const now = snapshot(current, checked, photos);
  /** What was last refused: not tried again by itself while it stands. */
  const [refused, setRefused] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [note, setNote] = useState<{ text: string; failed: boolean } | null>(null);
  const [outdated, setOutdated] = useState(false);
  /** The save whose answer was lost: whether the server stored it is not known. */
  const lost = useRef<Sent | null>(null);
  const [unanswered, setUnanswered] = useState(false);
  const setLost = (sent: Sent | null) => {
    lost.current = sent;
    setUnanswered(sent !== null);
  };
  // An unanswered save may be what the server holds, whatever is on screen by now.
  const unsaved = now !== stored || unanswered;
  const foreign = !own.versions.has(job.updated_at);
  // A reading that left the draft as it was gives it a new version, and is no change of it.
  const sameAs = foreign && JSON.stringify(job.draft) === own.draft ? job.updated_at : null;
  useEffect(() => {
    if (sameAs === null) return;
    version.current = sameAs;
    readAgain(job.model_read_at);
  }, [sameAs, job.model_read_at]);
  // Our own save may be seen before its answer, or without one.
  const changed = outdated || (foreign && sameAs === null && !saving && !unanswered);
  // Seen without one: saving again, once for each version seen, tells whose it is.
  const [asked, setAsked] = useState(job.updated_at);
  if (auto && foreign && unanswered && asked !== job.updated_at) {
    setAsked(job.updated_at);
    setRefused(null);
  }
  const changedRef = useRef(changed);
  useEffect(() => {
    changedRef.current = changed;
  }, [changed]);

  /** Go on from what the server stored of what was sent. */
  const accept = async (out: ImportJobOut, sent: Sent) => {
    // A reload already on its way must not put the old draft back.
    await queryClient.cancelQueries({ queryKey: getGetImportQueryKey(jobId) });
    take(out);
    reading.current = theirReading.current = out.model_read_at;
    setLost(null);
    onStored?.(out, sent.current);
    // The form keeps its state; the cache holds what is stored, for the next visit.
    queryClient.setQueryData(getGetImportQueryKey(jobId), out);
    void queryClient.invalidateQueries({ queryKey: getListImportsQueryKey() });
    storedNow.current = sent.now;
    setStored(sent.now);
    setRefused(null);
    setNote(null);
  };

  /**
   * Send the save whose answer was lost again, as it was: the server answers the very draft it stored as
   * stored. Whether there was one and it is stored; throws when there is no answer again.
   */
  const settleLost = async (): Promise<boolean> => {
    const sent = lost.current;
    if (sent === null) return false;
    let out;
    try {
      out = await updateImportDraft(jobId, sent.draft, basedOn(sent));
    } catch (error) {
      if (apiError(error).status === undefined) throw error;
      setLost(null);
      return false;
    }
    await accept(out, sent);
    return true;
  };

  /**
   * After a refusal of an old version: whether the draft is in fact as it was here, or as this page sent
   * it, to go on from.
   */
  const recheck = async (): Promise<boolean> => {
    if (await settleLost()) return true;
    try {
      const out = await getImport(jobId);
      if (out.status === 'review' && JSON.stringify(out.draft) === ownDraft.current) {
        take(out);
        readAgain(out.model_read_at);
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
      const send = async () => {
        const sent = {
          draft: built.draft,
          version: version.current,
          reading: reading.current,
          current,
          now,
        };
        const out = await updateImportDraft(
          jobId,
          sent.draft,
          basedOn(sent),
          // A page put away may be dropped with its requests; the browser takes at most 64 KB so.
          { keepalive: keepalive && JSON.stringify(sent.draft).length < 20_000 },
        ).catch((error: unknown) => {
          if (apiError(error).status === undefined) setLost(sent);
          throw error;
        });
        await accept(out, sent);
      };
      // Sent again as it still stands, it is all there is to store.
      if (!((await settleLost()) && storedNow.current === now))
        await send().catch(async (error: unknown) => {
          if (apiError(error).code === IMPORT_CHANGED && (await recheck())) return send();
          throw error;
        });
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
    return (latest.current.now === storedNow.current && lost.current === null) || save(keepalive);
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
      theirReading.current = out.model_read_at; // what is here is still of the reading it was
      setLost(null);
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

  return { now, unsaved, saving, note, changed, sameAs, save, flush, keep, settled, recheck };
}

/** What a save says it goes on from; '' for a draft no model had read. */
const basedOn = (sent: Sent) => ({
  updated_at: sent.version,
  model_read_at: sent.reading ?? '',
});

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
