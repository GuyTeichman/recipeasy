import type { RecipeSummaryOut, TagNodeOut, TagOut } from '../api/generated/recipeasy.schemas';

// The recipe matrix: recipes plotted by complexity against duration. Pure functions, so the
// filtering and the split into plotted and unplaced recipes are tested without rendering.

/** Which recorded time places a recipe on the duration axis. */
export type TimeField = 'total_time_s' | 'work_time_s';

/** How each time field is named: on the axis and switch ("Total time"), and in running text ("total"). */
export const TIME_WORDS: Record<TimeField, { axis: string; short: string }> = {
  total_time_s: { axis: 'Total time', short: 'total' },
  work_time_s: { axis: 'Work time', short: 'work' },
};

/** Each tag's parents by id: the type tag hierarchy, as `GET /api/tags` gives it. */
export type TagParents = ReadonlyMap<string, readonly string[]>;

/** The hierarchy from the tag list; a tag listed without parents has none. */
export function tagParents(tags: readonly TagNodeOut[]): TagParents {
  return new Map(tags.map((tag) => [tag.id, Array.isArray(tag.parents) ? tag.parents : []]));
}

/** A tag's id and the ids of every tag above it, however far up: a recipe carrying it is under each. */
export function withAncestors(id: string, parents: TagParents): Set<string> {
  const found = new Set<string>();
  const stack = [id];
  for (let next = stack.pop(); next !== undefined; next = stack.pop()) {
    if (found.has(next)) continue;
    found.add(next);
    stack.push(...(parents.get(next) ?? []));
  }
  return found;
}

/** Anything carrying manual tags: a recipe, or a variant as the recipe list shows it (#285). */
export interface Tagged {
  tags: readonly TagOut[];
}

/**
 * The recipes under every one of `tagIds` (all of them, so each chosen tag narrows the list); all
 * recipes when none is chosen. A recipe is under each tag it carries and every tag above those in
 * the type tag hierarchy (#272): Frostings takes in a recipe tagged Swiss meringue buttercream.
 */
export function filterByTags<T extends Tagged>(
  recipes: readonly T[],
  tagIds: readonly string[],
  parents: TagParents = new Map(),
): T[] {
  return recipes.filter((recipe) => {
    const under = new Set(recipe.tags.flatMap((tag) => [...withAncestors(tag.id, parents)]));
    return tagIds.every((id) => under.has(id));
  });
}

/**
 * Every manual tag the recipes are under, once each, sorted by name: the tags they carry, and the
 * tags above those in the hierarchy (looked up in `tags`), so Swiss meringue buttercream on a recipe
 * offers Frostings too.
 */
export function tagsInUse(recipes: readonly Tagged[], tags: readonly TagNodeOut[] = []): TagOut[] {
  const parents = tagParents(tags);
  const known = new Map(tags.map((tag) => [tag.id, tag]));
  const byId = new Map<string, TagOut>();
  for (const recipe of recipes) {
    for (const tag of recipe.tags) {
      byId.set(tag.id, tag);
      for (const id of withAncestors(tag.id, parents)) {
        const above = known.get(id);
        if (above && !byId.has(id))
          byId.set(id, { id: above.id, name: above.name, kind: above.kind });
      }
    }
  }
  return [...byId.values()].sort((a, b) =>
    a.name.localeCompare(b.name, undefined, { sensitivity: 'base' }),
  );
}

/** A recipe with both coordinates, ready to plot. */
export interface Plotted {
  recipe: RecipeSummaryOut;
  complexity: number;
  seconds: number;
}

/** A recipe the chart cannot place, and why. */
export interface Unplaced {
  recipe: RecipeSummaryOut;
  missingComplexity: boolean;
  missingTime: boolean;
}

/**
 * Split recipes into those with a complexity and the chosen time (plotted, in the order given) and
 * those without (unplaced, saying what is missing), so none vanishes silently.
 */
export function partitionPlotted(
  recipes: RecipeSummaryOut[],
  timeField: TimeField,
): { plotted: Plotted[]; unplaced: Unplaced[] } {
  const plotted: Plotted[] = [];
  const unplaced: Unplaced[] = [];
  for (const recipe of recipes) {
    const seconds = recipe[timeField];
    const { complexity } = recipe;
    if (complexity === null || seconds === null) {
      unplaced.push({
        recipe,
        missingComplexity: complexity === null,
        missingTime: seconds === null,
      });
    } else {
      plotted.push({ recipe, complexity, seconds });
    }
  }
  return { plotted, unplaced };
}
