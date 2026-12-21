import { readQuantityText } from '../api/generated/recipeasy';

/** The server's reading of typed amount text in the line's unit, for the form's "= 3 g" note. */
export const readQuantity = (text: string, subRecipe: boolean, unit: string | null) =>
  readQuantityText({ text, sub_recipe: subRecipe, ...(unit !== null && { unit }) });
