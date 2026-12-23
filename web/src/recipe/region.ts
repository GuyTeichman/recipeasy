import type { RecipeView } from '../api/generated/recipeasy.schemas';

/** How many lines' weights wait for the recipe's region (counted eggs), while it is unknown. */
export function regionWaiting(recipe: RecipeView): number {
  if (recipe.region !== null) return 0;
  return recipe.lines.filter((line) => line.note === 'region_unknown').length;
}
