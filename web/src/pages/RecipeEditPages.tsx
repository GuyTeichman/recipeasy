import { useQueryClient } from '@tanstack/react-query';
import {
  type ReactNode,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import { Link, useNavigate, useParams } from 'react-router';
import { apiError, describeError } from '../api/errors';
import { LoadError } from '../api/LoadError';
import {
  createRecipe,
  getGetRecipeQueryKey,
  getGetRecipeQueryOptions,
  updateRecipe,
  useGetRecipe,
  useListRecipes,
  useListUnits,
} from '../api/generated/recipeasy';
import type { RecipeOut, RecipeReplace, UnitOut } from '../api/generated/recipeasy.schemas';
import {
  draftFromRecipe,
  emptyDraft,
  type RecipeDraft,
  type StepDraft,
} from '../recipe-form/draft';
import {
  changedFields,
  droppedPhotos,
  type FieldChange,
  overwriteRequest,
  revisionConflict,
} from '../recipe-form/conflict';
import { isolated } from '../text';
import { ConflictView, YourChangesNote } from '../recipe-form/ConflictView';
import { PhotoAfterSaving, PhotoEditor } from '../recipe-form/PhotoEditor';
import { DeleteRecipe } from '../recipe-form/DeleteRecipe';
import { PhotoWriteContext } from '../recipe-form/photoChanges';
import { StepPhotoEditor, StepPhotosAfterSaving } from '../recipe-form/StepPhotoEditor';
import { readLines } from '../recipe-form/readLines';
import { readQuantity } from '../recipe-form/readQuantity';
import { takenNames } from '../recipe-form/names';
import { RecipeForm } from '../recipe-form/RecipeForm';
import { useCatalogue } from '../recipe-form/useCatalogue';
import { useKnownTags } from '../recipe-form/useKnownTags';
import { useItemNames } from '../recipe-form/useItemNames';
import { useOpenedOnce } from '../recipe-form/useOpenedOnce';
import { useUnsavedChangesWarning } from '../recipe-form/useUnsavedChangesWarning';
import type { SavedState } from './RecipeViewPage';
import { DraftEditor } from '../drafts/DraftEditPage';
import { startEditDraft, startNewDraft, useDrafts } from '../drafts/start';
import { freshDraft, newDraftId } from '../drafts/store';
import { isOffline, useOffline } from '../offline/connection';
import { editorOpened } from '../offline/update';
import { SubRecipeVariantSelect } from '../variant/SubRecipeVariantSelect';
import { showSubRecipeSize } from '../recipe-form/showSubRecipeSize';

const NO_UNITS: UnitOut[] = [];

const afterSaving = () => <StepPhotosAfterSaving />;

const removeStepQuestion = (stepNumber: number, photos: number) =>
  `Remove step ${stepNumber}? ${
    photos === 1 ? 'Its photo' : `Its ${photos} photos`
  } will be deleted when you save.`;

/**
 * /recipes/new: a blank form; saving creates the recipe and opens it. Opened offline, it is a draft
 * on this device instead (#106), kept there once something is typed (#392).
 */
export function NewRecipePage() {
  const initial = useMemo(() => emptyDraft(), []);
  // Decided once, as the page opens: a connection dropping later offers to keep it as a draft.
  const [offlineAtStart] = useState(isOffline);
  const [draft] = useState(() =>
    offlineAtStart
      ? freshDraft({
          id: newDraftId(),
          kind: 'new',
          recipeId: null,
          baseRevision: null,
          base: null,
          form: initial,
        })
      : null,
  );
  if (draft !== null) return <DraftEditor draft={draft} kept={false} />;
  return (
    <RecipeEditor
      heading="New recipe"
      initial={initial}
      submitLabel="Create recipe"
      cancelTo="/"
      photo={<PhotoAfterSaving />}
      stepPhotos={afterSaving}
      save={(body) => createRecipe(body)}
      keepAsDraft={(form) => startNewDraft(form)}
    />
  );
}

/**
 * Run `start` once (a Strict Mode re-run must not make a second draft), then open the draft it
 * made, in place of the page that started it.
 */
function useDraftOpener() {
  const navigate = useNavigate();
  const started = useRef(false);
  const [failed, setFailed] = useState(false);
  const open = useCallback(
    (start: () => Promise<string>) => {
      if (started.current) return;
      started.current = true;
      start().then(
        (id) => navigate(`/drafts/${id}`, { replace: true }),
        () => setFailed(true),
      );
    },
    [navigate],
  );
  return { open, failed };
}

/** Said when the device's storage would not take a draft (private browsing, or full). */
const NO_DRAFT =
  'Could not keep a draft on this device: its storage is unavailable or full. Editing needs the server until then.';

/** /recipes/:recipeId/edit: the stored recipe in the form; saving replaces it and opens it. */
export function EditRecipePage() {
  const { recipeId = '' } = useParams();
  // Opening another recipe's editor starts afresh: a new form, base and count of photo writes.
  return <EditRecipe key={recipeId} recipeId={recipeId} />;
}

/** Where the form started: the recipe as loaded (the base a conflict is shown against). */
interface EditStart {
  base: RecipeOut;
  initial: RecipeDraft;
  /** After "Edit on top": the cook's own changes, listed above the form to copy in. */
  yours: FieldChange[];
  /** Bumped to open a fresh form on a new base. */
  round: number;
}

/** A save refused because the recipe changed since the form opened: the edit and the server's now. */
interface Conflict {
  mine: RecipeDraft;
  current: RecipeOut;
}

function EditRecipe({ recipeId }: { recipeId: string }) {
  const [offlineAtStart] = useState(isOffline);
  return offlineAtStart ? (
    <StartEditDraft recipeId={recipeId} />
  ) : (
    <OnlineEditRecipe recipeId={recipeId} />
  );
}

/** Offline: an edit of the recipe as the offline copy holds it, kept as a draft on this device. */
function StartEditDraft({ recipeId }: { recipeId: string }) {
  const recipe = useGetRecipe(recipeId);
  const { open, failed } = useDraftOpener();
  const data = recipe.data;
  useEffect(() => {
    if (data !== undefined) open(() => startEditDraft(data));
  }, [data, open]);
  if (failed) return <p role="alert">{NO_DRAFT}</p>;
  if (recipe.isError) {
    return (
      <>
        <h1>Not on this device</h1>
        <p>
          This recipe is not in the offline copy, so it cannot be edited until the server answers.{' '}
          <Link to={`/recipes/${recipeId}`}>Back to the recipe</Link>
        </p>
      </>
    );
  }
  return <p role="status">Starting a draft on this device…</p>;
}

function OnlineEditRecipe({ recipeId }: { recipeId: string }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const recipe = useGetRecipe(recipeId);
  // Sub-recipe lines carry only an id; the recipe list gives their titles.
  const recipes = useListRecipes();
  const titles = useMemo(
    () => new Map((recipes.data ?? []).map((r) => [r.id, r.title])),
    [recipes.data],
  );
  const [start, setStart] = useState<EditStart | null>(null);
  const [conflict, setConflict] = useState<Conflict | null>(null);
  // A delete was asked for on a version since replaced: it is shown as it is now instead.
  const [notDeleted, setNotDeleted] = useState(false);
  // The form as it is now, not as it was at the click: typing goes on while the server is asked.
  const typed = useRef<RecipeDraft | null>(null);
  const dirty = useRef(false);
  const keepDirty = useCallback((now: boolean) => {
    dirty.current = now;
  }, []);
  const keepTyped = useCallback((form: RecipeDraft) => {
    typed.current = form;
  }, []);
  // A draft of this recipe kept on the device, which this edit would not include.
  const localDraft = useDrafts()?.find((draft) => draft.recipeId === recipeId);
  // Photo changes saved while the form is open: each adds one to the revision (PhotoWriteContext).
  const photoWrites = useRef(0);
  const countPhotoWrite = useCallback(() => {
    photoWrites.current += 1;
  }, []);

  // The base is taken once: a later refetch of the recipe must not move it, or a save made
  // elsewhere meanwhile would be taken as the one this edit started from.
  // Taken once fetched afresh, not from a cached copy that may be older than the server's.
  if (
    start === null &&
    recipe.data !== undefined &&
    recipe.isFetchedAfterMount &&
    !recipes.isPending
  ) {
    setStart({
      base: recipe.data,
      initial: draftFromRecipe(recipe.data, titles),
      yours: [],
      round: 0,
    });
  }

  // Only before the form opens: a failed background refetch later must not replace the form, or
  // the conflict screen, which hold the only copy of the edit.
  if (recipe.isError && start === null) {
    return recipe.error.status === 404 ? (
      <>
        <h1>Recipe not found</h1>
        <p>
          <Link to="/">All recipes</Link>
        </p>
      </>
    ) : (
      <LoadError what="the recipe" />
    );
  }
  if (start === null || recipe.data === undefined) return <p role="status">Loading recipe…</p>;

  /** Before a delete: the recipe as saved elsewhere since, compared with what was typed, if anything. */
  const showAsItIsNow = async () => {
    const current = await queryClient.fetchQuery({
      ...getGetRecipeQueryOptions(recipeId),
      staleTime: 0,
    });
    setNotDeleted(true);
    if (dirty.current) return setConflict({ mine: typed.current ?? start.initial, current });
    photoWrites.current = 0;
    setStart({
      base: current,
      initial: draftFromRecipe(current, titles),
      yours: [],
      round: start.round + 1,
    });
  };

  if (conflict !== null) {
    return (
      <>
        {notDeleted && <NotDeleted />}
        <EditConflict
          recipeId={recipeId}
          base={start.base}
          conflict={conflict}
          onConflictAgain={setConflict}
          onEditOnTop={(yours) => {
            photoWrites.current = 0;
            setStart({
              base: conflict.current,
              initial: draftFromRecipe(conflict.current, titles),
              yours,
              round: start.round + 1,
            });
            setConflict(null);
            setNotDeleted(false);
            // The cached recipe is the server's now, for the photo editors under the new form.
            queryClient.setQueryData(getGetRecipeQueryKey(recipeId), conflict.current);
          }}
          onDone={(state) => navigate(`/recipes/${recipeId}`, { state })}
        />
      </>
    );
  }

  const stored = recipe.data;
  return (
    <PhotoWriteContext.Provider value={countPhotoWrite}>
      <RecipeEditor
        key={start.round}
        heading={`Edit ${isolated(stored.title)}`}
        initial={start.initial}
        submitLabel="Save changes"
        cancelTo={`/recipes/${recipeId}`}
        excludeRecipeId={recipeId}
        before={
          <>
            {notDeleted && <NotDeleted />}
            {localDraft && (
              <p className="draft-note notice notice-warning" role="note">
                This device also has a{' '}
                <Link to={`/drafts/${localDraft.id}`}>draft of this recipe</Link>, not uploaded yet.
                Saving here leaves it as it is; its upload will then show a conflict.
              </p>
            )}
            <YourChangesNote changes={start.yours} />
          </>
        }
        photo={<PhotoEditor recipeId={recipeId} title={stored.title} url={stored.photo_url} />}
        confirmRemoveStep={(step, stepNumber) => {
          // Its photos go with it when the edit is saved; say so, as removing one photo does.
          const count = stored.steps.find((s) => s.id === step.id)?.photos.length ?? 0;
          return count === 0 || window.confirm(removeStepQuestion(stepNumber, count));
        }}
        stepPhotos={(step, stepNumber) => {
          // Only a step the server holds can take photos; a step added in this edit is not saved yet.
          const saved = stored.steps.find((s) => s.id === step.id);
          return saved === undefined ? (
            afterSaving()
          ) : (
            <StepPhotoEditor
              recipeId={recipeId}
              stepId={saved.id}
              stepNumber={stepNumber}
              photos={saved.photos}
            />
          );
        }}
        onTyped={keepTyped}
        onDirty={keepDirty}
        after={(allowLeaving) => (
          <DeleteRecipe
            recipeId={recipeId}
            title={start.base.title}
            shownRevision={() => start.base.revision + photoWrites.current}
            draftKept={localDraft !== undefined}
            allowLeaving={allowLeaving}
            onChanged={showAsItIsNow}
          />
        )}
        keepAsDraft={(form) =>
          startEditDraft(start.base, {
            form,
            revision: start.base.revision + photoWrites.current,
          })
        }
        save={async (body, draft) => {
          // The revision the form started from, plus this page's own photo writes since: any
          // other save meanwhile makes it differ, and the server refuses with the recipe as it is.
          const expected = start.base.revision + photoWrites.current;
          try {
            return await updateRecipe(recipeId, { ...body, expected_revision: expected });
          } catch (error) {
            const current = revisionConflict(error);
            if (current === null) throw error;
            setConflict({ mine: draft, current });
            return null;
          }
        }}
      />
    </PhotoWriteContext.Provider>
  );
}

/** Says why a delete asked nothing, focused as the form it was asked from is replaced. */
function NotDeleted() {
  const notice = useRef<HTMLParagraphElement>(null);
  useLayoutEffect(() => notice.current?.focus(), []);
  return (
    <p className="notice notice-warning" role="status" tabIndex={-1} ref={notice}>
      Not deleted: this recipe has changed since you opened it. Look at it as it is now before
      deleting it.
    </p>
  );
}

const dropPhotosQuestion = (photos: number) =>
  `Your version leaves out steps the other version has, with ${
    photos === 1 ? 'a photo' : `${photos} photos`
  }. Saving yours deletes ${photos === 1 ? 'it' : 'them'}. Save anyway?`;

/** Why a save over the server's version failed, for the conflict screen. */
function overwriteFailure(error: unknown): string {
  if (apiError(error).status === 422) {
    return 'The server refused your version as it now stands (it may name something since removed). Edit on top of the other version instead.';
  }
  return describeError(error, { action: 'save' });
}

/** The conflict screen of the edit page, with its three ways out. */
function EditConflict({
  recipeId,
  base,
  conflict,
  onConflictAgain,
  onEditOnTop,
  onDone,
}: {
  recipeId: string;
  base: RecipeOut;
  conflict: Conflict;
  onConflictAgain: (conflict: Conflict) => void;
  onEditOnTop: (yours: FieldChange[]) => void;
  onDone: (state: SavedState) => void;
}) {
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // The edit exists only here now: leaving asks first, as the form did.
  const allowLeaving = useUnsavedChangesWarning(true);
  const { names, loading, failed: namesFailed } = useItemNames();
  const changes = changedFields(
    draftFromRecipe(base),
    conflict.mine,
    draftFromRecipe(conflict.current),
    names,
  );
  const leave = async (saved: RecipeOut | null) => {
    await queryClient.invalidateQueries();
    allowLeaving();
    onDone({
      recipeId,
      overused: saved?.warnings.filter((flag) => flag.reason === 'portion_overused') ?? [],
    });
  };

  if (loading) return <p role="status">Loading the comparison…</p>;
  return (
    <ConflictView
      title={`${conflict.current.title} changed while you were editing`}
      intro="It was saved somewhere else since you opened it, so your changes were not saved. Compare the versions and choose what to keep."
      changes={changes}
      namesFailed={namesFailed}
      busy={busy}
      error={error}
      onKeepServer={() => void leave(null)}
      onEditOnTop={() => onEditOnTop(changes.filter((change) => change.mineChanged))}
      onUseMine={async () => {
        const photos = droppedPhotos(conflict.mine, conflict.current);
        if (photos > 0 && !window.confirm(dropPhotosQuestion(photos))) return;
        setBusy(true);
        setError(null);
        try {
          const saved = await updateRecipe(
            recipeId,
            overwriteRequest(conflict.mine, conflict.current),
          );
          await leave(saved);
        } catch (failure) {
          const newer = revisionConflict(failure);
          if (newer !== null) onConflictAgain({ mine: conflict.mine, current: newer });
          else setError(overwriteFailure(failure));
        } finally {
          setBusy(false);
        }
      }}
    />
  );
}

function RecipeEditor({
  heading,
  initial,
  submitLabel,
  cancelTo,
  excludeRecipeId,
  photo,
  stepPhotos,
  confirmRemoveStep,
  before,
  after,
  onTyped,
  onDirty,
  save,
  keepAsDraft,
}: {
  heading: string;
  initial: RecipeDraft;
  submitLabel: string;
  cancelTo: string;
  excludeRecipeId?: string;
  /** The photo section: outside the form, since a photo is saved on its own. */
  photo: ReactNode;
  /** Each step's photo area, saved on its own like the recipe photo. */
  stepPhotos: (step: StepDraft, stepNumber: number) => ReactNode;
  confirmRemoveStep?: (step: StepDraft, stepNumber: number) => boolean;
  /** Shown above the form, under the heading. */
  before?: ReactNode;
  /** Shown under the form; `allowLeaving` lets it leave without the question about unsaved changes. */
  after?: (allowLeaving: () => void) => ReactNode;
  /** Told the form as typed, on each change; stable, as the form's own callback is. */
  onTyped?: (form: RecipeDraft) => void;
  /** Told when the form gets or loses unsaved changes; stable too. */
  onDirty?: (dirty: boolean) => void;
  /** Save the body; resolves null when the page has taken over (a conflict), so nothing opens. */
  save: (body: RecipeReplace, draft: RecipeDraft) => Promise<RecipeOut | null>;
  /** Keep the form as typed as a draft on this device, when the server is out of reach; its id. */
  keepAsDraft: (form: RecipeDraft) => Promise<string>;
}) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const units = useListUnits({ query: { staleTime: Infinity } });
  const unitsReady = useOpenedOnce('units', !units.isPending);
  const catalogue = useCatalogue(excludeRecipeId, { variants: true });
  const knownTags = useKnownTags();
  // Other recipes' titles and other names, so a name one of them has is refused as it is typed (#268).
  const recipes = useListRecipes();
  const taken = useMemo(
    () => takenNames(recipes.data ?? [], excludeRecipeId),
    [recipes.data, excludeRecipeId],
  );
  const [dirty, setDirty] = useState(false);
  const keepDirty = useCallback(
    (now: boolean) => {
      setDirty(now);
      onDirty?.(now);
    },
    [onDirty],
  );
  const allowLeaving = useUnsavedChangesWarning(dirty);
  const offline = useOffline();
  // The form as typed, for keeping it as a draft.
  const typed = useRef(initial);
  const keepTyped = useCallback(
    (form: RecipeDraft) => {
      typed.current = form;
      onTyped?.(form);
    },
    [onTyped],
  );
  // A new version of the app waits for the editor to close before reloading the page.
  useEffect(() => editorOpened(), []);
  // One draft per tap: a second tap while the first is kept would make a second recipe on upload.
  const keeping = useRef(false);
  const [keepFailed, setKeepFailed] = useState(false);

  if (!unitsReady) return <p role="status">Loading…</p>;

  const onSubmit = async (body: RecipeReplace, draft: RecipeDraft) => {
    const saved = await save(body, draft);
    if (saved === null) return;
    // Every list, view and scaled view of recipes may now be out of date.
    await queryClient.invalidateQueries();
    allowLeaving();
    // Flagged on save, not refused: the saved recipe says so once, as it opens.
    const state: SavedState = {
      recipeId: saved.id,
      overused: saved.warnings.filter((flag) => flag.reason === 'portion_overused'),
    };
    navigate(`/recipes/${saved.id}`, { state });
  };

  return (
    <>
      <p className="back">
        <Link to={cancelTo}>{excludeRecipeId ? 'Back to the recipe' : 'All recipes'}</Link>
      </p>
      <h1>{heading}</h1>
      {units.isError && (
        <p role="alert" className="notice notice-error">
          Could not load the list of units: type units by hand, or reload to try again.
        </p>
      )}
      {offline && (
        <div className="offline-lock-note notice notice-info" role="status">
          <p>
            Offline: this cannot be saved to the server now. Keep it as a draft on this device, and
            upload it when the server answers.
          </p>
          <button
            type="button"
            className="button-link primary"
            onClick={async () => {
              if (keeping.current) return;
              keeping.current = true;
              try {
                const id = await keepAsDraft(typed.current);
                allowLeaving();
                navigate(`/drafts/${id}`);
              } catch {
                keeping.current = false;
                setKeepFailed(true);
              }
            }}
          >
            Keep it as a draft
          </button>
          {keepFailed && <p role="alert">{NO_DRAFT}</p>}
        </div>
      )}
      {before}
      {photo}
      <RecipeForm
        onDraftChange={keepTyped}
        initial={initial}
        units={units.data ?? NO_UNITS}
        catalogue={catalogue}
        knownTags={knownTags}
        readQuantity={readQuantity}
        readLines={readLines}
        onSubmit={onSubmit}
        submitLabel={submitLabel}
        onDirtyChange={keepDirty}
        stepPhotos={stepPhotos}
        confirmRemoveStep={confirmRemoveStep}
        takenNames={taken}
        subRecipeVariant={(line, label, onChange) => (
          <SubRecipeVariantSelect line={line} label={label} onChange={onChange} />
        )}
        subRecipeSize={showSubRecipeSize}
        cancel={
          <Link to={cancelTo} className="button-link">
            Cancel
          </Link>
        }
      />
      {after?.(allowLeaving)}
    </>
  );
}
