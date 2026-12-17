import { useId, useState } from 'react';
import {
  useGetDerivedTagGuide,
  useListCategories,
  useListIngredients,
  useListTags,
} from '../api/generated/recipeasy';
import { formatDuration } from '../recipe/format';
import { rank } from '../recipe-form/useCatalogue';
import { categoryPaths, type Choice } from './results';
import type { DerivedKey, SearchState } from './searchState';

type Change = (change: Partial<SearchState>) => void;

/** Every filter a search takes. Each change goes straight to the address (and so to the search). */
export function SearchFilters({ state, onChange }: { state: SearchState; onChange: Change }) {
  return (
    <div className="search-filters">
      <TagFilter state={state} onChange={onChange} />
      <DerivedFilter state={state} onChange={onChange} />
      <IngredientFilter state={state} onChange={onChange} />
      <CategoryFilter state={state} onChange={onChange} />
      <LimitFilter state={state} onChange={onChange} />
    </div>
  );
}

/** One select per item: either way, must have it, or must not; the item's name labels it. */
function WithOrWithout({
  items,
  included,
  excluded,
  words,
  onChange,
}: {
  items: Choice[];
  included: string[];
  excluded: string[];
  words: { with: string; without: string };
  onChange: (included: string[], excluded: string[]) => void;
}) {
  function choose(id: string, choice: string) {
    const otherIncluded = included.filter((other) => other !== id);
    const otherExcluded = excluded.filter((other) => other !== id);
    onChange(
      choice === 'with' ? [...otherIncluded, id] : otherIncluded,
      choice === 'without' ? [...otherExcluded, id] : otherExcluded,
    );
  }
  return (
    <ul className="filter-choices">
      {items.map((item) => (
        <li key={item.id}>
          <label>
            <span className="filter-choice-name">{item.label}</span>
            <select
              value={
                included.includes(item.id) ? 'with' : excluded.includes(item.id) ? 'without' : ''
              }
              onChange={(event) => choose(item.id, event.target.value)}
            >
              <option value="">Either</option>
              <option value="with">{words.with}</option>
              <option value="without">{words.without}</option>
            </select>
          </label>
        </li>
      ))}
    </ul>
  );
}

function TagFilter({ state, onChange }: { state: SearchState; onChange: Change }) {
  const tags = useListTags();
  const items = (tags.data ?? [])
    .map((tag) => ({ id: tag.id, label: tag.name }))
    .sort((a, b) => a.label.localeCompare(b.label));
  return (
    <fieldset className="filter-section">
      <legend>Tags</legend>
      {tags.isPending ? (
        <p role="status">Loading tags…</p>
      ) : tags.isError ? (
        <p role="alert" className="error">
          Could not load tags.
        </p>
      ) : items.length === 0 ? (
        <p className="muted">No recipe has a tag yet.</p>
      ) : (
        <WithOrWithout
          items={items}
          included={state.tags}
          excluded={state.excludeTags}
          words={{ with: 'Has it', without: "Doesn't have it" }}
          onChange={(tags, excludeTags) => onChange({ tags, excludeTags })}
        />
      )}
    </fieldset>
  );
}

function DerivedFilter({ state, onChange }: { state: SearchState; onChange: Change }) {
  const guide = useGetDerivedTagGuide();
  function toggle(key: DerivedKey, on: boolean) {
    const kept = state.derived.filter((other) => other !== key);
    onChange({ derived: on ? [...kept, key] : kept });
  }
  return (
    <fieldset className="filter-section">
      <legend>Diet and allergens</legend>
      {guide.isPending ? (
        <p role="status">Loading diet and allergen tags…</p>
      ) : guide.isError ? (
        <p role="alert" className="error">
          Could not load diet and allergen tags.
        </p>
      ) : (
        <>
          <p className="muted filter-hint">
            Only recipes where each chosen tag reads yes. Unknown never counts as yes.
          </p>
          <div className="filter-checks">
            {guide.data.tags.map((tag) => (
              <label key={tag.key}>
                <input
                  type="checkbox"
                  checked={state.derived.includes(tag.key as DerivedKey)}
                  onChange={(event) => toggle(tag.key as DerivedKey, event.target.checked)}
                />
                {tag.label}
                {tag.assumes_sourcing && '*'}
              </label>
            ))}
          </div>
          <p className="muted filter-hint">* {guide.data.sourcing_note}</p>
          <p className="derived-disclaimer">{guide.data.disclaimer}</p>
        </>
      )}
    </fieldset>
  );
}

function IngredientFilter({ state, onChange }: { state: SearchState; onChange: Change }) {
  const ingredients = useListIngredients();
  const [query, setQuery] = useState('');
  const inputId = useId();
  const chosen = new Set([...state.ingredients, ...state.excludeIngredients]);
  const all = ingredients.data ?? [];
  const names = new Map(all.map((ingredient) => [ingredient.id, ingredient.name]));
  const matches =
    query.trim() === ''
      ? []
      : rank(
          all.filter((ingredient) => !chosen.has(ingredient.id)),
          query,
          (ingredient) => [ingredient.name, ...ingredient.aliases],
          (ingredient) => ingredient.name,
        );

  function add(id: string, way: 'with' | 'without') {
    setQuery('');
    if (way === 'with') onChange({ ingredients: [...state.ingredients, id] });
    else onChange({ excludeIngredients: [...state.excludeIngredients, id] });
  }

  function remove(id: string) {
    onChange({
      ingredients: state.ingredients.filter((other) => other !== id),
      excludeIngredients: state.excludeIngredients.filter((other) => other !== id),
    });
  }

  const nameOf = (id: string) =>
    names.get(id) ?? (ingredients.isPending ? 'Loading…' : 'An ingredient no longer listed');

  return (
    <fieldset className="filter-section">
      <legend>Ingredients</legend>
      <p className="muted filter-hint">
        Anywhere in the recipe, sub-recipes and optional lines too.
      </p>
      <ChosenList
        title="Uses"
        ids={state.ingredients}
        nameOf={nameOf}
        onRemove={remove}
        removeWord="Stop requiring"
      />
      <ChosenList
        title="Doesn't use"
        ids={state.excludeIngredients}
        nameOf={nameOf}
        onRemove={remove}
        removeWord="Stop excluding"
      />
      {ingredients.isError ? (
        <p role="alert" className="error">
          Could not load ingredients.
        </p>
      ) : (
        <>
          <label htmlFor={inputId} className="filter-label">
            Find an ingredient
          </label>
          <input
            id={inputId}
            type="search"
            className="filter-input"
            value={query}
            autoComplete="off"
            onChange={(event) => setQuery(event.target.value)}
          />
          {query.trim() !== '' && matches.length === 0 && !ingredients.isPending && (
            <p className="muted">No ingredient matches.</p>
          )}
          {matches.length > 0 && (
            <ul className="filter-matches" aria-label="Matching ingredients">
              {matches.map((ingredient) => (
                <li key={ingredient.id}>
                  <span className="filter-choice-name">{ingredient.name}</span>
                  <button
                    type="button"
                    className="button-link"
                    aria-label={`Uses ${ingredient.name}`}
                    onClick={() => add(ingredient.id, 'with')}
                  >
                    Uses
                  </button>
                  <button
                    type="button"
                    className="button-link"
                    aria-label={`Doesn't use ${ingredient.name}`}
                    onClick={() => add(ingredient.id, 'without')}
                  >
                    Doesn&rsquo;t use
                  </button>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </fieldset>
  );
}

function ChosenList({
  title,
  ids,
  nameOf,
  onRemove,
  removeWord,
}: {
  title: string;
  ids: string[];
  nameOf: (id: string) => string;
  onRemove: (id: string) => void;
  removeWord: string;
}) {
  if (ids.length === 0) return null;
  return (
    <div className="filter-chosen">
      <span className="filter-label">{title}</span>
      <ul className="chips">
        {ids.map((id) => (
          <li key={id}>
            {nameOf(id)}
            <button
              type="button"
              className="chip-remove"
              aria-label={`${removeWord} ${nameOf(id)}`}
              onClick={() => onRemove(id)}
            >
              ×
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

function CategoryFilter({ state, onChange }: { state: SearchState; onChange: Change }) {
  const categories = useListCategories();
  return (
    <fieldset className="filter-section">
      <legend>Ingredient categories</legend>
      {categories.isPending ? (
        <p role="status">Loading categories…</p>
      ) : categories.isError ? (
        <p role="alert" className="error">
          Could not load categories.
        </p>
      ) : categories.data.length === 0 ? (
        <p className="muted">No ingredient categories yet.</p>
      ) : (
        <>
          <p className="muted filter-hint">A category includes every category under it.</p>
          <WithOrWithout
            items={categoryPaths(categories.data)}
            included={state.categories}
            excluded={state.excludeCategories}
            words={{ with: 'Uses some', without: 'Uses none' }}
            onChange={(categories, excludeCategories) =>
              onChange({ categories, excludeCategories })
            }
          />
        </>
      )}
    </fieldset>
  );
}

/** Time limits offered, in minutes. A bookmarked limit not among them is offered too. */
const TIME_LIMITS = [10, 15, 20, 30, 45, 60, 90, 120, 180, 240, 360, 480, 720, 1440, 2880];

function TimeLimit({
  label,
  value,
  onChange,
}: {
  label: string;
  value: number | null;
  onChange: (value: number | null) => void;
}) {
  const options =
    value === null || TIME_LIMITS.includes(value)
      ? TIME_LIMITS
      : [...TIME_LIMITS, value].sort((a, b) => a - b);
  return (
    <label className="filter-limit">
      <span className="filter-label">{label}</span>
      <select
        value={value === null ? '' : String(value)}
        onChange={(event) =>
          onChange(event.target.value === '' ? null : Number(event.target.value))
        }
      >
        <option value="">Any</option>
        {options.map((minutes) => (
          <option key={minutes} value={minutes}>
            At most {formatDuration(minutes * 60)}
          </option>
        ))}
      </select>
    </label>
  );
}

function LimitFilter({ state, onChange }: { state: SearchState; onChange: Change }) {
  return (
    <fieldset className="filter-section">
      <legend>Time and complexity</legend>
      <p className="muted filter-hint">A recipe without the value recorded is left out.</p>
      <div className="filter-limits">
        <TimeLimit
          label="Work time"
          value={state.maxWorkMin}
          onChange={(maxWorkMin) => onChange({ maxWorkMin })}
        />
        <TimeLimit
          label="Total time"
          value={state.maxTotalMin}
          onChange={(maxTotalMin) => onChange({ maxTotalMin })}
        />
        <label className="filter-limit">
          <span className="filter-label">Complexity</span>
          <select
            value={state.maxComplexity === null ? '' : String(state.maxComplexity)}
            onChange={(event) =>
              onChange({
                maxComplexity: event.target.value === '' ? null : Number(event.target.value),
              })
            }
          >
            <option value="">Any</option>
            {Array.from({ length: 10 }, (_, i) => i + 1).map((level) => (
              <option key={level} value={level}>
                At most {level} of 10
              </option>
            ))}
          </select>
        </label>
      </div>
    </fieldset>
  );
}
