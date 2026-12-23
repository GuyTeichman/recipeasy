/** Where an import with variants is reviewed (#378): one page for all of it, and its recipe's own review. */

/** The page of a base with its variants; with `variantId`, at that variant's card. */
export const withVariantsPath = (baseId: string, variantId?: string) =>
  `/imports/${baseId}#${variantId === undefined ? RECIPE_CARD_ID : variantCardId(variantId)}`;

export const recipeReviewPath = (baseId: string) => `/imports/${baseId}/recipe`;

/** What to come back to on that page: the recipe's "Review", a variant's card. */
export const RECIPE_CARD_ID = 'the-recipe';
export const variantCardId = (importId: string) => `variant-${importId}`;
