import { useCanWrite } from '../auth/session';
import { type ReactNode, useEffect, useId, useRef, useState } from 'react';
import { Link, useLocation, useNavigate, useParams, useSearchParams } from 'react-router';
import { useQueryClient } from '@tanstack/react-query';
import {
  useGetVariant,
  useListTags,
  useSetRecipeRegion,
  useViewRecipe,
  useViewVariant,
} from '../api/generated/recipeasy';
import {
  DisplayPreference,
  type ExtraYieldView,
  type FlagReason,
  type LineView,
  type RecipeView,
  type RegionClueOut,
  type ScalingFlagOut,
  type StepView,
  type SubRecipeView,
  type TagOut,
  type TranslationView,
  type VariantView,
} from '../api/generated/recipeasy.schemas';
import { type Mark, type MetaField, variantChanges, withRemoved } from '../variant/changes';
import { DeleteVariant, NeedsReview, VariantSwitcher } from '../variant/VariantParts';
import { type PhotoNotSaved, VariantPhotoNotSaved } from '../variant/VariantPhoto';
import { RecipePhoto } from '../recipe/RecipePhoto';
import { StepPhotos } from '../recipe/StepPhotos';
import { ScaleControl } from '../recipe/ScaleControl';
import { Flags } from '../recipe/Flags';
import { FlowChart } from '../recipe/FlowChart';
import {
  formatDuration,
  formatFactor,
  formatTemperature,
  groupLines,
  itemSizeLabel,
  NOTE_LABELS,
  portionText,
  REGION_LABELS,
  creditedSource,
  sourceUrl,
  UNIT_LABELS,
  yieldWithAside,
} from '../recipe/format';
import { baseScale, type Scale, scaleFromParams, scaleToParams, viewParams } from '../recipe/scale';
import { addPath } from '../shopping/selection';
import { useUnitPreference } from '../recipe/useUnitPreference';
import { useWakeLock } from '../recipe/useWakeLock';
import { useOffline } from '../offline/connection';
import { noteViewed } from '../offline/controller';
import { EditLink, PinControl } from '../offline/OfflineParts';
import { pageKey } from '../offline/policy';
import { useOfflineState } from '../offline/store';
import { tagParents } from '../matrix/matrix';
import { placeUnder } from '../recipe-form/tagChoices';
import { topTags } from '../shelves/shelves';
import { isolated, listed } from '../text';

/** What a save hands the recipe view through the router: what the method uses more than all of. */
export interface SavedState {
  recipeId: string;
  overused: ScalingFlagOut[];
  /** A variant created with a photo that could not be uploaded (#277). */
  photoNotSaved?: PhotoNotSaved;
}

/** Which item of the view a mark is for: an item's id, or a time or complexity. */
interface Marks {
  lines: Map<string, Mark>;
  steps: Map<string, Mark>;
  meta: Set<MetaField>;
}

const NO_MARKS: Marks = { lines: new Map(), steps: new Map(), meta: new Set() };

/**
 * One recipe, or one of its variants resolved (/recipes/:id/variants/:vid), to cook from: scaled,
 * in the chosen units, with what needs checking flagged. A variant shows what differs from its base.
 */
export function RecipeViewPage() {
  const { recipeId = '', variantId } = useParams();
  const [searchParams, setSearchParams] = useSearchParams();
  const scale = scaleFromParams(searchParams);
  // The flow chart is a second view of the same recipe, kept in the URL with the scale.
  const asChart = searchParams.get('view') === 'chart';
  const [units, setUnits] = useUnitPreference();
  const saved = useSaveNotice();
  const [photoNoticeDone, setPhotoNoticeDone] = useState(false);
  useWakeLock();
  const params = viewParams(scale, units);
  // Keep showing the recipe while a new scale or unit loads, instead of flashing "Loading"; but
  // never another recipe's (or variant's) data: the first key part is its path.
  const keepFrom =
    (path: string) =>
    <T,>(previous: T | undefined, previousQuery?: { queryKey: readonly unknown[] }) =>
      previousQuery?.queryKey[0] === path ? previous : undefined;
  const variantPath = `/api/recipes/${recipeId}/variants/${variantId}/view`;
  const variantView = useViewVariant(recipeId, variantId ?? '', params, {
    query: { enabled: variantId !== undefined, placeholderData: keepFrom(variantPath) },
  });
  // A variant view reads the base at the variant's factor, to show the lines and steps it removed
  // at the scale the variant is shown (#190); not yet while the variant at this scale is loading.
  const variantFactor = variantView.isPlaceholderData ? undefined : variantView.data?.factor;
  const forBase = variantId === undefined ? scale : baseScale(scale, variantFactor);
  const baseView = useViewRecipe(
    recipeId,
    forBase === undefined ? params : viewParams(forBase, units),
    {
      query: {
        enabled: forBase !== undefined,
        placeholderData: keepFrom(`/api/recipes/${recipeId}/view`),
      },
    },
  );
  const variant = useGetVariant(recipeId, variantId ?? '', {
    query: { enabled: variantId !== undefined },
  });
  const view = variantId === undefined ? baseView : variantView;
  // The last recipe shown, so a refused scale (422) or a failed refetch keeps it on screen with
  // the error beside the controls; TanStack drops placeholder data once the new query fails.
  const [lastShown, setLastShown] = useState<RecipeView | VariantView | null>(null);
  if (view.data !== undefined && !view.isPlaceholderData && view.data !== lastShown) {
    setLastShown(view.data);
  }
  const shownVariant = (shown: RecipeView | VariantView | null) =>
    shown !== null && isVariantView(shown) ? shown.variant.id : undefined;
  const recipe =
    view.data ??
    (lastShown?.id === recipeId && shownVariant(lastShown) === variantId ? lastShown : undefined);
  const offline = useOffline();
  const page = pageKey(recipeId, variantId);
  const { scales } = useOfflineState();
  // Each loaded page is offered to the offline copy at its scale (the copy skips it when offline).
  const loaded = view.data !== undefined && !view.isPlaceholderData;
  const scaleKind = scale?.kind;
  const scaleValue = scale?.value;
  const scaleUnit = scale?.kind === 'weight' ? scale.unit : undefined;
  const scaleYieldUnit = scale?.kind === 'yield' ? scale.unit : undefined;
  useEffect(() => {
    if (!loaded) return;
    const shown: Scale | null =
      scaleKind === undefined || scaleValue === undefined
        ? null
        : scaleKind === 'weight'
          ? scaleUnit === undefined
            ? null
            : { kind: scaleKind, value: scaleValue, unit: scaleUnit }
          : scaleKind === 'yield' && scaleYieldUnit !== undefined
            ? { kind: scaleKind, value: scaleValue, unit: scaleYieldUnit }
            : { kind: scaleKind, value: scaleValue };
    noteViewed(page, shown);
  }, [loaded, page, scaleKind, scaleValue, scaleUnit, scaleYieldUnit]);

  if (recipe === undefined) {
    if (!view.isError) return <p role="status">Loading recipe…</p>;
    if (view.error.status === 404) {
      return (
        <>
          <h1>{variantId === undefined ? 'Recipe not found' : 'Variant not found'}</h1>
          <p>
            <Link to="/">All recipes</Link>
          </p>
        </>
      );
    }
    return (
      <div role="alert" className="error">
        <p>{failureText(view.error, offline)}</p>
        {scale !== null && (
          <p>
            <Link to={pagePath(recipeId, variantId)}>Show it unscaled</Link>
          </p>
        )}
        {variantId !== undefined && (
          <p>
            <Link to={`/recipes/${recipeId}`}>Open the base recipe</Link>
          </p>
        )}
        {view.error.status === 409 && variantId === undefined && (
          // Its sub-recipes can't be followed (nested too deep, too many): the fix is in the editor.
          <p>
            <EditLink to={`/recipes/${recipeId}/edit`} draftable>
              Edit the recipe
            </EditLink>
          </p>
        )}
      </div>
    );
  }

  const asVariant = isVariantView(recipe) ? recipe : null;
  // What the variant changes, from its stored operations (skipping the stale ones), once loaded.
  const changes =
    asVariant !== null && variant.data !== undefined
      ? variantChanges(
          variant.data.operations,
          new Set(asVariant.stale_operations.map((stale) => stale.index)),
        )
      : null;
  const base = baseView.data;
  const marks: Marks = changes ?? NO_MARKS;
  const removed = (map: Map<string, Mark>) =>
    new Set([...map].filter(([, mark]) => mark === 'removed').map(([id]) => id));
  const lines =
    changes && base ? withRemoved(recipe.lines, base.lines, removed(changes.lines)) : recipe.lines;
  const steps =
    changes && base ? withRemoved(recipe.steps, base.steps, removed(changes.steps)) : recipe.steps;
  const removedTags =
    changes && base ? base.tags.filter((tag) => changes.tagsRemoved.has(tag.id)) : [];
  // A variant goes by its own name; the line under the heading says which recipe it varies (#283).
  const title = asVariant ? asVariant.variant.name : recipe.title;
  // Its own source, shown with its base's in the line under the heading (#286).
  const variantBy = asVariant ? creditedSource(asVariant.variant.source, recipe.source) : null;
  const editPath = asVariant
    ? `/recipes/${recipe.id}/variants/${asVariant.variant.id}/edit`
    : `/recipes/${recipe.id}/edit`;
  const body = (
    <div className="recipe-body">
      <Ingredients lines={lines} marks={marks.lines} />
      <Steps steps={steps} lines={lines} marks={marks.steps} />
    </div>
  );
  const scaleQuery = scaleToParams(scale, new URLSearchParams()).toString();
  const extraTarget = scale?.kind === 'yield' && scale.unit !== undefined;
  const showsScale = loaded && !view.isError;
  const shoppingPath = `${pagePath(recipe.id, asVariant?.variant.id)}/shopping-list${scaleQuery ? `?${scaleQuery}` : ''}`;

  return (
    <article className="recipe">
      <p className="back recipe-nav">
        <Link to="/">All recipes</Link>
        <span className="recipe-actions">
          <PinControl page={page} />
          {/* At the scale shown: the list reads the same ?factor or ?yield. */}
          <Link to={shoppingPath} className="button-link">
            Shopping list
          </Link>
          {/* Onto the list across several recipes, at the scale shown, keeping what is on it already.
              The list keeps a target in the main yield only: one in an extra yield goes as the factor
              shown, so only once the page shows that target (not while it loads, nor once refused). */}
          {!(extraTarget && !showsScale) && (
            <Link
              to={addPath({
                recipeId: recipe.id,
                variantId: asVariant?.variant.id ?? null,
                scale: extraTarget ? { kind: 'factor', value: recipe.factor } : scale,
              })}
              state={{ title }}
              className="button-link"
            >
              Add to shopping list
            </Link>
          )}
          <EditLink to={editPath} className="button-link" draftable={!asVariant}>
            {asVariant ? 'Edit variant' : 'Edit'}
          </EditLink>
        </span>
      </p>
      <h1 dir="auto">{title}</h1>
      {!asVariant && recipe.aliases.length > 0 && (
        <p className="also-known">Also known as: {recipe.aliases.map(isolated).join(', ')}</p>
      )}
      {asVariant && (
        <p className="variant-of">
          {variantBy === null ? (
            <>
              Variant of{' '}
              <Link to={`/recipes/${recipe.id}`} dir="auto">
                {recipe.title}
              </Link>
            </>
          ) : (
            <>
              Variant by: <SourceText source={variantBy} /> · based on{' '}
              <Link to={`/recipes/${recipe.id}`} dir="auto">
                {recipe.title}
              </Link>
              {recipe.source?.trim() && (
                <>
                  {' '}
                  (source: <SourceText source={recipe.source} />)
                </>
              )}
            </>
          )}
        </p>
      )}
      {/* A base save's notice: the variant view shares the base's id, so it is kept off there. */}
      {!asVariant && saved?.recipeId === recipe.id && saved.overused.length > 0 && (
        <SaveNotice names={saved.overused.map((flag) => overusedName(flag, recipe))} />
      )}
      <VariantSwitcher recipeId={recipe.id} currentVariantId={asVariant?.variant.id} />
      {asVariant && asVariant.stale_operations.length > 0 && (
        <NeedsReview stale={asVariant.stale_operations} editPath={editPath} />
      )}
      {recipe.description && (
        <p className="description" dir="auto">
          {recipe.description}
        </p>
      )}
      {asVariant &&
        saved?.photoNotSaved?.variantId === asVariant.variant.id &&
        !photoNoticeDone && (
          <VariantPhotoNotSaved
            recipeId={recipe.id}
            notSaved={saved.photoNotSaved}
            onDone={() => setPhotoNoticeDone(true)}
          />
        )}
      {asVariant?.photo_is_base ? (
        // The variant has no photo of its own: the base's stands in, and says so (#176).
        <RecipePhoto
          url={recipe.photo_url}
          title={recipe.title}
          caption="Photo of the base recipe"
        />
      ) : (
        <RecipePhoto url={recipe.photo_url} title={title} />
      )}
      <Metadata
        recipe={recipe}
        showSource={variantBy === null}
        changedMeta={marks.meta}
        base={changes ? base : undefined}
        addedTags={changes?.tagsAdded}
        removedTags={removedTags}
      />
      <RegionUnknown recipe={recipe} />
      <section className="controls" aria-label="Scale, units and view">
        <ScaleControl
          // A new recipe starts its own control state.
          key={recipe.id}
          factor={recipe.factor}
          yieldQuantity={recipe.yield_quantity}
          yieldUnit={recipe.yield_unit}
          extraYields={recipe.extra_yields}
          initialYieldUnit={scale?.kind === 'yield' ? scale.unit : undefined}
          measuredWeightG={recipe.measured_weight_g}
          targetsMeasuredWeight={recipe.targets_measured_weight}
          initialKind={scale?.kind}
          initialWeightUnit={scale?.kind === 'weight' ? scale.unit : undefined}
          onChange={(next) => setSearchParams(scaleToParams(next, searchParams), { replace: true })}
        />
        {/* Offline, the copy holds each recipe in the units it was saved in only. */}
        <fieldset className="units-control" disabled={offline}>
          <legend>Units</legend>
          <div className="segmented">
            {Object.values(DisplayPreference).map((preference) => (
              <label key={preference}>
                <input
                  type="radio"
                  name="units"
                  value={preference}
                  checked={units === preference}
                  onChange={() => setUnits(preference)}
                />
                {UNIT_LABELS[preference]}
              </label>
            ))}
          </div>
        </fieldset>
        <fieldset className="view-control">
          <legend>View</legend>
          <div className="segmented">
            {VIEWS.map(({ value, label }) => (
              <label key={value}>
                <input
                  type="radio"
                  name="view"
                  value={value}
                  checked={(asChart ? 'chart' : 'list') === value}
                  onChange={() =>
                    setSearchParams(viewToParams(value, searchParams), { replace: true })
                  }
                />
                {label}
              </label>
            ))}
          </div>
        </fieldset>
      </section>
      {offline && (
        <p className="muted offline-note">{offlineScales(scales[page], recipe.yield_unit)}</p>
      )}
      {view.isError && (
        <p role="alert" className="inline-error">
          {failureText(view.error, offline)} Showing the recipe as last loaded.
        </p>
      )}
      {recipe.factor !== 1 && (
        <p className="scaled-banner" role="status">
          Scaled {formatFactor(recipe.factor)}. Check the flagged lines and steps.
        </p>
      )}
      {changes && (
        <p className="muted variant-legend">
          Marked lines and steps differ from <bdi>{recipe.title}</bdi>: changed, added or removed.
          {(removed(changes.lines).size > 0 || removed(changes.steps).size > 0) &&
            ' To bring back a removed one, edit the variant and restore it.'}
        </p>
      )}
      {asChart ? (
        // The resolved recipe only: a variant's removed lines and steps are not part of its flow.
        // A new recipe or variant starts with its sub-recipes closed.
        <FlowChart
          key={pagePath(recipe.id, asVariant?.variant.id)}
          lines={recipe.lines}
          steps={recipe.steps}
        >
          {body}
        </FlowChart>
      ) : (
        body
      )}
      {recipe.notes && (
        <section>
          <h2>Notes</h2>
          <p className="notes" dir="auto">
            {recipe.notes}
          </p>
        </section>
      )}
      {asVariant && (
        <DeleteVariant
          recipeId={recipe.id}
          variantId={asVariant.variant.id}
          name={asVariant.variant.name}
        />
      )}
    </article>
  );
}

type View = 'list' | 'chart';

const VIEWS: { value: View; label: string }[] = [
  { value: 'list', label: 'List' },
  { value: 'chart', label: 'Flow chart' },
];

/** Search params showing a view, keeping the others (the scale); the list is the default, so none. */
function viewToParams(view: View, current: URLSearchParams): URLSearchParams {
  const next = new URLSearchParams(current);
  if (view === 'chart') next.set('view', 'chart');
  else next.delete('view');
  return next;
}

function isVariantView(view: RecipeView | VariantView): view is VariantView {
  return 'variant' in view;
}

/** The page of a recipe, or of one of its variants. */
function pagePath(recipeId: string, variantId: string | undefined): string {
  return variantId === undefined
    ? `/recipes/${recipeId}`
    : `/recipes/${recipeId}/variants/${variantId}`;
}

const MARK_LABELS: Record<Mark, string> = {
  changed: 'Changed',
  added: 'Added',
  removed: 'Removed',
};

/** A word saying how an item differs from the base: the colour is a second cue, never the only one. */
function MarkBadge({ mark }: { mark: Mark | undefined }) {
  if (mark === undefined) return null;
  return <span className={`mark-badge mark-badge-${mark}`}>{MARK_LABELS[mark]}</span>;
}

/** A source as the cook wrote it: a link only when it is a web address (rule 8), else text. */
function SourceText({ source }: { source: string }) {
  const url = sourceUrl(source);
  return url === null ? (
    <bdi>{source}</bdi>
  ) : (
    <a href={url} dir="auto" rel="noopener noreferrer" target="_blank">
      {source}
    </a>
  );
}

function Metadata({
  recipe,
  showSource,
  changedMeta = new Set(),
  base,
  addedTags = new Set(),
  removedTags = [],
}: {
  recipe: RecipeView;
  /** False when the line under a variant's heading gives the source already. */
  showSource: boolean;
  changedMeta?: ReadonlySet<MetaField>;
  /** The base, for a variant: a time or complexity it clears shows the base's, struck through. */
  base?: RecipeView;
  addedTags?: ReadonlySet<string>;
  removedTags?: readonly TagOut[];
}) {
  /**
   * A time, complexity, servings or weight (`show` gives its text, or null when unset), marked when
   * the variant changes it; one it clears shows the base's struck through.
   */
  const metaFact = (term: string, field: MetaField, show: (view: RecipeView) => string | null) => {
    const value = show(recipe);
    if (value !== null) {
      return (
        <Fact term={term}>
          {value}
          {changedMeta.has(field) && <MarkBadge mark="changed" />}
        </Fact>
      );
    }
    const was = base === undefined ? null : show(base);
    if (!changedMeta.has(field) || was === null) return null;
    return (
      <Fact term={term}>
        <del>{was}</del>
        <MarkBadge mark="removed" />
      </Fact>
    );
  };
  const formatted =
    (field: 'work_time_s' | 'total_time_s' | 'complexity', format: (value: number) => string) =>
    (view: RecipeView) => {
      const value = view[field];
      return value === null ? null : format(value);
    };
  return (
    <>
      <dl className="metadata">
        {recipe.yield_text && (
          <Fact term="Makes">
            <Yields
              yieldText={recipe.yield_text}
              tinSize={recipe.tin_size}
              flags={recipe.flags}
              extraYields={recipe.extra_yields}
            />
          </Fact>
        )}
        {metaFact('Serves', 'servings', (view) => view.servings_text || null)}
        {metaFact('Weighs', 'measured_weight_g', (view) => view.measured_weight_text || null)}
        {metaFact('Work time', 'work_time_s', formatted('work_time_s', formatDuration))}
        {metaFact('Total time', 'total_time_s', formatted('total_time_s', formatDuration))}
        {metaFact(
          'Complexity',
          'complexity',
          formatted('complexity', (value) => `${value} / 10`),
        )}
        {recipe.tin_size && !(recipe.yield_text && recipe.extra_yields.length > 0) && (
          <Fact term="Tin">
            <bdi>{recipe.tin_size}</bdi>
            <Flags flags={recipe.flags} />
          </Fact>
        )}
        {recipe.region !== null && (
          <Fact term="Region">
            {recipe.region_inferred ? (
              <InferredRegion recipe={recipe} region={recipe.region} />
            ) : (
              REGION_LABELS[recipe.region]
            )}
          </Fact>
        )}
        {showSource && recipe.source && (
          <Fact term="Source">
            <SourceText source={recipe.source} />
          </Fact>
        )}
      </dl>
      {(recipe.tags.length > 0 || removedTags.length > 0) && (
        <ul className="tags" aria-label="Tags">
          {recipe.tags.map((tag) => (
            <li key={tag.id} className={addedTags.has(tag.id) ? 'mark-added' : undefined}>
              <bdi>{tag.name}</bdi>
              <TagPlace id={tag.id} />
              {addedTags.has(tag.id) && <MarkBadge mark="added" />}
            </li>
          ))}
          {removedTags.map((tag) => (
            <li key={tag.id} className="mark-removed">
              <del dir="auto">{tag.name}</del>
              <MarkBadge mark="removed" />
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

/** The shelves a type tag is on through the hierarchy (#317); nothing for a top tag, or with no list. */
function TagPlace({ id }: { id: string }) {
  const { data } = useListTags();
  if (!Array.isArray(data)) return null;
  const place = placeUnder(id, topTags(data), tagParents(data));
  return place === '' ? null : <span className="muted tag-place"> {place}</span>;
}

type Region = keyof typeof REGION_LABELS;
const REGIONS = Object.keys(REGION_LABELS) as Region[];

/** "cups, °F" */
const clueList = (clues: RegionClueOut[]) => clues.map((clue) => clue.text).join(', ');

/** Sets the recipe's region by hand, then reloads everything: its lines' grams change with it. */
function useSetRegion(recipeId: string) {
  const queryClient = useQueryClient();
  const mutation = useSetRecipeRegion({
    mutation: { onSuccess: () => queryClient.invalidateQueries() },
  });
  const error = mutation.isError ? (
    <p role="alert" className="inline-error">
      Could not set the region. Check that the server is running, then try again.
    </p>
  ) : null;
  const set = (region: Region) => mutation.mutate({ recipeId, data: { region } });
  // Offline it could not be saved: the buttons stay, disabled, with the banner saying why.
  const offline = useOffline();
  // A reader (#47) can't set it: the buttons are left out, the explanation stays.
  const writable = useCanWrite();
  return { set, pending: mutation.isPending || offline, error, writable };
}

/**
 * Shown while the region is unknown and a line's weight depends on it (a counted egg): what the
 * recipe's text suggests, and both regions to set in one tap, the suggested one first. A variant
 * has its base's region, so this sets the base's.
 */
function RegionUnknown({ recipe }: { recipe: RecipeView }) {
  const { set, pending, error, writable } = useSetRegion(recipe.id);
  const waiting = recipe.lines.filter((line) => line.note === 'region_unknown').length;
  if (recipe.region !== null || waiting === 0) return null;
  const { region: suggested, clues } = recipe.region_suggestion;
  const why =
    suggested !== null
      ? `Looks ${REGION_LABELS[suggested]}: ${clueList(clues)}.`
      : clues.length > 0
        ? `Its clues disagree: ${clues.map((c) => `${c.text} (${REGION_LABELS[c.region]})`).join(', ')}.`
        : 'Nothing in it says where it is from.';
  const order =
    suggested === null ? REGIONS : [suggested, ...REGIONS.filter((r) => r !== suggested)];
  return (
    <section className="region-flag" aria-labelledby="region-flag-heading">
      <h2 id="region-flag-heading">Region unknown</h2>
      <p>
        Egg sizes weigh differently in US and EU/UK recipes, so {waiting}{' '}
        {waiting === 1 ? 'line is' : 'lines are'} shown as typed. {why}
      </p>
      <p className="region-actions" hidden={!writable}>
        {order.map((region) => (
          <button
            key={region}
            type="button"
            className={region === suggested ? 'primary' : undefined}
            disabled={pending}
            onClick={() => set(region)}
          >
            Set {REGION_LABELS[region]}
          </button>
        ))}
      </p>
      {error}
    </section>
  );
}

/** A region the app inferred, said as such, to confirm or change in one tap. */
function InferredRegion({ recipe, region }: { recipe: RecipeView; region: Region }) {
  const { set, pending, error, writable } = useSetRegion(recipe.id);
  const { region: suggested, clues } = recipe.region_suggestion;
  const other = REGIONS.find((r) => r !== region)!;
  return (
    <>
      {REGION_LABELS[region]}, inferred
      {suggested === region && clues.length > 0 && ` from ${clueList(clues)}`}{' '}
      <span className="region-actions" hidden={!writable}>
        <button type="button" disabled={pending} onClick={() => set(region)}>
          Confirm {REGION_LABELS[region]}
        </button>
        <button type="button" disabled={pending} onClick={() => set(other)}>
          Change to {REGION_LABELS[other]}
        </button>
      </span>
      {error}
    </>
  );
}

/**
 * What the recipe makes: its yield, and with extra yields (#257) each of them after it, every one with
 * its tin and its flags: "2 layers (8″ round) · or 18 cupcakes (muffin tin)". Without extra yields
 * this is the yield alone, its tin shown on its own line as before.
 */
function Yields({
  yieldText,
  tinSize,
  flags,
  extraYields,
}: {
  yieldText: string;
  tinSize: string | null;
  flags: FlagReason[];
  extraYields: ExtraYieldView[];
}) {
  if (extraYields.length === 0) return <bdi>{yieldText}</bdi>;
  // A flag sits under its yield, so once one is flagged each yield takes its own line, read "or …".
  const stacked = flags.length > 0 || extraYields.some((extra) => extra.flags.length > 0);
  return (
    <span className={stacked ? 'yields stacked' : 'yields'}>
      <span className="yield">
        <bdi>{yieldWithAside(yieldText, tinSize)}</bdi>
        <Flags flags={flags} />
      </span>
      {extraYields.map((extra, index) => (
        <span key={index} className="yield">
          {stacked ? 'or ' : ' · or '}
          <bdi>{yieldWithAside(extra.text, extra.note, extra.tin)}</bdi>
          <Flags flags={extra.flags} />
        </span>
      ))}
    </span>
  );
}

function Fact({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div>
      <dt>{term}</dt>
      <dd>{children}</dd>
    </div>
  );
}

function Ingredients({ lines, marks }: { lines: LineView[]; marks: Map<string, Mark> }) {
  return (
    <section className="ingredients" aria-labelledby="ingredients-heading">
      <h2 id="ingredients-heading">Ingredients</h2>
      {lines.length === 0 ? (
        <p className="muted">No ingredients.</p>
      ) : (
        <LineGroups lines={lines} marks={marks} />
      )}
    </section>
  );
}

/** Lines under their group labels; a sub-recipe's own groups use a lower heading level. */
function LineGroups({
  lines,
  nested = false,
  marks,
}: {
  lines: LineView[];
  nested?: boolean;
  marks?: Map<string, Mark>;
}) {
  const Heading = nested ? 'h4' : 'h3';
  return groupLines(lines).map((group, index) => (
    <div key={group.label ?? `ungrouped-${index}`} className="line-group">
      {group.label && <Heading dir="auto">{group.label}</Heading>}
      <ul>
        {group.lines.map((line) => (
          <Line key={line.id} line={line} mark={marks?.get(line.id)} />
        ))}
      </ul>
    </div>
  ));
}

/**
 * A line in the kitchen's own eggs, "≈ 3 medium": hovering shows what the recipe says, and a tap
 * (or Enter) shows it in the line, since a phone has no hover.
 */
function TranslatedAmount({
  translation,
  original,
  showOriginal,
  noteId,
  onToggle,
}: {
  translation: TranslationView;
  original: string;
  showOriginal: boolean;
  noteId: string;
  onToggle: () => void;
}) {
  const size = itemSizeLabel(translation.item_size);
  return (
    <>
      <button
        type="button"
        className="translation"
        dir="auto"
        title={`Recipe says: ${original}`}
        aria-expanded={showOriginal}
        aria-controls={showOriginal ? noteId : undefined}
        onClick={onToggle}
      >
        <span className="amount">≈ {translation.count_text}</span>
        {size && ` ${size}`}
      </button>{' '}
    </>
  );
}

function Line({ line, mark }: { line: LineView; mark?: Mark }) {
  const [open, setOpen] = useState(false);
  const [showOriginal, setShowOriginal] = useState(false);
  const panelId = useId();
  const originalId = useId();
  // An unmeasured line shows its typed text ("a pinch"); `text` is the backend's display string.
  const amount = line.text ?? line.quantity_text;
  const size = itemSizeLabel(line.item_size);
  // The name as the line shows it: "3 large eggs", "200 g butter" (#124); a sub-recipe's title as is.
  const name = line.display_name ?? line.name ?? 'Unnamed';
  // A removed line is the base's, shown struck through; it opens nothing.
  const sub = mark === 'removed' ? null : line.sub_recipe;
  // "(US)" after the size: a count from another region than the kitchen's (no whole count of the
  // cook's own eggs was close enough, or this is the original of a translated line).
  const tag = line.region_tag && `(${REGION_LABELS[line.region_tag]})`;
  const sized = [size, tag].filter(Boolean).join(' ');
  const translation = line.translation;
  const original = [amount, sized, name].filter(Boolean).join(' ');
  // A translated count names its own number of items: "≈ 1 medium egg" for "2 small eggs".
  const shownName = translation ? translation.display_name : name;
  const content = (
    <>
      {translation ? (
        <TranslatedAmount
          translation={translation}
          original={original}
          showOriginal={showOriginal}
          noteId={originalId}
          onToggle={() => setShowOriginal(!showOriginal)}
        />
      ) : (
        <>
          {amount && <bdi className="amount">{amount}</bdi>} {sized && <bdi>{sized}</bdi>}
          {sized && ' '}
        </>
      )}
      {line.sub_recipe_id && mark !== 'removed' ? (
        <Link to={`/recipes/${line.sub_recipe_id}`}>{name}</Link>
      ) : (
        shownName
      )}
      {/* Count first ("3 large eggs (150 g)"): the backend sends the count as `text` and its grams here.
          A translated line keeps the recipe's grams in the brackets. */}
      {translation ? (
        <>
          {' '}
          <bdi>({translation.weight_text})</bdi>
        </>
      ) : (
        line.weight_text && (
          <>
            {' '}
            <bdi>({line.weight_text})</bdi>
          </>
        )
      )}
      {line.prep_note && (
        <span className="muted">
          , <bdi>{line.prep_note}</bdi>
        </span>
      )}
      {line.optional && (
        <>
          {' '}
          <bdi className="optional">(optional)</bdi>
        </>
      )}
    </>
  );
  const classes = ['line', line.flags.length > 0 && 'flagged', mark && `mark-${mark}`];
  return (
    <li className={classes.filter(Boolean).join(' ')}>
      {/* Each part apart, so the name alone says which way the line reads: "250 g קמח" from the right. */}
      <span className="line-main" dir="auto">
        {mark === 'removed' ? <del>{content}</del> : content}
        <MarkBadge mark={mark} />
      </span>
      {translation && showOriginal && (
        <span id={originalId} className="line-note">
          Recipe says: <bdi>{original}</bdi>
        </span>
      )}
      {line.note && <span className="line-note">{NOTE_LABELS[line.note]}</span>}
      <Flags flags={line.flags} />
      {sub && (
        <button
          type="button"
          className="sub-recipe-toggle"
          aria-expanded={open}
          aria-controls={open ? panelId : undefined}
          onClick={() => setOpen(!open)}
        >
          <span aria-hidden="true">{open ? '▾ ' : '▸ '}</span>
          {open ? 'Hide' : 'Show'} <span className="sr-only">{name}</span>
        </button>
      )}
      {sub && sub.has_flags && !open && (
        // Flags inside a closed sub-recipe would otherwise go unseen.
        <ul className="flags">
          <li className="flag">
            <span aria-hidden="true">⚠ </span>
            Something inside needs checking
          </li>
        </ul>
      )}
      {sub && open && <SubRecipe id={panelId} sub={sub} />}
    </li>
  );
}

/**
 * A sub-recipe opened in place under its line, at the share the line asks for: the backend has
 * already scaled it and put it in the chosen units, so this only lays it out.
 */
function SubRecipe({ id, sub }: { id: string; sub: SubRecipeView }) {
  const made =
    sub.factor_text === null
      ? `Shown as written${sub.yield_text ? `: makes ${isolated(sub.yield_text)}` : ''}`
      : [sub.yield_text && `Makes ${isolated(sub.yield_text)}`, `${sub.factor_text} the recipe`]
          .filter(Boolean)
          .join(' · ');
  return (
    <div id={id} className="sub-recipe">
      <p className="muted">{made}</p>
      {sub.extra_yields.length > 0 && (
        <div className="muted sub-recipe-yields">
          {sub.extra_yields.map((extra, index) => (
            <div key={index}>
              or {isolated(yieldWithAside(extra.text, extra.note, extra.tin))}
              <Flags flags={extra.flags} />
            </div>
          ))}
        </div>
      )}
      {sub.tin_size && <p className="muted">Tin: {isolated(sub.tin_size)}</p>}
      <Flags flags={sub.flags} />
      {sub.lines.length === 0 ? (
        <p className="muted">No ingredients.</p>
      ) : (
        <LineGroups lines={sub.lines} nested />
      )}
      {sub.steps.length > 0 && (
        <>
          <h4>Method</h4>
          <StepList steps={sub.steps} lines={sub.lines} />
        </>
      )}
    </div>
  );
}

function Steps({
  steps,
  lines,
  marks,
}: {
  steps: StepView[];
  lines: LineView[];
  marks: Map<string, Mark>;
}) {
  return (
    <section className="steps" aria-labelledby="method-heading">
      <h2 id="method-heading">Method</h2>
      {steps.length === 0 ? (
        <p className="muted">No steps.</p>
      ) : (
        <StepList steps={steps} lines={lines} marks={marks} />
      )}
    </section>
  );
}

function StepList({
  steps,
  lines,
  marks,
}: {
  steps: StepView[];
  lines: LineView[];
  marks?: Map<string, Mark>;
}) {
  // A removed step (the base's, struck through) takes no number; the steps after it keep counting.
  const numbers = new Map<string, number>();
  for (const step of steps) {
    if (marks?.get(step.id) !== 'removed') numbers.set(step.id, numbers.size + 1);
  }
  return (
    <ol>
      {steps.map((step) => {
        const mark = marks?.get(step.id);
        const number = numbers.get(step.id) ?? 0;
        const details = [
          step.duration_s !== null ? formatDuration(step.duration_s) : null,
          step.temperature !== null
            ? formatTemperature(step.temperature, step.temperature_unit)
            : null,
        ].filter((detail) => detail !== null);
        const classes = ['step', step.flags.length > 0 && 'flagged', mark && `mark-${mark}`];
        if (mark === 'removed') {
          return (
            <li key={step.id} dir="auto" className={classes.filter(Boolean).join(' ')}>
              <p>
                <del>{step.text}</del> <MarkBadge mark={mark} />
              </p>
            </li>
          );
        }
        return (
          <li key={step.id} value={number} dir="auto" className={classes.filter(Boolean).join(' ')}>
            <p>
              {step.text}
              {mark && (
                <>
                  {' '}
                  <MarkBadge mark={mark} />
                </>
              )}
            </p>
            {details.length > 0 && (
              <p className="muted">
                <bdi>{details.join(' · ')}</bdi>
              </p>
            )}
            <Portions step={step} lines={lines} numbers={numbers} />
            <StepPhotos photos={step.photos} stepNumber={number} />
            <Flags flags={step.flags} />
          </li>
        );
      })}
    </ol>
  );
}

/**
 * How much of its inputs a step uses, for the inputs that take less than all: "½ of Spelt flour
 * (≈ 125 g)", "1 tbsp Lemon juice", "⅓ of step 1". The backend gives the amounts, scaled and in the
 * chosen units; an input with no portion uses all of it and is not listed.
 */
function Portions({
  step,
  lines,
  numbers,
}: {
  step: StepView;
  lines: LineView[];
  /** Each step's number as the list shows it: a variant's removed step takes none. */
  numbers: Map<string, number>;
}) {
  const inputs = [...step.input_line_ids, ...step.input_step_ids].flatMap((id) => {
    const portion = step.portions[id];
    if (portion === undefined) return [];
    const line = lines.find((l) => l.id === id);
    // The input as the portion names it ("1 egg", "½ of the eggs"), else as its line does.
    const name = line
      ? (portion.display_name ?? line.display_name ?? line.name ?? 'Unnamed')
      : `step ${numbers.get(id) ?? '?'}`;
    const text = portionText(portion, name);
    return [{ id, text }];
  });
  if (inputs.length === 0) return null;
  return (
    <ul className="portions" aria-label="How much it uses">
      {inputs.map(({ id, text }) => (
        // Worded in English around the names, whichever way the step reads.
        <li key={id} dir="ltr">
          {text}
        </li>
      ))}
    </ul>
  );
}

/**
 * What scales open offline: the unscaled view is saved for every recipe, and a pinned or recent
 * page's last scale too. Scaling is worked out by the server, so nothing else can be shown.
 */
function offlineScales(saved: Scale | undefined, yieldUnit: string | null): string {
  const also =
    saved === undefined
      ? ''
      : saved.kind === 'factor'
        ? ` and at ${formatFactor(saved.value)}`
        : saved.kind === 'weight'
          ? ` and for ${saved.value} ${saved.unit}`
          : ` and for ${saved.value}${(saved.unit ?? yieldUnit) ? ` ${saved.unit ?? yieldUnit}` : ''}`;
  return `Offline: saved on this device unscaled${also}. Other scales and units need a connection.`;
}

/**
 * What went wrong, in words: the backend's reason for a refused scale, else a generic failure.
 * Offline, a request with no answer is one the offline copy does not hold.
 */
function failureText(error: { status?: number; info?: unknown }, offline: boolean): string {
  if (offline && error.status === undefined) {
    return 'This is not saved on this device, and the server cannot be reached.';
  }
  if (error.status === 409) {
    // Sub-recipes nested too deep or too many to follow, or an amount out of range.
    const detail = (error.info as { detail?: unknown } | undefined)?.detail;
    return typeof detail === 'string'
      ? `Could not work out this recipe: ${detail.replace(/\.$/, '')}.`
      : 'Could not work out this recipe.';
  }
  if (error.status === 422) {
    const detail = (error.info as { detail?: unknown } | undefined)?.detail;
    const reason = Array.isArray(detail) ? (detail[0] as { msg?: unknown } | undefined)?.msg : null;
    return typeof reason === 'string'
      ? `This recipe cannot be scaled that way: ${reason.replace(/\.$/, '')}.`
      : 'This recipe cannot be scaled that way.';
  }
  return 'Could not load the recipe. Check that the server is running, then reload.';
}

/**
 * What the save that opened this page handed it, kept for as long as the page is open; the history
 * entry is cleared at once, so a reload or coming back to it does not say it again. The router keeps
 * this component from a recipe to its variants and back, so the over-use notice goes once the page
 * shows another address; a photo still to be sent stays, or its file would be lost.
 */
function useSaveNotice(): SavedState | null {
  const location = useLocation();
  const navigate = useNavigate();
  const [saved, setSaved] = useState(() => location.state as SavedState | null);
  const [savedAt] = useState(location.pathname);
  if (saved !== null && saved.overused.length > 0 && location.pathname !== savedAt) {
    setSaved({ ...saved, overused: [] });
  }
  const carriesState = location.state !== null;
  useEffect(() => {
    if (carriesState) {
      void navigate(location.pathname + location.search, { replace: true, state: null });
    }
  }, [carriesState, navigate, location.pathname, location.search]);
  return saved;
}

/** The notice a save with over-use warnings opens the recipe with, focused so a screen reader reads it. */
function SaveNotice({ names }: { names: string[] }) {
  const notice = useRef<HTMLParagraphElement>(null);
  useEffect(() => notice.current?.focus(), []);
  return (
    <p className="save-notice" role="status" tabIndex={-1} ref={notice}>
      Saved, but the method uses more than all of {listed(names)}. Check the portions of its steps.
    </p>
  );
}

/** A flagged line or step as the view names it: "the wholemeal flour", "the Pound cake", "step 2". */
function overusedName(flag: ScalingFlagOut, recipe: RecipeView): string {
  if (flag.target === 'step') {
    return `step ${recipe.steps.findIndex((step) => step.id === flag.target_id) + 1}`;
  }
  const line = recipe.lines.find((l) => l.id === flag.target_id);
  return line?.name ? `the ${line.name}` : 'a line';
}
