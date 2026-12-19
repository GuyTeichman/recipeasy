import { useQueryClient } from '@tanstack/react-query';
import { type FormEvent, useId, useState } from 'react';
import { Link } from 'react-router';
import {
  createCategory,
  deleteCategory,
  deleteTag,
  mergeTag,
  updateCategory,
  updateTag,
  useListCategories,
  useListIngredients,
  useListTagUsage,
  useListTags,
} from '../api/generated/recipeasy';
import type { CategoryOut, TagIn, TagOut } from '../api/generated/recipeasy.schemas';
import { categoryTree, insideOf } from '../catalogue/tree';
import { sentence } from '../recipe-form/draft';

const KINDS: { value: TagIn['kind']; label: string }[] = [
  { value: 'type', label: 'Type' },
  { value: 'cuisine', label: 'Cuisine' },
  { value: 'occasion', label: 'Occasion' },
  { value: 'other', label: 'Other' },
];

const plural = (count: number, noun: string, nouns = `${noun}s`) =>
  `${count} ${count === 1 ? noun : nouns}`;

/** Why a write was refused, in the server's words when it gave any. */
function failure(action: string, error: unknown): string {
  const { info } = (error ?? {}) as { info?: { detail?: unknown } };
  const detail = info?.detail;
  const message =
    typeof detail === 'string'
      ? detail
      : Array.isArray(detail) && typeof detail[0]?.msg === 'string'
        ? (detail[0].msg as string)
        : null;
  return message !== null && message.trim() !== ''
    ? `Could not ${action}: ${sentence(message).replace(/^./, (c) => c.toLowerCase())}`
    : `Could not ${action}. Check that the server is running, then try again.`;
}

/**
 * /categories-and-tags: the ingredient categories (a small hierarchy) and the manual recipe tags,
 * to tidy up: rename, move, merge and delete. Linked from the ingredients page and from settings.
 */
export function CategoriesTagsPage() {
  return (
    <>
      <p className="back">
        <Link to="/ingredients">← Ingredients</Link>
      </p>
      <h1>Categories and tags</h1>
      <CategorySection />
      <TagSection />
    </>
  );
}

/** Run a write, then reload every cached view it may have changed; returns the error text or ''. */
function useWrite() {
  const queryClient = useQueryClient();
  return async (action: string, write: () => Promise<unknown>): Promise<string> => {
    try {
      await write();
    } catch (error) {
      return failure(action, error);
    }
    // Recipes show their tags, search reads both, ingredients their category: all may be stale.
    await queryClient.invalidateQueries();
    return '';
  };
}

// ---- categories ----

type CategoryMode = { id: string; mode: 'edit' | 'delete' } | null;

function CategorySection() {
  const categories = useListCategories();
  const ingredients = useListIngredients();
  const [open, setOpen] = useState<CategoryMode>(null);
  const [error, setError] = useState('');
  const all = categories.data ?? [];
  const placed = categoryTree(all);
  const held = new Map<string, number>();
  for (const ingredient of ingredients.data ?? []) {
    if (ingredient.category_id !== null) {
      held.set(ingredient.category_id, (held.get(ingredient.category_id) ?? 0) + 1);
    }
  }

  return (
    <section aria-labelledby="categories-heading" className="settings-section">
      <h2 id="categories-heading">Ingredient categories</h2>
      <p className="muted">
        Categories group the ingredient catalogue, and search can include or leave out a category,
        with every category under it. Keep the hierarchy small: a few levels at most.
      </p>
      {error !== '' && (
        <p role="alert" className="inline-error">
          {error}
        </p>
      )}
      {categories.isPending ? (
        <p role="status">Loading categories…</p>
      ) : categories.isError ? (
        <p role="alert" className="error">
          Could not load the categories. Check that the server is running, then reload.
        </p>
      ) : placed.length === 0 ? (
        <p className="muted">No categories yet.</p>
      ) : (
        <ul className="manage-list" aria-label="Ingredient categories">
          {placed.map(({ category, depth }) => (
            <CategoryRow
              key={category.id}
              category={category}
              depth={depth}
              all={all}
              ingredients={held.get(category.id) ?? 0}
              mode={open?.id === category.id ? open.mode : null}
              onMode={(mode) => {
                setError('');
                setOpen(mode === null ? null : { id: category.id, mode });
              }}
              onError={setError}
            />
          ))}
        </ul>
      )}
      <NewCategory all={all} onError={setError} />
    </section>
  );
}

/** The parent choices for a category: every other category, by path, none inside `id`. */
function parentOptions(all: CategoryOut[], id: string | null) {
  const inside = id === null ? new Set<string>() : insideOf(all, id);
  return categoryTree(all)
    .filter(({ category }) => !inside.has(category.id))
    .sort((a, b) => a.path.localeCompare(b.path));
}

function CategoryRow({
  category,
  depth,
  all,
  ingredients,
  mode,
  onMode,
  onError,
}: {
  category: CategoryOut;
  depth: number;
  all: CategoryOut[];
  ingredients: number;
  mode: 'edit' | 'delete' | null;
  onMode: (mode: 'edit' | 'delete' | null) => void;
  onError: (message: string) => void;
}) {
  const write = useWrite();
  const children = all.filter((c) => c.parent_id === category.id).length;
  const inUse = ingredients > 0 || children > 0;

  const startDelete = async () => {
    if (inUse) {
      onMode('delete');
      return;
    }
    if (!window.confirm(`Delete the category ${category.name}?`)) return;
    let refused = false;
    const message = await write('delete the category', () =>
      deleteCategory(category.id).catch((error: unknown) => {
        // Not empty after all (the ingredient counts had not loaded, or changed since): ask where
        // its contents go instead of only saying no.
        refused = (error as { status?: number } | null)?.status === 409;
        throw error;
      }),
    );
    if (refused) onMode('delete');
    else onError(message);
  };

  return (
    <li aria-label={category.name} style={{ paddingInlineStart: `${depth * 1.5}rem` }}>
      {mode === 'edit' ? (
        <CategoryEditor
          category={category}
          all={all}
          onDone={() => onMode(null)}
          onError={onError}
        />
      ) : (
        <div className="manage-row">
          <span className="manage-name">{category.name}</span>
          <span className="muted">
            {ingredients === 0 ? 'No ingredients' : plural(ingredients, 'ingredient')}
          </span>
          <span className="manage-actions">
            <button
              type="button"
              className="button-link small"
              aria-label={`Edit ${category.name}`}
              onClick={() => onMode('edit')}
            >
              Edit
            </button>
            <button
              type="button"
              className="button-link small"
              aria-label={`Delete ${category.name}`}
              onClick={() => void startDelete()}
            >
              Delete
            </button>
          </span>
        </div>
      )}
      {mode === 'delete' && (
        <MoveContents
          category={category}
          all={all}
          ingredients={ingredients}
          subcategories={children}
          onDone={() => onMode(null)}
          onError={onError}
        />
      )}
    </li>
  );
}

function CategoryEditor({
  category,
  all,
  onDone,
  onError,
}: {
  category: CategoryOut;
  all: CategoryOut[];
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
    <form className="manage-edit" onSubmit={(event) => void save(event)}>
      <div className="field">
        <label htmlFor={`${id}-name`}>Name</label>
        <input
          id={`${id}-name`}
          value={name}
          required
          onChange={(event) => setName(event.target.value)}
        />
      </div>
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
  onDone,
  onError,
}: {
  category: CategoryOut;
  all: CategoryOut[];
  ingredients: number;
  subcategories: number;
  onDone: () => void;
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
    if (message === '') onDone();
  };

  return (
    <div className="manage-edit" role="group" aria-label={`Delete ${category.name}`}>
      <p>
        {category.name}{' '}
        {held.length > 0 ? `holds ${held.join(' and ')}` : 'still holds ingredients'}. Choose where
        they go before it is deleted. With no category, its ingredients drop out of every category
        search filter.
      </p>
      <div className="field">
        <label htmlFor={`${id}-target`}>Move them to</label>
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
        <button type="button" className="button-link small" onClick={onDone}>
          Cancel
        </button>
      </div>
    </div>
  );
}

function NewCategory({ all, onError }: { all: CategoryOut[]; onError: (message: string) => void }) {
  const write = useWrite();
  const id = useId();
  const [name, setName] = useState('');
  const [parent, setParent] = useState('');
  const [busy, setBusy] = useState(false);

  const add = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    const message = await write('add the category', () =>
      createCategory({ name: name.trim(), parent_id: parent || null }),
    );
    setBusy(false);
    onError(message);
    if (message === '') setName('');
  };

  return (
    <form
      className="manage-new"
      aria-labelledby={`${id}-heading`}
      onSubmit={(event) => void add(event)}
    >
      <h3 id={`${id}-heading`}>New category</h3>
      <div className="field-row">
        <div className="field">
          <label htmlFor={`${id}-name`}>Name</label>
          <input
            id={`${id}-name`}
            value={name}
            required
            onChange={(event) => setName(event.target.value)}
          />
        </div>
        <div className="field">
          <label htmlFor={`${id}-parent`}>Under</label>
          <select
            id={`${id}-parent`}
            value={parent}
            onChange={(event) => setParent(event.target.value)}
          >
            <option value="">None (top level)</option>
            {parentOptions(all, null).map(({ category, path }) => (
              <option key={category.id} value={category.id}>
                {path}
              </option>
            ))}
          </select>
        </div>
      </div>
      <button type="submit" className="button-link primary" disabled={busy}>
        Add category
      </button>
    </form>
  );
}

// ---- tags ----

type TagMode = { id: string; mode: 'edit' | 'merge' } | null;

function TagSection() {
  const tags = useListTags();
  const usage = useListTagUsage();
  const [open, setOpen] = useState<TagMode>(null);
  const [error, setError] = useState('');
  const all = tags.data ?? [];
  const uses = new Map((usage.data ?? []).map((u) => [u.tag_id, u]));

  return (
    <section aria-labelledby="tags-heading" className="settings-section">
      <h2 id="tags-heading">Recipe tags</h2>
      <p className="muted">
        The type, cuisine and occasion tags set on recipes. New ones are added in the recipe editor;
        here a misspelt tag can be renamed, two that mean the same merged, and one no longer wanted
        deleted. Diet and allergen tags are worked out from the ingredients, so they are not listed.
      </p>
      {error !== '' && (
        <p role="alert" className="inline-error">
          {error}
        </p>
      )}
      {tags.isPending ? (
        <p role="status">Loading tags…</p>
      ) : tags.isError ? (
        <p role="alert" className="error">
          Could not load the tags. Check that the server is running, then reload.
        </p>
      ) : all.length === 0 ? (
        <p className="muted">No tags yet.</p>
      ) : (
        <ul className="manage-list" aria-label="Recipe tags">
          {all.map((tag) => (
            <TagRow
              key={tag.id}
              tag={tag}
              all={all}
              use={uses.get(tag.id)}
              mode={open?.id === tag.id ? open.mode : null}
              onMode={(mode) => {
                setError('');
                setOpen(mode === null ? null : { id: tag.id, mode });
              }}
              onError={setError}
            />
          ))}
        </ul>
      )}
    </section>
  );
}

/** "3 recipes, 1 variant", "Not used", or nothing while the counts load. */
function usageText(use: { recipes: number; variants: number } | undefined): string {
  if (use === undefined) return '';
  if (use.recipes === 0 && use.variants === 0) return 'Not used';
  return [
    use.recipes > 0 && plural(use.recipes, 'recipe'),
    use.variants > 0 && plural(use.variants, 'variant'),
  ]
    .filter(Boolean)
    .join(', ');
}

function TagRow({
  tag,
  all,
  use,
  mode,
  onMode,
  onError,
}: {
  tag: TagOut;
  all: TagOut[];
  use: { recipes: number; variants: number } | undefined;
  mode: 'edit' | 'merge' | null;
  onMode: (mode: 'edit' | 'merge' | null) => void;
  onError: (message: string) => void;
}) {
  const write = useWrite();

  const remove = async () => {
    const users =
      use === undefined
        ? ''
        : use.recipes === 0 && use.variants === 0
          ? ' Nothing uses it.'
          : ` ${[
              use.recipes > 0 && plural(use.recipes, 'recipe'),
              use.variants > 0 && plural(use.variants, 'variant'),
            ]
              .filter(Boolean)
              .join(' and ')} use it; it comes off all of them.`;
    if (!window.confirm(`Delete the tag ${tag.name}?${users} This cannot be undone.`)) return;
    onError(await write('delete the tag', () => deleteTag(tag.id)));
  };

  return (
    <li aria-label={tag.name}>
      {mode === 'edit' ? (
        <TagEditor tag={tag} onDone={() => onMode(null)} onError={onError} />
      ) : (
        <div className="manage-row">
          <span className="manage-name">{tag.name}</span>
          <span className="tag-kind">{KINDS.find((k) => k.value === tag.kind)?.label}</span>
          <span className="muted">{usageText(use)}</span>
          <span className="manage-actions">
            <button
              type="button"
              className="button-link small"
              aria-label={`Edit ${tag.name}`}
              onClick={() => onMode('edit')}
            >
              Edit
            </button>
            {all.length > 1 && (
              <button
                type="button"
                className="button-link small"
                aria-label={`Merge ${tag.name}`}
                onClick={() => onMode('merge')}
              >
                Merge…
              </button>
            )}
            <button
              type="button"
              className="button-link small"
              aria-label={`Delete ${tag.name}`}
              onClick={() => void remove()}
            >
              Delete
            </button>
          </span>
        </div>
      )}
      {mode === 'merge' && (
        <TagMerge tag={tag} all={all} onDone={() => onMode(null)} onError={onError} />
      )}
    </li>
  );
}

function TagEditor({
  tag,
  onDone,
  onError,
}: {
  tag: TagOut;
  onDone: () => void;
  onError: (message: string) => void;
}) {
  const write = useWrite();
  const id = useId();
  const [name, setName] = useState(tag.name);
  const [kind, setKind] = useState(tag.kind);
  const [busy, setBusy] = useState(false);

  const save = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    const message = await write('save', () => updateTag(tag.id, { name: name.trim(), kind }));
    setBusy(false);
    onError(message);
    if (message === '') onDone();
  };

  return (
    <form className="manage-edit" onSubmit={(event) => void save(event)}>
      <div className="field-row">
        <div className="field">
          <label htmlFor={`${id}-name`}>Name</label>
          <input
            id={`${id}-name`}
            value={name}
            required
            onChange={(event) => setName(event.target.value)}
          />
        </div>
        <div className="field">
          <label htmlFor={`${id}-kind`}>Kind</label>
          <select
            id={`${id}-kind`}
            value={kind}
            onChange={(event) => setKind(event.target.value as TagIn['kind'])}
          >
            {KINDS.map((k) => (
              <option key={k.value} value={k.value}>
                {k.label}
              </option>
            ))}
          </select>
        </div>
      </div>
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

function TagMerge({
  tag,
  all,
  onDone,
  onError,
}: {
  tag: TagOut;
  all: TagOut[];
  onDone: () => void;
  onError: (message: string) => void;
}) {
  const write = useWrite();
  const id = useId();
  const others = all.filter((other) => other.id !== tag.id);
  const [into, setInto] = useState(others[0]?.id ?? '');
  const [busy, setBusy] = useState(false);

  const merge = async () => {
    const kept = others.find((other) => other.id === into);
    if (kept === undefined) return;
    const question =
      `Merge ${tag.name} into ${kept.name}? Every recipe and variant tagged ${tag.name} is ` +
      `tagged ${kept.name} instead, and ${tag.name} is removed. This cannot be undone.`;
    if (!window.confirm(question)) return;
    setBusy(true);
    const message = await write('merge the tags', () => mergeTag(tag.id, { into }));
    setBusy(false);
    onError(message);
    if (message === '') onDone();
  };

  return (
    <div className="manage-edit" role="group" aria-label={`Merge ${tag.name}`}>
      <div className="field">
        <label htmlFor={`${id}-into`}>Merge into</label>
        <select id={`${id}-into`} value={into} onChange={(event) => setInto(event.target.value)}>
          {others.map((other) => (
            <option key={other.id} value={other.id}>
              {other.name}
            </option>
          ))}
        </select>
      </div>
      <div className="manage-actions">
        <button
          type="button"
          className="button-link small primary"
          disabled={busy}
          onClick={() => void merge()}
        >
          Merge
        </button>
        <button type="button" className="button-link small" onClick={onDone}>
          Cancel
        </button>
      </div>
    </div>
  );
}
