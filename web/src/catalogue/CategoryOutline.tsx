import { type FormEvent, useId, useRef, useState } from 'react';
import { LoadError } from '../api/LoadError';
import { createCategory, useListCategories, useListIngredients } from '../api/generated/recipeasy';
import type { CategoryOut } from '../api/generated/recipeasy.schemas';
import { OutlineList } from './Outline';
import {
  categoryAddress,
  categoryCounts,
  heldBy,
  type OutlineNode,
  openState,
  parentOptions,
  wayTo,
} from './outlineModel';
import { categoryTree } from './tree';
import { useLastOpened } from './useLastOpened';
import { useWrite } from './useWrite';

/** The ingredient categories as a folded outline (#499), like the tags, with the New category form. */
export function CategoryOutline({ current }: { current: string | null }) {
  const categories = useListCategories();
  const ingredients = useListIngredients();
  const [opened, setOpened] = useState<ReadonlyMap<string, boolean>>(new Map());
  const [error, setError] = useState('');
  const outline = useRef<HTMLElement>(null);
  const shown = useLastOpened(current, outline);
  const all = categories.data ?? [];
  const held = heldBy(ingredients.data);

  // categoryTree's order, nested again by depth: it already shows a category cut off by a cycle at the top.
  const roots: OutlineNode[] = [];
  const stack: OutlineNode[] = [];
  for (const { category, depth } of categoryTree(all)) {
    const node: OutlineNode = {
      key: category.id,
      id: category.id,
      name: category.name,
      href: categoryAddress(category.id),
      counts: categoryCounts(
        held.get(category.id) ?? 0,
        all.filter((other) => other.parent_id === category.id).length,
      ),
      note: '',
      children: [],
    };
    stack.length = depth;
    (depth === 0 ? roots : (stack[depth - 1]?.children ?? roots)).push(node);
    stack[depth] = node;
  }
  const way = wayTo(roots, shown);
  const isOpen = openState(opened, (row) => way.has(row.key));

  return (
    <section ref={outline} className="catalogue-outline" aria-label="All ingredient categories">
      <h2 className="sr-only">Ingredient categories</h2>
      <p className="muted small">
        Categories group the ingredient catalogue, and search can include or leave out a category,
        with every category under it. Keep the hierarchy small: a few levels at most.
      </p>
      {error !== '' && (
        <p role="alert" className="notice notice-error">
          {error}
        </p>
      )}
      {categories.data !== undefined && categories.isError && (
        <p role="alert" className="notice notice-error">
          Could not reload the categories: showing them as last loaded.
        </p>
      )}
      {categories.isPending ? (
        <p role="status">Loading categories…</p>
      ) : categories.data === undefined ? (
        <LoadError what="the categories" />
      ) : roots.length === 0 ? (
        <p className="muted">No categories yet.</p>
      ) : (
        <OutlineList
          nodes={roots}
          label="Ingredient categories"
          current={current}
          isOpen={isOpen}
          onToggle={(row) => setOpened((now) => new Map(now).set(row.key, !isOpen(row)))}
          insideLabel={(name) => `Categories inside ${name}`}
        />
      )}
      <NewCategory all={all} onError={setError} />
    </section>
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
            dir="auto"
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
