import { useEffect, useState } from 'react';
import type { LineItem } from './draft';

/** How the form searches the catalogue and adds to it; the page supplies these, the form never fetches. */
export interface Catalogue {
  /** Ingredients (and recipes, for sub-recipe lines) matching what was typed. */
  search: (query: string) => Promise<LineItem[]>;
  /** Add an ingredient by name; rejects with the server's error (409 when the name is taken). */
  createIngredient: (name: string) => Promise<LineItem>;
}

/** How long typing must pause before the catalogue is searched. */
export const SEARCH_DELAY_MS = 250;

interface IngredientPickerProps {
  id: string;
  /** Names the line in labels: "line 2". */
  lineLabel: string;
  value: LineItem | null;
  onChange: (item: LineItem) => void;
  catalogue: Catalogue;
  invalid?: boolean;
  describedBy?: string;
}

type Results =
  | { state: 'idle' }
  | { state: 'searching' }
  | { state: 'done'; items: LineItem[] }
  | { state: 'failed' };

/**
 * Pick what a line uses: type to search the catalogue (after a short pause), choose a match, or
 * create the typed name as a new ingredient. Results are plain buttons, so it works by keyboard.
 */
export function IngredientPicker({
  id,
  lineLabel,
  value,
  onChange,
  catalogue,
  invalid = false,
  describedBy,
}: IngredientPickerProps) {
  const [editing, setEditing] = useState(value === null);
  const [query, setQuery] = useState('');
  const [results, setResults] = useState<Results>({ state: 'idle' });
  const [createError, setCreateError] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const trimmed = query.trim();

  useEffect(() => {
    if (!editing || trimmed === '') return;
    let current = true;
    const timer = setTimeout(() => {
      setResults({ state: 'searching' });
      catalogue.search(trimmed).then(
        (items) => current && setResults({ state: 'done', items }),
        () => current && setResults({ state: 'failed' }),
      );
    }, SEARCH_DELAY_MS);
    // A newer query supersedes this one: its timer is cancelled and a late answer ignored.
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [catalogue, editing, trimmed]);

  const choose = (item: LineItem) => {
    onChange(item);
    setEditing(false);
    setQuery('');
    setResults({ state: 'idle' });
    setCreateError(null);
  };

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

  if (!editing && value !== null) {
    return (
      <span className="picked">
        <span id={id} className="picked-name">
          {value.name}
          {value.kind === 'recipe' && <span className="muted"> (recipe)</span>}
        </span>
        <button
          type="button"
          className="link-button"
          aria-label={`Change the ingredient of ${lineLabel}`}
          onClick={() => setEditing(true)}
        >
          Change
        </button>
      </span>
    );
  }

  const items = results.state === 'done' && trimmed !== '' ? results.items : [];
  const exact = items.some((item) => item.kind === 'ingredient' && sameName(item.name, trimmed));
  const listId = `${id}-results`;
  return (
    <span className="ingredient-picker">
      <input
        id={id}
        type="search"
        autoComplete="off"
        placeholder="Search ingredients"
        value={query}
        aria-invalid={invalid || undefined}
        aria-describedby={describedBy}
        aria-controls={listId}
        onChange={(event) => setQuery(event.target.value)}
      />
      {value !== null && (
        <button type="button" className="link-button" onClick={() => setEditing(false)}>
          Keep {value.name}
        </button>
      )}
      <span role="status" className="sr-only">
        {results.state === 'searching'
          ? 'Searching…'
          : results.state === 'done' && trimmed !== ''
            ? `${items.length} found`
            : ''}
      </span>
      {trimmed !== '' && (
        <ul id={listId} className="picker-results" aria-label={`Matches for ${lineLabel}`}>
          {items.map((item) => (
            <li key={`${item.kind}-${item.id}`}>
              <button type="button" onClick={() => choose(item)}>
                {item.name}
                {item.kind === 'recipe' && <span className="muted"> (recipe)</span>}
              </button>
            </li>
          ))}
          {results.state === 'failed' && <li className="error">Could not search the catalogue.</li>}
          {!exact && (
            <li>
              <button type="button" className="create" disabled={creating} onClick={create}>
                Create “{trimmed}” as a new ingredient
              </button>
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

const sameName = (a: string, b: string) => a.trim().toLowerCase() === b.trim().toLowerCase();

function createFailure(error: unknown): string {
  const { status, info } = (error ?? {}) as { status?: number; info?: { detail?: unknown } };
  if (status === 409 && typeof info?.detail === 'string')
    return `Could not create it: ${info.detail}`;
  return 'Could not create the ingredient. Try again.';
}
