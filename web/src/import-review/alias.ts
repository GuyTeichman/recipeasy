/**
 * Remembering an import correction as an alias (#177): when the cook picks another ingredient for an
 * imported line than the one it matched (or none), the review offers to save the line's name as an
 * alias of the picked one, so the next import matches it. Offered, never done unasked; the server
 * refuses a name that is another ingredient's name, alias or plural, and its reason is shown. A name
 * that says how much ("(400 g) coconut cream", "heaped tbsp sugar") is never offered (#384).
 */
import { apiError } from '../api/errors';
import type { IngredientOut, IngredientReplace, UnitOut } from '../api/generated/recipeasy.schemas';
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

/** A unit's name as the server looks it up: case, accents, dots and underscores aside, Hebrew quotes as ASCII. */
const unitKey = (name: string) =>
  name
    .normalize('NFD')
    .replace(/\p{M}/gu, '')
    .toLowerCase()
    .replace(/[\u05f3\u2019]/g, "'")
    .replace(/[\u05f4\u201c\u201d]/g, '"')
    .replace(/[._]/g, ' ')
    .split(/\s+/)
    .filter(Boolean)
    .join(' ');

/**
 * The words of every weight and volume, as keys: what a name saying how much has in it. Not a count's
 * ("egg" is also the food), nor one letter ("c", "g", "l"), too short to tell a unit by.
 */
export function unitWords(units: readonly UnitOut[]): ReadonlySet<string> {
  return new Set(
    units
      .filter((unit) => unit.dimension !== 'count')
      .flatMap((unit) => [unit.name, ...unit.aliases].map(unitKey))
      .filter((word) => word.length > 1),
  );
}

/** Whether a name says how much: a number, or a weight or volume's word, alone or of up to three. */
function saysHowMuch(name: string, units: ReadonlySet<string>): boolean {
  if (/\p{N}/u.test(name)) return true;
  const words = unitKey(name)
    .split(' ')
    .map((word) => word.replace(/^[([,;:]+|[)\],;:]+$/g, ''))
    .filter(Boolean);
  return words.some((_, start) =>
    [1, 2, 3].some(
      (count) =>
        start + count <= words.length && units.has(words.slice(start, start + count).join(' ')),
    ),
  );
}

/**
 * The alias to offer for an imported line: its name, when the cook picked an ingredient the import
 * did not match and the ingredient does not already answer to that name; null otherwise, and for a
 * name with a number or a unit's word in it (`unitWords`).
 */
export function aliasOffer(
  imported: ImportedLine,
  item: LineItem | null,
  ingredient: { name: string; aliases: readonly string[] } | undefined,
  units: ReadonlySet<string> = new Set(),
): string | null {
  if (item === null || item.kind !== 'ingredient' || item.id === imported.matchedId) return null;
  if (imported.unparsed || imported.name === null) return null;
  const alias = visible(imported.name);
  if (!alias || saysHowMuch(alias, units)) return null;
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
