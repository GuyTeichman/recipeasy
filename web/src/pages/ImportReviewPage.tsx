import { useQueryClient } from '@tanstack/react-query';
import { type KeyboardEvent, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router';
import {
  checkQuantities,
  discardImport,
  extractImport,
  getEstimateExtractionQueryKey,
  getGetImportQueryKey,
  getGetModelUsageQueryKey,
  getIngredient,
  getListImportsQueryKey,
  saveImport,
  updateImportDraft,
  updateIngredient,
  useGetImport,
  useEstimateExtraction,
  useGetImportText,
  useListImports,
  useListIngredients,
  useListRecipes,
  useListUnits,
} from '../api/generated/recipeasy';
import type {
  ImportJobOut,
  IngredientReplace,
  QuantityCheckIn,
  QuantityHintOut,
  RecipeReplace,
  RecipeSummaryOut,
  UnitOut,
} from '../api/generated/recipeasy.schemas';
import {
  CHECK_DELAY_MS,
  checkRequest,
  type CheckState,
  checkSummary,
  currentLines,
  dismissKey,
  hintText,
  openHints,
  UNWEIGHED_TEXT,
  unweighedLines,
  suggestionText,
} from '../import-review/quantityChecks';
import { aliasOffer, aliasRefusal, asReplace, withAlias } from '../import-review/alias';
import {
  costText,
  extractFailure,
  extractLabel,
  REPLACE_QUESTION,
  REPLACE_TYPED_QUESTION,
  whereText,
} from '../import-review/extract';
import { ImportPhoto } from '../import-review/ImportPhoto';
import { SaveAsVariant, SaveWithVariations } from '../import-review/VariantSave';
import { variationsOf } from '../import-review/variantProposal';
import {
  activeMarks,
  confirmedInputs,
  type ImportedLine,
  externalLink,
  type RecipeOffer,
  markLabel,
  markText,
  openSuggestions,
  progressDraft,
  reviewErrors,
  reviewFromImport,
  type StepSuggestion,
  tied,
} from '../import-review/review';
import { type LineDraft, type LineItem, type RecipeDraft, sentence } from '../recipe-form/draft';
import { createFailure } from '../recipe-form/createFailure';
import { type TakenNames, takenNames } from '../recipe-form/names';
import type { Catalogue } from '../recipe-form/IngredientPicker';
import { readQuantity } from '../recipe-form/readQuantity';
import type { FieldNote } from '../recipe-form/formTools';
import { RecipeForm } from '../recipe-form/RecipeForm';
import { useCatalogue } from '../recipe-form/useCatalogue';
import { useUnsavedChangesWarning } from '../recipe-form/useUnsavedChangesWarning';
import type { SavedState } from './RecipeViewPage';

export const DISCARD_IMPORT_QUESTION =
  'Discard this import? Its draft and its original will be deleted, and nothing is saved.';

const NO_UNITS: UnitOut[] = [];
const NO_RECIPES: RecipeSummaryOut[] = [];

/** An ingredient as it was before an alias was added to it, to put back if the recipe is not saved. */
interface AliasUndo {
  id: string;
  body: IngredientReplace;
  alias: string;
  lineKey: string;
}

/** /imports/:importId: the draft in the recipe form, beside the original; save it as a recipe or discard it. */
export function ImportReviewPage() {
  const { importId = '' } = useParams();
  // While a model reads it elsewhere (another window, a batch run), look again every few seconds.
  const job = useGetImport(importId, {
    query: {
      refetchInterval: (query) => (query.state.data?.extraction.state === 'running' ? 5000 : false),
    },
  });
  // One more each time a model reads the import: its review starts afresh from the new draft.
  const [readings, setReadings] = useState(0);
  // The import on screen now: a reading that ends after the cook moved on must not reset another one.
  const shown = useRef(importId);
  useEffect(() => {
    shown.current = importId;
  }, [importId]);
  const onRead = (id: string) => {
    if (id === shown.current) setReadings((n) => n + 1);
  };
  // A reading elsewhere that ends brings a new draft: start the review afresh from it.
  const runningState = job.data?.extraction.state;
  const [wasRunning, setWasRunning] = useState(false);
  if (runningState === 'running' && !wasRunning) setWasRunning(true);
  if (runningState !== undefined && runningState !== 'running' && wasRunning) {
    setWasRunning(false);
    setReadings((n) => n + 1);
  }
  const ingredients = useListIngredients();
  const units = useListUnits({ query: { staleTime: Infinity } });
  // Names a sub-recipe the cook picked before saving progress (#220); without the list, "Recipe".
  const recipes = useListRecipes();
  const recipeTitles = useMemo(
    () => new Map((recipes.data ?? []).map((r) => [r.id, r.title])),
    [recipes.data],
  );
  // Saved recipes' titles and other names, so a name one of them has is refused as it is typed (#268).
  const taken = useMemo(() => takenNames(recipes.data ?? []), [recipes.data]);
  // Matches and candidates carry only an id; the catalogue names them, as it is now.
  const names = useMemo(
    () => new Map((ingredients.data ?? []).map((i) => [i.id, i.name])),
    [ingredients.data],
  );
  // What each ingredient already answers to, so a correction offers only a name it lacks (#177).
  const known = useMemo(
    () => new Map((ingredients.data ?? []).map((i) => [i.id, i])),
    [ingredients.data],
  );

  if (job.isError) {
    return job.error.status === 404 ? (
      <>
        <h1>Import not found</h1>
        <p>
          <Link to="/imports">All imports</Link>
        </p>
      </>
    ) : (
      <p role="alert" className="error">
        Could not load the import. Check that the server is running, then reload.
      </p>
    );
  }
  if (ingredients.isError) {
    return (
      <p role="alert" className="error">
        Could not load the ingredients to match against. Check that the server is running, then
        reload.
      </p>
    );
  }
  if (job.isPending || ingredients.isPending || units.isPending || recipes.isPending) {
    return <p role="status">Loading import…</p>;
  }
  if (job.data.status === 'saved') {
    return (
      <>
        <p className="back">
          <Link to="/imports">All imports</Link>
        </p>
        <h1>Import saved</h1>
        <p>
          This import has been saved as a recipe.{' '}
          {job.data.recipe_id && <Link to={`/recipes/${job.data.recipe_id}`}>Open the recipe</Link>}
        </p>
      </>
    );
  }
  return (
    <ImportReview
      // Another import's review, or a new reading of this one, starts afresh.
      key={`${importId}:${readings}`}
      job={job.data}
      onRead={onRead}
      names={names}
      recipeTitles={recipeTitles}
      recipes={recipes.data ?? NO_RECIPES}
      taken={taken}
      known={known}
      units={units.data ?? NO_UNITS}
      unitsFailed={units.isError}
    />
  );
}

function ImportReview({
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
  known: ReadonlyMap<string, { name: string; aliases: readonly string[] }>;
  units: readonly UnitOut[];
  unitsFailed: boolean;
}) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const catalogue = useCatalogue();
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
  // Lines whose correction the cook asked to remember as an alias, each with the ingredient it was
  // ticked for: picking another ingredient leaves the new one unticked. And why the server refused any.
  const [remember, setRemember] = useState<ReadonlyMap<string, string>>(new Map());
  const ticked = (line: LineDraft) => line.item !== null && remember.get(line.key) === line.item.id;
  const [aliasErrors, setAliasErrors] = useState<Readonly<Record<string, string>>>({});
  const offerFor = (line: LineDraft) => {
    const imported = review.lines[line.key];
    if (!imported || line.item === null) return null;
    return aliasOffer(imported, line.item, known.get(line.item.id));
  };
  const [dirty, setDirty] = useState(false);
  const [reading, setReading] = useState(false);
  const busy = reading || job.extraction.state === 'running';
  const [discarding, setDiscarding] = useState(false);
  const [discardError, setDiscardError] = useState<string | null>(null);
  // What "Save progress" last stored (#220): leaving asks only about what came after it. Checked
  // marks count too, since they are stored with the draft.
  const snapshot = (draft: RecipeDraft, marks: ReadonlySet<string>) =>
    JSON.stringify([draft, [...marks].sort()]);
  const [stored, setStored] = useState(() => snapshot(initial, new Set()));
  const unsaved = snapshot(current, checked) !== stored;
  const [savingProgress, setSavingProgress] = useState(false);
  const [photoBusy, setPhotoBusy] = useState(false);
  const [progressNote, setProgressNote] = useState<{ text: string; failed: boolean } | null>(null);
  const allowLeaving = useUnsavedChangesWarning(unsaved);
  // The variations read beside this draft (#290): saved with it as its variants, if the cook says so.
  const imports = useListImports();
  const variations = variationsOf(imports.data ?? [], job.id);
  /** After a save as a variant, or of a base with its variations: the base recipe, with its variants. */
  const onVariantSaved = (recipeId: string) => {
    allowLeaving();
    navigate(`/recipes/${recipeId}`);
    void queryClient.invalidateQueries();
  };

  // Unusual amounts (#143): checked by the server as the cook edits, shown as hints, never applied.
  const [quantityCheck, setQuantityCheck] = useState<CheckState | 'failed' | null>(null);
  const [dismissedHints, setDismissedHints] = useState<ReadonlySet<string>>(new Set());
  const checkBody = JSON.stringify(checkRequest(current));
  useEffect(() => {
    let live = true;
    const timer = setTimeout(() => {
      const sent = JSON.parse(checkBody) as QuantityCheckIn;
      checkQuantities(sent).then(
        (result) => live && setQuantityCheck({ sent, result }),
        () => live && setQuantityCheck('failed'),
      );
    }, CHECK_DELAY_MS);
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [checkBody]);
  const checkState = quantityCheck === 'failed' ? null : quantityCheck;
  const hints = openHints(checkState, current, dismissedHints);
  const unweighed = unweighedLines(checkState, current);
  const amountsSummary =
    quantityCheck === 'failed'
      ? 'Amounts not checked: the check failed.'
      : checkSummary(checkState?.result ?? null, hints, unweighed.length);

  const active = activeMarks(review.marks, initial, current, checked);
  const notes: Record<string, FieldNote> = {};
  // A line's amount and unit sit side by side, their notes stacked under both: the same words twice
  // read as one note doubled. When both are medium, the amount's note stands for both and checks
  // both. Never when low: an unread field is checked on its own, so one tap never vouches for two.
  const amountFor = (unitPath: string) => {
    const [section, key, field] = unitPath.split('.');
    const amount = `lines.${key}.quantity_text`;
    return section === 'lines' &&
      field === 'unit' &&
      active[unitPath] === 'medium' &&
      active[amount] === 'medium'
      ? amount
      : null;
  };
  for (const [path, level] of Object.entries(active)) {
    const [section, key = ''] = path.split('.');
    const nameUnsure = section === 'lines' && (review.lines[key]?.nameUnsure ?? false);
    const text = markText(path, level, nameUnsure);
    const amount = amountFor(path);
    if (amount !== null) {
      notes[path] = { text, shownWith: amount };
      continue;
    }
    const unit = `lines.${key}.unit`;
    const paths = section === 'lines' && amountFor(unit) === path ? [path, unit] : [path];
    const label =
      paths.length > 1
        ? `the amount and unit of ${markLabel(`lines.${key}`, current)}`
        : markLabel(path, current);
    notes[path] = {
      text,
      action: (
        <button
          type="button"
          className="link-button"
          aria-label={`Mark ${label} as checked`}
          onClick={() => {
            setChecked((was) => new Set([...was, ...paths]));
            // The button goes with its note: focus moves to the input the note was about.
            focusInput(path);
          }}
        >
          Mark as checked
        </button>
      ),
    };
  }
  // The region the import inferred, while it stands: say what it was inferred from.
  if (
    initial.regionInferred &&
    current.region === initial.region &&
    current.regionInferred &&
    review.regionClues.length > 0
  ) {
    notes.region = { text: `Inferred by the import from: ${review.regionClues.join(', ')}.` };
  }

  /**
   * Save each alias the cook ticked, before the recipe: one the server refuses stops the save, with
   * its reason beside the line, so the cook can untick it or pick another ingredient. One the
   * ingredient already has is not sent again. Returns how to put back each ingredient changed, for
   * a recipe save that then fails: an alias is kept only with the recipe it was ticked in.
   */
  const saveAliases = async (draft: RecipeDraft) => {
    const undo: AliasUndo[] = [];
    const putBack = () => restoreAliases(undo);
    for (const line of draft.lines) {
      const alias = ticked(line) ? offerFor(line) : null;
      if (alias === null || line.item === null) continue;
      try {
        const stored = await getIngredient(line.item.id);
        const replaced = withAlias(stored, alias);
        if (replaced !== null) {
          await updateIngredient(line.item.id, replaced);
          undo.push({ id: line.item.id, body: asReplace(stored), alias, lineKey: line.key });
        }
      } catch (error) {
        await putBack();
        const reason = aliasRefusal(error).replace(/\.$/, '');
        setAliasErrors((was) => ({ ...was, [line.key]: `Not remembered: ${reason}.` }));
        throw {
          status: 409,
          info: {
            detail: `“${alias}” could not be remembered as ${line.item.name}. Untick it to save the recipe without it.`,
          },
        };
      }
      setAliasErrors(({ [line.key]: _done, ...rest }) => rest);
    }
    return putBack;
  };

  /** Put ingredients back as they were before their aliases were added, latest first. */
  const restoreAliases = async (undo: readonly AliasUndo[]) => {
    for (const { id, body, alias, lineKey } of [...undo].reverse()) {
      try {
        await updateIngredient(id, body);
      } catch {
        // Never silent: the cook sees it was kept, and can remove it from the ingredient.
        setAliasErrors((was) => ({
          ...was,
          [lineKey]: `“${alias}” was saved as an alias, but the recipe was not, and it could not be taken back: remove it from the ingredient if it is wrong.`,
        }));
      }
    }
  };

  const onSubmit = async (body: RecipeReplace, draft: RecipeDraft) => {
    const putBack = await saveAliases(draft);
    let saved;
    try {
      saved = await saveImport(job.id, body);
    } catch (error) {
      await putBack();
      // Saved already (another tab): show that, rather than a form that can no longer save.
      if ((error as { status?: number }).status === 409) {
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
    void queryClient.invalidateQueries();
  };

  /**
   * Store the review as it stands in the import's draft, edits and checked marks with it (#220): the
   * import stays in review, and coming back to it brings both back. Nothing is saved as a recipe.
   */
  const saveProgress = async () => {
    const built = progressDraft(review, initial, current, checked, suggestions);
    if ('problem' in built) {
      setProgressNote({ text: built.problem, failed: true });
      return;
    }
    const sent = snapshot(current, checked);
    setSavingProgress(true);
    setProgressNote(null);
    try {
      const out = await updateImportDraft(job.id, built.draft);
      // The form keeps its state; the cache holds what is stored, for the next visit.
      queryClient.setQueryData(getGetImportQueryKey(job.id), out);
      void queryClient.invalidateQueries({ queryKey: getListImportsQueryKey() });
      setStored(sent);
      setProgressNote({ text: 'Progress saved. The import stays in review.', failed: false });
    } catch (error) {
      const status = (error as { status?: number }).status;
      const detail = (error as { info?: { detail?: unknown } }).info?.detail;
      const first = Array.isArray(detail)
        ? (detail[0] as { msg?: unknown; loc?: unknown } | undefined)
        : { msg: detail };
      const place = progressPlace(first?.loc);
      setProgressNote({
        text:
          typeof first?.msg === 'string'
            ? `Progress not saved: ${place}${place ? first.msg : sentence(first.msg)}`
            : 'Progress not saved. Check that the server is running, then try again.',
        failed: true,
      });
      // Saved as a recipe meanwhile (another tab): show that rather than a form that cannot save.
      if (status === 409) {
        void queryClient.invalidateQueries({ queryKey: getGetImportQueryKey(job.id) });
      }
    } finally {
      setSavingProgress(false);
    }
  };

  const discard = async () => {
    if (!window.confirm(DISCARD_IMPORT_QUESTION)) return;
    setDiscarding(true);
    setDiscardError(null);
    try {
      await discardImport(job.id);
    } catch (error) {
      // Already gone is what was asked for; anything else leaves the import as it was.
      if ((error as { status?: number }).status !== 404) {
        const detail = (error as { info?: { detail?: unknown } }).info?.detail;
        setDiscardError(
          typeof detail === 'string'
            ? `Could not discard it: ${sentence(detail)}`
            : 'Could not discard the import. Check that the server is running, then try again.',
        );
        setDiscarding(false);
        return;
      }
    }
    await queryClient.invalidateQueries({ queryKey: getListImportsQueryKey() });
    allowLeaving();
    navigate('/imports');
  };

  const image = externalLink(job.draft?.image_url);
  return (
    <>
      <p className="back">
        <Link to="/imports">All imports</Link>
      </p>
      <h1>Review the import</h1>
      <ModelReading
        job={job}
        dirty={dirty}
        reading={reading}
        setReading={setReading}
        onRead={onRead}
      />
      <p aria-live="polite" className={amountsSummary ? 'save-notice' : undefined}>
        {amountsSummary}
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
          <pre className="original-text">{job.draft_raw}</pre>
        </details>
      )}
      {job.draft !== null && (
        // As the form: out of reach while a model reads it, or while a photo change is on its way.
        <div inert={busy || photoBusy}>
          {variations.length > 0 ? (
            <SaveWithVariations
              // A draft saved again may have moved its lines: the cook's pairings start afresh.
              key={job.updated_at}
              job={job}
              variations={variations}
              unsaved={unsaved}
              names={names}
              recipeTitles={recipeTitles}
              onSaved={onVariantSaved}
            />
          ) : (
            <SaveAsVariant
              key={job.updated_at}
              job={job}
              unsaved={unsaved}
              names={names}
              recipeTitles={recipeTitles}
              recipes={recipes}
              onSaved={onVariantSaved}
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
            onBusyChange={setPhotoBusy}
          />
          {/* Held while a photo change is on its way: a save or discard meanwhile would leave it out. */}
          <div inert={photoBusy}>
            <RecipeForm
              initial={initial}
              units={units}
              catalogue={catalogue}
              readQuantity={readQuantity}
              onSubmit={onSubmit}
              submitLabel="Save recipe"
              onDirtyChange={setDirty}
              onDraftChange={setCurrent}
              fieldNotes={notes}
              takenNames={taken}
              aliasSuggestions={review.imported?.alias_suggestions}
              validate={(draft) => reviewErrors(activeMarks(review.marks, initial, draft, checked))}
              lineHint={(line, choose) => {
                const imported = review.lines[line.key];
                const lineHints = hints.filter((hint) => hint.keys.includes(line.key));
                return (
                  <>
                    {imported?.originalAmount && (
                      <p className="field-hint">From the original: {imported.originalAmount}</p>
                    )}
                    {lineHints.map((hint) => (
                      <QuantityHintNote
                        key={hint.keys.join(' ')}
                        hint={hint}
                        ingredientName={names.get(hint.ingredient_id) ?? 'This ingredient'}
                        units={units}
                        lineLabel={markLabel(`lines.${line.key}`, current)}
                        dismiss={() => {
                          const key = dismissKey(hint, currentLines(current));
                          setDismissedHints((was) => new Set([...was, key]));
                          // The note and its button go: focus moves to the amount it was about.
                          focusInput(`lines.${line.key}.quantity_text`);
                        }}
                      />
                    ))}
                    {unweighed.includes(line.key) && (
                      <p className="review-note">{UNWEIGHED_TEXT}</p>
                    )}
                    {imported && (
                      <LineMatch
                        line={line}
                        imported={imported}
                        choose={choose}
                        catalogue={catalogue}
                        alias={offerFor(line)}
                        remembered={ticked(line)}
                        aliasError={aliasErrors[line.key] ?? null}
                        toggleRemember={() => {
                          const id = line.item?.id;
                          if (id === undefined) return;
                          setRemember((was) => {
                            const next = new Map(was);
                            if (next.get(line.key) === id) next.delete(line.key);
                            else next.set(line.key, id);
                            return next;
                          });
                          setAliasErrors(({ [line.key]: _dropped, ...rest }) => rest);
                        }}
                      />
                    )}
                  </>
                );
              }}
              sectionNotes={{
                steps: (anySuggestion || skipped) && (
                  <SuggestionsNote
                    skipped={skipped}
                    skip={() => {
                      setSuggestions({});
                      setSkipped(true);
                    }}
                  />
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
              cancel={
                <>
                  <button
                    type="button"
                    disabled={savingProgress || discarding}
                    onClick={() => void saveProgress()}
                  >
                    {savingProgress ? 'Saving progress…' : 'Save progress'}
                  </button>
                  <button type="button" disabled={discarding} onClick={() => void discard()}>
                    {discarding ? 'Discarding…' : 'Discard import'}
                  </button>
                </>
              }
            />
          </div>
          {/* "Saved" stands only until the next edit; a failure stays until the next try. */}
          {progressNote && (progressNote.failed || !unsaved) && (
            <p
              role={progressNote.failed ? 'alert' : 'status'}
              className={progressNote.failed ? 'inline-error' : 'save-notice'}
            >
              {progressNote.text}
            </p>
          )}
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

/**
 * A hint that a line's amount is far from what recipes use: what was measured, what is typical and
 * where that comes from, and the likely slip as a question. Words only: the cook retypes the amount
 * if the original says otherwise, and "Looks right" hides the note. Nothing is changed or blocked.
 */
function QuantityHintNote({
  hint,
  ingredientName,
  units,
  lineLabel,
  dismiss,
}: {
  hint: QuantityHintOut;
  ingredientName: string;
  units: readonly UnitOut[];
  lineLabel: string;
  dismiss: () => void;
}) {
  const question = suggestionText(hint, units);
  return (
    <div
      className="review-note quantity-hint"
      role="note"
      aria-label={`Amount to check on ${lineLabel}`}
    >
      <span>
        <strong>Check this amount.</strong> {hintText(hint, ingredientName)}
        {question && <> {question}</>}
        <span className="quantity-hint-source"> Typical range: {hint.source}.</span>
      </span>
      <button
        type="button"
        className="link-button"
        aria-label={`The amount on ${lineLabel} looks right: hide this note`}
        onClick={dismiss}
      >
        Looks right
      </button>
    </div>
  );
}

/** Focus the input a form path names (the recipe form's ids), or the button beside a picked item. */
function focusInput(path: string) {
  const element = document.getElementById(`f-${path.replace(/\./g, '-')}`);
  const target = element?.matches('input, select, textarea')
    ? element
    : element?.parentElement?.querySelector<HTMLElement>('button, input');
  target?.focus();
}

/** Have the configured model read the original (#45): which model, where it goes, what it may cost. */
function ModelReading({
  job,
  dirty,
  reading,
  setReading,
  onRead,
}: {
  job: ImportJobOut;
  dirty: boolean;
  reading: boolean;
  setReading: (reading: boolean) => void;
  onRead: (importId: string) => void;
}) {
  const queryClient = useQueryClient();
  const { extraction } = job;
  const sibling = job.extracted_from !== null;
  const paid = extraction.state !== 'off' && extraction.local === false;
  // Worked out on the server from the original: nothing is sent to the model for it.
  const estimate = useEstimateExtraction(job.id, { query: { enabled: paid && !sibling } });
  const [failure, setFailure] = useState<string | null>(null);
  if (extraction.state === 'off') return null;
  if (sibling) {
    return (
      <p className="model-reading">
        This recipe was found in another import&rsquo;s original. To read it again, read{' '}
        <Link to={`/imports/${job.extracted_from}`}>the import it was found in</Link>.
      </p>
    );
  }
  if (extraction.local && job.media_type === 'application/pdf') {
    // The server would refuse it unsent (providers/ollama.py): say so rather than offer a button that fails.
    return (
      <p className="model-reading">
        The local model reads photos and text, not PDFs. Read a PDF with Claude, or import a photo
        of each page.
      </p>
    );
  }
  const again = job.draft !== null || job.draft_raw !== null;
  const elsewhere = extraction.state === 'running' && !reading;
  const read = async () => {
    const question = again ? REPLACE_QUESTION : dirty ? REPLACE_TYPED_QUESTION : null;
    if (question !== null && !window.confirm(question)) return;
    setReading(true);
    setFailure(null);
    const importKey = getGetImportQueryKey(job.id);
    try {
      const out = await extractImport(job.id, again ? { replace: true } : undefined);
      // A reload of the import already on its way must not put the old draft back.
      await queryClient.cancelQueries({ queryKey: importKey });
      queryClient.setQueryData(importKey, out);
      onRead(job.id);
      void Promise.all([
        queryClient.invalidateQueries({ queryKey: getListImportsQueryKey() }),
        queryClient.invalidateQueries({ queryKey: getEstimateExtractionQueryKey(job.id) }),
        queryClient.invalidateQueries({ queryKey: getGetModelUsageQueryKey() }),
      ]);
    } catch (error) {
      setFailure(extractFailure(error));
      setReading(false);
      // The server may know better than this page (a draft, a reading elsewhere): look again.
      void queryClient.invalidateQueries({ queryKey: importKey });
    }
  };
  const cost = costText(estimate.data);
  return (
    <div className="model-reading">
      <p>
        <span>{whereText(extraction)}</span>
        {cost && (
          <>
            {' '}
            <span>{cost}</span>
          </>
        )}
      </p>
      {extraction.translate && job.draft !== null && job.model_outcome === null && (
        // A page's recipe data or typed text, read by our own rules (#294): only a model translates.
        <p className="muted">
          Drafted without the model, so it is not translated into English. Reading it with the model
          translates it.
        </p>
      )}
      <button type="button" disabled={reading || elsewhere} onClick={() => void read()}>
        {extractLabel(extraction, again)}
      </button>
      <p role="status">
        {reading
          ? 'Reading… this can take a minute or two.'
          : elsewhere
            ? 'Being read in another window or a batch run…'
            : ''}
      </p>
      {failure && (
        <p role="alert" className="inline-error">
          {failure}
        </p>
      )}
    </div>
  );
}

/** Other imports of the same original or page: flagged, never refused. */
function Duplicates({ job }: { job: ImportJobOut }) {
  if (job.duplicates.length === 0) return null;
  return (
    <div className="save-notice">
      <p>Also imported as:</p>
      <ul>
        {job.duplicates.map((other) => (
          <li key={other.id}>
            {other.status === 'saved' && other.recipe_id ? (
              <Link to={`/recipes/${other.recipe_id}`}>the recipe it was saved as</Link>
            ) : (
              <Link to={`/imports/${other.id}`}>another import waiting for review</Link>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

/**
 * The original beside the form: a page's readable text or typed text as plain text, a photo, or a
 * PDF to download. Never the page's markup, and nothing that would contact another site.
 */
function Original({ job, image }: { job: ImportJobOut; image: ReturnType<typeof externalLink> }) {
  const isText = job.media_type !== 'application/pdf' && !job.media_type.startsWith('image/');
  const text = useGetImportText(job.id, { query: { enabled: isText, staleTime: Infinity } });
  const page = externalLink(job.final_url ?? job.source_url);
  return (
    <section className="original" aria-labelledby="original-heading">
      <h2 id="original-heading">Original</h2>
      {page && (
        <p>
          From{' '}
          <a href={page.href} target="_blank" rel="noopener noreferrer">
            {page.host}
          </a>
        </p>
      )}
      {job.original_name && <p className="muted">{job.original_name}</p>}
      {isText ? (
        text.isPending ? (
          <p role="status">Loading the original…</p>
        ) : text.isError ? (
          <p role="alert" className="error">
            Could not load the original’s text.
          </p>
        ) : typeof text.data === 'string' && text.data.trim() !== '' ? (
          <pre className="original-text" tabIndex={0} aria-label="The original’s text">
            {text.data}
          </pre>
        ) : (
          // A page with no body text (#241); never anything but a string inside the <pre>.
          <p className="muted">No readable text on this page.</p>
        )
      ) : job.media_type === 'application/pdf' ? (
        <p>
          <a href={job.original_url} download>
            Download the PDF
          </a>
        </p>
      ) : (
        <img className="original-photo" src={job.original_url} alt="The original photo" />
      )}
      {image && (
        <p className="muted small">
          The page’s picture is at{' '}
          <a href={image.href} target="_blank" rel="noopener noreferrer">
            {image.host}
          </a>
          .{' '}
          {job.suggested_photo_url
            ? 'Recipeasy fetched it once, when the page was imported, and offers it under Photo; your browser never contacts that site.'
            : 'It is not shown here, so reviewing never contacts that site.'}
        </p>
      )}
    </section>
  );
}

/**
 * An imported line's match: the line as written, what it matched, and while nothing is picked, the
 * candidates to pick with one tap and the new ingredient it proposes, created only on request.
 */
function LineMatch({
  line,
  imported,
  choose,
  catalogue,
  alias,
  remembered,
  aliasError,
  toggleRemember,
}: {
  line: LineDraft;
  imported: ImportedLine;
  choose: (item: LineItem) => void;
  catalogue: Catalogue;
  /** The line's name to offer as an alias of the ingredient picked for it, if any (#177). */
  alias: string | null;
  remembered: boolean;
  aliasError: string | null;
  toggleRemember: () => void;
}) {
  const name = imported.name ?? imported.text;
  // A candidate's button goes once it is picked: focus moves to what the line now says.
  const status = useRef<HTMLParagraphElement>(null);
  const pickedHere = useRef(false);
  useEffect(() => {
    if (!pickedHere.current || line.item === null) return;
    pickedHere.current = false;
    status.current?.focus();
  });
  const pick = (item: LineItem) => {
    pickedHere.current = true;
    choose(item);
  };
  return (
    <div className="line-match">
      <p>
        <span className="muted">As written: </span>
        <span className="as-written">{imported.text}</span>
      </p>
      {line.item === null ? (
        <>
          {imported.recipeOffers.length > 0 && (
            <RecipeOffers name={name} offers={imported.recipeOffers} pick={pick} />
          )}
          {imported.unparsed ? (
            <p>Not read: fill in the amount and the ingredient from the line as written.</p>
          ) : imported.candidates.length === 0 ? (
            <p className="muted">No ingredient in the catalogue by that name, or one like it.</p>
          ) : tied(imported.candidates) ? (
            <p>
              “{name}” matches each of these equally once spelling is set aside (case, accents,
              punctuation, plurals, or words such as “chopped” or “large”), so none was picked for
              you:
            </p>
          ) : (
            <p>No ingredient by that name. Similar ones, most alike first:</p>
          )}
          {imported.candidates.length > 0 && (
            <ul className="candidates" aria-label={`Ingredients for “${name}”`}>
              {imported.candidates.map((candidate) => (
                <li key={candidate.id}>
                  <button
                    type="button"
                    onClick={() =>
                      pick({ kind: 'ingredient', id: candidate.id, name: candidate.name })
                    }
                  >
                    {candidate.name}
                    {candidate.score < 1 && (
                      <span className="muted"> · {Math.floor(candidate.score * 100)}% alike</span>
                    )}
                  </button>
                </li>
              ))}
            </ul>
          )}
          {imported.newIngredientName !== null && (
            <NewIngredient
              lineKey={line.key}
              proposed={imported.newIngredientName}
              catalogue={catalogue}
              choose={pick}
            />
          )}
        </>
      ) : line.item.kind === 'ingredient' && line.item.id === imported.matchedId ? (
        <p className="muted">Matched by the import.</p>
      ) : (
        <>
          <p ref={status} tabIndex={-1} className="muted">
            Picked by you.
          </p>
          {alias !== null && (
            <>
              {/* Off by default: a name is learnt only when the cook says so. */}
              <label className="remember-alias">
                <input type="checkbox" checked={remembered} onChange={toggleRemember} />
                Remember “{alias}” as {line.item.name}
              </label>
              {remembered && aliasError === null && (
                <p className="field-hint">
                  Saved as an alias of {line.item.name} when the recipe is saved, so a later import
                  matches it.
                </p>
              )}
              {aliasError !== null && (
                <p role="alert" className="inline-error">
                  {aliasError}
                </p>
              )}
            </>
          )}
        </>
      )}
    </div>
  );
}

/**
 * The recipes a line's name may be, offered and never picked for the cook: a saved recipe is picked
 * with one tap; another import still in review cannot be used until it is saved, so it opens in a
 * new tab, with a word on saving it first. Once saved there, reloading this page offers its recipe.
 */
function RecipeOffers({
  name,
  offers,
  pick,
}: {
  name: string;
  offers: readonly RecipeOffer[];
  pick: (item: LineItem) => void;
}) {
  const anyDraft = offers.some((offer) => offer.kind === 'import');
  return (
    <>
      <p>A recipe by that name, to use as this line’s sub-recipe:</p>
      <ul className="candidates" aria-label={`Recipes for “${name}”`}>
        {offers.map((offer) =>
          offer.kind === 'recipe' ? (
            <li key={`r-${offer.id}`}>
              <button
                type="button"
                onClick={() => pick({ kind: 'recipe', id: offer.id, name: offer.title })}
              >
                {offer.title}
              </button>
            </li>
          ) : (
            <li key={`i-${offer.id}`}>
              <Link to={`/imports/${offer.id}`} target="_blank" rel="noopener">
                {offer.title}
              </Link>{' '}
              <span className="muted">— still a draft: save it first</span>
            </li>
          ),
        )}
      </ul>
      {anyDraft && (
        <p className="field-hint">
          Save the draft it names first (it opens in a new tab), then reload this page to use its
          recipe here.
        </p>
      )}
    </>
  );
}

/**
 * A step's suggested inputs as chips: tap one to make its line, or the earlier step a model read it
 * as using (#230), an input of the step (with the fraction the text says, if any), or × to drop it.
 * A name several lines answer to offers each of them; nothing is used until the cook taps it.
 */
function StepSuggestions({
  stepNumber,
  suggestions,
  lineLabel,
  stepLabel,
  confirm,
  drop,
}: {
  stepNumber: number;
  suggestions: StepSuggestion[];
  lineLabel: (lineKey: string) => string;
  stepLabel: (stepKey: string) => string;
  confirm: (key: string, inputKey: string, portion: string | null, kind: 'line' | 'step') => void;
  drop: (key: string) => void;
}) {
  // A tapped chip goes: focus moves to the next one left, else to the step's "Uses" list (where a
  // confirmed line now is), never to the page. The wrapper stays, empty, to find the step by.
  const wrapper = useRef<HTMLDivElement>(null);
  const acted = useRef(false);
  useEffect(() => {
    if (!acted.current) return;
    acted.current = false;
    const next =
      wrapper.current?.querySelector('button') ??
      wrapper.current?.closest('li')?.querySelector('summary');
    next?.focus();
  });
  const act = (action: () => void) => () => {
    acted.current = true;
    action();
  };
  const amount = (portion: string | null, name: string) =>
    portion === null ? name : `${portion} of ${name}`;
  if (suggestions.length === 0) return <div ref={wrapper} hidden />;
  return (
    <div ref={wrapper} className="step-suggestions">
      <p className="muted small">Suggested from the text:</p>
      <ul className="chips" aria-label={`Suggested inputs for step ${stepNumber}`}>
        {suggestions.map((suggestion) => {
          const { key, lineKeys, stepKeys, mention, portion, confidence } = suggestion;
          const kind = stepKeys.length > 0 ? 'step' : 'line';
          const inputKeys = kind === 'step' ? stepKeys : lineKeys;
          const label = kind === 'step' ? stepLabel : lineLabel;
          const only = inputKeys.length === 1 ? inputKeys[0] : undefined;
          // What a sighted cook reads on the chip, spoken too: how loosely it was named.
          const how =
            confidence === 'medium'
              ? ` (named loosely, as “${mention}”)`
              : confidence === 'low'
                ? ` for “${mention}”`
                : '';
          const use = (inputKey: string) => (
            <button
              key={inputKey}
              type="button"
              className="chip-use"
              aria-label={`Use ${amount(portion, label(inputKey))}${how} in step ${stepNumber}`}
              onClick={act(() => confirm(key, inputKey, portion, kind))}
            >
              + {amount(portion, label(inputKey))}
              {confidence === 'medium' && <span className="muted"> (as “{mention}”)</span>}
            </button>
          );
          return (
            <li key={key} className={confidence === 'high' ? 'suggestion' : 'suggestion unsure'}>
              {only !== undefined ? (
                use(only)
              ) : (
                <>
                  <span className="suggestion-question">“{mention}”: which one?</span>
                  {inputKeys.map(use)}
                </>
              )}
              <button
                type="button"
                className="chip-remove"
                aria-label={`Drop the suggestion “${mention}” from step ${stepNumber}`}
                onClick={act(() => drop(key))}
              >
                ×
              </button>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

/**
 * The Method section's note on suggested inputs, with "Skip all suggestions". Once skipped, it says
 * so, and takes the focus from the button that is gone.
 */
function SuggestionsNote({ skipped, skip }: { skipped: boolean; skip: () => void }) {
  const status = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    if (skipped) status.current?.focus();
  }, [skipped]);
  return skipped ? (
    <p ref={status} tabIndex={-1} role="status" className="suggestions-note">
      Suggestions skipped: each step uses only what you tick under Uses.
    </p>
  ) : (
    <p className="suggestions-note">
      Under each step are the ingredients and earlier steps it seems to use. None is used until you
      confirm it: tap one to use it, or × to drop it.{' '}
      <button type="button" className="link-button" onClick={skip}>
        Skip all suggestions
      </button>
    </p>
  );
}

/** The ingredient the import proposes, by a name the cook may change; created only when asked. */
function NewIngredient({
  lineKey,
  proposed,
  catalogue,
  choose,
}: {
  lineKey: string;
  proposed: string;
  catalogue: Catalogue;
  choose: (item: LineItem) => void;
}) {
  const [name, setName] = useState(proposed);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const id = `new-ingredient-${lineKey}`;

  const create = async () => {
    if (name.trim() === '') return;
    setBusy(true);
    setError(null);
    try {
      choose(await catalogue.createIngredient(name.trim()));
    } catch (failure) {
      setError(createFailure(failure));
      setBusy(false);
    }
  };
  // Enter here creates the ingredient; it must not submit the whole recipe.
  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key !== 'Enter') return;
    event.preventDefault();
    void create();
  };

  return (
    <div className="new-ingredient">
      <label htmlFor={id}>Or create a new ingredient</label>
      <span className="inline-inputs">
        <input
          id={id}
          type="text"
          value={name}
          aria-invalid={error !== null || undefined}
          aria-describedby={error !== null ? `${id}-error` : undefined}
          onChange={(event) => setName(event.target.value)}
          onKeyDown={onKeyDown}
        />
        <button type="button" disabled={busy || name.trim() === ''} onClick={() => void create()}>
          {busy ? 'Creating…' : 'Create'}
        </button>
      </span>
      {error && (
        <span id={`${id}-error`} role="alert" className="field-error">
          {error}
        </span>
      )}
    </div>
  );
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
