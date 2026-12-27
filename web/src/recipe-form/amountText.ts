import type { DraftLine, UnitOut } from '../api/generated/recipeasy.schemas';
import { ambiguousSeparator, type LineDraft } from './draft';
import { findUnit, isMultiple, unitKey } from './units';

/*
 * What the form tells from an amount's text by itself, as it is typed: the unit it names, and whether
 * it already says the number stored. Only plain cases; the server (domain/ranges.py) reads the rest.
 */

// A number (or a range of two), the words after it, and once more: "2-3 cups", "1 lb 2 oz".
const NUMBER_THEN_WORDS =
  /^[^\p{L}()]*\p{N}[^\p{L}()]*(\p{L}[^\p{N}()]*)(?:\p{N}[^\p{L}()]*(\p{L}[^\p{N}()]*))?$/u;

/**
 * The weight or volume unit an amount names ("250 g"; of "1 lb 2 oz", lb), null if it names none or
 * says more than that. A count ("2 eggs") is not one: the line needs no unit for it.
 */
export function unitInAmount(text: string, units: readonly UnitOut[]): UnitOut | null {
  const [, ...words] = NUMBER_THEN_WORDS.exec(text.trim()) ?? [];
  const [first, second] = words
    .filter((word) => word !== undefined)
    .map((word) => findUnit(units, word));
  if (!first || first.dimension === 'count') return null;
  return second === undefined || second?.dimension === first.dimension ? first : null;
}

// One word of a unit's name, with a Hebrew abbreviation's quotes ('ק"ג') and a full stop ("fl.").
const WORD = /[\p{L}\p{M}'"’״׳]+\.?/gu;
/** The longest unit name is three words ("us fl oz"). */
const MAX_UNIT_WORDS = 3;

/** The unit a run of words starts with, its longest name first ("fl oz" of "fl oz, cold"). */
function leadingUnit(words: readonly string[], units: readonly UnitOut[]): UnitOut | null {
  for (let count = Math.min(MAX_UNIT_WORDS, words.length); count > 0; count--) {
    const unit = findUnit(units, words.slice(0, count).join(' '));
    if (unit !== null) return unit;
  }
  return null;
}

/**
 * Whether `text` still starts with a number and `unit`, whatever follows: "250 g (about 1 cup)". Not
 * for a lone "c", which with more after it may be a spoon ("c. de miel"): the server tells those apart.
 */
function startsWithUnit(text: string, unit: string, units: readonly UnitOut[]): boolean {
  const after = text.trim().slice(numberPart(text).length).trimStart();
  if (!/\p{N}/u.test(numberPart(text)) || !/^\p{L}/u.test(after) || /^c(?!\p{L})/iu.test(after))
    return false;
  const words = /^[^\p{N}()]*/u.exec(after)?.[0].match(WORD) ?? [];
  return leadingUnit(words, units)?.name === unit;
}

const hasWords = (text: string) => /\p{L}/u.test(text);
const numberPart = (text: string) => (/^[^\p{L}()]*/u.exec(text.trim())?.[0] ?? '').trim();

/**
 * The line's unit once its amount reads `text`: the one the text names, unless the cook chose one.
 * `typed` is the unit an earlier text gave, null if none did; it goes with a text that no longer
 * names it, but stays when more is typed after it ("250 g (about 1 cup)") or only its word is taken
 * out ("250 g" → "250").
 */
export function unitAfterTyping(
  line: Pick<LineDraft, 'quantityText' | 'unit'>,
  text: string,
  units: readonly UnitOut[],
  typed: string | null,
): { unit: string | null; typed: string | null } {
  if (line.unit !== null && line.unit !== typed) return { unit: line.unit, typed: null };
  const named = unitInAmount(text, units)?.name ?? null;
  const wordTakenOut =
    text.trim() !== '' &&
    !hasWords(text) &&
    (!hasWords(line.quantityText) || numberPart(text) === numberPart(line.quantityText));
  const stays = wordTakenOut || (typed !== null && startsWithUnit(text, typed, units));
  const unit = named ?? (stays ? line.unit : null);
  return { unit, typed: unit };
}

/** "250", "1.5", "2/3", "1 1/2" or "1½" as a number; null for anything else, a comma included. */
export function plainNumber(text: string): number | null {
  const spaced = text.replace(/(\d)([¼-¾⅐-⅞])/u, '$1 $2').normalize('NFKC');
  const [, whole, top, bottom] =
    /^(\d+(?:\.\d+)?)?\s*(?:(?<=^|\s)(\d+)\s*[/⁄]\s*(\d+))?$/u.exec(spaced.trim()) ?? [];
  if (whole === undefined && top === undefined) return null;
  return Number(whole ?? 0) + (top === undefined ? 0 : Number(top) / Number(bottom));
}

/**
 * A unit's word after `quantity` of it, as the server writes one (`_LABELS`, domain/display.py):
 * "cups" for 2 us_cup, "UK pint" for 1 uk_pint; free text is its own word.
 */
function unitWord(unit: string, quantity: number): string {
  const [, system, name] = /^(us|uk|il)_(.+)$/.exec(unit) ?? [null, null, unit];
  const word = name!.replaceAll('_', ' ');
  const plural = quantity > 1 && /^(cup|pint|quart|gallon)$/.test(word) ? 's' : '';
  const whose = system === 'uk' ? 'UK ' : system === 'il' && word === 'cup' ? 'Israeli ' : '';
  return `${whose}${word}${plural}`;
}

const COUNTS = new Set(['piece', 'clove', 'egg', 'stick']);

/**
 * A stored amount with its unit, to say it in a few words: "175" in g is "175 g". Text that has words
 * is said as it is, and so is a count ("3" of eggs), a multiple, and an amount with no unit. The
 * server says a base line by the same rule (`entered_amount`, domain/display.py).
 */
export function amountInWords(
  text: string,
  unit: string | null | undefined,
  quantity?: number | null,
): string {
  if (!unit?.trim() || hasWords(text) || isMultiple(unit) || COUNTS.has(unitKey(unit))) return text;
  return `${text} ${unitWord(unit.trim(), quantity ?? plainNumber(text) ?? 2)}`;
}

/**
 * The measure an import took from its text's brackets in the line's unit, not its leading number
 * ("1/2 tsp (3g)" as 3 g), to show in place of the text; null for any other. Only a number that
 * writes short and exactly ("3", "113.4"): "⅓ cup" kept as 0.3333… stays as written.
 */
export function preciseMeasure(line: DraftLine): number | null {
  const { amount_in_brackets, quantity } = line;
  return amount_in_brackets &&
    quantity !== null &&
    quantity !== undefined &&
    Number(quantity.toPrecision(6)) === quantity
    ? quantity
    : null;
}

/**
 * An amount that is one number and the line's unit ("175 g" in g) without the unit ("175"), which
 * stands beside it; any other text as it is. Only where nothing changes by it: the number stored, and
 * the amount as shown and exported. An export writes an amount as typed, so "175 grams" is left, as is
 * "175g". The table `backend/tests/fixtures/amounts/tidied.json` holds this and the server together.
 */
export function tidyAmount(text: string, unit: string | null, units: readonly UnitOut[]): string {
  const number = numberPart(text);
  const quantity = plainNumber(number);
  const known = unit === null ? null : findUnit(units, unit);
  if (known === null || quantity === null || !(quantity > 0 && Number.isFinite(quantity)))
    return text;
  if (ambiguousSeparator(number) !== null) return text;
  const word = unitWord(known.name, quantity);
  if (known.dimension === 'count' || text.trim() !== `${number} ${word}`) return text;
  // The word alone may name another unit: "2 tbsp" is the US spoon, also beside the 15 ml one.
  return findUnit(units, word) === known ? number : text;
}

/** Whether an amount's text already says `quantity` in the line's unit, so there is nothing to add. */
export function amountAsTyped(
  text: string,
  quantity: number,
  unit: string | null,
  units: readonly UnitOut[],
): boolean {
  const typed = plainNumber(numberPart(text));
  if (typed === null || typed.toPrecision(6) !== quantity.toPrecision(6)) return false;
  const words = text.trim().slice(numberPart(text).length).trim();
  if (words === '') return true;
  if (unit === null) {
    // So many of them, whatever they are called ("3 cloves"), but for a weight or a volume: "250 g"
    // stored without its unit is 250 of them.
    const each = words.match(WORD) ?? [];
    const measured = each.some((_, at) => {
      const named = leadingUnit(each.slice(at), units);
      return named !== null && named.dimension !== 'count';
    });
    return !measured && !/[\p{N}(]/u.test(words);
  }
  const named = findUnit(units, words);
  return named === null ? isMultiple(words) && isMultiple(unit) : named === findUnit(units, unit);
}
