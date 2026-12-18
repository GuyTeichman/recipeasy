/**
 * Remembering an import correction as an alias (#177): when the cook picks another ingredient for an
 * imported line than the one it matched (or none), the review offers to save the line's name as an
 * alias of the picked one, so the next import matches it. Offered, never done unasked; the server
 * refuses a name that is another ingredient's name, alias or plural, and its reason is shown.
 */
import type { IngredientOut, IngredientReplace } from '../api/generated/recipeasy.schemas';
import type { LineItem } from '../recipe-form/draft';
import type { ImportedLine } from './review';

/** A name as the catalogue compares names, near enough to skip offering one it already has. */
const key = (name: string) =>
  name.normalize('NFKC').toLocaleLowerCase().split(/\s+/).join(' ').trim();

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
  const alias = imported.name.split(/\s+/).join(' ').trim();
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
  // No id, and no display_as_count, which measured_as replaced (#169).
  const { id: _id, display_as_count: _count, ...body } = stored;
  return { ...body, aliases: [...stored.aliases, alias] };
}

/** Why the server refused to save an alias, in its own words. */
export function aliasRefusal(error: unknown): string {
  const detail = (error as { info?: { detail?: unknown } } | null)?.info?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    const message = (detail[0] as { msg?: unknown } | undefined)?.msg;
    if (typeof message === 'string') return message;
  }
  return 'the server could not be reached';
}
