import {
  useGetDerivedTagGuide,
  useListCategories,
  useListIngredients,
  useListTags,
} from '../api/generated/recipeasy';
import { formatDuration } from '../recipe/format';
import type { ComboOption } from './combo';
import { MultiCombobox } from './MultiCombobox';
import { categoryPaths } from './results';
import { isDerivedKey, MAX_VALUES, type DerivedKey, type SearchState } from './searchState';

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

/**
 * Two combo boxes, one for what a recipe must have and one for what it must not: each says what it
 * does in its own label, so no chip carries a hidden mode. An item chosen in one is not offered in
 * the other.
 */
function WithAndWithout({
  options,
  included,
  excluded,
  labels,
  nameOf,
  loading,
  onChange,
}: {
  options: ComboOption[];
  included: string[];
  excluded: string[];
  labels: { with: string; without: string };
  nameOf: (id: string) => string;
  loading: boolean;
  onChange: (included: string[], excluded: string[]) => void;
}) {
  return (
    <>
      <MultiCombobox
        label={labels.with}
        options={options.filter((option) => !excluded.includes(option.id))}
        selected={included}
        nameOf={nameOf}
        loading={loading}
        max={MAX_VALUES}
        onChange={(next) => onChange(next, excluded)}
      />
      <MultiCombobox
        label={labels.without}
        options={options.filter((option) => !included.includes(option.id))}
        selected={excluded}
        nameOf={nameOf}
        loading={loading}
        max={MAX_VALUES}
        onChange={(next) => onChange(included, next)}
      />
    </>
  );
}

/** A chosen id's name from the options, or a plain word for one that is gone or still loading. */
function namer(options: ComboOption[], loading: boolean, gone: string) {
  const names = new Map(options.map((option) => [option.id, option.label]));
  return (id: string) => names.get(id) ?? (loading ? 'Loading…' : gone);
}

function TagFilter({ state, onChange }: { state: SearchState; onChange: Change }) {
  const tags = useListTags();
  const options = (tags.data ?? [])
    .map((tag) => ({ id: tag.id, label: tag.name }))
    .sort((a, b) => a.label.localeCompare(b.label));
  return (
    <fieldset className="filter-section">
      <legend>Tags</legend>
      {tags.isError ? (
        <p role="alert" className="error">
          Could not load tags.
        </p>
      ) : tags.isSuccess && options.length === 0 ? (
        <p className="muted">No recipe has a tag yet.</p>
      ) : (
        <WithAndWithout
          options={options}
          included={state.tags}
          excluded={state.excludeTags}
          labels={{ with: 'Has tags', without: 'Without tags' }}
          nameOf={namer(options, tags.isPending, 'A deleted tag')}
          loading={tags.isPending}
          onChange={(tags, excludeTags) => onChange({ tags, excludeTags })}
        />
      )}
    </fieldset>
  );
}

function DerivedFilter({ state, onChange }: { state: SearchState; onChange: Change }) {
  const guide = useGetDerivedTagGuide();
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
          <DerivedCombo
            // Only keys the search takes: one it doesn't would make the whole search fail.
            options={guide.data.tags
              .filter((tag) => isDerivedKey(tag.key))
              .map((tag) => ({
                id: tag.key,
                label: tag.assumes_sourcing ? `${tag.label}*` : tag.label,
              }))}
            selected={state.derived}
            onChange={(derived) => onChange({ derived })}
          />
          <p className="muted filter-hint">* {guide.data.sourcing_note}</p>
          <p className="derived-disclaimer">{guide.data.disclaimer}</p>
        </>
      )}
    </fieldset>
  );
}

function DerivedCombo({
  options,
  selected,
  onChange,
}: {
  options: ComboOption[];
  selected: DerivedKey[];
  onChange: (derived: DerivedKey[]) => void;
}) {
  return (
    <MultiCombobox
      label="Must read yes"
      options={options}
      selected={selected}
      nameOf={namer(options, false, 'An unknown tag')}
      max={MAX_VALUES}
      onChange={(next) => onChange(next.filter(isDerivedKey))}
    />
  );
}

function IngredientFilter({ state, onChange }: { state: SearchState; onChange: Change }) {
  const ingredients = useListIngredients();
  const options = (ingredients.data ?? [])
    .map((ingredient) => ({ id: ingredient.id, label: ingredient.name, names: ingredient.aliases }))
    .sort((a, b) => a.label.localeCompare(b.label));
  return (
    <fieldset className="filter-section">
      <legend>Ingredients</legend>
      <p className="muted filter-hint">
        Anywhere in the recipe, sub-recipes and optional lines too. Found by name or other name.
      </p>
      {ingredients.isError ? (
        <p role="alert" className="error">
          Could not load ingredients.
        </p>
      ) : ingredients.isSuccess && options.length === 0 ? (
        <p className="muted">No ingredients yet.</p>
      ) : (
        <WithAndWithout
          options={options}
          included={state.ingredients}
          excluded={state.excludeIngredients}
          labels={{ with: 'Uses ingredients', without: 'Without ingredients' }}
          nameOf={namer(options, ingredients.isPending, 'An ingredient no longer listed')}
          loading={ingredients.isPending}
          onChange={(ingredients, excludeIngredients) =>
            onChange({ ingredients, excludeIngredients })
          }
        />
      )}
    </fieldset>
  );
}

function CategoryFilter({ state, onChange }: { state: SearchState; onChange: Change }) {
  const categories = useListCategories();
  const options = categoryPaths(categories.data ?? []);
  return (
    <fieldset className="filter-section">
      <legend>Ingredient categories</legend>
      {categories.isError ? (
        <p role="alert" className="error">
          Could not load categories.
        </p>
      ) : categories.isSuccess && options.length === 0 ? (
        <p className="muted">No ingredient categories yet.</p>
      ) : (
        <>
          <p className="muted filter-hint">A category includes every category under it.</p>
          <WithAndWithout
            options={options}
            included={state.categories}
            excluded={state.excludeCategories}
            labels={{ with: 'Uses from categories', without: 'Without categories' }}
            nameOf={namer(options, categories.isPending, 'A deleted category')}
            loading={categories.isPending}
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
