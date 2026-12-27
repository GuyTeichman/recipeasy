import type { RecipeDraft } from './draft';
import { isolated, listed, plural } from '../text';

type Usage = Pick<RecipeDraft, 'lines' | 'steps'>;

/** A line or step, by key, with the numbers (from 1) of the other steps that use it. */
export interface UsedInput {
  key: string;
  usedIn: number[];
}

/** A step's "Uses" list in three parts (#484), each in the recipe's order: lines first, then steps. */
export interface UsesGroups {
  /** What the step uses now: its ticked lines, and its ticked steps (a later one too, to untick). */
  own: { lines: string[]; steps: string[] };
  /** What no step uses yet: lines, and the step just before while nothing uses its result. */
  notYet: { lines: string[]; steps: string[] };
  /** The rest, behind "Show all": lines other steps use, and the other earlier steps. */
  rest: { lines: UsedInput[]; steps: UsedInput[] };
}

/** The numbers (from 1) of the steps that use each line and step, by its key. */
export function stepUsers(draft: Usage): Map<string, number[]> {
  const found = new Map<string, number[]>();
  draft.steps.forEach((step, index) => {
    for (const key of new Set([...step.inputLineKeys, ...step.inputStepKeys])) {
      found.set(key, [...(found.get(key) ?? []), index + 1]);
    }
  });
  return found;
}

/**
 * A step's "Uses" list, grouped so the likely inputs come first (#484): what it uses, then what no
 * step uses yet, then the rest, each marked with the steps it is used in.
 */
export function usesGroups(draft: Usage, index: number): UsesGroups {
  const step = draft.steps[index];
  const usedBy = stepUsers(draft);
  const own = (key: string) =>
    step !== undefined && (step.inputLineKeys.includes(key) || step.inputStepKeys.includes(key));
  const others = (key: string) => (usedBy.get(key) ?? []).filter((n) => n !== index + 1);
  const earlier = draft.steps.slice(0, index);
  const previous = earlier.at(-1);
  const groups: UsesGroups = {
    own: {
      lines: draft.lines.filter((l) => own(l.key)).map((l) => l.key),
      steps: draft.steps.filter((s, i) => i !== index && own(s.key)).map((s) => s.key),
    },
    notYet: { lines: [], steps: [] },
    rest: { lines: [], steps: [] },
  };
  for (const { key } of draft.lines) {
    if (own(key)) continue;
    const usedIn = others(key);
    if (usedIn.length === 0) groups.notYet.lines.push(key);
    else groups.rest.lines.push({ key, usedIn });
  }
  for (const { key } of earlier) {
    if (own(key)) continue;
    const usedIn = others(key);
    if (key === previous?.key && usedIn.length === 0) groups.notYet.steps.push(key);
    else groups.rest.steps.push({ key, usedIn });
  }
  return groups;
}

/**
 * What the recipe leaves unused (#484): the lines no step uses, and the steps, but the last, whose
 * result no step uses. By key; nothing for a recipe with no steps, which has no inputs to tick.
 */
export function unusedInputs(draft: Usage): { lines: string[]; steps: string[] } {
  if (draft.steps.length === 0) return { lines: [], steps: [] };
  const usedBy = stepUsers(draft);
  return {
    lines: draft.lines.filter((l) => !usedBy.has(l.key)).map((l) => l.key),
    steps: draft.steps
      .slice(0, -1)
      .filter((s) => !usedBy.has(s.key))
      .map((s) => s.key),
  };
}

const VULGAR: Record<string, number> = {
  '½': 1 / 2,
  '⅓': 1 / 3,
  '⅔': 2 / 3,
  '¼': 1 / 4,
  '¾': 3 / 4,
  '⅕': 1 / 5,
  '⅛': 1 / 8,
  '⅜': 3 / 8,
  '⅝': 5 / 8,
  '⅞': 7 / 8,
};

/**
 * How much of its input a portion is, when it is a plain fraction ("½", "1/3", "0.25", "1 ½"); a
 * blank one is the whole. Null for an amount ("1 tbsp"), which says nothing of what is left.
 */
export function portionFraction(text: string): number | null {
  const value = text.trim().replace(/⁄/g, '/');
  if (value === '') return 1;
  const match = /^(?:(\d+)\s+)?(?:(\d+(?:\.\d+)?)|(\d+)\/(\d+)|([½⅓⅔¼¾⅕⅛⅜⅝⅞]))$/u.exec(value);
  if (match === null) return null;
  const [, whole, decimal, top, bottom, vulgar] = match;
  if (whole !== undefined && decimal !== undefined) return null;
  const part =
    decimal !== undefined
      ? Number(decimal)
      : top !== undefined
        ? Number(bottom) === 0
          ? NaN
          : Number(top) / Number(bottom)
        : VULGAR[vulgar ?? ''];
  const total = Number(whole ?? 0) + (part ?? NaN);
  return Number.isFinite(total) && total > 0 ? total : null;
}

const SAME = 1e-6;
const SYMBOLS = Object.entries(VULGAR);

/** A fraction as a cook writes it: "½", "1 ¼", "5/12", else a decimal. */
export function fractionText(value: number): string {
  const whole = Math.floor(value + SAME);
  const part = value - whole;
  if (part < SAME) return String(whole);
  const symbol = SYMBOLS.find(([, v]) => Math.abs(v - part) < SAME)?.[0];
  let written = symbol;
  for (let bottom = 2; written === undefined && bottom <= 12; bottom++) {
    const top = Math.round(part * bottom);
    if (Math.abs(top / bottom - part) < SAME) written = `${top}/${bottom}`;
  }
  written ??= String(Math.round(part * 100) / 100);
  return whole > 0 ? `${whole} ${written}` : written;
}

const steps = (numbers: readonly number[]) =>
  `${numbers.length === 1 ? 'step' : 'steps'} ${listed(numbers.map(String))}`;

/**
 * What the recipe's step inputs leave wrong, by the rule that each ingredient, and each step but the
 * last, is used once, or in parts that add up to the whole (#484): what no step uses, what two steps
 * use whole, and what is used only in part, or more than whole. Plain sentences, in the recipe's
 * order. A blank portion is the whole, or what is left beside other uses, as the server reads it.
 * `name` names a line by key, null for a blank one; an optional or blank line is never named as
 * unused. A portion given as an amount ("1 tbsp") says nothing of the rest: nothing is claimed.
 */
export function usageNotes(draft: Usage, name: (lineKey: string) => string | null): string[] {
  const unused = unusedInputs(draft);
  const unusedLines = unused.lines.flatMap((key) => {
    const line = draft.lines.find((l) => l.key === key);
    const called = name(key);
    return line?.optional || !called ? [] : [called];
  });
  const notes: string[] = [];
  if (unusedLines.length > 0) {
    const times = new Map<string, number>();
    for (const called of unusedLines) times.set(called, (times.get(called) ?? 0) + 1);
    const named = [...times].map(([called, n]) =>
      n === 1 ? isolated(called) : `${isolated(called)}, ${n === 2 ? 'twice' : `${n} times`}`,
    );
    notes.push(`${plural(unusedLines.length, 'ingredient')} no step uses yet: ${listed(named)}.`);
  }
  if (unused.steps.length > 0) {
    const numbers = unused.steps.map((key) => draft.steps.findIndex((s) => s.key === key) + 1);
    notes.push(`No later step uses ${steps(numbers)}.`);
  }
  const inputs = [
    ...draft.lines.flatMap((l) => {
      const called = name(l.key);
      return called ? [{ key: l.key, called: isolated(called), start: isolated(called) }] : [];
    }),
    ...draft.steps.slice(0, -1).map((s, i) => ({
      key: s.key,
      called: `step ${i + 1}`,
      start: `Step ${i + 1}`,
    })),
  ];
  for (const { key, called, start } of inputs) {
    const uses = draft.steps.flatMap((s, i) => {
      if (!s.inputLineKeys.includes(key) && !s.inputStepKeys.includes(key)) return [];
      const text = (s.portions[key] ?? '').trim();
      return [{ number: i + 1, text, fraction: portionFraction(text) }];
    });
    // As the server reads them (domain/portions.py): a blank portion is the whole, or what is left
    // beside other uses; a whole typed out ("1") is the whole; any other is a part.
    const blank = uses.filter((use) => use.text === '');
    const typedWhole = uses.filter(
      (use) => use.text !== '' && use.fraction !== null && Math.abs(use.fraction - 1) < SAME,
    );
    const parts = uses.filter((use) => use.text !== '' && !typedWhole.includes(use));
    const whole = [...blank, ...typedWhole].sort((a, b) => a.number - b.number);
    if (parts.length === 0) {
      if (whole.length >= 2) {
        notes.push(`${start} is used whole by ${steps(whole.map((use) => use.number))}.`);
      }
      continue;
    }
    if (typedWhole.length > 0) {
      notes.push(
        `${start} is used whole by ${steps(typedWhole.map((use) => use.number))} and in part by ${steps(parts.map((use) => use.number))}.`,
      );
      continue;
    }
    // An amount ("1 tbsp") says nothing of how much is left: nothing is claimed.
    if (!parts.every((use) => use.fraction !== null)) continue;
    const sum = parts.reduce((total, use) => total + use.fraction!, 0);
    // A decimal is rounded as typed ("0.33" for a third): within 2 % of the whole is the whole.
    const near = parts.some((use) => /\./.test(use.text)) ? 0.02 : SAME;
    if (sum > 1 + near) {
      const each = parts.map((use) => `${fractionText(use.fraction!)} in step ${use.number}`);
      notes.push(`More than all of ${called} is used: ${listed(each)}.`);
    } else if (blank.length === 0 && sum < 1 - near) {
      notes.push(`Only ${fractionText(sum)} of ${called} is used.`);
    }
  }
  return notes;
}

/** Which group of a step's "Uses" list a line or step is in. */
export type Place = 'own' | 'notYet' | 'rest';

/** Each line and step a step can use, by key, with the group it is in. */
export function placesOf(groups: UsesGroups): Map<string, Place> {
  return new Map<string, Place>([
    ...[...groups.own.lines, ...groups.own.steps].map((key) => [key, 'own'] as const),
    ...[...groups.notYet.lines, ...groups.notYet.steps].map((key) => [key, 'notYet'] as const),
    ...[...groups.rest.lines, ...groups.rest.steps].map(({ key }) => [key, 'rest'] as const),
  ]);
}
