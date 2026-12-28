import { useQueryClient } from '@tanstack/react-query';
import { type KeyboardEvent, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router';
import { ApiError, apiError, checkServer } from '../api/errors';
import { LoadError } from '../api/LoadError';
import {
  createVariant,
  ensureTag,
  putVariantPhoto,
  updateVariant,
  useGetRecipe,
  useGetResolvedVariant,
  useGetVariant,
  useListRecipes,
  useListUnits,
  useViewVariant,
} from '../api/generated/recipeasy';
import type {
  RecipeOut,
  StaleOperationOut,
  TagOut,
  UnitOut,
  VariantOut,
} from '../api/generated/recipeasy.schemas';
import { useOffline } from '../offline/connection';
import { SYNC_HEADER } from '../offline/swFetch';
import {
  draftFromRecipe,
  type RecipeDraft,
  titleProblem,
  validateDraft,
} from '../recipe-form/draft';
import { amountInWords } from '../recipe-form/amountText';
import { RECIPE_FIELDS, RECIPE_PATHS } from '../recipe-form/fields';
import { photoErrorText } from '../recipe-form/photoChanges';
import { FormErrors } from '../recipe-form/RecipeForm';
import { useCatalogue } from '../recipe-form/useCatalogue';
import { useKnownTags } from '../recipe-form/useKnownTags';
import { useOpenedOnce } from '../recipe-form/useOpenedOnce';
import { useRecipeForm } from '../recipe-form/useRecipeForm';
import { useUnsavedChangesWarning } from '../recipe-form/useUnsavedChangesWarning';
import {
  type VariantForm,
  VariantDetails,
  VariantLines,
  VariantSteps,
  VariantTags,
} from '../variant/ChangeSections';
import type { RowMark } from '../variant/ChangeRows';
import { describeStale, retarget, retargetKind } from '../variant/changes';
import {
  diffToOperations,
  draftFromResolved,
  type Inexpressible,
  type Operation,
  rescaledLines,
  followOf,
  sameOps,
  tagsNeedingIds,
  targetOf,
  variantErrorsToForm,
} from '../variant/patch';
import { countChanges, metaChanges, refollow } from '../variant/rows';
import { SubRecipeVariantSelect } from '../variant/SubRecipeVariantSelect';
import { showSubRecipeSize } from '../recipe-form/showSubRecipeSize';
import { recipeWithVariant } from '../recipe-form/lineLabel';
import { useVariantNames } from '../variant/useVariantNames';
import { useNames } from '../variant/useNames';
import { NewVariantPhoto, type PhotoNotSaved, VariantPhotoEditor } from '../variant/VariantPhoto';
import { readQuantity } from '../recipe-form/readQuantity';
import type { SavedState } from './RecipeViewPage';
import { plural, stopped } from '../text';

const NO_UNITS: UnitOut[] = [];

/** A refused save the recipe form shows above itself, as it shows a server's message. */
function saveError(detail: unknown, status?: number): ApiError {
  return new ApiError({ status, info: { detail } });
}

/** The base's details a variant can change (ADR-0003); the others have no input here. */
const VARIANT_FIELDS: ReadonlySet<string> = new Set(
  RECIPE_PATHS.filter((path) => RECIPE_FIELDS[path].inVariant),
);

const INEXPRESSIBLE_LABELS: Record<Inexpressible, string> = {
  title: 'the title',
  description: 'the description',
  yield: 'the yield',
  tin_size: 'the tin size',
  source: 'the source',
  notes: 'the notes',
  line_order: 'the order of the original’s ingredients',
  step_order: 'the order of the original’s steps',
};

function NotFound({ what }: { what: string }) {
  return (
    <>
      <h1>{what} not found</h1>
      <p>
        <Link to="/">All recipes</Link>
      </p>
    </>
  );
}

/** Sub-recipe titles by id, for the lines' pickers; null while the list loads. */
function useRecipeTitles(): ReadonlyMap<string, string> | null {
  const recipes = useListRecipes();
  const loading = !useOpenedOnce('titles', !recipes.isPending);
  return useMemo(
    () => (loading ? null : new Map((recipes.data ?? []).map((r) => [r.id, r.title]))),
    [loading, recipes.data],
  );
}

/**
 * How both editors read what they open on: from the server, never the offline copy. A patch is worked
 * out against the base, and nothing in its save says which revision that was, so an older one would
 * go unnoticed. With no answer the page says so, and reads again once the server is back.
 */
const FROM_SERVER = { request: { headers: { [SYNC_HEADER]: '1' } } };

const NO_TAGS: readonly TagOut[] = [];

/** /recipes/:recipeId/variants/new: the base, unchanged so far; saving creates the variant's patch. */
export function NewVariantPage() {
  const { recipeId = '' } = useParams();
  const base = useGetRecipe(recipeId, FROM_SERVER);
  const offline = useOffline();
  const titles = useRecipeTitles();
  const initial = useMemo(
    () => (base.data && titles ? draftFromRecipe(base.data, titles) : null),
    [base.data, titles],
  );
  // Not from a cached base: an older one would make the patch claim changes the cook never made (#281).
  const opened = useOpenedOnce(
    recipeId,
    initial !== null && !offline && !base.isFetching && !base.isError,
  );
  if (base.isError && !opened) {
    return base.error.status === 404 ? <NotFound what="Recipe" /> : <LoadError what="the recipe" />;
  }
  if (base.data === undefined || initial === null || !opened) {
    return <p role="status">Loading recipe…</p>;
  }
  return (
    <VariantEditor
      key={recipeId}
      base={base.data}
      baseDraft={initial}
      initial={initial}
      resolvedTags={NO_TAGS}
    />
  );
}

/** /recipes/:recipeId/variants/:variantId/edit: the variant resolved in the form; saving rebuilds its patch. */
export function EditVariantPage() {
  const { recipeId = '', variantId = '' } = useParams();
  const base = useGetRecipe(recipeId, FROM_SERVER);
  const variant = useGetVariant(recipeId, variantId, FROM_SERVER);
  const resolved = useGetResolvedVariant(recipeId, variantId, FROM_SERVER);
  const offline = useOffline();
  // The view lists the operations that are stale now.
  const view = useViewVariant(recipeId, variantId, undefined, FROM_SERVER);
  const titles = useRecipeTitles();
  const initial = useMemo(
    () =>
      resolved.data && titles && base.data && variant.data && view.data
        ? draftFromResolved(resolved.data, titles, {
            base: base.data,
            operations: variant.data.operations,
            stale: new Set(view.data.stale_operations.map((s) => s.index)),
          })
        : null,
    [resolved.data, titles, base.data, variant.data, view.data],
  );
  const baseDraft = useMemo(
    () => (base.data && titles ? draftFromRecipe(base.data, titles) : null),
    [base.data, titles],
  );
  // Cached answers from before a base edit would fill the form with the variant as it was, while a
  // refetch replaced the base the patch is worked out against: a field the cook never touched would
  // read as changed, and a base line the form never showed as removed (#281). So the form waits for
  // the server's answers, then keeps them (VariantEditor) whatever a later refetch says.
  const opened = useOpenedOnce(
    variantId,
    initial !== null &&
      !offline &&
      [base, variant, resolved, view].every((query) => !query.isFetching && !query.isError),
  );
  const failed = [base, variant, resolved, view].find((query) => query.isError);
  if (failed?.error && !opened) {
    const { status, detail } = apiError(failed.error);
    if (status === 404) return <NotFound what="Variant" />;
    return (
      <div role="alert" className="error">
        <p>
          {status === 409 && detail !== null
            ? `This variant cannot be edited: ${stopped(detail)}`
            : checkServer('Could not load the variant', 'reload')}
        </p>
        <p>
          <Link to={`/recipes/${recipeId}`}>Open the original recipe</Link>
        </p>
      </div>
    );
  }
  if (
    base.data === undefined ||
    variant.data === undefined ||
    view.data === undefined ||
    resolved.data === undefined ||
    initial === null ||
    baseDraft === null ||
    !opened
  ) {
    return <p role="status">Loading variant…</p>;
  }
  return (
    <VariantEditor
      key={variantId}
      base={base.data}
      baseDraft={baseDraft}
      initial={initial}
      variant={variant.data}
      stale={view.data.stale_operations}
      resolvedTags={resolved.data.tags}
    />
  );
}

/** A broken operation in the editor: kept as it is, retargeted, or removed when the variant is saved. */
interface BrokenOp {
  stale: StaleOperationOut;
  operation: Operation;
  removed: boolean;
}

/** The operations under "Needs review" the cook pointed at another line or step: the save applies them. */
const pointedOf = (broken: readonly BrokenOp[]): Operation[] =>
  broken.flatMap(({ stale, operation, removed }) =>
    removed || operation === stale.operation ? [] : [operation],
  );

function VariantEditor({
  variant,
  resolvedTags,
  ...opening
}: {
  base: RecipeOut;
  /** The base in the form's terms, its sub-recipes named. */
  baseDraft: RecipeDraft;
  initial: RecipeDraft;
  variant?: VariantOut;
  stale?: readonly StaleOperationOut[];
  /** The tags the variant has now, so a kept one needs no lookup. */
  resolvedTags: readonly TagOut[];
}) {
  // The base, form, patch and broken operations as the editor opened on them, kept together: the
  // patch is worked out against the base the form was filled from, never one a later refetch brings
  // (#281). The server applies it to the base as it is then, so a line the base gains meanwhile is
  // inherited. The variant's name and photo are read live.
  const [{ base, baseDraft, initial, stale, previous, openedSource }] = useState(() => ({
    base: opening.base,
    baseDraft: opening.baseDraft,
    initial: opening.initial,
    stale: opening.stale ?? [],
    previous: variant?.operations ?? [],
    openedSource: variant?.source ?? '',
  }));
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const units = useListUnits({ query: { staleTime: Infinity } });
  const unitsReady = useOpenedOnce('units', !units.isPending);
  const catalogue = useCatalogue(base.id, { variants: true });
  const storedTags = useKnownTags();
  const names = useNames();
  const [name, setName] = useState(variant?.name ?? '');
  // The variant's own source (#286), outside its patch, shown beside its base's.
  const [source, setSource] = useState(openedSource);
  const [nameError, setNameError] = useState<string | null>(null);
  const [broken, setBroken] = useState<BrokenOp[]>(() =>
    stale.map((item) => ({ stale: item, operation: item.operation, removed: false })),
  );
  // A photo picked for a variant not yet created: uploaded once it is (#277).
  const [photo, setPhoto] = useState<File | null>(null);
  // Read when the variant is created, not when Create was pressed: the cook may remove or replace
  // the photo while the save is on its way, and what the form then shows is what is sent.
  const photoNow = useRef(photo);
  useEffect(() => {
    photoNow.current = photo;
  }, [photo]);
  // What the cook undid or restored: lines, steps (by id) and details (by name) that follow the base again.
  const [undone, setUndone] = useState<ReadonlySet<string>>(() => new Set());
  const staleIndexes = useMemo(() => new Set(stale.map((s) => s.index)), [stale]);
  const rescaled = useMemo(() => rescaledLines(previous, staleIndexes), [previous, staleIndexes]);
  /** The stored operations that apply. */
  const live = useMemo(
    () => previous.filter((_, index) => !staleIndexes.has(index)),
    [previous, staleIndexes],
  );
  const keep = broken.filter((b) => !b.removed).map((b) => b.operation);

  /** The patch for a draft with the tag ids known so far (none minted for good: ids are throwaway). */
  const diffFor = (draft: RecipeDraft, tagIds: ReadonlyMap<string, string>) =>
    diffToOperations({
      base,
      initial,
      draft,
      previous,
      stale: staleIndexes,
      keep,
      tagIds,
      mintId: () => crypto.randomUUID(),
      undone,
      pointed: pointedOf(broken),
    });
  const knownTags = useMemo(() => [...base.tags, ...resolvedTags], [base.tags, resolvedTags]);
  const backTo = variant ? `/recipes/${base.id}/variants/${variant.id}` : `/recipes/${base.id}`;

  const onSubmit = async (_body: unknown, draft: RecipeDraft) => {
    const trimmed = name.trim();
    if (trimmed === '') {
      setNameError('Give the variant a name: a short label such as “vegan” is enough.');
      throw saveError('give the variant a name');
    }
    const tooLong = titleProblem(trimmed, variant?.name);
    if (tooLong !== null) {
      setNameError(tooLong);
      throw saveError('the variant’s name is too long');
    }
    setNameError(null);
    // The patch is worked out from the one the editor opened on; saving over one stored since (in
    // another tab) would silently undo it, and so for its source, which is named: the form shows the
    // old one.
    const sourceNow = variant?.source ?? '';
    const sourceMoved = variant !== undefined && sourceNow !== openedSource;
    if (
      sourceMoved ||
      (variant && JSON.stringify(variant.operations) !== JSON.stringify(previous))
    ) {
      const what = !sourceMoved
        ? ''
        : sourceNow === ''
          ? ' Its source was removed there.'
          : ` Its source there is now “${sourceNow}”.`;
      throw saveError(
        `this variant was changed somewhere else after you opened it.${what} Reload the page to edit it as it is now`,
      );
    }

    // Refused saves are refused before anything is stored, a tag included.
    const { ids, missing } = tagsNeedingIds(draft.tags, knownTags);
    const first = diffFor(draft, ids);
    if (first.inexpressible.length > 0) {
      // The form has no input for these; reaching here means a change would be lost, so it is refused instead.
      const what = first.inexpressible.map((item) => INEXPRESSIBLE_LABELS[item]).join(', ');
      throw saveError(`a variant cannot change ${what}; undo that change`);
    }
    if (first.conflicts.length > 0) {
      throw saveError(
        'a change under “Needs review” would overwrite an edit of yours: you also edited that line or step in the form. Remove that change, or point it at another one',
      );
    }

    // A tag the variant does not have yet is found (or stored) by name, so the patch can add it by id.
    for (const tag of missing) {
      try {
        const found = await ensureTag({ name: tag.name.trim(), kind: tag.kind });
        ids.set(tag.key, found.id);
      } catch (error) {
        const { status, problems } = apiError(error);
        if (status === 422 && problems !== null) {
          const index = draft.tags.indexOf(tag);
          throw saveError(
            problems.map((e) => ({ ...e, loc: ['body', 'tags', index, 'kind'] })),
            422,
          );
        }
        throw error;
      }
    }

    const diff = diffFor(draft, ids);
    const body = {
      name: trimmed,
      operations: diff.operations,
      // Left out when the cook did not touch it: the server keeps the one it has.
      ...(source.trim() === openedSource ? {} : { source: source.trim() || null }),
    };
    let saved: VariantOut;
    try {
      saved = variant
        ? await updateVariant(base.id, variant.id, body)
        : await createVariant(base.id, body);
    } catch (error) {
      const { status, detail, problems } = apiError(error);
      if (status === 422 && problems !== null) {
        const nameProblem = problems.find((e) => e.loc[1] === 'name');
        if (nameProblem) setNameError(nameProblem.msg);
        throw saveError(variantErrorsToForm(problems, diff.origins, draft, diff.keys), 422);
      }
      // A taken name is the usual 409; say it beside the name too.
      if (status === 409 && detail !== null && /name/i.test(detail)) setNameError(detail);
      throw error;
    }
    // The variant is created whatever becomes of its photo. A photo that fails is said on the
    // variant's page, which keeps it to send again; it is never shown here as a failed save.
    let photoNotSaved: PhotoNotSaved | undefined;
    const picked = photoNow.current;
    if (!variant && picked !== null) {
      try {
        await putVariantPhoto(base.id, saved.id, { file: picked });
      } catch (error) {
        photoNotSaved = {
          variantId: saved.id,
          file: picked,
          reason: photoErrorText('upload', error),
        };
      }
    }
    await queryClient.invalidateQueries();
    allowLeaving();
    const state: SavedState | undefined = photoNotSaved && {
      recipeId: base.id,
      overused: [],
      photoNotSaved,
    };
    navigate(`/recipes/${base.id}/variants/${saved.id}`, { state });
  };

  const { form, formRef, submit, saving, dirty, unplaced, insertStepAt } = useRecipeForm({
    initial,
    onSubmit,
    knownTags: storedTags,
    topFields: VARIANT_FIELDS,
  });
  const { draft } = form;
  const { ids: tagIds, missing: newTags } = useMemo(
    () => tagsNeedingIds(draft.tags, knownTags),
    [draft.tags, knownTags],
  );
  const pointedOps = useMemo(() => pointedOf(broken), [broken]);
  const followWith = (pointed: readonly Operation[]) =>
    followOf({ base, baseDraft, initial, live, undone, pointed });
  const follow = followWith(pointedOps);
  // What the edits change now, to mark and count; a broken change cannot be pointed at any of it either.
  const changes = useMemo(
    () =>
      diffToOperations({
        base,
        initial,
        draft,
        previous,
        stale: staleIndexes,
        keep: [],
        tagIds,
        mintId: () => crypto.randomUUID(),
        undone,
        pointed: pointedOps,
      }),
    [base, initial, draft, previous, staleIndexes, tagIds, undone, pointedOps],
  );
  // Unsaved is what a save would store otherwise than it is, or would refuse: not a form that only
  // reads differently (an undone edit can leave a step's inputs in another order).
  const problems = (of: RecipeDraft) => Object.keys(validateDraft(of));
  const unsavedPatch =
    (dirty || undone.size > 0) &&
    (!sameOps(changes.operations, live) ||
      newTags.length > 0 ||
      changes.inexpressible.length > 0 ||
      problems(draft).some((path) => !problems(initial).includes(path)));
  const allowLeaving = useUnsavedChangesWarning(
    unsavedPatch ||
      name !== (variant?.name ?? '') ||
      source !== openedSource ||
      photo !== null ||
      broken.some((b) => b.removed || b.operation !== b.stale.operation),
  );
  const usesVariants =
    base.lines.some((line) => line.sub_recipe_variant_id !== null) ||
    draft.lines.some((line) => line.item?.variantId !== undefined);
  const variantNames = useVariantNames(usesVariants);

  if (!unitsReady) return <p role="status">Loading…</p>;

  // Changes under "Needs review" pointed at another line or step: the save applies them there.
  const pointed = new Map<string, RowMark>(
    pointedOps.flatMap((operation) => {
      const target = targetOf(operation);
      const mark = operation.op.startsWith('remove_') ? 'left-out' : 'changed';
      return target === null ? [] : [[target, mark]];
    }),
  );
  const rows: VariantForm = {
    form,
    follow,
    touched: changes.touched,
    dependents: changes.dependents,
    pointed,
    forget: (target) => setUndone((current) => new Set(current).add(target)),
  };
  const count = countChanges(changes, base, draft, tagIds, pointed.keys());

  return (
    <>
      <h1>
        <bdi>{variant?.name ?? 'New variant'}</bdi>
      </h1>
      <p className="muted">
        Change only what differs. Everything else follows{' '}
        <strong>
          <bdi>{base.title}</bdi>
        </strong>
        .
      </p>
      {broken.length > 0 && (
        <BrokenOperations
          base={base}
          broken={broken}
          touched={changes.touched}
          variantNames={variantNames}
          describe={(b) => describeStale(b.stale, names)}
          onChange={(next) => {
            setBroken(next);
            // A rescale pointed at a line moves the amounts steps take of it, and back.
            const after = { draft, follow: followWith(pointedOf(next)) };
            form.update(refollow({ draft, follow }, after));
          }}
        />
      )}
      {units.isError && (
        <p role="alert" className="notice notice-error">
          Could not load the list of units: type units by hand, or reload to try again.
        </p>
      )}
      <form ref={formRef} className="recipe-form variant-form" noValidate onSubmit={submit}>
        <FormErrors unplaced={unplaced} />
        <div className="field variant-name">
          <label htmlFor="variant-name">Variant name</label>
          <input
            id="variant-name"
            type="text"
            dir="auto"
            value={name}
            placeholder="e.g. Vegan shortbread"
            onKeyDown={notSaving}
            aria-invalid={nameError !== null || undefined}
            aria-describedby={nameError !== null ? 'variant-name-error' : undefined}
            onChange={(event) => {
              setName(event.target.value);
              setNameError(null);
            }}
          />
          {nameError !== null && (
            <span id="variant-name-error" className="field-error">
              {nameError}
            </span>
          )}
        </div>
        <VariantLines
          variant={rows}
          variantNames={variantNames}
          units={units.data ?? NO_UNITS}
          catalogue={catalogue}
          readQuantity={readQuantity}
          subRecipeVariant={(line, label, onChange) => (
            <SubRecipeVariantSelect line={line} label={label} onChange={onChange} />
          )}
          subRecipeSize={showSubRecipeSize}
          lineHint={(line) => {
            const factor = undone.has(line.key) ? undefined : rescaled.get(line.key);
            return factor === undefined ? null : (
              <p className="field-hint">
                This variant scales the amount ×{factor}; typing a new amount replaces that.
              </p>
            );
          }}
        />
        <VariantSteps variant={rows} units={units.data ?? NO_UNITS} onInsert={insertStepAt} />
        <VariantDetails
          variant={rows}
          base={base}
          changed={metaChanges(changes.operations)}
          units={units.data ?? NO_UNITS}
        >
          <div className="field variant-name">
            <label htmlFor="variant-source">Variant source</label>
            <input
              id="variant-source"
              type="text"
              dir="auto"
              value={source}
              placeholder="A book, a person or a web address"
              onKeyDown={notSaving}
              aria-describedby="variant-source-hint"
              onChange={(event) => setSource(event.target.value)}
            />
            <span id="variant-source-hint" className="field-hint">
              Who or where this variant comes from, shown beside the original recipe’s source.
              Optional.
            </span>
          </div>
        </VariantDetails>
        <VariantTags form={form} base={base} tagIds={tagIds} knownTags={storedTags} />
        {variant ? (
          <VariantPhotoEditor
            recipeId={base.id}
            variantId={variant.id}
            title={variant.name}
            url={variant.photo_url}
          />
        ) : (
          <NewVariantPhoto title={name.trim() || 'new variant'} file={photo} onChange={setPhoto} />
        )}
        <div className="form-actions">
          <button type="submit" className="primary" disabled={saving}>
            {saving ? 'Saving…' : `Save variant${count > 0 ? ` · ${plural(count, 'change')}` : ''}`}
          </button>
          <Link to={backTo} className="button-link">
            Cancel
          </Link>
        </div>
      </form>
    </>
  );
}

/** Enter in the variant's name or source does not save the variant. */
const notSaving = (event: KeyboardEvent) => {
  if (event.key === 'Enter') event.preventDefault();
};

/** "Step 2: Fold in the flour…" for a base step, by its place in the base. */
function stepLabel(step: RecipeOut['steps'][number], index: number) {
  return `Step ${index + 1}: ${step.text.length > 40 ? `${step.text.slice(0, 40)}…` : step.text}`;
}

/** "200 g butter" or "1 Ganache (Vegan)" for a base line, to choose a new target by. */
function lineLabel(
  line: RecipeOut['lines'][number],
  titles: (id: string) => string | null,
  variantNames: ReadonlyMap<string, string>,
) {
  const typed = line.quantity_text ?? (line.quantity !== null ? String(line.quantity) : '');
  const amount = typed && amountInWords(typed, line.unit);
  const title = line.sub_recipe_id ? titles(line.sub_recipe_id) : null;
  const name =
    line.ingredient_name ??
    (title && recipeWithVariant(title, line.sub_recipe_variant_id, variantNames)) ??
    'a line';
  return [amount.trim(), name].filter(Boolean).join(' ');
}

/**
 * The variant's broken operations, each with what it wanted in plain words: keep it as it is (it
 * stays broken), point it at another line or step of the base, or remove it.
 */
function BrokenOperations({
  base,
  broken,
  touched,
  variantNames,
  describe,
  onChange,
}: {
  base: RecipeOut;
  broken: BrokenOp[];
  /** Lines and steps the form's edits change: not offered as targets. */
  touched: ReadonlySet<string>;
  variantNames: ReadonlyMap<string, string>;
  describe: (op: BrokenOp) => string;
  onChange: (next: BrokenOp[]) => void;
}) {
  const names = useNames();
  const update = (index: number, patch: Partial<BrokenOp>) =>
    onChange(broken.map((b, i) => (i === index ? { ...b, ...patch } : b)));
  return (
    <section className="needs-review notice notice-warning" aria-labelledby="broken-heading">
      <h2 id="broken-heading">Needs review</h2>
      <p>
        {broken.length === 1
          ? 'This change no longer applies, because the original recipe changed. Remove it, or point it at another line or step. Kept as it is, it stays unapplied and the variant still needs review.'
          : 'These changes no longer apply, because the original recipe changed. Remove them, or point them at another line or step. Kept as they are, they stay unapplied and the variant still needs review.'}
      </p>
      <ul className="broken-list">
        {broken.map((item, index) => {
          const kind = retargetKind(item.stale);
          const target =
            'line_id' in item.operation
              ? item.operation.line_id
              : 'step_id' in item.operation
                ? item.operation.step_id
                : null;
          const retargeted = item.operation !== item.stale.operation;
          const selectId = `broken-${index}-target`;
          return (
            <li key={item.stale.index} className={item.removed ? 'broken removed' : 'broken'}>
              <p>
                {item.removed ? <del>{describe(item)}</del> : describe(item)}
                {item.removed && (
                  <span className="mark-badge mark-badge-removed">Will be removed</span>
                )}
                {retargeted && !item.removed && (
                  <span className="mark-badge mark-badge-changed">
                    Will apply to the chosen one
                  </span>
                )}
              </p>
              {!item.removed && kind !== null && (
                <div className="field">
                  <label htmlFor={selectId}>
                    Apply to {kind === 'line' ? 'the line' : 'the step'}
                  </label>
                  <select
                    id={selectId}
                    value={retargeted ? (target ?? '') : ''}
                    onChange={(event) =>
                      update(index, {
                        operation:
                          event.target.value === ''
                            ? item.stale.operation
                            : retarget(item.stale.operation, event.target.value),
                      })
                    }
                  >
                    <option value="">The one it lost (leave it broken)</option>
                    {kind === 'line'
                      ? base.lines
                          .filter((line) => !touched.has(line.id) || line.id === target)
                          .map((line) => (
                            <option key={line.id} value={line.id}>
                              {lineLabel(line, names.recipe, variantNames)}
                            </option>
                          ))
                      : base.steps
                          .filter((step) => !touched.has(step.id) || step.id === target)
                          .map((step) => (
                            <option key={step.id} value={step.id}>
                              {stepLabel(step, base.steps.indexOf(step))}
                            </option>
                          ))}
                  </select>
                </div>
              )}
              <button
                type="button"
                onClick={() => update(index, { removed: !item.removed })}
                aria-label={`${item.removed ? 'Keep' : 'Remove'} the change: ${describe(item)}`}
              >
                {item.removed ? 'Keep it' : 'Remove it'}
              </button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
