import { type FormEvent, useId, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router';
import { apiError } from '../api/errors';
import { LoadError } from '../api/LoadError';
import {
  deleteCategory,
  updateCategory,
  useListCategories,
  useListIngredients,
} from '../api/generated/recipeasy';
import type { CategoryOut } from '../api/generated/recipeasy.schemas';
import { isolated, plural } from '../text';
import { DetailFrame } from './Outline';
import {
  CATEGORIES_HOME,
  categoryAddress,
  categoryCounts,
  heldBy,
  parentOptions,
} from './outlineModel';
import { useWrite } from './useWrite';

/**
 * /categories-and-tags/categories/:categoryId (#499): where a category sits, rename, move and
 * delete (a category still holding ingredients or subcategories only once the cook says where they
 * go, as before), the categories inside it and its ingredients.
 */
export function CategoryPage() {
  const { categoryId = '' } = useParams();
  const categories = useListCategories();
  const all = categories.data ?? [];
  const category = all.find((candidate) => candidate.id === categoryId);

  if (categories.isPending) return <p role="status">Loading the category…</p>;
  if (categories.data === undefined) return <LoadError what="the categories" />;
  if (category === undefined) {
    return (
      <section className="catalogue-detail-page" aria-labelledby="no-such-category">
        <h2 id="no-such-category">No such category</h2>
        <p>
          It may have been deleted. <Link to={CATEGORIES_HOME}>All ingredient categories</Link>
        </p>
      </section>
    );
  }
  return <CategoryDetail key={category.id} category={category} all={all} />;
}

type Mode = 'rename' | 'move' | 'delete';

/** The categories above one, top first; a cycle (which the server refuses) is cut. */
function above(category: CategoryOut, all: CategoryOut[]): CategoryOut[] {
  const chain: CategoryOut[] = [];
  const seen = new Set([category.id]);
  let parent = all.find((other) => other.id === category.parent_id);
  while (parent !== undefined && !seen.has(parent.id)) {
    seen.add(parent.id);
    chain.unshift(parent);
    const next = parent.parent_id;
    parent = all.find((other) => other.id === next);
  }
  return chain;
}

function CategoryDetail({ category, all }: { category: CategoryOut; all: CategoryOut[] }) {
  const ingredients = useListIngredients();
  const write = useWrite();
  const navigate = useNavigate();
  const [mode, setMode] = useState<Mode | null>(null);
  const [error, setError] = useState('');
  const buttons = useRef(new Map<Mode, HTMLButtonElement | null>());
  const held = heldBy(ingredients.data);
  const count = held.get(category.id) ?? 0;
  const children = all
    .filter((other) => other.parent_id === category.id)
    .sort((a, b) => a.name.localeCompare(b.name));
  const inUse = count > 0 || children.length > 0;
  const mine = (ingredients.data ?? [])
    .filter((ingredient) => ingredient.category_id === category.id)
    .sort((a, b) => a.name.localeCompare(b.name));

  const done = (from: Mode) => {
    setMode(null);
    setError('');
    setTimeout(() => buttons.current.get(from)?.focus());
  };
  const deleted = () =>
    void navigate(
      category.parent_id === null ? CATEGORIES_HOME : categoryAddress(category.parent_id),
      { replace: true },
    );

  const startDelete = async () => {
    setError('');
    if (inUse) {
      setMode('delete');
      return;
    }
    if (!window.confirm(`Delete the category ${category.name}?`)) return;
    let refused = false;
    const message = await write('delete the category', () =>
      deleteCategory(category.id).catch((failure: unknown) => {
        // Not empty after all (the ingredient counts had not loaded, or changed since): ask where
        // its contents go instead of only saying no.
        refused = apiError(failure).status === 409;
        throw failure;
      }),
    );
    if (refused) setMode('delete');
    else if (message !== '') setError(message);
    else deleted();
  };

  const button = (which: Mode, label: string) => (
    <button
      type="button"
      className="button-link small"
      aria-expanded={mode === which}
      ref={(element) => void buttons.current.set(which, element)}
      onClick={() => {
        setError('');
        setMode((now) => (now === which ? null : which));
      }}
    >
      {label}
    </button>
  );

  return (
    <DetailFrame
      crumbs={[
        { to: CATEGORIES_HOME, label: 'Ingredient categories' },
        ...above(category, all).map((parent) => ({
          to: categoryAddress(parent.id),
          label: parent.name,
        })),
      ]}
      name={category.name}
    >
      <p className="muted">{count === 0 ? 'No ingredients' : plural(count, 'ingredient')}</p>
      <div className="detail-actions">
        {button('rename', 'Rename')}
        {button('move', 'Move…')}
        <button type="button" className="button-link small" onClick={() => void startDelete()}>
          Delete
        </button>
      </div>
      {mode === 'rename' && (
        <CategoryForm
          category={category}
          all={all}
          field="name"
          onDone={() => done('rename')}
          onError={setError}
        />
      )}
      {mode === 'move' && (
        <CategoryForm
          category={category}
          all={all}
          field="parent"
          onDone={() => done('move')}
          onError={setError}
        />
      )}
      {mode === 'delete' && (
        <MoveContents
          category={category}
          all={all}
          ingredients={count}
          subcategories={children.length}
          onCancel={() => setMode(null)}
          onDeleted={deleted}
          onError={setError}
        />
      )}
      {error !== '' && (
        <p role="alert" className="notice notice-error">
          {error}
        </p>
      )}

      <section aria-labelledby="category-inside-heading">
        <h3 id="category-inside-heading">
          Inside <bdi>{category.name}</bdi>
        </h3>
        {children.length === 0 ? (
          <p className="muted">No category inside it.</p>
        ) : (
          <ul className="detail-list" aria-label={`Inside ${category.name}`}>
            {children.map((child) => (
              <li key={child.id}>
                <Link to={categoryAddress(child.id)} dir="auto">
                  {child.name}
                </Link>
                <span className="outline-counts muted">
                  {categoryCounts(
                    held.get(child.id) ?? 0,
                    all.filter((other) => other.parent_id === child.id).length,
                  )}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section aria-labelledby="category-ingredients-heading">
        <h3 id="category-ingredients-heading">
          Ingredients in <bdi>{category.name}</bdi>
        </h3>
        {ingredients.isPending ? (
          <p role="status">Loading ingredients…</p>
        ) : ingredients.data === undefined ? (
          // Quiet: the cook came to change the category, and its delete asks if it turns out in use.
          <p className="muted">Could not load its ingredients.</p>
        ) : mine.length === 0 ? (
          <p className="muted">None in this category itself.</p>
        ) : (
          <ul className="detail-list" aria-label={`Ingredients in ${category.name}`}>
            {mine.map((ingredient) => (
              <li key={ingredient.id}>
                <Link to={`/ingredients/${ingredient.id}`} dir="auto">
                  {ingredient.name}
                </Link>
              </li>
            ))}
          </ul>
        )}
      </section>
    </DetailFrame>
  );
}

/** Rename (`name`) or move (`parent`): the category's other field is sent as it is. */
function CategoryForm({
  category,
  all,
  field,
  onDone,
  onError,
}: {
  category: CategoryOut;
  all: CategoryOut[];
  field: 'name' | 'parent';
  onDone: () => void;
  onError: (message: string) => void;
}) {
  const write = useWrite();
  const id = useId();
  const [name, setName] = useState(category.name);
  const [parent, setParent] = useState(category.parent_id ?? '');
  const [busy, setBusy] = useState(false);

  const save = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    const message = await write('save', () =>
      updateCategory(category.id, { name: name.trim(), parent_id: parent || null }),
    );
    setBusy(false);
    onError(message);
    if (message === '') onDone();
  };

  return (
    <form
      className="manage-edit"
      aria-label={`${field === 'name' ? 'Rename' : 'Move'} ${category.name}`}
      onSubmit={(event) => void save(event)}
    >
      {field === 'name' ? (
        <div className="field">
          <label htmlFor={`${id}-name`}>Name</label>
          <input
            id={`${id}-name`}
            dir="auto"
            value={name}
            required
            onChange={(event) => setName(event.target.value)}
          />
        </div>
      ) : (
        <div className="field">
          <label htmlFor={`${id}-parent`}>Parent</label>
          {/* Itself and the categories inside it are left out: placing it under one would loop. */}
          <select
            id={`${id}-parent`}
            value={parent}
            onChange={(event) => setParent(event.target.value)}
          >
            <option value="">None (top level)</option>
            {parentOptions(all, category.id).map(({ category: option, path }) => (
              <option key={option.id} value={option.id}>
                {path}
              </option>
            ))}
          </select>
        </div>
      )}
      <div className="manage-actions">
        <button type="submit" className="button-link small primary" disabled={busy}>
          Save
        </button>
        <button type="button" className="button-link small" onClick={onDone}>
          Cancel
        </button>
      </div>
    </form>
  );
}

/** A category still in use is deleted only once the cook says where its contents go. */
function MoveContents({
  category,
  all,
  ingredients,
  subcategories,
  onCancel,
  onDeleted,
  onError,
}: {
  category: CategoryOut;
  all: CategoryOut[];
  ingredients: number;
  subcategories: number;
  onCancel: () => void;
  onDeleted: () => void;
  onError: (message: string) => void;
}) {
  const write = useWrite();
  const id = useId();
  // Its own parent by default: ingredients moved there stay inside every category above it, so a
  // search leaving out one of those still leaves them out.
  const [target, setTarget] = useState(category.parent_id ?? '');
  const [busy, setBusy] = useState(false);
  const held = [
    ingredients > 0 && plural(ingredients, 'ingredient'),
    subcategories > 0 && plural(subcategories, 'subcategory', 'subcategories'),
  ].filter(Boolean);

  const one = ingredients + subcategories === 1;

  const confirm = async () => {
    setBusy(true);
    const message = await write('delete the category', () =>
      deleteCategory(
        category.id,
        target === '' ? { move_contents: true } : { move_contents: true, move_to: target },
      ),
    );
    setBusy(false);
    onError(message);
    if (message === '') onDeleted();
  };

  return (
    <div className="manage-edit" role="group" aria-label={`Delete ${category.name}`}>
      <p>
        <bdi>{category.name}</bdi>{' '}
        {held.length > 0 ? `holds ${held.join(' and ')}` : 'still holds ingredients'}. Choose where{' '}
        {one ? 'it goes' : 'they go'} before {isolated(category.name)} is deleted. With no category,
        its ingredients drop out of every category search filter.
      </p>
      <div className="field">
        <label htmlFor={`${id}-target`}>{one ? 'Move it to' : 'Move them to'}</label>
        <select
          id={`${id}-target`}
          value={target}
          onChange={(event) => setTarget(event.target.value)}
        >
          <option value="">No category (subcategories go to the top level)</option>
          {parentOptions(all, category.id).map(({ category: option, path }) => (
            <option key={option.id} value={option.id}>
              {path}
            </option>
          ))}
        </select>
      </div>
      <div className="manage-actions">
        <button
          type="button"
          className="button-link small primary"
          disabled={busy}
          onClick={() => void confirm()}
        >
          Move and delete
        </button>
        <button type="button" className="button-link small" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </div>
  );
}
