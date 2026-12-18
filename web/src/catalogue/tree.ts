import type { CategoryOut } from '../api/generated/recipeasy.schemas';

/** A category placed in the tree: its depth (0 at the top), with its parents' names before it. */
export interface PlacedCategory {
  category: CategoryOut;
  depth: number;
  /** "Pantry / Tree nuts": the category after every category above it. */
  path: string;
}

/**
 * Every category in tree order: each one followed by those under it, siblings by name. A category
 * whose parent is missing is shown at the top, and a cycle (which the server refuses) is cut, so
 * nothing is ever left out of the list or walked forever.
 */
export function categoryTree(categories: CategoryOut[]): PlacedCategory[] {
  const ids = new Set(categories.map((c) => c.id));
  const children = new Map<string | null, CategoryOut[]>();
  for (const category of categories) {
    const parent =
      category.parent_id !== null && ids.has(category.parent_id) ? category.parent_id : null;
    children.set(parent, [...(children.get(parent) ?? []), category]);
  }
  const placed: PlacedCategory[] = [];
  const seen = new Set<string>();
  const walk = (parent: string | null, depth: number, above: string) => {
    const under = [...(children.get(parent) ?? [])].sort((a, b) => a.name.localeCompare(b.name));
    for (const category of under) {
      if (seen.has(category.id)) continue;
      seen.add(category.id);
      const path = above === '' ? category.name : `${above} / ${category.name}`;
      placed.push({ category, depth, path });
      walk(category.id, depth + 1, path);
    }
  };
  walk(null, 0, '');
  // Only a cycle leaves categories unplaced: show them at the top rather than lose them.
  for (const category of categories) {
    if (!seen.has(category.id)) {
      seen.add(category.id);
      placed.push({ category, depth: 0, path: category.name });
    }
  }
  return placed;
}

/** The ids of a category and every category under it: none of them can become its parent. */
export function insideOf(categories: CategoryOut[], id: string): Set<string> {
  const inside = new Set([id]);
  let grew = true;
  while (grew) {
    grew = false;
    for (const category of categories) {
      if (
        category.parent_id !== null &&
        inside.has(category.parent_id) &&
        !inside.has(category.id)
      ) {
        inside.add(category.id);
        grew = true;
      }
    }
  }
  return inside;
}
