import { keepPreviousData, type UseQueryResult } from '@tanstack/react-query';
import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router';
import { checkServer } from '../api/errors';
import {
  useGetDerivedTagGuide,
  useListAllVariants,
  useSearchRecipes,
  useSuggestSearch,
  type SearchRecipesQueryError,
} from '../api/generated/recipeasy';
import type {
  DerivedTagGuideOut,
  SearchHitOut,
  VariantListEntryOut,
} from '../api/generated/recipeasy.schemas';
import { useOffline } from '../offline/connection';
import { checkLines, containsLine } from '../diet/diet';
import { formatDuration } from '../recipe/format';
import { groupHits, moreVariantsLabel, otherVariants, type HitGroup } from '../search/results';
import { BEST_CASE, focusAddFilter } from '../search/filters';
import { SearchFilters } from '../search/SearchFilters';
import { SearchStart } from '../search/SearchStart';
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

const WORD = /[\p{L}\p{N}\p{Co}]/u;

/**
 * Search every recipe and variant by words and filters. The whole search lives in the address, so
 * it can be bookmarked and the back button steps back through the filters.
 */
export function SearchPage() {
  const [params, setParams] = useSearchParams();
  const state = useMemo(() => readSearchState(params), [params]);
  const filters = useRef<HTMLDivElement>(null);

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

  function clearFilters() {
    // Before the button pressed goes, with the filters it cleared.
    focusAddFilter(filters);
    update({ ...EMPTY_SEARCH, group: state.group, q: text });
  }

  // With no words and no filter, search starts from recent recipes instead of listing them all (#392).
  // Words are letters and digits, as the index cuts them: punctuation alone is no search either.
  const starting = !WORD.test(state.q) && activeFilterCount(state) === 0;
  const search = useSearchRecipes(toQueryParams(state), {
    query: { placeholderData: keepPreviousData, enabled: !starting },
  });
  const guide = useGetDerivedTagGuide();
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
      </form>
      <SearchFilters ref={filters} state={state} onChange={update} onClear={clearFilters} />
      {starting ? (
        <SearchStart />
      ) : (
        <>
          <div className="search-options">
            <label className="check">
              <input
                type="checkbox"
                checked={state.group}
                onChange={(event) => update({ group: event.target.checked })}
              />
              Group variants under their recipe
            </label>
          </div>
          <Results
            search={search}
            guide={guide}
            state={state}
            onClearFilters={clearFilters}
            onSearch={(q) => update({ q })}
          />
        </>
      )}
    </>
  );
}

function Results({
  search,
  guide,
  state,
  onClearFilters,
  onSearch,
}: {
  search: UseQueryResult<SearchHitOut[], SearchRecipesQueryError>;
  guide: UseQueryResult<DerivedTagGuideOut>;
  state: SearchState;
  onClearFilters: () => void;
  onSearch: (q: string) => void;
}) {
  const offline = useOffline();
  // Grouped, each recipe can show its variants the search did not find; ungrouped, none are needed.
  const variants = useListAllVariants({ query: { enabled: state.group, staleTime: 30_000 } });
  if (search.isPending) return <p role="status">Searching…</p>;
  if (search.isError) {
    if (search.error.status === 422)
      return (
        <div role="alert" className="notice notice-error">
          <p>A filter names a tag, ingredient or category that no longer exists.</p>
          <button type="button" className="button" onClick={onClearFilters}>
            Clear filters
          </button>
        </div>
      );
    return (
      <div role="alert" className="notice notice-error">
        <p>{offline ? 'Search needs a connection.' : checkServer('Could not search')}</p>
        <button type="button" className="button" onClick={() => void search.refetch()}>
          Try again
        </button>
      </div>
    );
  }
  const hits = search.data;
  if (hits.length === 0) {
    return (
      <>
        <p role="status">No recipe matches. Try fewer words or filters.</p>
        {WORD.test(state.q) && !search.isPlaceholderData && (
          <DidYouMean state={state} onSearch={onSearch} />
        )}
      </>
    );
  }
  const showsDerived = hits.some((hit) => hit.derived_tags !== null);
  // What the derived tags say shows only beside the caveat, so both hang on one condition: a guide that
  // loaded and is not in error. A failed refetch keeps stale data, which must not show alone.
  const guideData = guide.isSuccess ? guide.data : undefined;
  const groups = state.group ? groupHits(hits) : null;
  // Grouped, a recipe is one entry however many of its variants matched, so the count is of recipes.
  const [count, noun] = groups === null ? [hits.length, 'result'] : [groups.length, 'recipe'];
  return (
    <>
      <h2 className="search-count">
        <span role="status">
          {search.isFetching ? 'Searching…' : count === 1 ? `1 ${noun}` : `${count} ${noun}s`}
        </span>
      </h2>
      {showsDerived &&
        (guideData !== undefined ? (
          // A diet filter already has it, beside the filters.
          state.derived.length === 0 && <p className="muted search-caveat">{BEST_CASE}</p>
        ) : guide.isError ? (
          <p role="alert" className="error">
            Diet and allergen tags could not be loaded, so they are not shown.
          </p>
        ) : null)}
      {groups !== null ? (
        // A list that failed or has not loaded yet only hides the others: the matches stand alone.
        <>
          {variants.isError && (
            <p className="muted">The other variants of these recipes could not be loaded.</p>
          )}
          <GroupedResults
            groups={groups}
            variants={variants.data}
            guide={guideData}
            diets={state.derived}
          />
        </>
      ) : (
        <ul className="result-list">
          {hits.map((hit) => (
            <li key={hit.variant_id ?? hit.recipe_id}>
              <ResultCard hit={hit} guide={guideData} diets={state.derived} />
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

/** Words the library holds, close to those typed, that find something (#392); nothing when there are none. */
function DidYouMean({ state, onSearch }: { state: SearchState; onSearch: (q: string) => void }) {
  const suggestion = useSuggestSearch(toQueryParams(state));
  const query = suggestion.data?.query ?? null;
  if (query === null) return null;
  return (
    <p className="did-you-mean">
      Did you mean{' '}
      <button type="button" className="text-button" dir="auto" onClick={() => onSearch(query)}>
        {query}
      </button>
      ?
    </p>
  );
}

function GroupedResults({
  groups,
  variants,
  guide,
  diets,
}: {
  groups: HitGroup[];
  variants?: VariantListEntryOut[];
  guide?: DerivedTagGuideOut;
  diets: readonly string[];
}) {
  return (
    <ul className="result-list grouped">
      {groups.map((group) => (
        <li key={group.recipeId}>
          <ResultGroup
            group={group}
            others={variants === undefined ? [] : otherVariants(group, variants)}
            guide={guide}
            diets={diets}
          />
        </li>
      ))}
    </ul>
  );
}

/** A recipe, the variants of it that matched, then a control that shows the ones that did not. */
function ResultGroup({
  group,
  others,
  guide,
  diets,
}: {
  group: HitGroup;
  others: VariantListEntryOut[];
  guide?: DerivedTagGuideOut;
  diets: readonly string[];
}) {
  const [open, setOpen] = useState(false);
  const othersId = useId();
  const unread = others.filter((variant) => variant.problem !== null).length;
  return (
    <>
      {group.base ? (
        <ResultCard hit={group.base} guide={guide} diets={diets} />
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
              <ResultCard hit={hit} guide={guide} diets={diets} />
            </li>
          ))}
        </ul>
      )}
      {others.length > 0 && (
        <div className="result-others">
          <button
            type="button"
            className="text-button"
            aria-expanded={open}
            aria-controls={open ? othersId : undefined}
            onClick={() => setOpen(!open)}
          >
            {/* Named for its recipe, so a list of these buttons reads each apart. */}
            <span className="sr-only">{group.title}:</span>{' '}
            {open ? 'Hide the other variants' : moreVariantsLabel(others.length - unread, unread)}
          </button>
          {open && (
            <ul id={othersId} aria-label={`Other variants of ${group.title}`}>
              {others.map((variant) => (
                <li key={variant.id}>
                  <Link to={`/recipes/${group.recipeId}/variants/${variant.id}`} dir="auto">
                    {variant.name}
                  </Link>
                  {variant.problem !== null && (
                    <>
                      {' '}
                      <span className="muted">(couldn&rsquo;t be read)</span>
                    </>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </>
  );
}

const PROBLEMS = {
  unreadable: 'Saved by a newer version of Recipeasy, so only its name is searched.',
  unresolvable: 'Too large or too deeply nested to work out, so only its name is searched.',
} as const;

/** One hit: its name, links, times and tags. Recipe text is shown as text, never as markup. */
function ResultCard({
  hit,
  guide,
  diets,
}: {
  hit: SearchHitOut;
  guide?: DerivedTagGuideOut;
  /** The diet filters on: for each, what its yes rests on (#234). */
  diets: readonly string[];
}) {
  const isVariant = hit.variant_id !== null;
  const href = isVariant
    ? `/recipes/${hit.recipe_id}/variants/${hit.variant_id}`
    : `/recipes/${hit.recipe_id}`;
  const contains = containsLine(hit.derived_tags, guide);
  const checks = checkLines(hit.derived_tags, guide, diets);
  const facts = [
    hit.work_time_s !== null ? `Work ${formatDuration(hit.work_time_s)}` : null,
    hit.total_time_s !== null ? `Total ${formatDuration(hit.total_time_s)}` : null,
    hit.complexity !== null ? `Complexity ${hit.complexity}/10` : null,
  ].filter((fact) => fact !== null);
  return (
    <article className="result-card">
      <h3 className="result-title" dir="auto">
        <Link to={href}>{isVariant ? (hit.variant_name ?? 'Unnamed variant') : hit.title}</Link>
      </h3>
      {isVariant && (
        <p className="result-variant-of">
          Variant of{' '}
          <Link to={`/recipes/${hit.recipe_id}`} dir="auto">
            {hit.title}
          </Link>
        </p>
      )}
      {hit.matched_alias !== null && (
        <p className="muted">Also known as {isolated(hit.matched_alias)}</p>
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
      {contains !== null && <p className="muted result-contains">{contains}</p>}
      {checks.map((line) => (
        <p key={line.key} className="result-check">
          {line.label} · check:{' '}
          {line.items.map((item, i) => (
            <span key={item.ingredientId}>
              {i > 0 && ', '}
              {item.optional && 'optional '}
              <bdi>{item.name}</bdi>
            </span>
          ))}
        </p>
      ))}
    </article>
  );
}
