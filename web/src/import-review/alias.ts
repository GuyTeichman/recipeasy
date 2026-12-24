/**
 * Remembering an import correction as an alias (#177): when the cook picks another ingredient for an
 * imported line than the one it matched (or none), the review offers to save the line's name as an
 * alias of the picked one, so the next import matches it. Offered, never done unasked; the server
 * refuses a name that is another ingredient's name, alias or plural, and its reason is shown.
 */
import { apiError } from '../api/errors';
import type { IngredientOut, IngredientReplace } from '../api/generated/recipeasy.schemas';
import type { LineItem } from '../recipe-form/draft';
import type { ImportedLine } from './review';

/** Text with its invisible format characters (soft hyphen, zero-width space) dropped, spacing collapsed. */
const visible = (text: string) =>
  text
    .replace(/\p{Cf}/gu, '')
    .split(/\s+/)
    .filter(Boolean)
    .join(' ');

/**
 * A name as the server's name key reads it: NFKC, format characters dropped, case folded (upper then
 * lower, not locale-dependent, so "ß" folds with "SS" as Python's casefold does), spacing collapsed.
 */
const key = (name: string) => visible(name.normalize('NFKC')).toUpperCase().toLowerCase();

/** A name's key, and what it would be in the singular by the usual English endings. */
function forms(name: string): string[] {
  const whole = key(name);
  const cut = (ending: string, to = '') =>
    whole.endsWith(ending) ? [whole.slice(0, -ending.length) + to] : [];
  return [whole, ...cut('s'), ...cut('es'), ...cut('ies', 'y'), ...cut('ves', 'f')];
}

/** Whether two names are one but for case, spacing and a plural: "eggs" and "Egg". */
export function sameName(a: string, b: string): boolean {
  const other = forms(b);
  return forms(a).some((form) => other.includes(form));
}

/**
 * The alias to offer for an imported line: its name, when the cook picked an ingredient the import
 * did not match and the ingredient does not already answer to that name; null otherwise.
 */
export function aliasOffer(
  imported: ImportedLine,
  item: LineItem | null,
  ingredient: { name: string; aliases: readonly string[] } | undefined,
): string | null {
  if (item === null || item.kind !== 'ingredient' || item.id === imported.matchedId) return null;
  if (imported.unparsed || imported.name === null) return null;
  const alias = visible(imported.name);
  if (!alias) return null;
  const known = ingredient ? [ingredient.name, ...ingredient.aliases] : [item.name];
  return known.some((name) => key(name) === key(alias)) ? null : alias;
}

/**
 * The stored ingredient as the full PUT that adds `alias` to it, changing nothing else; null when it
 * already answers to the name (a save tried before, or another line with the same name).
 */
export function withAlias(stored: IngredientOut, alias: string): IngredientReplace | null {
  if ([stored.name, ...stored.aliases].some((name) => key(name) === key(alias))) return null;
  const body = asReplace(stored);
  return { ...body, aliases: [...body.aliases, alias] };
}

/** A stored ingredient as the PUT that stores it unchanged: no id, and no display_as_count (#169). */
export function asReplace(stored: IngredientOut): IngredientReplace {
  const { id: _id, display_as_count: _count, ...body } = stored;
  return body;
}

/** Why the server refused to save an alias, in its own words. */
export function aliasRefusal(error: unknown): string {
  return apiError(error).reason ?? 'the server could not be reached';
}
