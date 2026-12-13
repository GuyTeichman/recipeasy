import { readQuantityText } from '../api/generated/recipeasy';

/** The server's reading of typed amount text, for the form's "will not scale" note. */
export const readQuantity = (text: string, subRecipe: boolean) =>
  readQuantityText({ text, sub_recipe: subRecipe });
