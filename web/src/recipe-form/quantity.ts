/**
 * Reading a line's quantity out of what the user typed ("2", "1 1/2", "2-3", "a pinch").
 *
 * The backend stores both the typed text and a number (`quantity`, a range's high end) and refuses a
 * line whose readable text disagrees with its number (domain/ranges.py, `quantity_text_problem`). The
 * form asks only for the text and derives the number from it here, so the two cannot drift apart.
 * This mirrors the backend's reading: numbers, decimals (point or comma), fractions, mixed numbers,
 * vulgar fractions and ranges. Text it cannot read is free text with no number, which the backend
 * accepts as is. Anything this gets wrong still comes back as a 422 on `quantity_text`, shown inline.
 */

const FRACTION_CLASS = '¼½¾⅐-⅞';
const SLASH = '[/⁄]';
const MIXED_HYPHEN = `\\d+-\\d+${SLASH}\\d+`;
const NUMBER_BODY = `${MIXED_HYPHEN}|\\d+\\s+\\d+${SLASH}\\d+|\\d+${SLASH}\\d+|\\d+(?:[.,]\\d+)?\\s*[${FRACTION_CLASS}]?|[${FRACTION_CLASS}]`;
// JavaScript has no atomic groups; a lookahead capture plus a backreference behaves like one, so
// "1-1/2" is never backtracked into the range 1 to 1/2. `n` is the capture group's number.
const atomicNumber = (n: number) => `(?=(${NUMBER_BODY}))\\${n}`;
const SEPARATOR = '(?:[-–—]|\\bto\\b)';
const UNIT_WORD = '(?:\\p{L}+\\.?\\s*)?';
const RANGE = new RegExp(
  `^\\s*${atomicNumber(1)}\\s*${UNIT_WORD}${SEPARATOR}\\s*${atomicNumber(2)}`,
  'u',
);
const LEADING_NUMBER = new RegExp(`^\\s*${atomicNumber(1)}`, 'u');
const RANGE_LIKE = new RegExp(
  `[\\d${FRACTION_CLASS}]\\s*${SEPARATOR}|${SEPARATOR}\\s*[\\d${FRACTION_CLASS}]`,
  'u',
);
const MIXED_HYPHEN_GLOBAL = new RegExp(MIXED_HYPHEN, 'gu');
const THOUSANDS_OR_DECIMAL = /^(\d+)[.,](\d{3})$/;

const FRACTION_VALUES: Record<string, number> = {
  '¼': 1 / 4,
  '½': 1 / 2,
  '¾': 3 / 4,
  '⅐': 1 / 7,
  '⅑': 1 / 9,
  '⅒': 1 / 10,
  '⅓': 1 / 3,
  '⅔': 2 / 3,
  '⅕': 1 / 5,
  '⅖': 2 / 5,
  '⅗': 3 / 5,
  '⅘': 4 / 5,
  '⅙': 1 / 6,
  '⅚': 5 / 6,
  '⅛': 1 / 8,
  '⅜': 3 / 8,
  '⅝': 5 / 8,
  '⅞': 7 / 8,
};

/** What typed quantity text means. */
export type QuantityReading =
  /** Nothing typed: no quantity ("to taste" lines leave it blank). */
  | { kind: 'empty' }
  /** A number or a range; `value` is the number (a range's high end), `low` a range's low end. */
  | { kind: 'number'; value: number; low: number | null }
  /** "1,000": a thousand or one; the form can't pick, so it asks the user to write it plainly. */
  | { kind: 'ambiguous'; readings: number[] }
  /** "3-2": a range whose low end is above its high end. */
  | { kind: 'backwards'; low: number; high: number }
  /** Text with no readable number ("a pinch"): stored as typed, with no quantity. */
  | { kind: 'free' };

class NoNumber extends Error {}

/** Every value one number match may mean: one, or two for a possible thousands separator. */
function readings(raw: string): [number] | [number, number] {
  const text = raw.trim().split(/\s+/u).join(' ');
  let fraction = 0;
  let whole = text;
  const last = text.at(-1) ?? '';
  if (last in FRACTION_VALUES) {
    fraction = FRACTION_VALUES[last] ?? 0;
    whole = text.slice(0, -1).trimEnd();
  }
  const ambiguous = THOUSANDS_OR_DECIMAL.exec(whole);
  const [, unit = '', thousandths = ''] = ambiguous ?? [];
  if (ambiguous && Number(unit) !== 0) {
    return [Number(unit + thousandths) + fraction, Number(`${unit}.${thousandths}`) + fraction];
  }
  return [parseOne(text)];
}

function parseOne(raw: string): number {
  const text = raw.replace(/⁄/gu, '/').replace(/,/gu, '.');
  if (text.includes('/')) {
    const spaced = text.replace(/-/gu, ' ');
    const cut = spaced.lastIndexOf(' ');
    const whole = cut >= 0 ? spaced.slice(0, cut) : '';
    const [numerator = '', denominator = ''] = spaced.slice(cut + 1).split('/');
    if (Number(denominator) === 0) throw new NoNumber();
    return (whole.trim() ? Number(whole) : 0) + Number(numerator) / Number(denominator);
  }
  const last = text.at(-1) ?? '';
  if (/[0-9]/u.test(last)) return Number(text);
  const head = text.slice(0, -1).trim();
  return (head ? Number(head) : 0) + (FRACTION_VALUES[last] ?? Number.NaN);
}

/** Read typed quantity text the way the backend does. */
export function readQuantity(typed: string): QuantityReading {
  if (typed.trim() === '') return { kind: 'empty' };
  try {
    const range = RANGE.exec(typed);
    if (range) {
      const lows = readings(range[1] ?? '');
      const highs = readings(range[2] ?? '');
      if (highs.length > 1) return { kind: 'ambiguous', readings: highs };
      const [high] = highs;
      if (lows.every((low) => low > high)) return { kind: 'backwards', low: lows[0], high };
      return { kind: 'number', value: high, low: lows.length === 1 ? lows[0] : null };
    }
    // Looks like a range but can't be read: free text, as the backend takes it.
    if (RANGE_LIKE.test(typed.replace(MIXED_HYPHEN_GLOBAL, ' '))) return { kind: 'free' };
    const leading = LEADING_NUMBER.exec(typed);
    if (!leading) return { kind: 'free' };
    const values = readings(leading[1] ?? '');
    if (values.length > 1) return { kind: 'ambiguous', readings: values };
    return { kind: 'number', value: values[0], low: null };
  } catch (error) {
    if (error instanceof NoNumber) return { kind: 'free' }; // "1/0" is no number
    throw error;
  }
}

/** The quantity to store for typed text: a reading's number, or null when there is none to store. */
export function quantityFor(typed: string): number | null {
  const reading = readQuantity(typed);
  return reading.kind === 'number' && reading.value > 0 ? reading.value : null;
}

const sameNumber = (a: number, b: number) =>
  Math.abs(a - b) <= 1e-6 * Math.max(Math.abs(a), Math.abs(b));

/**
 * Why typed text and the line's quantity can't be saved together, or null when they can. The form
 * keeps the quantity derived from the text, so this mostly catches text that needs rewriting.
 */
export function quantityProblem(typed: string, quantity: number | null): string | null {
  const reading = readQuantity(typed);
  switch (reading.kind) {
    case 'empty':
    case 'free':
      return null;
    case 'ambiguous': {
      if (quantity !== null && reading.readings.some((r) => sameNumber(r, quantity))) return null;
      const [thousands, decimal] = reading.readings;
      return `Could mean ${thousands} or ${decimal}: write it without the separator, e.g. ${thousands} or ${decimal}.`;
    }
    case 'backwards':
      return `The range starts above where it ends (${reading.low} to ${reading.high}).`;
    case 'number':
      if (reading.value <= 0) return 'Must be more than zero.';
      if (quantity === null || !sameNumber(reading.value, quantity)) {
        return `Reads ${reading.value}, but the stored quantity is ${quantity ?? 'empty'}: retype it.`;
      }
      return null;
  }
}
