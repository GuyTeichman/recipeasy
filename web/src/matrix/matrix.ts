import type { RecipeSummaryOut, TagOut } from '../api/generated/recipeasy.schemas';

// The recipe matrix: recipes plotted by complexity against duration. Pure functions, so the
// filtering and the split into plotted and unplaced recipes are tested without rendering.

/** Which recorded time places a recipe on the duration axis. */
export type TimeField = 'total_time_s' | 'work_time_s';

/** How each time field is named: on the axis and switch ("Total time"), and in running text ("total"). */
export const TIME_WORDS: Record<TimeField, { axis: string; short: string }> = {
  total_time_s: { axis: 'Total time', short: 'total' },
  work_time_s: { axis: 'Work time', short: 'work' },
};

/**
 * The recipes carrying every one of `tagIds` (all of them, so each chosen tag narrows the list);
 * all recipes when none is chosen. Stand-in until search filters (#37) replace it.
 */
export function filterByTags(
  recipes: RecipeSummaryOut[],
  tagIds: readonly string[],
): RecipeSummaryOut[] {
  return recipes.filter((recipe) => tagIds.every((id) => recipe.tags.some((tag) => tag.id === id)));
}

/** Every manual tag the recipes use, once each, sorted by name. */
export function tagsInUse(recipes: RecipeSummaryOut[]): TagOut[] {
  const byId = new Map<string, TagOut>();
  for (const recipe of recipes) for (const tag of recipe.tags) byId.set(tag.id, tag);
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
