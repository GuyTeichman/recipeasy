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

/** The unit words that say how much, as keys (`unitWords`). */
export interface UnitWords {
  /** Every unit's names, but those that are the food after a number ("3 egg yolks", "6 whole cloves"). */
  any: ReadonlySet<string>;
  /** A weight or volume's, of two letters or more: an amount's with "of" after it, or a measure word before. */
  measures: ReadonlySet<string>;
  /** A spoon's, never a food's first word. */
  spoons: ReadonlySet<string>;
}

const NOT_UNITS = new Set(['egg', 'eggs', 'whole', 'item', 'items']);
const SPOONS = new Set(['us_tsp', 'us_tbsp', 'il_tsp', 'il_tbsp']);
const NO_UNIT_WORDS: UnitWords = { any: new Set(), measures: new Set(), spoons: new Set() };

/** The words of the units, as the server's proposed name for a new ingredient reads them. */
export function unitWords(units: readonly UnitOut[]): UnitWords {
  const keys = (unit: UnitOut) => [unit.name, ...unit.aliases].map(unitKey);
  return {
    any: new Set(units.flatMap(keys).filter((word) => !NOT_UNITS.has(word))),
    measures: new Set(
      units
        .filter((unit) => unit.dimension !== 'count')
        .flatMap(keys)
        .filter((word) => word.length > 1),
    ),
    spoons: new Set(units.filter((unit) => SPOONS.has(unit.name)).flatMap(keys)),
  };
}

// As the server's proposed name reads how much a name says (ingredient_matching.py, #384).
const BRACKETED_AMOUNT = /\([^()]*\d[^()]*\)|\[[^[\]]*\d[^[\]]*\]/;
const NUMBER =
  '(?:\\d+(?:[.,/\u2044]\\d+)?[\u00bc-\u00be\u2150-\u215e]?|[\u00bc-\u00be\u2150-\u215e])';
const AMOUNT_WORD = new RegExp(
  `^${NUMBER}(?:[-\u2013x\u00d7]${NUMBER})*[x\u00d7]?(?<unit>\\p{L}\\S*)?$`,
  'u',
);
const MEASURE_WORDS = new Set(['heaped', 'heaping', 'level', 'rounded', 'scant', 'generous']);
const HEBREW_MEASURE_WORDS = new Set(
  ['גדוש', 'שטוח', 'מחוק'].flatMap((word) => [word, `${word}ה`, `${word}ים`, `${word}ות`]),
);

/** Whether a unit's word is plural ("cups", "כוסות"): a measure, where "cup cakes" may be a food. */
function isPlural(typed: string): boolean {
  const last = typed.split(' ').at(-1) ?? '';
  return (last.length > 2 && last.endsWith('s')) || /(?:ות|ים)$/.test(last);
}

/** Whether a word is a blend's two parts in a hundred ("80/20"), the product's, not an amount. */
function isRatio(word: string): boolean {
  const parts = /^(\d+)\/(\d+)$/.exec(word);
  return parts !== null && Number(parts[1]) + Number(parts[2]) === 100;
}

/**
 * Whether a name says how much, as the server's proposed name leaves it out: a bracketed amount
 * anywhere, or a leading amount, measure word, spoon or plural unit ("200 g …", "heaped tbsp …",
 * "cup of …", "Cups …"). A
 * number or unit word that may be the food's own is not: "gram flour", "00 flour", "80/20 beef", "7up".
 */
function saysHowMuch(name: string, units: UnitWords): boolean {
  if (BRACKETED_AMOUNT.test(name)) return true;
  const words = name
    .split(/\s+/)
    .map((word) => word.toLowerCase().replace(/^[,;:]+|[,;:]+$/g, ''))
    .filter(Boolean);
  let measured = false; // a measure word came before: "heaped tbsp"
  for (const [at, word] of words.entries()) {
    const amount = AMOUNT_WORD.exec(word);
    if (amount !== null) {
      if (/^0\d/.test(word) || isRatio(word)) return false;
      const tail = amount.groups?.unit;
      return tail === undefined || units.any.has(unitKey(tail));
    }
    if (['a', 'an', 'x', '\u00d7'].includes(word)) continue;
    if (MEASURE_WORDS.has(word)) {
      measured = true;
      continue;
    }
    if (HEBREW_MEASURE_WORDS.has(word)) return true;
    for (const count of [3, 2, 1]) {
      const typed = unitKey(words.slice(at, at + count).join(' '));
      if (at + count > words.length || !units.measures.has(typed)) continue;
      const after = words[at + count];
      return (
        measured || units.spoons.has(typed) || isPlural(typed) || after === 'of' || after === 'של'
      );
    }
    return false;
  }
  return false;
}

/**
 * The alias to offer for an imported line: its name, when the cook picked an ingredient the import
 * did not match and the ingredient does not already answer to that name; null otherwise, and for a
 * name that says how much (`saysHowMuch`).
 */
export function aliasOffer(
  imported: ImportedLine,
  item: LineItem | null,
  ingredient: { name: string; aliases: readonly string[] } | undefined,
  units: UnitWords = NO_UNIT_WORDS,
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
