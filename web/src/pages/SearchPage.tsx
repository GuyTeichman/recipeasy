import { keepPreviousData, type UseQueryResult } from '@tanstack/react-query';
import { useEffect, useId, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router';
import {
  useGetDerivedTagGuide,
  useSearchRecipes,
  type SearchRecipesQueryError,
} from '../api/generated/recipeasy';
import type { DerivedTagGuideOut, SearchHitOut } from '../api/generated/recipeasy.schemas';
import { useOffline } from '../offline/connection';
import { EditLink } from '../offline/OfflineParts';
import { formatDuration } from '../recipe/format';
import { DerivedTags } from '../search/DerivedTags';
import { groupHits } from '../search/results';
import { SearchFilters } from '../search/SearchFilters';
import {
  activeFilterCount,
  EMPTY_SEARCH,
  MAX_QUERY,
  readSearchState,
  toQueryParams,
  writeSearchState,
  type SearchState,
} from '../search/searchState';
import { isolated } from '../text';

/** How long typing must pause before the words are searched. */
export const SEARCH_DELAY_MS = 300;

/**
 * Search every recipe and variant by words and filters. The whole search lives in the address, so
 * it can be bookmarked and the back button steps back through the filters.
 */
export function SearchPage() {
  const [params, setParams] = useSearchParams();
  const state = useMemo(() => readSearchState(params), [params]);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const filtersId = useId();

  // What is typed, ahead of the address until typing pauses. When the address changes from
  // elsewhere (back, a link), the box follows it.
  const [text, setText] = useState(state.q);
  const [addressQ, setAddressQ] = useState(state.q);
  // The words this page last wrote itself: when they reach the address, the box already holds
  // them (and maybe a keystroke typed since), so it must not be reset to them.
  const [writtenQ, setWrittenQ] = useState<string | null>(null);
  if (addressQ !== state.q) {
    setAddressQ(state.q);
    if (state.q !== writtenQ) setText(state.q);
    setWrittenQ(null);
  }

  useEffect(() => {
    const next = writeSearchState({ ...state, q: text });
    if (next.toString() === writeSearchState(state).toString()) return;
    // Typing replaces the entry rather than adding one per pause, so back leaves the search.
    const timer = setTimeout(() => {
      setWrittenQ(readSearchState(next).q);
      setParams(next, { replace: true });
    }, SEARCH_DELAY_MS);
    return () => clearTimeout(timer);
  }, [text, state, setParams]);

  /** A filter change adds a history entry, so back undoes it. Words typed so far go with it. */
  function update(change: Partial<SearchState>) {
    setParams(writeSearchState({ ...state, q: text, ...change }));
  }

  const search = useSearchRecipes(toQueryParams(state), {
    query: { placeholderData: keepPreviousData },
  });
  const guide = useGetDerivedTagGuide();
  const filterCount = activeFilterCount(state);
  const searchBoxId = useId();

  return (
    <>
      <div className="page-heading">
        <h1>Search</h1>
        <Link to="/">All recipes</Link>
      </div>
      <form
        role="search"
        className="search-form"
        onSubmit={(event) => {
          event.preventDefault();
          setParams(writeSearchState({ ...state, q: text }), { replace: true });
        }}
      >
        <label htmlFor={searchBoxId} className="sr-only">
          Search recipes
        </label>
        <input
          id={searchBoxId}
          type="search"
          dir="auto"
          className="search-box"
          placeholder="Search recipes, ingredients, steps…"
          value={text}
          maxLength={MAX_QUERY}
          enterKeyHint="search"
          onChange={(event) => setText(event.target.value)}
        />
        <button
          type="button"
          className="button-link"
          aria-expanded={filtersOpen}
          aria-controls={filtersId}
          onClick={() => setFiltersOpen((open) => !open)}
        >
          Filters{filterCount > 0 && ` (${filterCount})`}
        </button>
      </form>
      <div id={filtersId} hidden={!filtersOpen}>
        {filtersOpen && <SearchFilters state={state} onChange={update} />}
      </div>
      <div className="search-options">
        <label className="check">
          <input
            type="checkbox"
            checked={state.group}
            onChange={(event) => update({ group: event.target.checked })}
          />
          Group variants under their recipe
        </label>
        {filterCount > 0 && (
          <button
            type="button"
            className="button-link"
            onClick={() => update({ ...EMPTY_SEARCH, q: text, group: state.group })}
          >
            Clear filters
          </button>
        )}
      </div>
      <Results
        search={search}
        guide={guide}
        state={state}
        onClearFilters={() => update({ ...EMPTY_SEARCH, q: text, group: state.group })}
      />
    </>
  );
}

function Results({
  search,
  guide,
  state,
  onClearFilters,
}: {
  search: UseQueryResult<SearchHitOut[], SearchRecipesQueryError>;
  guide: UseQueryResult<DerivedTagGuideOut>;
  state: SearchState;
  onClearFilters: () => void;
}) {
  const offline = useOffline();
  if (search.isPending) return <p role="status">Searching…</p>;
  if (search.isError) {
    if (search.error.status === 422)
      return (
        <div role="alert" className="inline-error">
          <p>A filter names a tag, ingredient or category that no longer exists.</p>
          <button type="button" className="button-link" onClick={onClearFilters}>
            Clear filters
          </button>
        </div>
      );
    return (
      <div role="alert" className="inline-error">
        <p>
          {offline
            ? 'Search needs a connection.'
            : 'Could not search. Check that the server is running, then try again.'}
        </p>
        <button type="button" className="button-link" onClick={() => void search.refetch()}>
          Try again
        </button>
      </div>
    );
  }
  const hits = search.data;
  const searched = state.q.trim() !== '' || activeFilterCount(state) > 0;
  if (hits.length === 0) {
    return searched ? (
      <p role="status">No recipe matches. Try fewer words or filters.</p>
    ) : (
      <p role="status">
        No recipes yet.{' '}
        <EditLink to="/recipes/new" draftable>
          Add one
        </EditLink>
        .
      </p>
    );
  }
  const showsDerived = hits.some((hit) => hit.derived_tags !== null);
  // Derived tags show only beside the disclaimer, so both hang on one condition: a guide that
  // loaded and is not in error. A failed refetch keeps stale data, which must not show alone.
  const guideData = guide.isSuccess ? guide.data : undefined;
  const sourcing = hits.some((hit) =>
    hit.derived_tags?.tags.some(
      (tag) =>
        tag.value === 'yes' && guideData?.tags.find((t) => t.key === tag.key)?.assumes_sourcing,
    ),
  );
  return (
    <>
      <p role="status" className="muted search-count">
        {search.isFetching
          ? 'Searching…'
          : hits.length === 1
            ? '1 match'
            : `${hits.length} matches`}
      </p>
      {showsDerived &&
        (guideData !== undefined ? (
          <p className="derived-disclaimer">
            {guideData.disclaimer}
            {sourcing && (
              <>
                <br />* {guideData.sourcing_note}
              </>
            )}
          </p>
        ) : guide.isError ? (
          <p role="alert" className="error">
            Diet and allergen tags could not be loaded, so they are not shown.
          </p>
        ) : null)}
      {state.group ? (
        <GroupedResults hits={hits} guide={guideData} />
      ) : (
        <ul className="result-list">
          {hits.map((hit) => (
            <li key={hit.variant_id ?? hit.recipe_id}>
              <ResultCard hit={hit} guide={guideData} />
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

function GroupedResults({ hits, guide }: { hits: SearchHitOut[]; guide?: DerivedTagGuideOut }) {
  return (
    <ul className="result-list grouped">
      {groupHits(hits).map((group) => (
        <li key={group.recipeId} className="result-group">
          {group.base ? (
            <ResultCard hit={group.base} guide={guide} />
          ) : (
            <p className="result-group-base">
              <Link to={`/recipes/${group.recipeId}`} dir="auto">
                {group.title}
              </Link>{' '}
              <span className="muted">(the recipe itself doesn&rsquo;t match)</span>
            </p>
          )}
          {group.variants.length > 0 && (
            <ul className="result-variants" aria-label={`Matching variants of ${group.title}`}>
              {group.variants.map((hit) => (
                <li key={hit.variant_id}>
                  <ResultCard hit={hit} guide={guide} />
                </li>
              ))}
            </ul>
          )}
        </li>
      ))}
    </ul>
  );
}

const PROBLEMS = {
  unreadable: 'Saved by a newer version of Recipeasy, so only its name is searched.',
  unresolvable: 'Too large or too deeply nested to work out, so only its name is searched.',
} as const;

/** One hit: its name, links, times and tags. Recipe text is shown as text, never as markup. */
function ResultCard({ hit, guide }: { hit: SearchHitOut; guide?: DerivedTagGuideOut }) {
  const isVariant = hit.variant_id !== null;
  const href = isVariant
    ? `/recipes/${hit.recipe_id}/variants/${hit.variant_id}`
    : `/recipes/${hit.recipe_id}`;
  const facts = [
    hit.work_time_s !== null ? `Work ${formatDuration(hit.work_time_s)}` : null,
    hit.total_time_s !== null ? `Total ${formatDuration(hit.total_time_s)}` : null,
    hit.complexity !== null ? `Complexity ${hit.complexity}/10` : null,
  ].filter((fact) => fact !== null);
  return (
    <article className="result-card">
      <h2 className="result-title" dir="auto">
        <Link to={href}>{isVariant ? (hit.variant_name ?? 'Unnamed variant') : hit.title}</Link>
      </h2>
      {isVariant && (
        <p className="result-variant-of">
          Variant of{' '}
          <Link to={`/recipes/${hit.recipe_id}`} dir="auto">
            {hit.title}
          </Link>
        </p>
      )}
      {hit.matched_alias !== null && (
        <p className="muted result-alias">Also known as {isolated(hit.matched_alias)}</p>
      )}
      {hit.problem !== null && PROBLEMS[hit.problem] !== undefined && (
        <p className="field-note">{PROBLEMS[hit.problem]}</p>
      )}
      {facts.length > 0 && <p className="muted result-facts">{facts.join(' · ')}</p>}
      {hit.tags.length > 0 && (
        <ul className="tags result-tags" aria-label="Tags">
          {hit.tags.map((tag) => (
            <li key={tag.id} dir="auto">
              {tag.name}
            </li>
          ))}
        </ul>
      )}
      {guide !== undefined && <DerivedTags derived={hit.derived_tags} guide={guide} />}
    </article>
  );
}
