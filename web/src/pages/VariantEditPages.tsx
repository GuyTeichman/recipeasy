import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router';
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
  ValidationError,
  VariantOut,
} from '../api/generated/recipeasy.schemas';
import { useOffline } from '../offline/connection';
import { SYNC_HEADER } from '../offline/swFetch';
import { draftFromRecipe, type RecipeDraft } from '../recipe-form/draft';
import { RECIPE_FIELDS, RECIPE_PATHS } from '../recipe-form/fields';
import { photoErrorText } from '../recipe-form/photoChanges';
import { RecipeForm } from '../recipe-form/RecipeForm';
import { useCatalogue } from '../recipe-form/useCatalogue';
import { useKnownTags } from '../recipe-form/useKnownTags';
import { useOpenedOnce } from '../recipe-form/useOpenedOnce';
import { useUnsavedChangesWarning } from '../recipe-form/useUnsavedChangesWarning';
import { describeStale, retarget, retargetKind } from '../variant/changes';
import {
  diffToOperations,
  draftFromResolved,
  type Inexpressible,
  type Operation,
  rescaledLines,
  tagsNeedingIds,
  variantErrorsToForm,
} from '../variant/patch';
import { SubRecipeVariantSelect } from '../variant/SubRecipeVariantSelect';
import { useNames } from '../variant/useNames';
import { NewVariantPhoto, type PhotoNotSaved, VariantPhotoEditor } from '../variant/VariantPhoto';
import { readQuantity } from '../recipe-form/readQuantity';
import type { SavedState } from './RecipeViewPage';
import { isolated } from '../text';

const NO_UNITS: UnitOut[] = [];

/** A refused save the recipe form shows above itself, as it shows a server's message. */
function saveError(detail: unknown, status?: number): Error & { status?: number; info: unknown } {
  return Object.assign(new Error(typeof detail === 'string' ? detail : 'refused'), {
    status,
    info: { detail },
  });
}

/** A variant keeps these of its base: patch format v1 cannot change them (ADR-0003). */
const BASE_FIELDS: ReadonlySet<string> = new Set([
  ...RECIPE_PATHS.filter((path) => !RECIPE_FIELDS[path].inVariant),
  'extra_yields',
  'aliases', // a variant has its own name (#268): its base's other names are not its to change
  'region',
]);

const INEXPRESSIBLE_LABELS: Record<Inexpressible, string> = {
  title: 'the title',
  description: 'the description',
  yield: 'the yield',
  tin_size: 'the tin size',
  source: 'the source',
  notes: 'the notes',
  line_order: 'the order of the base’s ingredients',
  step_order: 'the order of the base’s steps',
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

/** /recipes/:recipeId/variants/new: the base in the form; saving creates the variant's patch. */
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
    return base.error.status === 404 ? (
      <NotFound what="Recipe" />
    ) : (
      <p role="alert" className="error">
        Could not load the recipe. Check that the server is running, then reload.
      </p>
    );
  }
  if (base.data === undefined || initial === null || !opened) {
    return <p role="status">Loading recipe…</p>;
  }
  return <VariantEditor key={recipeId} base={base.data} initial={initial} resolvedTags={[]} />;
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
    const { status, info } = failed.error as { status?: number; info?: { detail?: unknown } };
    if (status === 404) return <NotFound what="Variant" />;
    return (
      <div role="alert" className="error">
        <p>
          {status === 409 && typeof info?.detail === 'string'
            ? `This variant cannot be edited: ${info.detail.replace(/\.$/, '')}.`
            : 'Could not load the variant. Check that the server is running, then reload.'}
        </p>
        <p>
          <Link to={`/recipes/${recipeId}`}>Open the base recipe</Link>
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
    !opened
  ) {
    return <p role="status">Loading variant…</p>;
  }
  return (
    <VariantEditor
      key={variantId}
      base={base.data}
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

function VariantEditor({
  variant,
  resolvedTags,
  ...opening
}: {
  base: RecipeOut;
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
  const [{ base, initial, stale, previous, openedSource }] = useState(() => ({
    base: opening.base,
    initial: opening.initial,
    stale: opening.stale ?? [],
    previous: variant?.operations ?? [],
    openedSource: variant?.source ?? '',
  }));
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const units = useListUnits({ query: { staleTime: Infinity } });
  const unitsReady = useOpenedOnce('units', !units.isPending);
  const catalogue = useCatalogue(base.id);
  const storedTags = useKnownTags();
  const names = useNames();
  const [name, setName] = useState(variant?.name ?? '');
  // The variant's own source (#286), outside its patch; the form below holds the base's, locked.
  const [source, setSource] = useState(openedSource);
  const [nameError, setNameError] = useState<string | null>(null);
  const [broken, setBroken] = useState<BrokenOp[]>(() =>
    stale.map((item) => ({ stale: item, operation: item.operation, removed: false })),
  );
  const [formDirty, setFormDirty] = useState(false);
  const [liveDraft, setLiveDraft] = useState(initial);
  // A photo picked for a variant not yet created: uploaded once it is (#277).
  const [photo, setPhoto] = useState<File | null>(null);
  // Read when the variant is created, not when Create was pressed: the cook may remove or replace
  // the photo while the save is on its way, and what the form then shows is what is sent.
  const photoNow = useRef(photo);
  useEffect(() => {
    photoNow.current = photo;
  }, [photo]);
  // Base lines and steps the variant removes that the cook is bringing back (#281).
  const [restored, setRestored] = useState<ReadonlySet<string>>(() => new Set());
  const dirty =
    formDirty ||
    restored.size > 0 ||
    name !== (variant?.name ?? '') ||
    source !== openedSource ||
    photo !== null ||
    broken.some((b) => b.removed || b.operation !== b.stale.operation);
  const allowLeaving = useUnsavedChangesWarning(dirty);
  const staleIndexes = useMemo(() => new Set(stale.map((s) => s.index)), [stale]);
  const rescaled = useMemo(() => rescaledLines(previous, staleIndexes), [previous, staleIndexes]);
  const baseLineIds = useMemo(() => new Set(base.lines.map((l) => l.id)), [base]);
  const baseStepIds = useMemo(() => new Set(base.steps.map((s) => s.id)), [base]);
  const keep = broken.filter((b) => !b.removed).map((b) => b.operation);
  const removals = useMemo(
    () => removedFromBase(base, previous, staleIndexes),
    [base, previous, staleIndexes],
  );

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
      restore: restored,
    });
  const knownTags = [...base.tags, ...resolvedTags];
  // Lines and steps the edits already change: a broken change cannot also be pointed at them.
  const touched = useMemo(
    () =>
      diffToOperations({
        base,
        initial,
        draft: liveDraft,
        previous,
        stale: staleIndexes,
        keep: [],
        tagIds: new Map(),
        mintId: () => 'unsaved',
        restore: restored,
      }).touched,
    [base, initial, liveDraft, previous, staleIndexes, restored],
  );

  if (!unitsReady) return <p role="status">Loading…</p>;

  const backTo = variant ? `/recipes/${base.id}/variants/${variant.id}` : `/recipes/${base.id}`;

  const onSubmit = async (_body: unknown, draft: RecipeDraft) => {
    const trimmed = name.trim();
    if (trimmed === '') {
      setNameError('Give the variant a name: a short label such as “vegan” is enough.');
      throw saveError('give the variant a name, above the form');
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
      // The form locks these; reaching here means a change would be lost, so it is refused instead.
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
        const { status, info } = (error ?? {}) as {
          status?: number;
          info?: { detail?: ValidationError[] };
        };
        if (status === 422 && Array.isArray(info?.detail)) {
          const index = draft.tags.indexOf(tag);
          throw saveError(
            info.detail.map((e) => ({ ...e, loc: ['body', 'tags', index, 'kind'] })),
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
      const { status, info } = (error ?? {}) as {
        status?: number;
        info?: { detail?: unknown };
      };
      if (status === 422 && Array.isArray(info?.detail)) {
        const detail = info.detail as ValidationError[];
        const nameProblem = detail.find((e) => e.loc[1] === 'name');
        if (nameProblem) setNameError(nameProblem.msg);
        throw saveError(variantErrorsToForm(detail, diff.origins, draft, diff.keys), 422);
      }
      if (status === 409 && typeof info?.detail === 'string') {
        // A taken name is the usual 409; say it beside the name too.
        if (/name/i.test(info.detail)) setNameError(info.detail);
      }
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

  const heading = variant
    ? `Edit ${isolated(variant.name)}`
    : `New variant of ${isolated(base.title)}`;

  return (
    <>
      <p className="back">
        <Link to={backTo}>{variant ? 'Back to the variant' : 'Back to the recipe'}</Link>
      </p>
      <h1>{heading}</h1>
      <p className="muted">
        Change what makes this variant different; the rest follows the base recipe, including later
        edits to it.
      </p>
      <div className="field variant-name">
        <label htmlFor="variant-name">Variant name</label>
        <input
          id="variant-name"
          type="text"
          dir="auto"
          value={name}
          placeholder="e.g. Vegan shortbread"
          aria-invalid={nameError !== null || undefined}
          aria-describedby={nameError !== null ? 'variant-name-error' : 'variant-name-hint'}
          onChange={(event) => {
            setName(event.target.value);
            setNameError(null);
          }}
        />
        {nameError !== null ? (
          <span id="variant-name-error" className="field-error">
            {nameError}
          </span>
        ) : (
          <span id="variant-name-hint" className="field-hint">
            Its own name, shown as its title, with {isolated(base.title)} named below it as its
            base.
          </span>
        )}
      </div>
      <div className="field variant-name">
        <label htmlFor="variant-source">Variant source</label>
        <input
          id="variant-source"
          type="text"
          dir="auto"
          value={source}
          placeholder="A book, a person or a web address"
          aria-describedby="variant-source-hint"
          onChange={(event) => setSource(event.target.value)}
        />
        <span id="variant-source-hint" className="field-hint">
          Who or where this variant comes from, shown beside the base recipe’s source. Optional.
        </span>
      </div>
      {broken.length > 0 && (
        <BrokenOperations
          base={base}
          broken={broken}
          touched={touched}
          describe={(b) => describeStale(b.stale, names)}
          onChange={setBroken}
        />
      )}
      {removals.length > 0 && (
        <RemovedFromBase
          removals={removals}
          restored={restored}
          onToggle={(id) =>
            setRestored((current) => {
              const next = new Set(current);
              if (!next.delete(id)) next.add(id);
              return next;
            })
          }
        />
      )}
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
      {units.isError && (
        <p role="alert" className="inline-error">
          Could not load the list of units: type units by hand, or reload to try again.
        </p>
      )}
      <RecipeForm
        initial={initial}
        units={units.data ?? NO_UNITS}
        catalogue={catalogue}
        knownTags={storedTags}
        readQuantity={readQuantity}
        onSubmit={onSubmit}
        submitLabel={variant ? 'Save variant' : 'Create variant'}
        onDirtyChange={setFormDirty}
        onDraftChange={setLiveDraft}
        readOnlyFields={BASE_FIELDS}
        canMove={(section, key) =>
          !(section === 'lines' ? baseLineIds.has(key) : baseStepIds.has(key))
        }
        sectionNotes={{
          details: (
            <p className="field-hint">
              The title, description, yield, tin size and region are the base recipe’s. A variant
              can change its times and complexity.
            </p>
          ),
          lines: (
            <p className="field-hint">
              The base’s ingredients keep the base’s order; ingredients you add go where you put
              them.
            </p>
          ),
          steps: (
            <p className="field-hint">
              The base’s steps keep the base’s order; steps you add go where you put them.
            </p>
          ),
          source: (
            <p className="field-hint">
              The source and notes are the base recipe’s. The variant’s own source is above, under
              its name.
            </p>
          ),
        }}
        subRecipeVariant={(line, label, onChange) => (
          <SubRecipeVariantSelect line={line} label={label} onChange={onChange} />
        )}
        lineHint={(line) => {
          const factor = rescaled.get(line.key);
          return factor === undefined ? null : (
            <p className="field-hint">
              This variant scales the amount ×{factor}; typing a new amount replaces that.
            </p>
          );
        }}
        cancel={
          <Link to={backTo} className="button-link">
            Cancel
          </Link>
        }
      />
    </>
  );
}

/** A base line or step the variant's patch removes, with how the cook knows it. */
interface Removal {
  id: string;
  label: string;
}

/** The base lines, then steps, that the patch's live operations remove, in the base's order. */
function removedFromBase(
  base: RecipeOut,
  operations: readonly Operation[],
  stale: ReadonlySet<number>,
): Removal[] {
  const removed = new Set(
    operations.flatMap((op, index) =>
      stale.has(index)
        ? []
        : op.op === 'remove_line'
          ? [op.line_id]
          : op.op === 'remove_step'
            ? [op.step_id]
            : [],
    ),
  );
  return [
    ...base.lines
      .filter((line) => removed.has(line.id))
      .map((line) => ({ id: line.id, label: lineLabel(line, () => null) })),
    ...base.steps.flatMap((step, index) =>
      removed.has(step.id) ? [{ id: step.id, label: stepLabel(step, index) }] : [],
    ),
  ];
}

/**
 * The base's lines and steps this variant leaves out, each with a way to bring it back: restored, it
 * is the base's again once the variant is saved, following later base edits like any other (#281).
 */
function RemovedFromBase({
  removals,
  restored,
  onToggle,
}: {
  removals: readonly Removal[];
  restored: ReadonlySet<string>;
  onToggle: (id: string) => void;
}) {
  return (
    <section className="removed-from-base" aria-labelledby="removed-heading">
      <h2 id="removed-heading">Removed from the base</h2>
      <p>
        This variant leaves out these lines and steps of the base recipe. Restore one to have it
        back as the base has it once you save; you can then change it like any other.
      </p>
      <ul className="broken-list">
        {removals.map(({ id, label }) => {
          const back = restored.has(id);
          return (
            <li key={id}>
              <p>
                {back ? <bdi>{label}</bdi> : <del dir="auto">{label}</del>}
                {back && <span className="mark-badge mark-badge-added">Will be restored</span>}
              </p>
              <button
                type="button"
                onClick={() => onToggle(id)}
                aria-label={back ? `Keep ${label} removed` : `Restore ${label}`}
              >
                {back ? 'Keep it removed' : 'Restore'}
              </button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

/** "Step 2: Fold in the flour…" for a base step, by its place in the base. */
function stepLabel(step: RecipeOut['steps'][number], index: number) {
  return `Step ${index + 1}: ${step.text.length > 40 ? `${step.text.slice(0, 40)}…` : step.text}`;
}

/** "200 g butter" for a base line, to choose a new target by. */
function lineLabel(line: RecipeOut['lines'][number], titles: (id: string) => string | null) {
  const amount =
    line.quantity_text ?? (line.quantity !== null ? `${line.quantity} ${line.unit ?? ''}` : '');
  const name =
    line.ingredient_name ?? (line.sub_recipe_id ? titles(line.sub_recipe_id) : null) ?? 'a line';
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
  describe,
  onChange,
}: {
  base: RecipeOut;
  broken: BrokenOp[];
  /** Lines and steps the form's edits change: not offered as targets. */
  touched: ReadonlySet<string>;
  describe: (op: BrokenOp) => string;
  onChange: (next: BrokenOp[]) => void;
}) {
  const names = useNames();
  const update = (index: number, patch: Partial<BrokenOp>) =>
    onChange(broken.map((b, i) => (i === index ? { ...b, ...patch } : b)));
  return (
    <section className="needs-review" aria-labelledby="broken-heading">
      <h2 id="broken-heading">Needs review</h2>
      <p>
        {broken.length === 1
          ? 'This change no longer applies, because the base recipe changed. Remove it, or point it at another line or step. Kept as it is, it stays unapplied and the variant still needs review.'
          : 'These changes no longer apply, because the base recipe changed. Remove them, or point them at another line or step. Kept as they are, they stay unapplied and the variant still needs review.'}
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
                              {lineLabel(line, names.recipe)}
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
