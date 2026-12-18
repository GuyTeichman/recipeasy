/**
 * The plural a counted line shows when an ingredient has no stored plural ("3 eggs"). Mirrors the
 * server's rule (backend domain/inflection.py, `counted_name`), only to show it as the plural
 * field's placeholder; the server applies it.
 */

const IRREGULAR: Record<string, string> = {
  leaf: 'leaves',
  loaf: 'loaves',
  half: 'halves',
  knife: 'knives',
  potato: 'potatoes',
  tomato: 'tomatoes',
  mango: 'mangoes',
};

/** One word's English plural; unchanged if it ends in s or has a letter outside the Latin script. */
function pluralWord(word: string): string {
  const letters = [...word].filter((ch) => /\p{L}/u.test(ch));
  if (letters.length === 0 || !letters.every((ch) => /\p{Script=Latin}/u.test(ch))) return word;
  const lower = word.toLowerCase();
  // A word in capitals ("UHT") takes its ending in capitals, as on the server.
  const caps = word.length > 1 && word === word.toUpperCase();
  const cased = (ending: string) => (caps ? ending.toUpperCase() : ending);
  const irregular = IRREGULAR[lower];
  if (irregular !== undefined) return caps ? irregular.toUpperCase() : word[0] + irregular.slice(1);
  if (lower.endsWith('s')) return word;
  if (/[^aeiou]y$/.test(lower)) return word.slice(0, -1) + cased('ies');
  if (/(x|z|ch|sh)$/.test(lower)) return word + cased('es');
  return word + cased('s');
}

/** The name as a line shows it: a plain sentence-case first word, with no later capital, starts lower case. */
function lineName(name: string): string {
  const space = name.indexOf(' ');
  const first = space === -1 ? name : name.slice(0, space);
  const rest = space === -1 ? '' : name.slice(space);
  const tail = first.slice(1);
  const plain =
    first.slice(0, 1) !== first.slice(0, 1).toLowerCase() &&
    tail === tail.toLowerCase() &&
    rest === rest.toLowerCase();
  return plain ? first.slice(0, 1).toLowerCase() + name.slice(1) : name;
}

/** The plural the rules give `name` after a count above 1: "Garlic clove" → "garlic cloves". */
export function pluralByRule(name: string): string {
  const trimmed = name.trim();
  if (trimmed === '') return '';
  const shown = lineName(trimmed);
  const space = shown.lastIndexOf(' ');
  return shown.slice(0, space + 1) + pluralWord(shown.slice(space + 1));
}
