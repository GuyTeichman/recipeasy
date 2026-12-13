import { Link, useSearchParams } from 'react-router';
import { useListRecipes } from '../api/generated/recipeasy';
import type { RecipeSummaryOut } from '../api/generated/recipeasy.schemas';
import {
  buildMatrix,
  COMPLEXITY_BANDS,
  DURATION_BUCKETS,
  filterByTags,
  tagsInUse,
  type TimeField,
  type Unplaced,
} from '../matrix/matrix';
import { formatDuration } from '../recipe/format';

const TIME_LABELS: Record<TimeField, { axis: string; short: string }> = {
  total_time_s: { axis: 'Total time', short: 'total' },
  work_time_s: { axis: 'Work time', short: 'work' },
};

/**
 * Recipes on a grid of complexity against duration, filtered by manual tags. The chosen tags and
 * time axis live in the address (`?tag=<id>&time=work`), so a filtered matrix can be bookmarked.
 */
export function RecipeMatrixPage() {
  const recipes = useListRecipes();
  const [searchParams, setSearchParams] = useSearchParams();
  const timeField: TimeField = searchParams.get('time') === 'work' ? 'work_time_s' : 'total_time_s';
  // A tag no recipe has (deleted, or a stale bookmark) is ignored: kept, it would empty the matrix
  // with no ticked box on screen to explain why.
  const knownTags = new Set(tagsInUse(recipes.data ?? []).map((tag) => tag.id));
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
      {recipes.isPending ? (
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
                    {TIME_LABELS[field].axis}
                  </label>
                ))}
              </div>
            </fieldset>
            <TagFilter
              recipes={recipes.data}
              chosen={chosenTags}
              onToggle={toggleTag}
              onClear={() => update((params) => params.delete('tag'))}
            />
          </section>
          <MatrixResult recipes={recipes.data} chosenTags={chosenTags} timeField={timeField} />
        </>
      )}
    </>
  );
}

function TagFilter({
  recipes,
  chosen,
  onToggle,
  onClear,
}: {
  recipes: RecipeSummaryOut[];
  chosen: string[];
  onToggle: (id: string, on: boolean) => void;
  onClear: () => void;
}) {
  const tags = tagsInUse(recipes);
  return (
    <fieldset>
      <legend>Tags</legend>
      {tags.length === 0 ? (
        <p className="muted">No recipe has a tag yet.</p>
      ) : (
        <>
          <p className="muted tag-filter-hint">Show recipes with every chosen tag.</p>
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
  chosenTags,
  timeField,
}: {
  recipes: RecipeSummaryOut[];
  chosenTags: string[];
  timeField: TimeField;
}) {
  if (recipes.length === 0) return <p>No recipes yet.</p>;
  const shown = filterByTags(recipes, chosenTags);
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
  const { rows, unplaced } = buildMatrix(shown, timeField);
  const time = TIME_LABELS[timeField];
  return (
    <>
      <p role="status" className="muted">
        {count}
      </p>
      <div className="matrix-scroll">
        <table className="matrix">
          <caption>
            Recipes by complexity (1 easiest, 10 hardest, across) and {time.axis.toLowerCase()}{' '}
            (down)
          </caption>
          <thead>
            <tr>
              <th scope="col" className="matrix-corner">
                {time.axis}
              </th>
              {COMPLEXITY_BANDS.map((band) => (
                <th scope="col" key={band.label}>
                  {band.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, r) => (
              <tr key={DURATION_BUCKETS[r]!.label}>
                <th scope="row">{DURATION_BUCKETS[r]!.label}</th>
                {row.cells.map((cell, c) => (
                  <td key={COMPLEXITY_BANDS[c]!.label}>
                    {cell.length > 0 && (
                      <ul>
                        {cell.map((recipe) => (
                          <li key={recipe.id}>
                            <MatrixLink recipe={recipe} timeField={timeField} />
                          </li>
                        ))}
                      </ul>
                    )}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {unplaced.length > 0 && <UnplacedList unplaced={unplaced} timeLabel={time.axis} />}
    </>
  );
}

function MatrixLink({ recipe, timeField }: { recipe: RecipeSummaryOut; timeField: TimeField }) {
  // The cell only shows the band; the exact values go in the accessible name (no title: it would repeat them).
  const details = `complexity ${recipe.complexity}, ${TIME_LABELS[timeField].short} ${formatDuration(recipe[timeField] ?? 0)}`;
  return (
    <Link to={`/recipes/${recipe.id}`}>
      {recipe.title}
      <span className="sr-only">, {details}</span>
    </Link>
  );
}

function UnplacedList({ unplaced, timeLabel }: { unplaced: Unplaced[]; timeLabel: string }) {
  return (
    <section className="matrix-unplaced" aria-labelledby="matrix-unplaced-heading">
      <h2 id="matrix-unplaced-heading">Not rated or no time</h2>
      <p className="muted">
        These recipes need a complexity or a {timeLabel.toLowerCase()} to go on the grid.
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
