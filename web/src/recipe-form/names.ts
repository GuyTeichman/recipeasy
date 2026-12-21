/**
 * The backend's name key (domain/names.py): NFKC, invisible format characters dropped, case folded,
 * spaces collapsed. Accents are kept, as the backend keeps them. Used only to tell whether the typed
 * name is already taken; the server has the last word (a 409).
 */
export function nameKey(name: string): string {
  return name
    .normalize('NFKC')
    .replace(/\p{Cf}/gu, '')
    .toLowerCase()
    .replace(/ß/g, 'ss')
    .split(/\s+/u)
    .filter(Boolean)
    .join(' ');
}

// Removed rather than read as a space, as the backend's `fold` removes them (domain/names.py).
const APOSTROPHES = new Set(["'", '’', 'ʼ', '׳', '״', '"']);

/**
 * How recipe titles and aliases are compared (#268), as the backend's `recipe_name_key` (`fold`):
 * the name key with accents dropped, apostrophes removed and any other punctuation read as a space.
 * "WACKY-cake" and "Wacky cake" are one name; "Wacky cakes" is another. Empty when the name has no
 * letter or digit.
 */
export function recipeNameKey(name: string): string {
  let out = '';
  for (const ch of nameKey(name).normalize('NFKD')) {
    if (/[\p{L}\p{N}]/u.test(ch)) out += ch;
    else if (!/\p{M}/u.test(ch) && !APOSTROPHES.has(ch)) out += ' ';
  }
  return out.split(/\s+/u).filter(Boolean).join(' ').normalize('NFC');
}

/** The names other recipes have (#268), by `recipeNameKey`, each to the title of the recipe that has it. */
export interface TakenNames {
  titles: ReadonlyMap<string, string>;
  aliases: ReadonlyMap<string, string>;
}

/** The names of every recipe but `exceptId` (the one being edited). */
export function takenNames(
  recipes: readonly { id: string; title: string; aliases?: readonly string[] }[],
  exceptId?: string,
): TakenNames {
  const titles = new Map<string, string>();
  const aliases = new Map<string, string>();
  for (const recipe of recipes) {
    if (recipe.id === exceptId) continue;
    titles.set(recipeNameKey(recipe.title), recipe.title);
    for (const alias of recipe.aliases ?? []) aliases.set(recipeNameKey(alias), recipe.title);
  }
  return { titles, aliases };
}
