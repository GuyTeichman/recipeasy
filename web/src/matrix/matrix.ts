import type { RecipeSummaryOut, TagOut } from '../api/generated/recipeasy.schemas';

// The recipe matrix: recipes placed by complexity (columns) and duration (rows). Pure functions,
// so the bucketing and filtering are tested without rendering.

/** Which recorded time places a recipe on the duration axis. */
export type TimeField = 'total_time_s' | 'work_time_s';

const MIN = 60;
const HOUR = 60 * MIN;

/**
 * Duration rows, each ending at its upper bound (inclusive). Roughly doubling widths read the way
 * cooks plan ("quick", "an afternoon", "overnight") and keep the grid to six rows on a phone.
 */
export const DURATION_BUCKETS: readonly { label: string; upTo: number }[] = [
  { label: '≤ 30 min', upTo: 30 * MIN },
  { label: '30 min – 1 h', upTo: HOUR },
  { label: '1 – 2 h', upTo: 2 * HOUR },
  { label: '2 – 4 h', upTo: 4 * HOUR },
  { label: '4 – 12 h', upTo: 12 * HOUR },
  { label: 'Over 12 h', upTo: Infinity },
];

/** Complexity columns: pairs of the 1–10 scale, so five columns fit a phone screen. */
export const COMPLEXITY_BANDS: readonly { label: string; upTo: number }[] = [
  { label: '1–2', upTo: 2 },
  { label: '3–4', upTo: 4 },
  { label: '5–6', upTo: 6 },
  { label: '7–8', upTo: 8 },
  { label: '9–10', upTo: 10 },
];

/** The row a duration in seconds falls in, on whole minutes so it agrees with the time as shown. */
export function durationBucketIndex(seconds: number): number {
  const shown = Math.round(seconds / 60) * 60;
  return DURATION_BUCKETS.findIndex((bucket) => shown <= bucket.upTo);
}

/** The column a complexity (1–10) falls in. */
export function complexityBandIndex(complexity: number): number {
  return COMPLEXITY_BANDS.findIndex((band) => complexity <= band.upTo);
}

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

/** A recipe the grid cannot place, and why. */
export interface Unplaced {
  recipe: RecipeSummaryOut;
  missingComplexity: boolean;
  missingTime: boolean;
}

export interface Matrix {
  /** One per duration bucket; `cells[i]` holds the recipes in complexity band i. */
  rows: { cells: RecipeSummaryOut[][] }[];
  /** Recipes without a complexity or without the chosen time, so none vanishes silently. */
  unplaced: Unplaced[];
}

/** Place each recipe in its duration row and complexity column, keeping the given order in a cell. */
export function buildMatrix(recipes: RecipeSummaryOut[], timeField: TimeField): Matrix {
  const rows = DURATION_BUCKETS.map(() => ({
    cells: COMPLEXITY_BANDS.map((): RecipeSummaryOut[] => []),
  }));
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
      continue;
    }
    rows[durationBucketIndex(seconds)]!.cells[complexityBandIndex(complexity)]!.push(recipe);
  }
  return { rows, unplaced };
}
