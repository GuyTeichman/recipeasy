import { readIngredientLines } from '../api/generated/recipeasy';

/** The server's reading of pasted ingredient lines, matched as an import's are (#426). */
export const readLines = async (text: string) => (await readIngredientLines({ text })).lines;
