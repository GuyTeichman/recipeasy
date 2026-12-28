import { useQueryClient } from '@tanstack/react-query';
import { type ReactNode, useId, useState } from 'react';
import { Link } from 'react-router';
import { checkServer } from '../api/errors';
import { useListIngredients, useListTags, useSetRecipeRegion } from '../api/generated/recipeasy';
import type {
  ExtraYieldView,
  FlagReason,
  RecipeView,
  RegionClueOut,
  TagOut,
} from '../api/generated/recipeasy.schemas';
import { useCanWrite } from '../auth/session';
import { tagParents } from '../matrix/matrix';
import { useOffline } from '../offline/connection';
import { placeUnder } from '../recipe-form/tagChoices';
import { topTags } from '../shelves/shelves';
import { isolated } from '../text';
import type { MetaField } from '../variant/changes';
import { MarkBadge } from '../variant/MarkBadge';
import { Flags } from './Flags';
import { regionWaiting } from './region';
import { formatDuration, REGION_LABELS, sourceUrl, yieldWithAside } from './format';

/**
 * What there is to know of a recipe that cooking it does not need: its description, other names,
 * further facts, source, tags, notes and region, under the method. With none of it, the
 * stylesheet hides the card.
 */
export function AboutRecipe({
  recipe,
  credit,
  changedMeta = new Set(),
  base,
  addedTags = new Set(),
  removedTags = [],
}: {
  recipe: RecipeView;
  /** A variant's own source with its base's (#286), instead of the recipe's source; null for none. */
  credit: ReactNode;
  changedMeta?: ReadonlySet<MetaField>;
  /** The base, for a variant: a time or complexity it clears shows the base's, struck through. */
  base?: RecipeView;
  addedTags?: ReadonlySet<string>;
  removedTags?: readonly TagOut[];
}) {
  return (
    <section className="about-recipe" aria-labelledby="about-heading">
      <h2 id="about-heading">About this recipe</h2>
      {recipe.description && (
        <p className="description" dir="auto">
          {recipe.description}
        </p>
      )}
      {!('variant' in recipe) && recipe.aliases.length > 0 && (
        <p className="also-known">Also known as: {recipe.aliases.map(isolated).join(', ')}</p>
      )}
      {credit}
      <Metadata
        recipe={recipe}
        showSource={credit === null}
        changedMeta={changedMeta}
        base={base}
        addedTags={addedTags}
        removedTags={removedTags}
      />
      {recipe.notes && (
        <>
          <h3>Notes</h3>
          <p className="notes" dir="auto">
            {recipe.notes}
          </p>
        </>
      )}
      {recipe.region !== null ? (
        <RegionLine recipe={recipe} region={recipe.region} />
      ) : (
        regionWaiting(recipe) > 0 && <RegionUnknown recipe={recipe} />
      )}
    </section>
  );
}

/** A source as the cook wrote it: a link only when it is a web address (rule 8), else text. */
export function SourceText({ source }: { source: string }) {
  const url = sourceUrl(source);
  return url === null ? (
    <bdi>{source}</bdi>
  ) : (
    <a href={url} dir="auto" rel="noopener noreferrer" target="_blank">
      {source}
    </a>
  );
}

/**
 * The facts the line under the title leaves out, and the tags. That line's own total time and
 * servings come again only where a variant changes them, marked.
 */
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
        {/* The line under the title has the yield alone: here with its tins and its other yields. */}
        {recipe.yield_text && recipe.extra_yields.length > 0 && (
          <Fact term="Makes">
            <Yields
              yieldText={recipe.yield_text}
              tinSize={recipe.tin_size}
              flags={recipe.flags}
              extraYields={recipe.extra_yields}
            />
          </Fact>
        )}
        {changedMeta.has('servings') &&
          metaFact('Serves', 'servings', (view) => view.servings_text || null)}
        {metaFact('Weighs', 'measured_weight_g', (view) => view.measured_weight_text || null)}
        {metaFact('Work time', 'work_time_s', formatted('work_time_s', formatDuration))}
        {changedMeta.has('total_time_s') &&
          metaFact('Total time', 'total_time_s', formatted('total_time_s', formatDuration))}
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
              {/* Its shelf: every recipe with the tag, the tags under it included (#388). */}
              <Link to={`/shelves/${tag.id}`}>
                <bdi>{tag.name}</bdi>
              </Link>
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
    <p role="alert" className="notice notice-error">
      {checkServer('Could not set the region')}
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
 * Whether the recipe's region changes anything in it: a line is counted in items that weigh
 * differently by region (eggs), as the line itself or its ingredient says.
 */
function useRegionMatters(recipe: RecipeView): boolean {
  const said = recipe.lines.some((line) => line.translation !== null || line.region_tag !== null);
  const { data } = useListIngredients({
    query: { enabled: recipe.region !== null && !said, staleTime: 5 * 60_000 },
  });
  if (said) return true;
  if (!Array.isArray(data)) return false;
  const regional = new Set(
    data
      .filter((ingredient) => Object.keys(ingredient.regional_item_weights ?? {}).length > 0)
      .map((ingredient) => ingredient.id),
  );
  return recipe.lines.some(
    (line) => line.ingredient_id !== null && regional.has(line.ingredient_id),
  );
}

/**
 * Shown while the region is unknown and a line's weight depends on it (a counted egg): what the
 * recipe's text suggests, and both regions to set in one tap, the suggested one first. A variant
 * has its base's region, so this sets the base's.
 */
function RegionUnknown({ recipe }: { recipe: RecipeView }) {
  const { set, pending, error, writable } = useSetRegion(recipe.id);
  const waiting = regionWaiting(recipe);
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
    <section className="region-flag notice notice-warning" aria-labelledby="region-flag-heading">
      <h3 id="region-flag-heading" tabIndex={-1}>
        Region unknown
      </h3>
      <p>
        Egg sizes weigh differently in US and EU/UK recipes, so {waiting}{' '}
        {waiting === 1 ? 'line is' : 'lines are'} shown as typed. {why}
      </p>
      <p className="region-actions" hidden={!writable}>
        {order.map((region) => (
          <button
            key={region}
            type="button"
            className={region === suggested ? 'button primary' : 'button'}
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

/** How egg sizes are read, for a known region that matters, with a way to change it in place. */
function RegionLine({ recipe, region }: { recipe: RecipeView; region: Region }) {
  const matters = useRegionMatters(recipe);
  const { set, pending, error, writable } = useSetRegion(recipe.id);
  const [changing, setChanging] = useState(false);
  const optionsId = useId();
  if (!matters) return null;
  const { region: suggested, clues } = recipe.region_suggestion;
  const other = REGIONS.find((r) => r !== region)!;
  return (
    <div className="muted region-line">
      Egg sizes read as {REGION_LABELS[region]}
      {recipe.region_inferred && ', inferred'}
      {recipe.region_inferred &&
        suggested === region &&
        clues.length > 0 &&
        ` from ${clueList(clues)}`}
      .
      {writable && (
        <button
          type="button"
          className="text-button"
          aria-expanded={changing}
          aria-controls={changing ? optionsId : undefined}
          onClick={() => setChanging(!changing)}
        >
          Change<span className="sr-only"> the region of the egg sizes</span>
        </button>
      )}
      {changing && writable && (
        <span id={optionsId} className="region-actions">
          {recipe.region_inferred && (
            <button className="button" type="button" disabled={pending} onClick={() => set(region)}>
              Confirm {REGION_LABELS[region]}
            </button>
          )}
          <button className="button" type="button" disabled={pending} onClick={() => set(other)}>
            Change to {REGION_LABELS[other]}
          </button>
        </span>
      )}
      {error}
    </div>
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
