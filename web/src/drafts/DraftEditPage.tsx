import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router';
import { useListUnits } from '../api/generated/recipeasy';
import type { UnitOut } from '../api/generated/recipeasy.schemas';
import { YourChangesNote } from '../recipe-form/ConflictView';
import {
  type FieldErrors,
  mapServerErrors,
  type RecipeDraft,
  reserveKeys,
  validateDraft,
} from '../recipe-form/draft';
import { RecipeForm } from '../recipe-form/RecipeForm';
import { useCatalogue } from '../recipe-form/useCatalogue';
import { useKnownTags } from '../recipe-form/useKnownTags';
import { useOpenedOnce } from '../recipe-form/useOpenedOnce';
import { editorOpened } from '../offline/update';
import { SubRecipeVariantSelect } from '../variant/SubRecipeVariantSelect';
import { showSubRecipeSize } from '../recipe-form/showSubRecipeSize';
import { DraftRecipePhoto, DraftStepPhotos } from './DraftPhotos';
import { isBlank, useDraftPhotos } from './start';
import {
  deleteDraft,
  deleteDraftPhoto,
  DRAFT_FORMAT,
  type DraftPhoto,
  getDraft,
  getOpenedDraft,
  type LocalDraft,
  putDraft,
} from './store';
import { draftRefusal, needsFixing } from './upload';
import { isolated } from '../text';

const NO_UNITS: UnitOut[] = [];
const NO_PHOTOS: DraftPhoto[] = [];

const removeStepQuestion = (stepNumber: number, photos: number) =>
  `Remove step ${stepNumber}? ${
    photos === 1 ? 'Its photo is' : `Its ${photos} photos are`
  } deleted from this device with it.`;
/** How long typing pauses before the draft is written to the device. */
export const DRAFT_SAVE_DELAY_MS = 500;

/**
 * What stops the draft's upload, on the inputs it concerns: the form's own checks for one held back
 * by them (or in conflict, where saving it over the server's makes them too), else the server's 422.
 */
function refusedErrors(draft: LocalDraft): FieldErrors | undefined {
  if (needsFixing(draft) || draft.state === 'conflict') return validateDraft(draft.form);
  const refusal = draftRefusal(draft);
  if (refusal?.status !== 422 || refusal.problems === null) return undefined;
  return mapServerErrors(refusal.problems, draft.form);
}

/**
 * /drafts/:draftId: a draft in the recipe form, online or not. Every change is written to the
 * device within half a second, so a reload or a closed app loses nothing but text in a tag box that is
 * no tag yet (#383). It is never saved to the server from here: that is the Drafts page's Upload.
 */
export function DraftEditPage() {
  const { draftId = '' } = useParams();
  const [found, setFound] = useState<LocalDraft | null | undefined>(undefined);

  useEffect(() => {
    let current = true;
    getDraft(draftId).then(
      (draft) => {
        if (!current) return;
        // Keys of lines added in an earlier visit must not be minted again.
        if (draft?.format === DRAFT_FORMAT) reserveKeys(draft.form);
        setFound(draft ?? null);
      },
      () => current && setFound(null),
    );
    return () => {
      current = false;
    };
  }, [draftId]);

  if (found === undefined) return <p role="status">Loading draft…</p>;
  if (found === null) {
    return (
      <>
        <h1>Draft not found</h1>
        <p>
          It may have been uploaded or discarded. <Link to="/drafts">All drafts</Link>
        </p>
      </>
    );
  }
  if (found.format !== DRAFT_FORMAT) {
    return (
      <>
        <h1 dir="auto">{found.form?.title || 'Draft'}</h1>
        <p>
          A newer version of the app kept this draft: update the app to open it. It is left as it
          is.
        </p>
      </>
    );
  }
  if (found.state === 'photos_pending' && found.saved !== undefined) {
    // The recipe is on the server now: it is edited there, and only its photos wait here.
    return (
      <>
        <h1 dir="auto">{found.saved.title}</h1>
        <p>
          Saved to the server; some of its photos are still on this device.{' '}
          <Link to={`/recipes/${found.saved.recipeId}`}>Open the recipe</Link> ·{' '}
          <Link to="/drafts">All drafts</Link>
        </p>
      </>
    );
  }
  return <DraftEditor key={found.id} draft={found} />;
}

/**
 * A draft in the form. One not `kept` yet (a new recipe opened offline) is written to the device only
 * once something is typed or a photo is picked, so opening the form and leaving keeps nothing (#392).
 */
export function DraftEditor({ draft, kept = true }: { draft: LocalDraft; kept?: boolean }) {
  const navigate = useNavigate();
  const units = useListUnits({ query: { staleTime: Infinity } });
  const unitsReady = useOpenedOnce('units', !units.isPending);
  const catalogue = useCatalogue(draft.recipeId ?? undefined, { variants: true });
  const knownTags = useKnownTags();
  const initialErrors = useMemo(() => refusedErrors(draft), [draft]);
  const photos = useDraftPhotos(draft.id) ?? NO_PHOTOS;
  const [savedAt, setSavedAt] = useState<string | null>(null);
  const [writeFailed, setWriteFailed] = useState(false);
  const [uploaded, setUploaded] = useState(false);
  // The form as last typed, and whether it is written yet.
  const latest = useRef<RecipeDraft>(draft.form);
  const pending = useRef<ReturnType<typeof setTimeout> | null>(null);
  // Whether the draft is on the device; and its first write, once asked for, which a write or
  // photo waits for until then.
  const onDevice = useRef(kept);
  const created = useRef<Promise<boolean> | null>(null);
  // False once the editor is closing: its last write may land after the next page is open.
  const mounted = useRef(true);

  /** Write the draft to the device if it is not there yet; false if storage refused it. */
  const keep = async () => {
    if (onDevice.current) return true;
    const now = new Date().toISOString();
    created.current ??= putDraft({ ...draft, form: latest.current, updatedAt: now }).then(
      () => {
        onDevice.current = true;
        setSavedAt(now);
        setWriteFailed(false);
        // The address of the draft from now on, so a reload or Back reopens it; not a navigation,
        // which would open the form anew under the cook's typing. Only while this page is still the
        // one shown: never over the address of the page that followed it.
        if (mounted.current && window.location.pathname === '/recipes/new') {
          window.history.replaceState(window.history.state, '', `/drafts/${draft.id}`);
        }
        return true;
      },
      () => {
        created.current = null;
        return false;
      },
    );
    return created.current;
  };

  // A new version of the app waits for the editor to close before reloading the page.
  useEffect(() => editorOpened(), []);

  const write = async () => {
    if (pending.current !== null) clearTimeout(pending.current);
    pending.current = null;
    // Nothing typed in a draft not kept yet: still nothing to keep.
    if (!onDevice.current && created.current === null && isBlank(latest.current)) return;
    // Awaited only before the first write: an editor closing writes what is left straight away.
    if (!onDevice.current && !(await keep())) {
      setWriteFailed(true);
      return;
    }
    // Read again: an upload may have changed its state, or deleted it, since this page opened it.
    const stored = await getOpenedDraft(draft.id);
    if (stored === undefined) return;
    // Uploaded meanwhile (from another tab): its recipe is on the server now, and typing here
    // would never reach it.
    if (stored.state === 'photos_pending') {
      setUploaded(true);
      return;
    }
    if (JSON.stringify(stored.form) === JSON.stringify(latest.current)) return;
    const now = new Date().toISOString();
    try {
      // A refused draft that is changed is the cook's fix: no longer refused, and the server's old
      // errors (placed by line position) would point at the wrong inputs. A conflict stays one.
      const fixed = stored.state === 'refused' ? { state: 'unsent' as const, problem: null } : {};
      await putDraft({ ...stored, ...fixed, form: latest.current, updatedAt: now });
      setSavedAt(now);
      setWriteFailed(false);
    } catch {
      setWriteFailed(true);
    }
  };

  // Leaving the page, or the app going to the background (a phone may close it there), writes at
  // once what the pause had not written yet.
  useEffect(
    () => {
      const flush = () => {
        if (pending.current !== null) void write();
      };
      const hidden = () => {
        if (document.visibilityState === 'hidden') flush();
      };
      // Again on a remount (Strict Mode runs the effect twice).
      mounted.current = true;
      window.addEventListener('pagehide', flush);
      document.addEventListener('visibilitychange', hidden);
      return () => {
        mounted.current = false;
        window.removeEventListener('pagehide', flush);
        document.removeEventListener('visibilitychange', hidden);
        flush();
      };
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once: write reads only refs
    [],
  );

  const changed = (form: RecipeDraft) => {
    latest.current = form;
    if (pending.current !== null) clearTimeout(pending.current);
    pending.current = setTimeout(() => void write(), DRAFT_SAVE_DELAY_MS);
  };

  const done = async (_body: unknown, form: RecipeDraft) => {
    latest.current = form;
    await write();
    if (!onDevice.current) {
      // Nothing typed: nothing to keep. Typed but not kept (storage full): stay, so the form and
      // the message saying so are not lost.
      if (isBlank(latest.current)) navigate('/drafts');
      return;
    }
    // A new recipe left blank, with no photo either, is not kept: there is nothing to upload.
    if (draft.kind === 'new' && isBlank(latest.current) && photos.length === 0) {
      await deleteDraft(draft.id);
    }
    navigate('/drafts');
  };

  if (!unitsReady) return <p role="status">Loading…</p>;
  const heading =
    draft.kind === 'new' ? 'New recipe' : `Edit ${isolated(draft.base?.title ?? 'recipe')}`;
  return (
    <>
      <p className="back">
        <Link to="/drafts">All drafts</Link>
      </p>
      <h1>
        <span className="draft-badge">Draft</span> {heading}
      </h1>
      <p className="draft-note notice notice-warning" role="note">
        <strong>On this device only: not saved to the server.</strong> Changes are kept here as you
        type. Upload it from <Link to="/drafts">Drafts</Link> when the server answers.
      </p>
      <p role="status" className="live-status draft-saved">
        {uploaded
          ? 'This draft has been uploaded meanwhile: further changes here are not kept. Edit the recipe instead.'
          : writeFailed
            ? 'Could not keep the latest changes on this device: storage may be full.'
            : savedAt !== null
              ? `Kept on this device at ${new Date(savedAt).toLocaleTimeString(undefined, { timeStyle: 'short' })}.`
              : ''}
      </p>
      {draft.yours && <YourChangesNote changes={draft.yours} />}
      <DraftRecipePhoto
        draftId={draft.id}
        keep={keep}
        photos={photos}
        onServer={Boolean(draft.base?.photo_url)}
      />
      <RecipeForm
        initial={draft.form}
        units={units.data ?? NO_UNITS}
        catalogue={catalogue}
        knownTags={knownTags}
        onSubmit={done}
        submitLabel="Done"
        unchecked
        initialErrors={initialErrors}
        onDraftChange={changed}
        stepPhotos={(step, stepNumber) => (
          <DraftStepPhotos
            draftId={draft.id}
            keep={keep}
            stepKey={step.key}
            stepNumber={stepNumber}
            photos={photos}
            onServer={draft.base?.steps.find((saved) => saved.id === step.id)?.photos.length ?? 0}
          />
        )}
        confirmRemoveStep={(step, stepNumber) => {
          const its = photos.filter(
            (photo) => photo.target.kind === 'step' && photo.target.stepKey === step.key,
          );
          if (its.length === 0) return true;
          if (!window.confirm(removeStepQuestion(stepNumber, its.length))) return false;
          // Deleted as the cook confirmed, so no photo is ever dropped at upload unasked.
          for (const photo of its) void deleteDraftPhoto(photo.id);
          return true;
        }}
        subRecipeVariant={(line, label, onChange) => (
          <SubRecipeVariantSelect line={line} label={label} onChange={onChange} />
        )}
        subRecipeSize={showSubRecipeSize}
      />
    </>
  );
}
