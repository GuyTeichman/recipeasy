import { type KeyboardEvent, useEffect, useLayoutEffect, useRef, useState } from 'react';
import type { LineItem } from './draft';
import { createFailure } from './createFailure';
import { nameKey } from './names';
import { isolated } from '../text';

/** A search match: what a line can use, with an ingredient's other names or a recipe's variant's name. */
export interface SearchResult extends LineItem {
  aliases?: string[];
  /** The name of the variant `variantId` is: `name` is its base recipe's. */
  variantName?: string;
  /** The other name it was found by, where its own name is not as close to what was typed. */
  matchedAlias?: string;
}

/** How the form searches the catalogue and adds to it; the page supplies these, the form never fetches. */
export interface Catalogue {
  /** Ingredients (and recipes and their variants, for sub-recipe lines) matching what was typed, by name or alias. */
  search: (query: string) => Promise<SearchResult[]>;
  /** Add an ingredient by name; rejects with the server's error (409 when the name is taken). */
  createIngredient: (name: string) => Promise<LineItem>;
  /** Whether `search` offers recipes' variants: a recipe picked without one is then the recipe itself. */
  offersVariants?: boolean;
}

/** How long typing must pause before the catalogue is searched. */
export const SEARCH_DELAY_MS = 250;

interface IngredientPickerProps {
  id: string;
  /** The id of the element that labels the picker ("Ingredient"). */
  labelledBy: string;
  /** Names the line in labels: "line 2". */
  lineLabel: string;
  value: LineItem | null;
  onChange: (item: LineItem) => void;
  catalogue: Catalogue;
  invalid?: boolean;
  describedBy?: string;
  /** What the box starts with, searched at once: a pasted line's proposed name (#426). */
  initialQuery?: string;
}

type Results =
  | { state: 'idle' }
  | { state: 'searching' }
  | { state: 'done'; query: string; items: SearchResult[] }
  | { state: 'failed'; query: string };

/**
 * Pick what a line uses: type to search the catalogue (after a short pause), choose a match, or
 * create the typed name as a new ingredient. A combobox: focus stays in the box while the arrow keys
 * go through the matches, and Enter picks the one marked, at first the best match. Creating is never
 * marked by itself, so a mistyped name and Enter add nothing to the catalogue.
 */
export function IngredientPicker({
  id,
  labelledBy,
  lineLabel,
  value,
  onChange,
  catalogue,
  invalid = false,
  describedBy,
  initialQuery = '',
}: IngredientPickerProps) {
  const [editing, setEditing] = useState(value === null);
  const [query, setQuery] = useState(value === null ? initialQuery : '');
  const [results, setResults] = useState<Results>({ state: 'idle' });
  const [createError, setCreateError] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  // Where focus goes after the next render: the input after "Change", the Change button after a pick.
  const focusNext = useRef<'input' | 'change' | null>(null);
  const wrapperRef = useRef<HTMLSpanElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const changeRef = useRef<HTMLButtonElement>(null);
  const listRef = useRef<HTMLUListElement>(null);
  // The match the arrow keys are on, for the search they were used in; null until then: the best one.
  const [moved, setMoved] = useState<{ query: string; index: number } | null>(null);
  // Closed by Escape or Tab, or a click elsewhere, until the box is used again.
  const [closed, setClosed] = useState(false);
  const trimmed = query.trim();

  // Picked from outside the picker (an import's candidate): show the pick, not a half-typed search.
  const [shown, setShown] = useState(value);
  if (value !== shown) {
    setShown(value);
    if (value !== null && editing) {
      setEditing(false);
      setQuery('');
      setResults({ state: 'idle' });
      setCreateError(null);
    }
  }

  // A layout effect, so it runs with the render that shows the target. A plain effect left over from the render before
  // could run after the pick and clear `focusNext` while the Change button is not there yet.
  useLayoutEffect(() => {
    if (focusNext.current === null) return;
    (focusNext.current === 'input' ? inputRef : changeRef).current?.focus();
    focusNext.current = null;
  });

  useEffect(() => {
    if (!editing || trimmed === '') return;
    let current = true;
    const timer = setTimeout(() => {
      setResults({ state: 'searching' });
      catalogue.search(trimmed).then(
        (items) => current && setResults({ state: 'done', query: trimmed, items }),
        () => current && setResults({ state: 'failed', query: trimmed }),
      );
    }, SEARCH_DELAY_MS);
    // A newer query supersedes this one: its timer is cancelled and a late answer ignored.
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [catalogue, editing, trimmed]);

  // Left by mouse or touch: closed once the click is done. On the blur before it, the matches going
  // would move what is under them away from the pointer, and the click would miss it.
  const searching = editing && trimmed !== '';
  useEffect(() => {
    if (!searching) return;
    // A box that starts with a name (#426) is drawn by a click elsewhere ("Add these lines"), and React
    // may run this while that click still bubbles: a click from before the listener closes nothing.
    const since = performance.now();
    const onClick = (event: MouseEvent) => {
      if (event.timeStamp < since) return;
      if (!wrapperRef.current?.contains(event.target as Node)) setClosed(true);
    };
    document.addEventListener('click', onClick);
    return () => document.removeEventListener('click', onClick);
  }, [searching]);

  const stopEditing = () => {
    setEditing(false);
    setQuery('');
    setResults({ state: 'idle' });
    setCreateError(null);
    setMoved(null);
    setClosed(false);
    focusNext.current = 'change';
  };

  const choose = (item: LineItem) => {
    onChange(item);
    stopEditing();
  };

  /** Choose a match: the line's item only, without what the search said of it. */
  const chooseMatch = ({
    aliases: _aliases,
    variantName: _variantName,
    matchedAlias: _matchedAlias,
    ...item
  }: SearchResult) => choose(item);

  const create = async () => {
    setCreating(true);
    setCreateError(null);
    try {
      choose(await catalogue.createIngredient(trimmed));
    } catch (error) {
      setCreateError(createFailure(error));
    } finally {
      setCreating(false);
    }
  };

  // Results answer the query typed now only once the search for it is back; until then nothing is
  // offered, so "Create" never appears for a name the catalogue may already have.
  const settled =
    (results.state === 'done' || results.state === 'failed') && results.query === trimmed;
  const items = settled && results.state === 'done' ? results.items : [];
  const key = nameKey(trimmed);
  const exact = items.some(
    (item) =>
      item.kind === 'ingredient' &&
      [item.name, ...(item.aliases ?? [])].some((n) => nameKey(n) === key),
  );
  const listId = `${id}-results`;
  const showList = trimmed !== '' && settled && !closed;
  const optionCount = items.length + (exact ? 0 : 1);
  const active = !showList
    ? -1
    : moved?.query === trimmed
      ? moved.index
      : items.length > 0
        ? 0
        : -1;
  const optionId = (index: number) => `${listId}-${index}`;

  // The marked match is scrolled to in the list, and the list, as it opens, clear of the Save bar.
  useEffect(() => {
    if (!showList) return;
    listRef.current?.scrollIntoView?.({ block: 'nearest' });
  }, [showList, trimmed]);
  useEffect(() => {
    if (moved !== null)
      listRef.current?.querySelector('[aria-selected="true"]')?.scrollIntoView?.({
        block: 'nearest',
      });
  }, [moved]);

  const onKeyDown = (event: KeyboardEvent) => {
    if (event.nativeEvent.isComposing) return;
    switch (event.key) {
      case 'ArrowDown':
      case 'ArrowUp': {
        event.preventDefault();
        if (closed) setClosed(false);
        if (!showList || optionCount === 0) return;
        const to = event.key === 'ArrowDown' ? active + 1 : active - 1;
        setMoved({ query: trimmed, index: to < 0 ? optionCount - 1 : to % optionCount });
        return;
      }
      case 'Enter':
        event.preventDefault(); // here it picks, and never saves the form
        if (active === -1) return;
        if (active < items.length) chooseMatch(items[active]!);
        else if (!creating) void create();
        return;
      case 'Escape':
        event.preventDefault();
        if (showList) setClosed(true);
        else if (value !== null) stopEditing();
        return;
      case 'Tab':
        setClosed(true);
    }
  };

  if (!editing && value !== null) {
    return (
      <span className="picked" role="group" aria-labelledby={labelledBy}>
        <button
          ref={changeRef}
          id={id}
          type="button"
          className="picked-name"
          aria-label={`Change the ingredient of ${lineLabel}: ${value.name}`}
          onClick={() => {
            setEditing(true);
            focusNext.current = 'input';
          }}
        >
          {/* One child: the button is a flex box, which drops the spaces between its children. */}
          <span>
            <bdi>{value.name}</bdi>
            {value.kind === 'recipe' && <span className="muted"> (recipe)</span>}
          </span>
        </button>
      </span>
    );
  }

  return (
    <span ref={wrapperRef} className="ingredient-picker">
      <input
        ref={inputRef}
        id={id}
        type="search"
        role="combobox"
        dir="auto"
        autoComplete="off"
        placeholder="Search ingredients"
        value={query}
        aria-labelledby={labelledBy}
        aria-invalid={invalid || undefined}
        aria-describedby={describedBy}
        aria-autocomplete="list"
        aria-expanded={showList}
        aria-controls={showList ? listId : undefined}
        aria-activedescendant={active === -1 ? undefined : optionId(active)}
        onChange={(event) => {
          setQuery(event.target.value);
          setCreateError(null);
          setMoved(null);
          setClosed(false);
        }}
        onClick={() => setClosed(false)}
        onKeyDown={onKeyDown}
      />
      {value !== null && (
        <button type="button" className="link-button" onClick={stopEditing}>
          {/* One child, as for the matches below: a flex box drops the space between two. */}
          <span>
            Keep <bdi>{value.name}</bdi>
          </span>
        </button>
      )}
      <span role="status" className="sr-only">
        {trimmed === '' ? '' : settled ? `${items.length} found` : 'Searching…'}
      </span>
      {showList && results.state === 'failed' && (
        <span className="picker-failed error">Could not search the catalogue.</span>
      )}
      {showList && optionCount > 0 && (
        <ul
          ref={listRef}
          id={listId}
          role="listbox"
          className="picker-results"
          aria-label={`Matches for ${lineLabel}`}
          // Focus stays in the box, and a phone's keyboard up.
          onMouseDown={(event) => event.preventDefault()}
        >
          {items.map((item, index) => (
            // The keys work from the box (aria-activedescendant), where the focus stays: an option is only clicked.
            // oxlint-disable-next-line jsx-a11y/click-events-have-key-events
            <li
              key={`${item.kind}-${item.id}-${item.variantId ?? ''}`}
              id={optionId(index)}
              role="option"
              aria-selected={index === active}
              onClick={() => chooseMatch(item)}
            >
              {/* One child: the match is a flex box, which drops the spaces between its children. */}
              <span>
                <bdi>{item.name}</bdi>
                {item.variantName !== undefined ? (
                  <>
                    {' '}
                    (<bdi>{item.variantName}</bdi>)
                  </>
                ) : (
                  item.kind === 'recipe' && (
                    <>
                      {' '}
                      <span className="muted">(recipe)</span>
                    </>
                  )
                )}
                {item.matchedAlias !== undefined && (
                  <>
                    {' '}
                    <span className="muted">
                      · also <bdi>{item.matchedAlias}</bdi>
                    </span>
                  </>
                )}
              </span>
            </li>
          ))}
          {!exact && (
            // The keys work from the box (aria-activedescendant), where the focus stays: an option is only clicked.
            // oxlint-disable-next-line jsx-a11y/click-events-have-key-events
            <li
              id={optionId(items.length)}
              role="option"
              aria-selected={active === items.length}
              aria-disabled={creating || undefined}
              className="create"
              onClick={() => !creating && void create()}
            >
              Create “{isolated(trimmed)}” as a new ingredient
            </li>
          )}
        </ul>
      )}
      {createError && (
        <span role="alert" className="field-error">
          {createError}
        </span>
      )}
    </span>
  );
}
