import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router';
import { ApiError, apiError } from '../api/errors';
import {
  getGetImportQueryKey,
  saveImport,
  useGetImport,
  useGetImportIntroduction,
} from '../api/generated/recipeasy';
import type {
  ImportJobOut,
  RecipeReplace,
  RecipeSummaryOut,
  UnitOut,
} from '../api/generated/recipeasy.schemas';
import type { SavedState } from '../pages/RecipeViewPage';
import { type RecipeDraft, sentence, textLengthProblems } from '../recipe-form/draft';
import { nameKey, type TakenNames } from '../recipe-form/names';
import { inputId } from '../recipe-form/formTools';
import { blankLine, lineLabel } from '../recipe-form/lineLabel';
import { readQuantity } from '../recipe-form/readQuantity';
import { RecipeForm } from '../recipe-form/RecipeForm';
import { UnusedInputs } from '../recipe-form/UnusedInputs';
import type { NewTags } from '../recipe-form/TagsSection';
import { useCatalogue } from '../recipe-form/useCatalogue';
import { useKnownTags } from '../recipe-form/useKnownTags';
import { useUnsavedChangesWarning } from '../recipe-form/useUnsavedChangesWarning';
import { ChangedElsewhere } from './ChangedElsewhere';
import { useFocusAfter } from './focusInput';
import { FRESH, forgetChoices, storedChoices, updateChoices, useChoices } from './choices';
import { ImportPhoto } from './ImportPhoto';
import { ModelReading } from './ModelReading';
import { Duplicates, Original } from './Original';
import { type WrittenLine } from './originalLine';
import { OriginalSheet } from './OriginalSheet';
import { withVariantsPath } from './paths';
import {
  assumedMeasures,
  type Facts,
  guessedFields,
  lineGuesses,
  lineQuestions,
  openFields,
  openThings,
  readBy,
} from './questions';
import {
  activeMarks,
  confirmedInputs,
  externalLink,
  openSuggestions,
  reviewErrors,
  reviewFromImport,
  savingErrors,
  titleErrors,
  writtenName,
} from './review';
import { type LineOpen, ReviewLine } from './ReviewLine';
import { questionNotes } from './reviewNotes';
import { ReviewSummary } from './ReviewSummary';
import { importSaveBody, onNoStep, PLACE_BEFORE_SAVING, unplacedText } from './stepPhotos';
import { StepPhotosNote, StepPhotoSuggestions } from './StepPhotoSuggestions';
import { StepSuggestions, SuggestionsNote } from './StepSuggestions';
import { type KnownNames, useAliasOffers } from './useAliasOffers';
import { useDiscardImport } from './useDiscardImport';
import { useQuantityChecks } from './useQuantityChecks';
import { IMPORT_CHANGED, useSaveProgress } from './useSaveProgress';
import { useStepPhotos } from './useStepPhotos';
import { afterSaving } from './needingDetails';
import { SaveAsVariant, VARIANT_SAVE_ID } from './VariantSave';
import { isolated } from '../text';
import { MenuButton } from '../recipe/Menu';
import { SubRecipeVariantSelect } from '../variant/SubRecipeVariantSelect';
import { showSubRecipeSize } from '../recipe-form/showSubRecipeSize';
import { useVariantNames } from '../variant/useVariantNames';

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
      (job.recipe_id && recipeTitles.get(job.recipe_id)) ||
      job.draft?.title ||
      'its original recipe',
    saved,
  };
}

/** Asked before "Discard changes" (#485): it is not "Discard import", which deletes the import. */
export const DISCARD_CHANGES_QUESTION =
  'Discard your changes? The review goes back to the draft as last saved.';

/** What needs the cook, in order: what the form marks as refused, or a line with a question. */
const FIRST_TO_FIX = '[aria-invalid="true"], .item-error, .form-errors, li:has(.line-asked)';

/** The ingredient line looked at: the one last worked on while it is on screen, else the one nearest its middle. */
function lineOnScreen(page: HTMLElement | null, last: string | null): string | null {
  const middle = window.innerHeight / 2;
  let nearest: { id: string; far: number } | null = null;
  for (const item of page?.querySelectorAll('.line-item') ?? []) {
    const { top, bottom } = item.getBoundingClientRect();
    if (bottom <= 0 || top >= window.innerHeight) continue;
    if (item.id === last) return last;
    const far =
      top <= middle && bottom >= middle
        ? 0
        : Math.min(Math.abs(top - middle), Math.abs(bottom - middle));
    if (nearest === null || far < nearest.far) nearest = { id: item.id, far };
  }
  return nearest?.id ?? null;
}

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
  onRestart,
  reloaded = false,
  isBase = false,
  variantsFound = false,
  onUnsavedChange,
  onHoldingChange,
}: {
  job: ImportJobOut;
  /** The recipe of an import with variants: it is saved with them, on their page. */
  isBase?: boolean;
  /** Variants of it turned up while something here was typed and not saved. */
  variantsFound?: boolean;
  /** Told whenever there starts or stops being something unsaved. */
  onUnsavedChange?: (unsaved: boolean) => void;
  /** Told whenever there starts or stops being something typed that the cook has not let a reading replace. */
  onHoldingChange?: (holding: boolean) => void;
  onRead: (importId: string, readAt: string | null) => void;
  /** Start afresh from the draft as it is now; false if it could not be fetched. */
  onReload: () => Promise<boolean>;
  /** Start afresh from the draft as last saved (#485): the server's, or the one last had from it. */
  onRestart: () => Promise<void>;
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
  const catalogue = useCatalogue(undefined, { variants: true });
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
  // How many times each step's suggestions were accepted or cleared, by step key: then its "Uses"
  // groups are worked out again; one unticked leaves them be (#484).
  const [settled, setSettled] = useState<Readonly<Record<string, number>>>({});
  const dropSuggestions = (stepKey: string, keys: readonly string[], settle = false) => {
    setSuggestions((was) => ({
      ...was,
      [stepKey]: (was[stepKey] ?? []).filter((suggestion) => !keys.includes(suggestion.key)),
    }));
    if (settle) setSettled((was) => ({ ...was, [stepKey]: (was[stepKey] ?? 0) + 1 }));
  };
  /** A line with nothing picked yet, as the import names it (#484). */
  const wordsOf = (lineKey: string) =>
    writtenName(
      review.lines[lineKey],
      current.lines.find((line) => line.key === lineKey),
    );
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
  // A page's article introduction (#311), offered as the description; a variant saves none of its own.
  const introduction = useGetImportIntroduction(job.id, {
    query: { enabled: job.source_kind === 'url' && !isVariant, staleTime: Infinity, retry: false },
  });
  const aliases = useAliasOffers(
    review,
    known,
    { importId: job.id, draft: current, kept: grouped },
    units,
  );
  // A variant's save creates only the new tags asked for (#448), kept as its other choices are.
  const choices = useChoices()[job.id] ?? FRESH;
  const setTags = (change: (was: readonly string[]) => string[]) =>
    updateChoices(job.id, { tags: change((storedChoices()[job.id] ?? FRESH).tags) });
  const without = (name: string) => (was: readonly string[]) =>
    was.filter((other) => nameKey(other) !== nameKey(name));
  const hasTag = (name: string) => choices.tags.some((other) => nameKey(other) === nameKey(name));
  const newTags: NewTags = {
    onlyAsked: isVariant || choices.base !== null,
    has: hasTag,
    ask: (name) => setTags((was) => [...without(name)(was), name]),
    forget: (name) => hasTag(name) && setTags(without(name)),
  };
  const [dirty, setDirty] = useState(false);
  /** "Discard changes" was confirmed: the review waits to start afresh from the saved draft (#485). */
  const [restarting, setRestarting] = useState(false);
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
  /** The form as it was when the cook had a model read the import, which that reading may replace. */
  const [given, setGiven] = useState<string | null>(null);
  const holding = unsaved && progress.now !== given;
  useEffect(() => onHoldingChange?.(holding), [holding, onHoldingChange]);
  // Read by a model since the form was opened, with the form kept for what is typed in it.
  const [openedAt] = useState(job.model_read_at);
  const { discarding, error: discardError, discard } = useDiscardImport(job.id, allowLeaving);
  // The lines whose inputs the cook has opened, and those closed (#376).
  const [opened, setOpened] = useState<ReadonlyMap<string, LineOpen>>(new Map());
  // The line the original is shown at, while it is open as a sheet; `at` null for none.
  const [sheet, setSheet] = useState<{ at: WrittenLine | null } | null>(null);
  /** The line last worked on, for the original to open at when none is on screen. */
  const lastLine = useRef<string | null>(null);
  // What would keep it from being saved, shown at once on a page that does not save it itself (#378):
  // but for what a line's box asks anyway.
  const [startErrors] = useState(() =>
    isBase
      ? Object.fromEntries(
          Object.entries(
            savingErrors(
              review,
              initial,
              initial,
              { placement: review.photos, suggested: job.step_photos ?? [] },
              taken,
            ),
          ).filter(
            ([path]) =>
              !initial.lines.some((line) =>
                lineQuestions(line, { review, initial, checked: new Set(), hints: [], known }).some(
                  (question) => question.paths.includes(path),
                ),
              ),
          ),
        )
      : // Said at once, not only on saving: an imported title or text is never cut to fit.
        { ...titleErrors(initial.title), ...textLengthProblems(initial) },
  );

  const page = useRef<HTMLDivElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const { hash, key: visit } = useLocation();
  // The router scrolls to no hash by itself, and leaves a page opened from far down another as far down.
  useLayoutEffect(() => {
    const section =
      hash === `#${VARIANT_SAVE_ID}` ? document.getElementById(VARIANT_SAVE_ID) : null;
    // A base opened to be fixed starts at what needs the cook.
    const toFix = isBase ? page.current?.querySelector<HTMLElement>(FIRST_TO_FIX) : null;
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
  const variantNames = useVariantNames(
    current.lines.some((line) => line.item?.variantId !== undefined),
  );
  const facts: Facts = { review, initial, checked, hints: amounts.hints, known, variantNames };
  // As they were when the form was opened: a reading since then left another draft, not the one shown here. With
  // none then, what is here the cook typed.
  const [{ model_outcome, read_by, draft: openedWith }] = useState(job);
  const reader = openedWith === null ? null : readBy({ ...job, model_outcome, read_by });
  // At most medium throughout, so no field of it stands out.
  const byModel = reader === 'model' || reader === 'before';
  /** The form as it is now, for what an answer waited for. */
  const latest = useRef(current);
  useEffect(() => {
    latest.current = current;
  }, [current]);
  const keep = (paths: readonly string[]) => setChecked((was) => new Set([...was, ...paths]));
  const notes = questionNotes(current, facts, byModel, keep);
  /** Open the original as a sheet, at the line being looked at. */
  const showOriginal = () => {
    const last = lastLine.current;
    const id = lineOnScreen(page.current, last && inputId(`lines.${last}`));
    const key = Object.keys(review.lines).find((k) => inputId(`lines.${k}`) === id) ?? last;
    const text = review.lines[key ?? '']?.text;
    const written = Object.entries(review.lines);
    const before = written.slice(
      0,
      written.findIndex(([k]) => k === key),
    );
    setSheet({
      at:
        text === undefined
          ? null
          : { text, nth: before.filter(([, other]) => other.text === text).length },
    });
  };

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
    // On to its new ingredients, if any need details (#532), else the recipe. Leave first: refreshed
    // now, this import would read as saved and replace the page mid-way.
    navigate(await afterSaving(queryClient, job.id, saved.id), { state });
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
      className={failed ? 'notice notice-error' : 'notice notice-warning'}
    >
      {failed ? (
        <>
          {progress.note.text}
          {grouped && (
            <>
              {' '}
              <button type="button" className="button quiet" onClick={() => void progress.save()}>
                Try again
              </button>
            </>
          )}
        </>
      ) : grouped ? (
        'Progress kept.'
      ) : base?.saved ? (
        <>
          Draft saved.{' '}
          <Link to={`/imports/${job.id}#${VARIANT_SAVE_ID}`}>Next: save it as a variant</Link>
        </>
      ) : (
        progress.note.text
      )}
    </p>
  );
  /** Back to the draft as last saved, once the cook confirms (#485): the form starts afresh from it. */
  const discardChanges = async () => {
    if (!window.confirm(DISCARD_CHANGES_QUESTION)) return;
    // Held until it starts afresh: what is typed meanwhile would go unasked.
    setRestarting(true);
    await onRestart();
  };
  // Listed always, so that the bar does not change; usable only while something is unsaved.
  const discardHint = !unsaved
    ? 'Nothing changed since it was saved'
    : photosHeld || discarding
      ? 'Wait until this is done'
      : undefined;
  const leave = async () => {
    if (back !== null) await navigate(back);
  };
  // With a variant to save, "Save recipe" is the lesser button, and what it does is said beside it.
  const saveRecipeNote = isVariant
    ? '“Save recipe” makes this a separate recipe, not a variant.'
    : null;

  const image = externalLink(job.draft?.image_url);
  return (
    <div ref={page} className="review-page">
      <div className="review-top">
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
        <div className="review-discard" inert={busy || photoBusy || restarting}>
          <button
            type="button"
            className="button quiet"
            disabled={discarding}
            onClick={() => void discard()}
          >
            {discarding ? 'Discarding…' : 'Discard import'}
          </button>
        </div>
      </div>
      {discardError && (
        <p role="alert" className="notice notice-error">
          {discardError}
        </p>
      )}
      <h1 ref={heading} tabIndex={-1}>
        {isBase ? 'Review the recipe' : 'Review the import'}
      </h1>
      {progress.changed && (
        <ChangedElsewhere
          typed={unsaved}
          read={job.model_read_at !== openedAt}
          onReload={onReload}
          onKeep={progress.keep}
        />
      )}
      {variantsFound && (
        <p className="notice notice-warning">
          Variants were found with this recipe. Press “Save draft” to go on to them, or save this
          recipe alone: they stay in review.
        </p>
      )}
      {base && (
        <p>
          A variant of{' '}
          <Link to={back ?? base.to}>
            <bdi>{base.title}</bdi>
          </Link>
          {base.saved
            ? ', already saved. Fix it here and press “Save draft”, then save it as a variant.'
            : ', to be saved with it there. What you change here is kept as you go.'}
        </p>
      )}
      {job.draft !== null && (
        <ReviewSummary
          things={openThings(current, facts, openFields(current, facts, unplaced !== null))}
          readBy={reader}
          by={read_by}
          guesses={
            guessedFields(current, facts, byModel).length > 0 ||
            current.lines.some((line) => lineGuesses(line, facts).length > 0)
          }
          measures={assumedMeasures(current, facts)}
          unchecked={amounts.unchecked}
        />
      )}
      <ModelReading
        job={job}
        dirty={dirty}
        reading={reading}
        setReading={setReading}
        setReplaceable={(yes) => setGiven(yes ? progress.now : null)}
        onRead={onRead}
      />
      {job.draft === null && (
        <p aria-live="polite" className={amounts.summary ? 'notice notice-warning' : undefined}>
          {amounts.summary}
        </p>
      )}
      <Duplicates job={job} />
      {job.draft_problem && <p className="notice notice-warning">{sentence(job.draft_problem)}</p>}
      {job.draft?.source_language && (
        // The review's own note (#294): never written into the recipe.
        <p className="notice notice-warning">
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
        <p role="alert" className="notice notice-error">
          Could not load the list of units: type units by hand, or reload to try again.
        </p>
      )}
      {/* Out of reach while a model reads it: what is typed then would be replaced. */}
      <div className="import-review" inert={busy || restarting}>
        <Original job={job} image={image} beside />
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
              newTags={isBase ? undefined : newTags}
              readQuantity={readQuantity}
              onSubmit={isBase ? leave : onSubmit}
              submitLabel={isBase ? 'Done' : 'Save recipe'}
              unchecked={isBase}
              initialErrors={startErrors}
              submitSecondary={saveRecipeNote !== null}
              beforeActions={saveRecipeNote !== null && <p>{saveRecipeNote}</p>}
              actionsNote={(grouped || saveRecipeNote !== null) && progressNote}
              doneTo={baseInReview && back !== null ? back : undefined}
              onDirtyChange={setDirty}
              onDraftChange={setCurrent}
              fieldNotes={unplaced === null ? notes : { ...notes, step_photos: { text: unplaced } }}
              takenNames={taken}
              aliasSuggestions={review.imported?.alias_suggestions}
              descriptionOffer={isVariant ? null : introduction.data?.introduction}
              validate={(draft) => ({
                ...titleErrors(draft.title),
                ...textLengthProblems(draft),
                ...reviewErrors(activeMarks(review.marks, initial, draft, checked)),
                ...(unplaced !== null && { step_photos: PLACE_BEFORE_SAVING }),
              })}
              amountsAsTyped
              subRecipeVariant={(line, label, onChange) => (
                <SubRecipeVariantSelect line={line} label={label} onChange={onChange} />
              )}
              subRecipeSize={showSubRecipeSize}
              lineRow={(row) => (
                <div
                  onFocus={() => {
                    lastLine.current = row.line.key;
                  }}
                >
                  <ReviewLine
                    {...row}
                    facts={facts}
                    units={units}
                    names={names}
                    amounts={amounts}
                    aliases={aliases}
                    catalogue={catalogue}
                    opened={opened.get(row.line.key)}
                    setOpened={(now) => setOpened((was) => new Map(was).set(row.line.key, now))}
                    keep={keep}
                    askAgain={() => {
                      const own = `lines.${row.line.key}.`;
                      setChecked(
                        (was) => new Set([...was].filter((path) => !path.startsWith(own))),
                      );
                      amounts.askAgain(row.line.key);
                    }}
                    hasNoItem={() =>
                      latest.current.lines.find(({ key }) => key === row.line.key)?.item === null
                    }
                  />
                </div>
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
                    <UnusedInputs
                      draft={current}
                      name={(key) => {
                        const index = current.lines.findIndex((line) => line.key === key);
                        const line = current.lines[index];
                        const written = wordsOf(key);
                        return line === undefined || blankLine(line, written)
                          ? null
                          : lineLabel(line, index, units, written);
                      }}
                    />
                    <StepPhotosNote
                      stepPhotos={stepPhotos}
                      steps={current.steps}
                      disabled={photosHeld}
                    />
                  </>
                ),
              }}
              writtenName={wordsOf}
              stepHint={(step, stepNumber, { change, lineLabel: formLabel }) => {
                const open = openSuggestions(suggestions, current, step.key);
                return {
                  waiting: open.length,
                  settled: settled[step.key] ?? 0,
                  // A suggestion of one line or step stands for it; a choice's lines stay listed.
                  shown: open.flatMap((suggestion) => {
                    const keys = [...suggestion.lineKeys, ...suggestion.stepKeys];
                    return keys.length === 1 ? keys : [];
                  }),
                  content: (
                    <StepSuggestions
                      stepNumber={stepNumber}
                      suggestions={open}
                      lineLabel={formLabel}
                      stepLabel={(stepKey) =>
                        `step ${current.steps.findIndex((s) => s.key === stepKey) + 1}`
                      }
                      accept={(picks, keys) => {
                        // Only on the cook's press, after seeing them (rule 7): each taken as a tick would.
                        let now = step;
                        for (const { inputKey, portion, kind } of picks) {
                          now = { ...now, ...confirmedInputs(now, inputKey, portion, kind) };
                        }
                        const { inputLineKeys, inputStepKeys, portions } = now;
                        change({ inputLineKeys, inputStepKeys, portions });
                        dropSuggestions(step.key, keys, true);
                      }}
                      drop={(keys, settle) => dropSuggestions(step.key, keys, settle)}
                    />
                  ),
                };
              }}
              stepPhotos={(step, stepNumber) => (
                <StepPhotoSuggestions
                  stepKey={step.key}
                  stepNumber={stepNumber}
                  stepPhotos={stepPhotos}
                  steps={current.steps}
                  disabled={photosHeld}
                />
              )}
              beforeSubmit={
                // Where the bar is short (#485), it is in "More actions".
                grouped && (
                  <button type="button" className="button show-original" onClick={showOriginal}>
                    Show source
                  </button>
                )
              }
              cancel={
                !grouped && (
                  <>
                    <button
                      type="button"
                      className="button"
                      disabled={progress.saving || discarding || restarting}
                      onClick={() => void progress.save()}
                    >
                      {progress.saving ? 'Saving…' : 'Save draft'}
                    </button>
                    {/* What is used less, kept off the bar so that it keeps one row (#485). */}
                    <MenuButton
                      label={restarting ? 'Discarding changes…' : 'More actions'}
                      disabled={restarting}
                      items={[
                        {
                          key: 'source',
                          label: 'Show source',
                          // Beside the form where it is wide enough: there it is in sight already.
                          className: 'show-original',
                          onSelect: showOriginal,
                        },
                        {
                          key: 'discard',
                          label: 'Discard changes',
                          disabled: discardHint !== undefined,
                          hint: discardHint,
                          onSelect: () => void discardChanges(),
                        },
                      ]}
                    >
                      <span aria-hidden="true">⋯</span>
                    </MenuButton>
                    {/* Said, as the button is off meanwhile: there from the start, so that it is heard. */}
                    <span role="status" className="sr-only">
                      {restarting && 'Discarding changes…'}
                    </span>
                  </>
                )
              }
            />
          </div>
          {!grouped && saveRecipeNote === null && progressNote}
        </div>
      </div>
      {sheet !== null && (
        <OriginalSheet onClose={() => setSheet(null)}>
          <Original job={job} image={image} line={sheet.at} />
        </OriginalSheet>
      )}
    </div>
  );
}
