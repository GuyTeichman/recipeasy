import { useMemo } from 'react';
import { Link, useSearchParams } from 'react-router';
import { useListRecipes, useListTags } from '../api/generated/recipeasy';
import type { RecipeSummaryOut, TagNodeOut } from '../api/generated/recipeasy.schemas';
import {
  filterByTags,
  partitionPlotted,
  tagParents,
  tagsInUse,
  TIME_WORDS,
  type TimeField,
  type Unplaced,
} from '../matrix/matrix';
import { RecipeScatter } from '../matrix/RecipeScatter';

/**
 * Recipes on a scatter plot of complexity against duration, filtered by manual tags. A tag takes in
 * every tag under it in the type tag hierarchy (#272), so the filter offers the tags above the ones
 * recipes carry too. The chosen tags and time axis live in the address (`?tag=<id>&time=work`), so
 * a filtered matrix can be bookmarked.
 */
export function RecipeMatrixPage() {
  const recipes = useListRecipes();
  // The hierarchy; until it loads (or if it fails), each tag stands alone, as before it existed.
  const tagList = useListTags();
  const allTags = Array.isArray(tagList.data) ? tagList.data : NO_TAGS;
  const [searchParams, setSearchParams] = useSearchParams();
  const timeField: TimeField = searchParams.get('time') === 'work' ? 'work_time_s' : 'total_time_s';
  // A tag no recipe has (deleted, or a stale bookmark) is ignored: kept, it would empty the matrix
  // with no ticked box on screen to explain why.
  const knownTags = new Set(tagsInUse(recipes.data ?? [], allTags).map((tag) => tag.id));
  const chosenTags = searchParams.getAll('tag').filter((id) => knownTags.has(id));

  function update(change: (params: URLSearchParams) => void) {
    const next = new URLSearchParams(searchParams);
    change(next);
    setSearchParams(next, { replace: true });
  }

  function toggleTag(id: string, on: boolean) {
    update((params) => {
      const kept = chosenTags.filter((tag) => tag !== id);
      params.delete('tag');
      for (const tag of on ? [...kept, id] : kept) params.append('tag', tag);
    });
  }

  return (
    <>
      <div className="page-heading">
        <h1>Recipe matrix</h1>
        <Link to="/">All recipes</Link>
      </div>
      {/* The tags too: a bookmarked tag reached only through the hierarchy would otherwise be
          dropped, and the matrix shown unfiltered, until they load. A failed tag list just leaves
          each tag on its own. */}
      {recipes.isPending || tagList.isPending ? (
        <p role="status">Loading recipes…</p>
      ) : recipes.isError ? (
        <p role="alert" className="error">
          Could not load recipes. Check that the server is running, then reload.
        </p>
      ) : (
        <>
          <section className="controls matrix-controls" aria-label="Matrix options">
            <fieldset>
              <legend>Duration</legend>
              <div className="segmented">
                {(['total_time_s', 'work_time_s'] as const).map((field) => (
                  <label key={field}>
                    <input
                      type="radio"
                      name="time"
                      checked={timeField === field}
                      onChange={() =>
                        update((params) =>
                          field === 'work_time_s'
                            ? params.set('time', 'work')
                            : params.delete('time'),
                        )
                      }
                    />
                    {TIME_WORDS[field].axis}
                  </label>
                ))}
              </div>
            </fieldset>
            <TagFilter
              recipes={recipes.data}
              allTags={allTags}
              chosen={chosenTags}
              onToggle={toggleTag}
              onClear={() => update((params) => params.delete('tag'))}
            />
          </section>
          <MatrixResult
            recipes={recipes.data}
            allTags={allTags}
            chosenTags={chosenTags}
            timeField={timeField}
          />
        </>
      )}
    </>
  );
}

const NO_TAGS: TagNodeOut[] = [];

function TagFilter({
  recipes,
  allTags,
  chosen,
  onToggle,
  onClear,
}: {
  recipes: RecipeSummaryOut[];
  allTags: TagNodeOut[];
  chosen: string[];
  onToggle: (id: string, on: boolean) => void;
  onClear: () => void;
}) {
  const tags = tagsInUse(recipes, allTags);
  return (
    <fieldset>
      <legend>Tags</legend>
      {tags.length === 0 ? (
        <p className="muted">No recipe has a tag yet.</p>
      ) : (
        <>
          <p className="muted tag-filter-hint">
            Show recipes with every chosen tag, or a tag under it.
          </p>
          <div className="tag-filter">
            {tags.map((tag) => (
              <label key={tag.id}>
                <input
                  type="checkbox"
                  checked={chosen.includes(tag.id)}
                  onChange={(event) => onToggle(tag.id, event.target.checked)}
                />
                {tag.name}
              </label>
            ))}
          </div>
        </>
      )}
      {chosen.length > 0 && (
        <button type="button" className="button-link" onClick={onClear}>
          Clear tags
        </button>
      )}
    </fieldset>
  );
}

function MatrixResult({
  recipes,
  allTags,
  chosenTags,
  timeField,
}: {
  recipes: RecipeSummaryOut[];
  allTags: TagNodeOut[];
  chosenTags: string[];
  timeField: TimeField;
}) {
  const parents = useMemo(() => tagParents(allTags), [allTags]);
  // Memoised on stable inputs (the query's data, the tag ids, the axis), so the chart's layout,
  // which is keyed on `plotted`, is not recomputed when nothing it shows has changed.
  const tagKey = JSON.stringify(chosenTags);
  const shown = useMemo(
    () => filterByTags(recipes, JSON.parse(tagKey) as string[], parents),
    [recipes, tagKey, parents],
  );
  const { plotted, unplaced } = useMemo(
    () => partitionPlotted(shown, timeField),
    [shown, timeField],
  );
  if (recipes.length === 0) return <p>No recipes yet.</p>;
  const count =
    chosenTags.length > 0
      ? `${shown.length} of ${recipes.length} recipes`
      : `${recipes.length} recipes`;
  if (shown.length === 0) {
    return (
      <>
        <p role="status" className="sr-only">
          {count}
        </p>
        <p>No recipes have all the chosen tags.</p>
      </>
    );
  }
  const time = TIME_WORDS[timeField];
  return (
    <>
      <p role="status" className="muted">
        {count}
      </p>
      {plotted.length > 0 ? (
        <RecipeScatter plotted={plotted} timeField={timeField} />
      ) : (
        <p>None of these recipes has both a complexity and a {time.axis.toLowerCase()} yet.</p>
      )}
      {unplaced.length > 0 && <UnplacedList unplaced={unplaced} timeLabel={time.axis} />}
    </>
  );
}

function UnplacedList({ unplaced, timeLabel }: { unplaced: Unplaced[]; timeLabel: string }) {
  return (
    <section className="matrix-unplaced" aria-labelledby="matrix-unplaced-heading">
      <h2 id="matrix-unplaced-heading">Not rated or no time</h2>
      <p className="muted">
        These recipes need a complexity or a {timeLabel.toLowerCase()} to go on the chart.
      </p>
      <ul>
        {unplaced.map(({ recipe, missingComplexity, missingTime }) => (
          <li key={recipe.id}>
            <Link to={`/recipes/${recipe.id}`}>{recipe.title}</Link>{' '}
            <span className="muted">
              {[
                missingComplexity && 'No complexity',
                missingTime && `No ${timeLabel.toLowerCase()}`,
              ]
                .filter(Boolean)
                .join(' · ')}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}
