import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router';
import { apiError } from '../api/errors';
import {
  getGetImportQueryKey,
  saveImport,
  useGetImport,
  useListImports,
} from '../api/generated/recipeasy';
import type {
  ImportJobOut,
  RecipeReplace,
  RecipeSummaryOut,
  UnitOut,
} from '../api/generated/recipeasy.schemas';
import type { SavedState } from '../pages/RecipeViewPage';
import { type FieldErrors, type RecipeDraft, sentence, titleProblem } from '../recipe-form/draft';
import type { TakenNames } from '../recipe-form/names';
import { readQuantity } from '../recipe-form/readQuantity';
import { RecipeForm } from '../recipe-form/RecipeForm';
import { useCatalogue } from '../recipe-form/useCatalogue';
import { useKnownTags } from '../recipe-form/useKnownTags';
import { useUnsavedChangesWarning } from '../recipe-form/useUnsavedChangesWarning';
import { forgetChoices } from './choices';
import { ImportPhoto } from './ImportPhoto';
import { LineReview } from './LineReview';
import { ModelReading } from './ModelReading';
import { Duplicates, Original } from './Original';
import {
  activeMarks,
  confirmedInputs,
  externalLink,
  openSuggestions,
  reviewErrors,
  reviewFromImport,
} from './review';
import { reviewNotes } from './reviewNotes';
import { onNoStep, photosOn, PLACE_BEFORE_SAVING, unplacedText } from './stepPhotos';
import { StepPhotosNote, StepPhotoSuggestions } from './StepPhotoSuggestions';
import { StepSuggestions, SuggestionsNote } from './StepSuggestions';
import { type KnownNames, useAliasOffers } from './useAliasOffers';
import { useDiscardImport } from './useDiscardImport';
import { useQuantityChecks } from './useQuantityChecks';
import { useSaveProgress } from './useSaveProgress';
import { useStepPhotos } from './useStepPhotos';
import { variationsOf } from './variantProposal';
import { SaveAsVariant, SaveWithVariations, VARIANT_SAVE_ID } from './VariantSave';
import { isolated } from '../text';

/** Where a variation's base is now: its review, or the recipe it was saved as; null if that is gone. */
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

/** The title's error when it is longer than a title may be, for the cook to shorten. */
function titleErrors(title: string): FieldErrors {
  const problem = titleProblem(title);
  return problem === null ? {} : { title: problem };
}

/**
 * An import's draft in the recipe form, beside its original: what the import was unsure of is marked,
 * and it is saved as a recipe or a variant, kept for later, or discarded.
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
}: {
  job: ImportJobOut;
  onRead: (importId: string) => void;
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
  const aliases = useAliasOffers(review, known);
  const [dirty, setDirty] = useState(false);
  const [reading, setReading] = useState(false);
  const busy = reading || job.extraction.state === 'running';
  const [dishPhotoBusy, setDishPhotoBusy] = useState(false);
  const stepPhotos = useStepPhotos(job, review.photos);
  const photoBusy = dishPhotoBusy || stepPhotos.busy !== null;
  const progress = useSaveProgress(
    job.id,
    { review, initial, current, checked, suggestions, photos: stepPhotos.placement },
    knownTags,
  );
  const { unsaved } = progress;
  // "Save recipe", or a save as a variant, until it fails: once saved, the page is left.
  const [saving, setSaving] = useState(false);
  // A reading or a save takes the photos, and the steps they are on, as they were when it began.
  const held = busy || saving || progress.saving;
  const photosHeld = held || photoBusy;
  const allowLeaving = useUnsavedChangesWarning(unsaved);
  const { discarding, error: discardError, discard } = useDiscardImport(job.id, allowLeaving);
  // The variations read beside this draft (#290): saved with it as its variants, if the cook says so.
  const imports = useListImports();
  const variations = variationsOf(imports.data ?? [], job.id);
  const hasVariations = variations.length > 0;
  // A variation's own base (#323): where it is reviewed, or its recipe once saved.
  const baseId = hasVariations ? null : (job.draft?.variant_of_import ?? null);
  const isVariation = baseId !== null;
  const baseJob = useGetImport(baseId ?? '', { query: { enabled: isVariation, retry: false } });
  // Discarded, it is gone even while cached; after any other failure it is taken to be as it was.
  const baseGone = baseJob.error?.status === 404;
  const base = isVariation && baseJob.data && !baseGone ? baseOf(baseJob.data, recipeTitles) : null;
  const others = isVariation
    ? variationsOf(imports.data ?? [], baseId).filter(({ id }) => id !== job.id).length
    : 0;
  // The only variation in review: it can be saved with its base from here.
  const alone = base !== null && !base.saved && imports.data !== undefined && others === 0;

  const heading = useRef<HTMLHeadingElement>(null);
  const { hash, key: visit } = useLocation();
  // The router scrolls to no hash by itself, and leaves a page opened from far down another as far down.
  useEffect(() => {
    if (hash !== `#${VARIANT_SAVE_ID}`) {
      if (!isVariation) return;
      heading.current?.scrollIntoView?.();
      heading.current?.focus({ preventScroll: true });
      return;
    }
    const section = document.getElementById(VARIANT_SAVE_ID);
    section?.scrollIntoView?.();
    (section?.querySelector<HTMLElement>(':scope > summary') ?? section)?.focus({
      preventScroll: true,
    });
  }, [hash, visit, hasVariations, isVariation]);
  /** After a save as a variant, or of a base with its variations: the base recipe, with its variants. */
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
      saved = await saveImport(job.id, {
        ...body,
        steps: body.steps.map((step, index) => ({
          ...step,
          photos: photosOn(
            stepPhotos.placement,
            stepPhotos.photos,
            draft.steps[index]?.key ?? '',
          ).map((photo) => photo.id),
        })),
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

  // Where the cook goes from here, once progress is saved.
  const toSave = `/imports/${job.id}#${VARIANT_SAVE_ID}`;
  const next = hasVariations
    ? { to: toSave, text: 'Next: its variations' }
    : base === null
      ? null
      : base.saved
        ? { to: toSave, text: 'Next: save it as a variant' }
        : alone
          ? { to: toSave, text: 'Next: save it with its base' }
          : { to: `${base.to}#${VARIANT_SAVE_ID}`, text: `Back to ${isolated(base.title)}` };
  // "Saved" stands only until the next edit; a failure stays until the next try.
  const progressNote = progress.note && (progress.note.failed || !unsaved) && (
    <p
      role={progress.note.failed ? 'alert' : 'status'}
      className={progress.note.failed ? 'inline-error' : 'save-notice'}
    >
      {next === null || progress.note.failed ? (
        progress.note.text
      ) : (
        <>
          Progress saved. <Link to={next.to}>{next.text}</Link>
        </>
      )}
    </p>
  );
  // With variants to save, "Save recipe" is the lesser button, and what it does is said beside it.
  const saveRecipeNote = hasVariations
    ? '“Save recipe” saves this one alone. Its variations stay in review, to save on it later.'
    : isVariation
      ? '“Save recipe” makes this a separate recipe, not a variant.'
      : null;

  const image = externalLink(job.draft?.image_url);
  return (
    <>
      <p className="back">
        <Link to="/imports">All imports</Link>
      </p>
      <h1 ref={heading} tabIndex={isVariation ? -1 : undefined}>
        Review the import
      </h1>
      {base && (
        <p>
          A variation of{' '}
          <Link to={base.saved || alone ? base.to : `${base.to}#${VARIANT_SAVE_ID}`}>
            <bdi>{base.title}</bdi>
          </Link>
          {base.saved
            ? ', already saved. Fix it here and save progress, then save it as a variant.'
            : alone
              ? '. Check that recipe first, then fix this one, save progress and save both here.'
              : '. Fix it here and save progress, then go back there to save them all together.'}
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
          {hasVariations ? (
            <SaveWithVariations
              // Made afresh for a draft saved again; the cook's choices are kept apart (choices.ts).
              key={job.updated_at}
              job={job}
              variations={variations}
              unsaved={unsaved}
              names={names}
              recipeTitles={recipeTitles}
              onSaved={onVariantSaved}
              onSavingChange={setSaving}
            />
          ) : (
            <SaveAsVariant
              key={job.updated_at}
              job={job}
              unsaved={unsaved}
              names={names}
              recipeTitles={recipeTitles}
              recipes={recipes}
              others={others}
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
              onSubmit={onSubmit}
              submitLabel="Save recipe"
              submitSecondary={saveRecipeNote !== null}
              beforeActions={saveRecipeNote !== null && <p>{saveRecipeNote}</p>}
              actionsNote={saveRecipeNote !== null && progressNote}
              onDirtyChange={setDirty}
              // Said at once, not only on saving: an imported title is never cut to fit.
              initialErrors={titleErrors(initial.title)}
              onDraftChange={setCurrent}
              fieldNotes={unplaced === null ? notes : { ...notes, step_photos: { text: unplaced } }}
              takenNames={taken}
              aliasSuggestions={review.imported?.alias_suggestions}
              validate={(draft) => ({
                ...titleErrors(draft.title),
                ...reviewErrors(activeMarks(review.marks, initial, draft, checked)),
                ...(unplaced !== null && { step_photos: PLACE_BEFORE_SAVING }),
              })}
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
                  <button
                    type="button"
                    disabled={progress.saving || discarding}
                    onClick={() => void progress.save()}
                  >
                    {progress.saving ? 'Saving progress…' : 'Save progress'}
                  </button>
                  <button type="button" disabled={discarding} onClick={() => void discard()}>
                    {discarding ? 'Discarding…' : 'Discard import'}
                  </button>
                </>
              }
            />
          </div>
          {saveRecipeNote === null && progressNote}
          {discardError && (
            <p role="alert" className="inline-error">
              {discardError}
            </p>
          )}
        </div>
      </div>
    </>
  );
}
