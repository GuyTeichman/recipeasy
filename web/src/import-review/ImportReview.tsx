import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router';
import { ApiError, apiError } from '../api/errors';
import { getGetImportQueryKey, saveImport, useGetImport } from '../api/generated/recipeasy';
import type {
  ImportJobOut,
  RecipeReplace,
  RecipeSummaryOut,
  UnitOut,
} from '../api/generated/recipeasy.schemas';
import type { SavedState } from '../pages/RecipeViewPage';
import { type RecipeDraft, sentence } from '../recipe-form/draft';
import type { TakenNames } from '../recipe-form/names';
import { readQuantity } from '../recipe-form/readQuantity';
import { RecipeForm } from '../recipe-form/RecipeForm';
import { useCatalogue } from '../recipe-form/useCatalogue';
import { useKnownTags } from '../recipe-form/useKnownTags';
import { useUnsavedChangesWarning } from '../recipe-form/useUnsavedChangesWarning';
import { ChangedElsewhere } from './ChangedElsewhere';
import { useFocusAfter } from './focusInput';
import { forgetChoices } from './choices';
import { ImportPhoto } from './ImportPhoto';
import { LineReview } from './LineReview';
import { ModelReading } from './ModelReading';
import { Duplicates, Original } from './Original';
import { withVariantsPath } from './paths';
import {
  activeMarks,
  confirmedInputs,
  externalLink,
  openSuggestions,
  reviewErrors,
  reviewFromImport,
  savingErrors,
  titleErrors,
} from './review';
import { reviewNotes } from './reviewNotes';
import { importSaveBody, onNoStep, PLACE_BEFORE_SAVING, unplacedText } from './stepPhotos';
import { StepPhotosNote, StepPhotoSuggestions } from './StepPhotoSuggestions';
import { StepSuggestions, SuggestionsNote } from './StepSuggestions';
import { type KnownNames, useAliasOffers } from './useAliasOffers';
import { useDiscardImport } from './useDiscardImport';
import { useQuantityChecks } from './useQuantityChecks';
import { IMPORT_CHANGED, useSaveProgress } from './useSaveProgress';
import { useStepPhotos } from './useStepPhotos';
import { SaveAsVariant, VARIANT_SAVE_ID } from './VariantSave';
import { isolated } from '../text';

/** Where a variant's base is now: the page it is saved with its variants on, or the recipe it was saved as; null if that is gone. */
function baseOf(
  job: ImportJobOut,
  recipeTitles: ReadonlyMap<string, string>,
): { to: string; title: string; saved: boolean } | null {
  const saved = job.status === 'saved';
  if (saved && !job.recipe_id) return null;
  return {
    to: saved ? `/recipes/${job.recipe_id}` : `/imports/${job.id}`,
    title:
      (job.recipe_id && recipeTitles.get(job.recipe_id)) || job.draft?.title || 'its base recipe',
    saved,
  };
}

/** What the form marks as refused, in order. */
const FIRST_ERROR = '[aria-invalid="true"], .item-error, .form-errors';

/**
 * An import's draft in the recipe form, beside its original: what the import was unsure of is marked,
 * and it is saved as a recipe or a variant, kept for later, or discarded. One that is saved with others
 * on one page (#378: a base with variants, or one of them) keeps its progress by itself and leads back.
 */
export function ImportReview({
  job,
  names,
  recipeTitles,
  recipes,
  taken,
  known,
  units,
  unitsFailed,
  onRead,
  onReload,
  reloaded = false,
  isBase = false,
  variantsFound = false,
  onUnsavedChange,
}: {
  job: ImportJobOut;
  /** The recipe of an import with variants: it is saved with them, on their page. */
  isBase?: boolean;
  /** Variants of it turned up while something here was typed and not saved. */
  variantsFound?: boolean;
  /** Told whenever there starts or stops being something unsaved. */
  onUnsavedChange?: (unsaved: boolean) => void;
  onRead: (importId: string) => void;
  /** Start afresh from the draft as it is now; false if it could not be fetched. */
  onReload: () => Promise<boolean>;
  /** It did: focus starts at the top, as the button pressed is gone. */
  reloaded?: boolean;
  names: ReadonlyMap<string, string>;
  recipeTitles: ReadonlyMap<string, string>;
  recipes: readonly RecipeSummaryOut[];
  taken: TakenNames;
  known: KnownNames;
  units: readonly UnitOut[];
  unitsFailed: boolean;
}) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const catalogue = useCatalogue();
  const knownTags = useKnownTags();
  // Built once: the form keeps its own draft, and lines are known by the keys made here.
  const [{ draft: initial, review }] = useState(() =>
    reviewFromImport(job.draft, names, job.offered_recipes, recipeTitles),
  );
  const [current, setCurrent] = useState<RecipeDraft>(initial);
  const [checked, setChecked] = useState<ReadonlySet<string>>(new Set());
  // The step inputs suggested from each step's text, less those the cook removed or skipped (#46).
  const [suggestions, setSuggestions] = useState(review.suggestions);
  const [skipped, setSkipped] = useState(false);
  const anySuggestion = current.steps.some(
    (step) => openSuggestions(suggestions, current, step.key).length > 0,
  );
  const dropSuggestion = (stepKey: string, key: string) =>
    setSuggestions((was) => ({
      ...was,
      [stepKey]: (was[stepKey] ?? []).filter((suggestion) => suggestion.key !== key),
    }));
  // A variant's own base (#323): where it is reviewed, or its recipe once saved.
  const baseId = isBase ? null : (job.draft?.variant_of_import ?? null);
  const isVariant = baseId !== null;
  const baseJob = useGetImport(baseId ?? '', { query: { enabled: isVariant, retry: false } });
  // Discarded, it is gone even while cached; after any other failure it is taken to be as it was.
  const baseGone = baseJob.error?.status === 404;
  const base = isVariant && baseJob.data && !baseGone ? baseOf(baseJob.data, recipeTitles) : null;
  const baseInReview = isVariant && !baseGone && baseJob.data?.status !== 'saved';
  // Saved on the page of a base with its variants, not here.
  const grouped = isBase || baseInReview;
  const aliases = useAliasOffers(review, known, {
    importId: job.id,
    draft: current,
    kept: grouped,
  });
  const [dirty, setDirty] = useState(false);
  const [reading, setReading] = useState(false);
  const busy = reading || job.extraction.state === 'running';
  const [dishPhotoBusy, setDishPhotoBusy] = useState(false);
  const stepPhotos = useStepPhotos(job, review.photos);
  const photoBusy = dishPhotoBusy || stepPhotos.busy !== null;
  const progress = useSaveProgress(
    job,
    { review, initial, current, checked, suggestions, photos: stepPhotos.placement },
    knownTags,
    { auto: grouped, held: busy || photoBusy },
  );
  const { unsaved } = progress;
  // "Save recipe", or a save as a variant, until it fails: once saved, the page is left.
  const [saving, setSaving] = useState(false);
  // A reading or a save takes the photos, and the steps they are on, as they were when it began.
  const held = busy || saving || progress.saving;
  const photosHeld = held || photoBusy;
  const allowLeaving = useUnsavedChangesWarning(unsaved, grouped ? progress.flush : undefined);
  useEffect(() => onUnsavedChange?.(unsaved), [unsaved, onUnsavedChange]);
  const { discarding, error: discardError, discard } = useDiscardImport(job.id, allowLeaving);
  // What would keep it from being saved, shown at once on a page that does not save it itself (#378).
  const [startErrors] = useState(() =>
    isBase
      ? savingErrors(
          review,
          initial,
          initial,
          { placement: review.photos, suggested: job.step_photos ?? [] },
          taken,
        )
      : // Said at once, not only on saving: an imported title is never cut to fit.
        titleErrors(initial.title),
  );

  const page = useRef<HTMLDivElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const { hash, key: visit } = useLocation();
  // The router scrolls to no hash by itself, and leaves a page opened from far down another as far down.
  useLayoutEffect(() => {
    const section =
      hash === `#${VARIANT_SAVE_ID}` ? document.getElementById(VARIANT_SAVE_ID) : null;
    // A base opened to be fixed starts at what needs the cook.
    const toFix = isBase ? page.current?.querySelector<HTMLElement>(FIRST_ERROR) : null;
    if (section === null && !isBase && !isVariant && !reloaded) return;
    const target =
      section === null
        ? (toFix ?? heading.current)
        : (section.querySelector<HTMLElement>(':scope > summary') ?? section);
    target?.scrollIntoView?.(toFix ? { block: 'center' } : undefined);
    target?.focus({ preventScroll: true });
  }, [hash, visit, isBase, isVariant, reloaded]);
  useFocusAfter(progress.changed, () => heading.current);
  /** After a save as a variant: the base recipe, with its variants. */
  const onVariantSaved = (recipeId: string) => {
    allowLeaving();
    navigate(`/recipes/${recipeId}`);
    void queryClient.invalidateQueries();
  };

  const amounts = useQuantityChecks(current);
  // Photos the cook chose to use that no step has: said by the steps, and never dropped in silence (#310).
  const unplaced = unplacedText(onNoStep(stepPhotos.placement, stepPhotos.photos, current.steps));
  const notes = reviewNotes(review, initial, current, checked, (paths) =>
    setChecked((was) => new Set([...was, ...paths])),
  );

  const onSubmit = async (body: RecipeReplace, draft: RecipeDraft) => {
    setSaving(true);
    try {
      await saveRecipe(body, draft);
    } catch (error) {
      setSaving(false);
      throw error;
    }
  };

  const saveRecipe = async (body: RecipeReplace, draft: RecipeDraft) => {
    const putBack = await aliases.save(draft);
    let saved;
    try {
      const send = async () =>
        saveImport(job.id, {
          ...importSaveBody(body, draft.steps, stepPhotos.placement, stepPhotos.photos),
          updated_at: await progress.settled(),
        });
      saved = await send().catch(async (error: unknown) => {
        if (apiError(error).code !== IMPORT_CHANGED) throw error;
        if (await progress.recheck()) return send();
        throw new ApiError({
          status: 409,
          info: { detail: 'Not saved: this draft was changed elsewhere since it was opened here.' },
        });
      });
    } catch (error) {
      await putBack();
      // Saved already (another tab): show that, rather than a form that can no longer save. Refused
      // (422): its photos may have changed there too, so show them as they are now.
      const { status } = apiError(error);
      if (status === 409 || status === 422) {
        void queryClient.invalidateQueries({ queryKey: getGetImportQueryKey(job.id) });
      }
      throw error;
    }
    allowLeaving();
    const state: SavedState = {
      recipeId: saved.id,
      overused: saved.warnings.filter((flag) => flag.reason === 'portion_overused'),
    };
    // Leave first: refreshed now, this import would read as saved and replace the page mid-way.
    navigate(`/recipes/${saved.id}`, { state });
    forgetChoices([job.id]);
    void queryClient.invalidateQueries();
  };

  const failed = progress.note?.failed ?? false;
  // Where it is saved: back there, everything typed is stored first (`useUnsavedChangesWarning`).
  const back = isBase
    ? withVariantsPath(job.id)
    : baseInReview
      ? withVariantsPath(baseId, job.id)
      : null;
  // "Saved" stands only until the next edit; a failure stays until the next try.
  const progressNote = progress.note && (failed || !unsaved) && !progress.changed && (
    // One stored by itself is not announced: there is one after every change.
    <p
      role={failed ? 'alert' : grouped ? undefined : 'status'}
      className={failed ? 'inline-error' : 'save-notice'}
    >
      {failed ? (
        <>
          {progress.note.text}
          {grouped && (
            <>
              {' '}
              <button type="button" className="link-button" onClick={() => void progress.save()}>
                Try again
              </button>
            </>
          )}
        </>
      ) : grouped ? (
        'Progress kept.'
      ) : base?.saved ? (
        <>
          Progress saved.{' '}
          <Link to={`/imports/${job.id}#${VARIANT_SAVE_ID}`}>Next: save it as a variant</Link>
        </>
      ) : (
        progress.note.text
      )}
    </p>
  );
  const leave = async () => {
    if (back !== null) await navigate(back);
  };
  // With a variant to save, "Save recipe" is the lesser button, and what it does is said beside it.
  const saveRecipeNote = isVariant
    ? '“Save recipe” makes this a separate recipe, not a variant.'
    : null;

  const image = externalLink(job.draft?.image_url);
  return (
    <div ref={page}>
      <p className="back">
        {back === null ? (
          <Link to="/imports">All imports</Link>
        ) : (
          <Link to={back}>
            {isBase
              ? 'The recipe and its variants'
              : `${isolated(base?.title ?? 'Its recipe')} and its variants`}
          </Link>
        )}
      </p>
      <h1 ref={heading} tabIndex={-1}>
        {isBase ? 'Review the recipe' : 'Review the import'}
      </h1>
      {progress.changed && (
        <ChangedElsewhere typed={unsaved} onReload={onReload} onKeep={progress.keep} />
      )}
      {variantsFound && (
        <p className="save-notice">
          Variants were found with this recipe. Save progress to go on to them, or save this recipe
          alone: they stay in review.
        </p>
      )}
      {base && (
        <p>
          A variant of{' '}
          <Link to={back ?? base.to}>
            <bdi>{base.title}</bdi>
          </Link>
          {base.saved
            ? ', already saved. Fix it here and save progress, then save it as a variant.'
            : ', to be saved with it there. What you change here is kept as you go.'}
        </p>
      )}
      <ModelReading
        job={job}
        dirty={dirty}
        reading={reading}
        setReading={setReading}
        onRead={onRead}
      />
      <p aria-live="polite" className={amounts.summary ? 'save-notice' : undefined}>
        {amounts.summary}
      </p>
      <Duplicates job={job} />
      {job.draft_problem && <p className="save-notice">{sentence(job.draft_problem)}</p>}
      {job.draft?.source_language && (
        // The review's own note (#294): never written into the recipe.
        <p className="save-notice">
          Translated from {job.draft.source_language} — check names and amounts against{' '}
          <a href={job.original_url} target="_blank" rel="noopener noreferrer">
            the original
          </a>
          .
        </p>
      )}
      {job.draft_raw !== null && (
        <details className="raw-draft">
          <summary>What was read, which could not be used</summary>
          <pre className="original-text" dir="auto">
            {job.draft_raw}
          </pre>
        </details>
      )}
      {job.draft !== null && (
        // As the form: out of reach while a model reads it, or while a photo change is on its way.
        <div inert={busy || photoBusy}>
          {!isBase && (
            <SaveAsVariant
              // Made afresh for a draft saved again; the cook's choices are kept apart (choices.ts).
              key={job.updated_at}
              job={job}
              unsaved={unsaved}
              names={names}
              recipeTitles={recipeTitles}
              recipes={recipes}
              baseInReview={baseInReview}
              onSaved={onVariantSaved}
              onSavingChange={setSaving}
            />
          )}
        </div>
      )}
      {unitsFailed && (
        <p role="alert" className="inline-error">
          Could not load the list of units: type units by hand, or reload to try again.
        </p>
      )}
      {/* Out of reach while a model reads it: what is typed then would be replaced. */}
      <div className="import-review" inert={busy}>
        <Original job={job} image={image} />
        <div className="import-form">
          {/* Saved at once, apart from the form: the import keeps it until the recipe is saved. */}
          <ImportPhoto
            job={job}
            title={current.title.trim() || 'This recipe'}
            held={held || stepPhotos.busy !== null}
            onBusyChange={setDishPhotoBusy}
          />
          {/* Outside what is held below, where it would not be announced. */}
          <p role="status" className={stepPhotos.busy === null ? 'sr-only' : 'live-status'}>
            {stepPhotos.busy ?? stepPhotos.done}
          </p>
          {/* Held while a photo change is on its way: a save or discard meanwhile would leave it out. */}
          <div inert={photoBusy}>
            <RecipeForm
              initial={initial}
              units={units}
              catalogue={catalogue}
              knownTags={knownTags}
              readQuantity={readQuantity}
              onSubmit={isBase ? leave : onSubmit}
              submitLabel={isBase ? 'Done' : 'Save recipe'}
              unchecked={isBase}
              initialErrors={startErrors}
              submitSecondary={saveRecipeNote !== null}
              beforeActions={saveRecipeNote !== null && <p>{saveRecipeNote}</p>}
              actionsNote={
                (grouped || saveRecipeNote !== null) && (
                  <>
                    {progressNote}
                    {baseInReview && back !== null && (
                      <Link to={back} className="button-link primary">
                        Done
                      </Link>
                    )}
                  </>
                )
              }
              onDirtyChange={setDirty}
              onDraftChange={setCurrent}
              fieldNotes={unplaced === null ? notes : { ...notes, step_photos: { text: unplaced } }}
              takenNames={taken}
              aliasSuggestions={review.imported?.alias_suggestions}
              validate={(draft) => ({
                ...titleErrors(draft.title),
                ...reviewErrors(activeMarks(review.marks, initial, draft, checked)),
                ...(unplaced !== null && { step_photos: PLACE_BEFORE_SAVING }),
              })}
              amountsAsTyped
              lineHint={(line, choose) => (
                <LineReview
                  line={line}
                  choose={choose}
                  current={current}
                  review={review}
                  amounts={amounts}
                  aliases={aliases}
                  names={names}
                  units={units}
                  catalogue={catalogue}
                />
              )}
              sectionNotes={{
                steps: (
                  <>
                    {(anySuggestion || skipped) && (
                      <SuggestionsNote
                        skipped={skipped}
                        skip={() => {
                          setSuggestions({});
                          setSkipped(true);
                        }}
                      />
                    )}
                    <StepPhotosNote
                      stepPhotos={stepPhotos}
                      steps={current.steps}
                      disabled={photosHeld}
                    />
                  </>
                ),
              }}
              stepHint={(step, stepNumber, { change, lineLabel }) => (
                <StepSuggestions
                  stepNumber={stepNumber}
                  suggestions={openSuggestions(suggestions, current, step.key)}
                  lineLabel={(lineKey) => {
                    // A line with nothing picked yet is named as the original names it.
                    const picked = current.lines.find((line) => line.key === lineKey)?.item;
                    const name = picked ? null : review.lines[lineKey]?.name;
                    return name ? `${lineLabel(lineKey)} ${name}` : lineLabel(lineKey);
                  }}
                  stepLabel={(stepKey) =>
                    `step ${current.steps.findIndex((s) => s.key === stepKey) + 1}`
                  }
                  confirm={(key, inputKey, portion, kind) => {
                    change(confirmedInputs(step, inputKey, portion, kind));
                    dropSuggestion(step.key, key); // a choice is made once one of its lines is picked
                  }}
                  drop={(key) => dropSuggestion(step.key, key)}
                />
              )}
              stepPhotos={(step, stepNumber) => (
                <StepPhotoSuggestions
                  stepKey={step.key}
                  stepNumber={stepNumber}
                  stepPhotos={stepPhotos}
                  steps={current.steps}
                  disabled={photosHeld}
                />
              )}
              cancel={
                <>
                  {!grouped && (
                    <button
                      type="button"
                      disabled={progress.saving || discarding}
                      onClick={() => void progress.save()}
                    >
                      {progress.saving ? 'Saving progress…' : 'Save progress'}
                    </button>
                  )}
                  <button type="button" disabled={discarding} onClick={() => void discard()}>
                    {discarding ? 'Discarding…' : 'Discard import'}
                  </button>
                </>
              }
            />
          </div>
          {!grouped && saveRecipeNote === null && progressNote}
          {discardError && (
            <p role="alert" className="inline-error">
              {discardError}
            </p>
          )}
        </div>
      </div>
    </div>
  );
}
