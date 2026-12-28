import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router';
import { LoadError } from '../api/LoadError';
import { EditLink } from '../offline/OfflineParts';
import {
  useGetShelfLayoutSetting,
  useListAllVariants,
  useListRecipes,
  useListTags,
} from '../api/generated/recipeasy';
import type {
  RecipeSummaryOut,
  ShelfLayoutSetting,
  TagNodeOut,
  VariantListEntryOut,
} from '../api/generated/recipeasy.schemas';
import { filterByTags, tagParents } from '../matrix/matrix';
import { RecipeThumbnail } from '../recipe/RecipePhoto';
import { formatDuration } from '../recipe/format';
import { nameKey } from '../recipe-form/names';
import {
  ArrangedShelf,
  ArrangeNotes,
  LuckyPick,
  ShelfRow,
  TagFilterBar,
  ViewSwitch,
} from '../shelves/ShelfParts';
import {
  type ShelfArranging,
  useLuckyDraw,
  useShelfArranging,
  useTagFilter,
} from '../shelves/hooks';
import {
  baseFirst,
  buildShelves,
  filterEntries,
  luckyPool,
  readVariants,
  type Shelf,
  shelfEntries,
  UNTAGGED,
} from '../shelves/shelves';
import { readView, type RecipesView, saveView } from '../shelves/storage';
import { isolated, plural } from '../text';

/** One entry of the list: a recipe, or a variant shown as the resolved recipe it is (#283). */
type Entry =
  | { kind: 'recipe'; key: string; name: string; recipe: RecipeSummaryOut }
  | { kind: 'variant'; key: string; name: string; variant: VariantListEntryOut };

/**
 * Recipes and variants in one list, by name as the server orders each (the name key, then the id),
 * each variant right after its original, the variants by name (#385); one whose original the tag
 * filter left out sits where its own name falls.
 */
function listEntries(
  recipes: readonly RecipeSummaryOut[],
  variants: readonly VariantListEntryOut[],
): Entry[] {
  const entries: Entry[] = [
    ...recipes.map((recipe): Entry => ({
      kind: 'recipe',
      key: recipe.id,
      name: recipe.title,
      recipe,
    })),
    ...variants.map((variant): Entry => ({
      kind: 'variant',
      key: variant.id,
      name: variant.name,
      variant,
    })),
  ];
  const sortKey = new Map(entries.map((entry) => [entry, nameKey(entry.name)]));
  // Code-point order, as the server's Python sort compares its keys.
  const compare = (a: string, b: string) => (a < b ? -1 : a > b ? 1 : 0);
  entries.sort((a, b) => compare(sortKey.get(a)!, sortKey.get(b)!) || compare(a.key, b.key));
  return baseFirst(
    entries,
    (entry) => (entry.kind === 'recipe' ? entry.recipe.id : entry.variant.recipe_id),
    (entry) => entry.kind === 'variant',
  );
}

/** What the edit page hands this one after deleting a recipe. */
export type DeletedNotice = { deleted: string };

const NO_TAGS: TagNodeOut[] = [];
const NO_LAYOUT: ShelfLayoutSetting = { order: [], hidden: [] };

/**
 * Says once which recipe was just deleted: the history entry is cleared, so a reload or coming back
 * does not say it again. Focused, so a screen reader reads it.
 */
function Deleted() {
  const { state, pathname, search } = useLocation();
  const navigate = useNavigate();
  const [title] = useState(() => (state as DeletedNotice | null)?.deleted ?? null);
  const notice = useRef<HTMLParagraphElement>(null);
  // In the step that shows it: after a paint, the page's heading would have taken focus first.
  useLayoutEffect(() => notice.current?.focus(), []);
  useEffect(() => {
    if (state !== null) void navigate(pathname + search, { replace: true, state: null });
  }, [state, navigate, pathname, search]);
  if (title === null) return null;
  return (
    <p className="save-status" role="status" tabIndex={-1} ref={notice}>
      Deleted <bdi>{title}</bdi>.
    </p>
  );
}

/**
 * Every recipe and every variant: the start page. Shelves by type tag (#285) or a list by name, as
 * last chosen on this device (`?view=` overrides it), both narrowed by the chosen tags (`?tag=`),
 * with a 🎲 that picks one from the visible shelves.
 */
export function RecipeListPage() {
  const recipes = useListRecipes();
  const variants = useListAllVariants();
  // The hierarchy and the layout; if either fails, the shelves follow the defaults.
  const tagList = useListTags();
  const layoutQuery = useGetShelfLayoutSetting();
  const [searchParams] = useSearchParams();
  const asked = searchParams.get('view');
  const view: RecipesView = asked === 'list' || asked === 'shelves' ? asked : readView();
  useEffect(() => saveView(view), [view]);

  const allTags = Array.isArray(tagList.data) ? tagList.data : NO_TAGS;
  const layout = layoutQuery.data ?? NO_LAYOUT;
  const recipeList = recipes.data ?? [];
  const variantList = readVariants(variants.data);
  const entries = shelfEntries(recipeList, variantList);
  const filter = useTagFilter(entries, allTags);
  const shown = filterEntries(entries, filter.chosen, allTags);
  const shelves = buildShelves(shown, allTags, layout);
  const lucky = useLuckyDraw((scope) => {
    if (scope === 'all') return { name: 'the shelves', pool: luckyPool(shelves) };
    const shelf = shelves.find((s) => s.id === scope);
    return { name: shelf?.name ?? 'this shelf', pool: shelf?.entries ?? [] };
  });
  // The 🎲 draws from the visible shelves in either view, so both wait for the layout too.
  const loading = recipes.isPending || tagList.isPending || layoutQuery.isPending;
  const arranging = useShelfArranging(allTags, layout);
  const [arrangeOn, setArrangeOn] = useState(false);
  // Another view, then back, is not arranging any more.
  const [arrangedView, setArrangedView] = useState(view);
  if (arrangedView !== view) {
    setArrangedView(view);
    setArrangeOn(false);
  }
  // Arranged from a layout or a tag list that failed to load, a tap would save over the cook's own
  // layout; and there is nothing to arrange in the list, or for a reader.
  const canArrange =
    view === 'shelves' && arranging.writable && !layoutQuery.isError && !tagList.isError;
  const arrangingNow = arrangeOn && canArrange;
  const ready = !loading && !recipes.isError && recipeList.length > 0;

  return (
    <>
      <div className="page-heading">
        <h1>Recipes</h1>
        <div className="page-heading-actions">
          {/* One recipe in all is nothing to pick between (#388). */}
          {!loading && luckyPool(shelves).length > 1 && (
            <button type="button" className="lucky-button" onClick={() => lucky.draw('all')}>
              <span aria-hidden="true">🎲</span> I'm feeling lucky
            </button>
          )}
          <EditLink to="/recipes/new" className="button-link primary" draftable>
            New recipe
          </EditLink>
        </div>
      </div>
      <Deleted />
      {/* The views, the filter and arranging in one row (#388). */}
      <div className="recipes-toolbar">
        <ViewSwitch current={view} />
        {ready && (
          <TagFilterBar items={entries} allTags={allTags} filter={filter}>
            {canArrange && (
              <button
                type="button"
                className={['toolbar-button', arrangingNow ? 'primary' : null]
                  .filter(Boolean)
                  .join(' ')}
                onClick={() => setArrangeOn(!arrangingNow)}
              >
                {arrangingNow ? 'Done arranging' : 'Arrange'}
              </button>
            )}
          </TagFilterBar>
        )}
      </div>
      {arrangingNow && <ArrangeNotes arranging={arranging} />}
      {loading ? (
        <p role="status">Loading recipes…</p>
      ) : recipes.isError ? (
        <LoadError what="recipes" />
      ) : recipeList.length === 0 ? (
        <p>No recipes yet.</p>
      ) : (
        <>
          {variants.isError && (
            <p role="alert" className="error">
              Could not load the variants: only recipes are listed. Reload to try again.
            </p>
          )}
          {view === 'shelves' && (layoutQuery.isError || tagList.isError) && (
            <p role="alert" className="notice notice-error">
              Could not load the shelf layout or the tags: shelves are in the default order. Reload
              to arrange them.
            </p>
          )}
          {lucky.drawn !== null && (
            <LuckyPick
              drawn={lucky.drawn}
              onAnother={() => lucky.draw(lucky.drawn!.scope)}
              onClose={lucky.close}
            />
          )}
          {arrangingNow && !arranging.offline ? (
            // The shelves themselves are placed, so what is on each counts whatever the filter.
            <ArrangingView
              shelves={buildShelves(entries, allTags, layout, { withHidden: true })}
              arranging={arranging}
            />
          ) : shown.length === 0 ? (
            <p>Nothing has all the chosen tags.</p>
          ) : view === 'shelves' ? (
            <ShelvesView shelves={shelves} chosen={filter.chosen} onLucky={lucky.draw} />
          ) : (
            <ListView
              recipes={filterByTags(recipeList, filter.chosen, tagParents(allTags))}
              variants={filterByTags(variantList, filter.chosen, tagParents(allTags))}
            />
          )}
        </>
      )}
    </>
  );
}

/**
 * The shelves being arranged (#388): every shelf there can be, each with its controls, hidden ones
 * too. Those with recipes on them in order, then those with none folded into one group (a new
 * install has dozens of top tags), each still moving one place in the whole order. A shelf moved
 * keeps the focus on the button that moved it (or, at an end, the other one), brought into view, so
 * the keyboard can carry on.
 */
function ArrangingView({ shelves, arranging }: { shelves: Shelf[]; arranging: ShelfArranging }) {
  const byId = new Map(shelves.map((shelf) => [shelf.id, shelf]));
  const placed = arranging.order.map((id, index) => ({ id, index, shelf: byId.get(id) ?? null }));
  const full = placed.filter(({ shelf }) => shelf !== null);
  const empty = placed.filter(({ shelf }) => shelf === null);
  const [emptyOpen, setEmptyOpen] = useState(false);
  const emptyId = useId();
  const root = useRef<HTMLDivElement>(null);
  const moved = useRef<{ id: string; by: -1 | 1 } | null>(null);
  useLayoutEffect(() => {
    const at = moved.current;
    if (at === null) return;
    moved.current = null;
    const find = (by: number) =>
      root.current?.querySelector<HTMLButtonElement>(`[data-move="${at.id}:${by}"]`);
    const same = find(at.by);
    const target = same && !same.disabled ? same : find(-at.by);
    target?.focus();
    target?.scrollIntoView?.({ block: 'nearest' });
  });
  const tracked: ShelfArranging = {
    ...arranging,
    move: (id, by) => {
      // Only a shelf that moved: one at an end already would take the focus on a later render.
      const done = arranging.move(id, by);
      if (done) moved.current = { id, by };
      return done;
    },
  };
  const shelf = ({ id, index, shelf: on }: (typeof placed)[number]) => (
    <ArrangedShelf key={id} id={id} shelf={on} index={index} arranging={tracked} />
  );
  return (
    <div ref={root}>
      {full.map(shelf)}
      {empty.length > 0 && (
        <div className="empty-shelves">
          <button
            type="button"
            className="button-link"
            aria-expanded={emptyOpen}
            aria-controls={emptyOpen ? emptyId : undefined}
            onClick={() => setEmptyOpen(!emptyOpen)}
          >
            <span aria-hidden="true">{emptyOpen ? '▾' : '▸'}</span>{' '}
            {plural(empty.length, 'empty shelf', 'empty shelves')}
          </button>
          {emptyOpen && <div id={emptyId}>{empty.map(shelf)}</div>}
        </div>
      )}
    </div>
  );
}

function ShelvesView({
  shelves,
  chosen,
  onLucky,
}: {
  shelves: Shelf[];
  chosen: readonly string[];
  onLucky: (scope: string) => void;
}) {
  return (
    <>
      {shelves.length === 0 && <p>Every shelf with something on it is hidden.</p>}
      {shelves.map((shelf) => (
        <ShelfRow
          key={shelf.id}
          shelf={shelf}
          chosen={chosen}
          onLucky={() => onLucky(shelf.id)}
          action={
            shelf.id === UNTAGGED && (
              <EditLink to="/suggest-tags" className="button-link small">
                Suggest tags
              </EditLink>
            )
          }
        />
      ))}
    </>
  );
}

function ListView({
  recipes,
  variants,
}: {
  recipes: readonly RecipeSummaryOut[];
  variants: readonly VariantListEntryOut[];
}) {
  return (
    <ul className="recipe-list">
      {listEntries(recipes, variants).map((entry) => (
        <li key={entry.key}>
          {entry.kind === 'recipe' ? (
            <RecipeCard recipe={entry.recipe} />
          ) : (
            <VariantCard variant={entry.variant} />
          )}
        </li>
      ))}
    </ul>
  );
}

function timesText(item: { work_time_s: number | null; total_time_s: number | null }) {
  return [
    item.work_time_s !== null ? `Work ${formatDuration(item.work_time_s)}` : null,
    item.total_time_s !== null ? `Total ${formatDuration(item.total_time_s)}` : null,
  ]
    .filter((time) => time !== null)
    .join(' · ');
}

function RecipeCard({ recipe }: { recipe: RecipeSummaryOut }) {
  const times = timesText(recipe);
  return (
    <Link to={`/recipes/${recipe.id}`} className="recipe-card">
      <RecipeThumbnail url={recipe.photo_url} />
      <span className="recipe-card-body">
        <span className="recipe-card-title" dir="auto">
          {recipe.title}
        </span>
        {recipe.aliases.length > 0 && (
          <span className="muted">Also known as {recipe.aliases.map(isolated).join(', ')}</span>
        )}
        {times && <span className="muted">{times}</span>}
      </span>
    </Link>
  );
}

/** A variant under its own name, its own photo or its base's, and the base it varies. */
function VariantCard({ variant }: { variant: VariantListEntryOut }) {
  const times = timesText(variant);
  return (
    <Link to={`/recipes/${variant.recipe_id}/variants/${variant.id}`} className="recipe-card">
      <RecipeThumbnail url={variant.photo_url} />
      <span className="recipe-card-body">
        <span className="recipe-card-title" dir="auto">
          {variant.name}
        </span>
        <span className="muted">Variant of {isolated(variant.base_title)}</span>
        {times && <span className="muted">{times}</span>}
      </span>
    </Link>
  );
}
