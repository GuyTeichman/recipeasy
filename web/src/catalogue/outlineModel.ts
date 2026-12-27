import type { CategoryOut, IngredientOut } from '../api/generated/recipeasy.schemas';
import { plural } from '../text';
import { categoryTree, insideOf } from './tree';

// The Categories and tags page's addresses and the outline's rows (#499), apart from the components
// so each is tested and reused without rendering.

export const TAGS_HOME = '/categories-and-tags';
export const CATEGORIES_HOME = '/categories-and-tags/categories';
export const tagAddress = (id: string) => `${TAGS_HOME}/tags/${id}`;
export const categoryAddress = (id: string) => `${CATEGORIES_HOME}/${id}`;

/** One row of the outline: a tag or category at one place in the tree. */
export interface OutlineNode {
  /** Unique in the outline: a tag under several others has a row under each. */
  key: string;
  id: string;
  name: string;
  href: string;
  /** "3 recipes · 2 inside" */
  counts: string;
  /** "also under Meringues" */
  note: string;
  children: OutlineNode[];
}

/** Whether a row is open: as the cook left it, else open by default (a search, the way to the open page). */
export function openState(
  overrides: ReadonlyMap<string, boolean>,
  byDefault: (node: OutlineNode) => boolean,
) {
  return (node: OutlineNode) => overrides.get(node.key) ?? byDefault(node);
}

/** The keys of the rows on the way to `id`'s rows: open by default, so the open page is in sight. */
export function wayTo(nodes: readonly OutlineNode[], id: string | null): Set<string> {
  const way = new Set<string>();
  const walk = (node: OutlineNode, above: string[]): boolean => {
    let found = false;
    for (const child of node.children) found = walk(child, [...above, node.key]) || found;
    if (node.id === id) found = true;
    if (found) for (const key of above) way.add(key);
    return found;
  };
  for (const node of nodes) walk(node, []);
  return way;
}

/** How many ingredients each category holds itself. */
export function heldBy(ingredients: readonly IngredientOut[] | undefined): Map<string, number> {
  const held = new Map<string, number>();
  for (const ingredient of ingredients ?? []) {
    if (ingredient.category_id !== null) {
      held.set(ingredient.category_id, (held.get(ingredient.category_id) ?? 0) + 1);
    }
  }
  return held;
}

/**
 * "3 recipes · 2 tags inside", "No recipes": the recipes under a tag (once the list is read) and the
 * tags directly inside it, which is what opening its row shows.
 */
export function tagCounts(recipes: number | undefined, inside: number): string {
  return [
    recipes === undefined ? '' : recipes === 0 ? 'No recipes' : plural(recipes, 'recipe'),
    inside > 0 ? `${plural(inside, 'tag')} inside` : '',
  ]
    .filter(Boolean)
    .join(' · ');
}

/** "2 ingredients · 1 category inside", "No ingredients": the categories directly inside it. */
export function categoryCounts(held: number, inside: number): string {
  const ingredients = held === 0 ? 'No ingredients' : plural(held, 'ingredient');
  return inside > 0
    ? `${ingredients} · ${plural(inside, 'category', 'categories')} inside`
    : ingredients;
}

/** The parent choices for a category: every other category, by path, none inside `id`. */
export function parentOptions(all: CategoryOut[], id: string | null) {
  const inside = id === null ? new Set<string>() : insideOf(all, id);
  return categoryTree(all)
    .filter(({ category }) => !inside.has(category.id))
    .sort((a, b) => a.path.localeCompare(b.path));
}
