import { useLayoutEffect, useRef, useState, type RefObject } from 'react';
import {
  useGetDerivedTagGuide,
  useListCategories,
  useListIngredients,
  useListTags,
} from '../api/generated/recipeasy';
import { MenuButton } from '../recipe/Menu';
import { Combobox } from './Combobox';
import type { ComboOption } from './combo';
import {
  BEST_CASE,
  COMPLEXITY_OPTIONS,
  FILTER_KINDS,
  focusAddFilter,
  limitText,
  MINUTE_OPTIONS,
  valuesOf,
  withFilter,
  withoutFilter,
  type FilterKind,
  type Source,
} from './filters';
import { categoryPaths } from './results';
import { isDerivedKey, MAX_VALUES, type SearchState } from './searchState';

interface SearchFiltersProps {
  ref: RefObject<HTMLDivElement | null>;
  state: SearchState;
  onChange: (change: Partial<SearchState>) => void;
  onClear: () => void;
}

/**
 * The search's filters, one row each ("Without · Hazelnut · ✕"), and the button that adds one more:
 * what kind, then which. Each change goes straight to the address, and so to the search.
 */
export function SearchFilters({ ref, state, onChange, onClear }: SearchFiltersProps) {
  const [picking, setPicking] = useState<FilterKind | null>(null);
  const [announcement, setAnnouncement] = useState('');
  // Choosing is over, so its box is gone and the button is back: focus goes to it as it appears.
  const backToButton = useRef(false);
  useLayoutEffect(() => {
    if (!backToButton.current) return;
    backToButton.current = false;
    focusAddFilter(ref);
  }, [picking, ref]);

  const rows = FILTER_KINDS.flatMap((kind) =>
    valuesOf(state, kind).map((value) => ({ kind, value })),
  );
  const lists = useLists(
    new Set([...rows.map((row) => row.kind.source), ...(picking === null ? [] : [picking.source])]),
  );

  /** A filter as its row reads: "Without Hazelnut". */
  const words = ({ kind, value }: Row) => `${kind.reads} ${lists.nameOf(kind.source, value)}`;

  /** A remove button's name: by its place too while the value has no name, as two may read alike. */
  const removeLabel = (row: Row, index: number) =>
    lists.isNamed(row.kind.source, row.value)
      ? `Remove filter: ${words(row)}`
      : `Remove filter ${index + 1} of ${rows.length}: ${words(row)}`;

  function stopPicking() {
    backToButton.current = true;
    setPicking(null);
  }

  function add(kind: FilterKind, option: ComboOption) {
    onChange(withFilter(state, kind, option.id));
    setAnnouncement(`Added: ${words({ kind, value: option.id })}.`);
    stopPicking();
  }

  function remove(row: Row, button: HTMLButtonElement) {
    // Before the row goes: to the next one's button, else the one before, else where one is added.
    const item = button.closest('li');
    const neighbour = item?.nextElementSibling ?? item?.previousElementSibling;
    if (neighbour) neighbour.querySelector('button')?.focus();
    else focusAddFilter(ref);
    onChange(withoutFilter(state, row.kind, row.value));
    setAnnouncement(`Removed: ${words(row)}.`);
  }

  return (
    <div ref={ref} className="search-filters">
      {rows.length > 0 && (
        <ul className="filter-rows" aria-label="Filters">
          {rows.map((row, index) => (
            <li key={`${row.kind.id} ${row.value}`}>
              <span className="filter-text">
                <span className="filter-reads">{row.kind.reads}</span>{' '}
                <bdi>{lists.nameOf(row.kind.source, row.value)}</bdi>
              </span>
              <button
                type="button"
                className="filter-remove"
                aria-label={removeLabel(row, index)}
                onClick={(event) => remove(row, event.currentTarget)}
              >
                <span aria-hidden="true">×</span>
              </button>
            </li>
          ))}
        </ul>
      )}
      {/* Whatever the search finds, even nothing, a diet filter never stands unqualified. */}
      {state.derived.length > 0 && <p className="muted filter-note">{BEST_CASE}</p>}
      {/* With every asterisk on screen; the box that chooses a diet says it itself. */}
      {lists.sourcingNote !== null &&
        state.derived.some((key) => lists.sourced.has(key)) &&
        picking?.source !== 'diet' && <p className="muted filter-note">* {lists.sourcingNote}</p>}
      {picking === null ? (
        <div className="add-filter">
          <MenuButton
            label="Add a filter"
            items={FILTER_KINDS.map((kind) => ({
              key: kind.id,
              label: kind.menu ?? `${kind.name}…`,
              onSelect: () => setPicking(kind),
            }))}
          >
            Add a filter
          </MenuButton>
          {rows.length > 0 && (
            <button type="button" className="text-button" onClick={onClear}>
              Clear filters
            </button>
          )}
        </div>
      ) : (
        <Combobox
          key={picking.id}
          label={picking.name}
          {...lists.offer(picking, state)}
          short={['diet', 'minutes', 'complexity'].includes(picking.source)}
          onPick={(option) => add(picking, option)}
          onCancel={stopPicking}
        />
      )}
      <p className="sr-only" aria-live="polite">
        {announcement}
      </p>
    </div>
  );
}

interface Row {
  kind: FilterKind;
  value: string;
}

interface List {
  options: ComboOption[];
  /** Why it has no options, when it has none. */
  empty: string;
  status: 'pending' | 'error' | 'success';
  /** What to call a value it does not hold. */
  gone: string;
}

/** The lists filters are named and chosen from; only those in `used` are asked for. */
function useLists(used: ReadonlySet<Source>) {
  const guide = useGetDerivedTagGuide({ query: { enabled: used.has('diet') } });
  const tags = useListTags({ query: { enabled: used.has('tags') } });
  const ingredients = useListIngredients({ query: { enabled: used.has('ingredients') } });
  const categories = useListCategories({ query: { enabled: used.has('categories') } });

  const byLabel = (a: ComboOption, b: ComboOption) => a.label.localeCompare(b.label);
  const lists: Record<Source, List> = {
    diet: {
      // Only keys the search takes: one it doesn't would make the whole search fail.
      options: (guide.data?.tags ?? [])
        .filter((tag) => isDerivedKey(tag.key))
        .map((tag) => ({
          id: tag.key,
          label: tag.assumes_sourcing ? `${tag.label}*` : tag.label,
        })),
      empty: emptyReason(guide.status, 'diet and allergen tags', 'No diet tags.'),
      status: guide.status,
      gone: 'An unknown tag',
    },
    tags: {
      options: (tags.data ?? []).map((tag) => ({ id: tag.id, label: tag.name })).sort(byLabel),
      empty: emptyReason(tags.status, 'tags', 'No recipe has a tag yet.'),
      status: tags.status,
      gone: 'A deleted tag',
    },
    ingredients: {
      options: (ingredients.data ?? [])
        .map(({ id, name, aliases }) => ({ id, label: name, names: aliases }))
        .sort(byLabel),
      empty: emptyReason(ingredients.status, 'ingredients', 'No ingredients yet.'),
      status: ingredients.status,
      gone: 'An ingredient no longer listed',
    },
    categories: {
      options: categoryPaths(categories.data ?? []),
      empty: emptyReason(categories.status, 'categories', 'No kinds of ingredient yet.'),
      status: categories.status,
      gone: 'A deleted category',
    },
    minutes: { options: MINUTE_OPTIONS, empty: '', status: 'success', gone: '' },
    complexity: { options: COMPLEXITY_OPTIONS, empty: '', status: 'success', gone: '' },
  };
  const sourcingNote = guide.data?.sourcing_note ?? null;

  return {
    sourcingNote,
    /** The diet tags that also assume suitably sourced ingredients. */
    sourced: new Set(
      (guide.data?.tags ?? []).filter((tag) => tag.assumes_sourcing).map((tag) => tag.key),
    ),
    /** Whether a value has a name of its own to show. */
    isNamed(source: Source, value: string): boolean {
      return (
        source === 'minutes' ||
        source === 'complexity' ||
        lists[source].options.some((option) => option.id === value)
      );
    },
    /** A value's name, or plain words for one that is gone, still loading or could not be loaded. */
    nameOf(source: Source, value: string): string {
      // The address may hold a limit the list does not offer.
      if (source === 'minutes' || source === 'complexity') return limitText(source, value);
      const { options, status, gone } = lists[source];
      const name = options.find((option) => option.id === value)?.label;
      if (name !== undefined) return name;
      return { pending: '(name loading)', error: '(name not loaded)', success: gone }[status];
    },
    /** What a kind offers now: nothing the search already asks for, with or without. */
    offer(kind: FilterKind, state: SearchState) {
      const { options, empty } = lists[kind.source];
      // A time is taken for its own limit alone: work and total may be the same.
      const taken = new Set(
        FILTER_KINDS.filter((other) =>
          kind.source === 'minutes' ? other === kind : other.source === kind.source,
        ).flatMap((other) => valuesOf(state, other)),
      );
      const full = valuesOf(state, kind).length >= MAX_VALUES;
      return {
        options: full ? [] : options.filter((option) => !taken.has(option.id)),
        emptyReason:
          options.length === 0
            ? empty
            : full
              ? `At most ${MAX_VALUES} can be chosen.`
              : 'Nothing left to choose.',
        hint:
          kind.source === 'diet' && sourcingNote !== null
            ? `${kind.hint} * ${sourcingNote}`
            : kind.hint,
      };
    },
  };
}

function emptyReason(status: List['status'], what: string, none: string): string {
  return { pending: 'Loading…', error: `Could not load ${what}.`, success: none }[status];
}
