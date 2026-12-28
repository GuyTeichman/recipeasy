/**
 * What an imported draft asks of the cook (#376): the questions on each line, the small guesses a dot
 * marks, and the summary of both. All of it is worked out from the draft, the form and what the cook
 * has kept as it is, so it goes as the form is edited. Nothing here changes a line.
 *
 * A mark at medium alone is not a guess: a model and loose text cap every part they read. What reading
 * a line had to assume is told apart by the server (`assumed`, worked out from the line's own text).
 */
import type {
  DraftLineAssumedItem,
  ImportJobOut,
  QuantityHintOut,
  UnitOut,
} from '../api/generated/recipeasy.schemas';
import { type LineDraft, type RecipeDraft, titleProblem } from '../recipe-form/draft';
import { lineParts, recipeWithVariant, SIZE_LABELS } from '../recipe-form/lineLabel';
import { findUnit, isMultiple } from '../recipe-form/units';
import { sameName } from './alias';
import { activeMarks, type ImportedLine, markLabel, type Review } from './review';
import { isolated } from '../text';

/** What the questions are worked out from, beside the line itself. */
export interface Facts {
  review: Review;
  initial: RecipeDraft;
  /** The form paths the cook has kept as they are. */
  checked: ReadonlySet<string>;
  /** The unusual amounts still to look at (#143). */
  hints: readonly QuantityHintOut[];
  /** What each ingredient answers to, by id. */
  known: ReadonlyMap<
    string,
    { name: string; aliases: readonly string[]; plural_name?: string | null }
  >;
  /** The names of recipes' variants, by id: read once a line uses one. */
  variantNames?: ReadonlyMap<string, string>;
}

const NO_NAMES: ReadonlyMap<string, string> = new Map();

/** One thing to ask about a line. `paths`: the form's fields it is about, all settled by one answer. */
export type LineQuestion = { paths: string[] } & (
  | {
      /**
       * line: nothing was read of it. ingredient: none is picked. unsure: read whole, but not
       * surely. no-amount: one is written, and was not read as the line's.
       */
      kind: 'line' | 'ingredient' | 'unsure' | 'no-amount';
    }
  /** A part that is written and was not read, by its name in the form ("unit"). */
  | { kind: 'unread'; field: string }
  | { kind: 'range'; low: number; high: number }
  | { kind: 'unusual'; hint: QuantityHintOut }
);

/** The marks of one line that still apply, by field ("unit"). */
function lineMarks(line: LineDraft, { review, initial, checked }: Facts) {
  const prefix = `lines.${line.key}.`;
  const own = Object.fromEntries(
    Object.entries(review.marks).filter(([path]) => path.startsWith(prefix)),
  );
  const active = activeMarks(own, initial, { ...initial, lines: [line] }, checked);
  return new Map(Object.entries(active).map(([path, level]) => [path.slice(prefix.length), level]));
}

/** The questions still open on a line, as it is in the form now; none for a line the cook added. */
export function lineQuestions(line: LineDraft, facts: Facts): LineQuestion[] {
  const { review, initial, checked, hints } = facts;
  const source = review.lineSources[line.key];
  const path = (field: string) => `lines.${line.key}.${field}`;
  const questions: LineQuestion[] = [];
  if (source !== undefined) {
    const marks = lineMarks(line, facts);
    const low = [...marks].flatMap(([field, level]) => (level === 'low' ? [field] : []));
    // What was read, however unsurely, can be shown whole and vouched for at once; what was not, cannot.
    const isRead: Record<string, boolean> = {
      quantity_text: typeof source.quantity === 'number',
      unit: line.unit !== null,
      item: line.item !== null,
      item_size: line.itemSize !== null,
      prep_note: line.prepNote !== '',
    };
    const unread = low.filter((field) => !isRead[field]);
    const unsure = low.filter((field) => isRead[field]);
    if (source.status === 'unparsed' && line.item === null && unread.includes('quantity_text')) {
      questions.push({ kind: 'line', paths: ['quantity_text', 'item'].map(path) });
    } else {
      if (line.item === null) questions.push({ kind: 'ingredient', paths: [path('item')] });
      if (unsure.length > 0) questions.push({ kind: 'unsure', paths: unsure.map(path) });
      for (const field of unread) {
        if (field !== 'item') questions.push({ kind: 'unread', field, paths: [path(field)] });
      }
    }
    // Only where the line says how much: of plain "Salt" nothing was missed.
    if (
      marks.get('quantity_text') === 'medium' &&
      line.quantityText.trim() === '' &&
      assumes(review, line.key, 'quantity')
    ) {
      questions.push({ kind: 'no-amount', paths: [path('quantity_text')] });
    }
    const amount = path('quantity_text');
    const before = initial.lines.find((other) => other.key === line.key);
    if (
      typeof source.range_low === 'number' &&
      typeof source.quantity === 'number' &&
      !low.includes('quantity_text') &&
      !source.checked?.includes('quantity') &&
      !checked.has(amount) &&
      line.quantityText === before?.quantityText
    ) {
      questions.push({
        kind: 'range',
        low: source.range_low,
        high: source.quantity,
        paths: [amount],
      });
    }
  }
  for (const hint of hints) {
    if (hint.keys.includes(line.key)) questions.push({ kind: 'unusual', hint, paths: [] });
  }
  return questions;
}

/**
 * Every part a line was read as, in words, for the cook to vouch for at once: the amount with the
 * ingredient, then the rest. The unit is named too, unless the amount is written in just that one: "2 T"
 * and "2 cups (500 ml)" do not say which was read.
 */
export function readAs(
  line: LineDraft,
  units: readonly UnitOut[],
  variantNames: ReadonlyMap<string, string> = NO_NAMES,
): string[] {
  const { amount, name: title } = lineParts(line, units);
  const name = recipeWithVariant(title, line.item?.variantId, variantNames);
  const words = line.quantityText.match(/\p{L}+/gu)?.join(' ') ?? '';
  const unsaid =
    amount === '' || (words !== '' && (findUnit(units, words)?.name ?? words) !== line.unit);
  return [
    [amount, name].filter(Boolean).join(' '),
    line.item?.kind === 'recipe' && 'a recipe',
    line.unit !== null && unsaid && `unit: ${findUnit(units, line.unit)?.label ?? line.unit}`,
    line.itemSize !== null && SIZE_LABELS[line.itemSize],
    line.prepNote.trim(),
    line.optional && 'optional',
  ].filter((part): part is string => typeof part === 'string' && part !== '');
}

/** Whether a line is no longer as the draft was opened with it: changed, or a question on it answered. */
export function unlikeRead(line: LineDraft, { initial, checked }: Facts): boolean {
  const before = initial.lines.find((other) => other.key === line.key);
  if (before === undefined) return false;
  const held = (of: LineDraft) =>
    JSON.stringify([
      [of.quantityText, of.known ?? null, of.unit, of.itemSize],
      [of.item, of.optional, of.prepNote],
    ]);
  return (
    held(line) !== held(before) ||
    [...checked].some((path) => path.startsWith(`lines.${line.key}.`))
  );
}

// The US measures an unqualified word is read as: one assumption about the whole recipe, said once.
const MEASURES = new Set(['us_cup', 'us_pint', 'us_quart', 'us_gallon', 'us_fl_oz']);

const assumes = (review: Review, key: string, part: DraftLineAssumedItem) =>
  review.lineSources[key]?.assumed?.includes(part) ?? false;

/** Whether the line reads "<amount> <name>", then nothing or a note: all of its words are accounted for. */
function restates(imported: ImportedLine, amount: string | null | undefined): boolean {
  const words = (text: string) => text.toLowerCase().split(/\s+/).filter(Boolean).join(' ');
  const text = words(imported.text);
  const said = words(`${amount ?? ''} ${imported.name ?? ''}`);
  return text.startsWith(said) && /^\s*(?:$|[,(;])/.test(text.slice(said.length));
}

/** A field read with a small guess, and what the guess is. */
export interface Guess {
  path: string;
  text: string;
}

/** The small guesses on a line that the cook has not changed since: what its dot stands for. */
export function lineGuesses(line: LineDraft, facts: Facts): Guess[] {
  const { review, known } = facts;
  const imported = review.lines[line.key];
  if (imported === undefined || imported.unparsed) return [];
  const source = review.lineSources[line.key];
  const marks = lineMarks(line, facts);
  const guessed = (field: string, part: DraftLineAssumedItem) =>
    marks.get(field) === 'medium' && assumes(review, line.key, part);
  const guesses: Guess[] = [];
  const add = (field: string, text: string) =>
    guesses.push({ path: `lines.${line.key}.${field}`, text });

  const { name } = imported;
  const ingredient = line.item?.kind === 'ingredient' ? known.get(line.item.id) : undefined;
  const answers =
    name !== null &&
    [ingredient?.name ?? line.item?.name, ingredient?.plural_name, ...(ingredient?.aliases ?? [])]
      .filter((other) => typeof other === 'string')
      .some((other) => sameName(other, name));
  // Every word is the amount or the ingredient's own name: nothing was left to guess about the name.
  const plain = answers && restates(imported, source?.quantity_text);
  if (marks.get('item') === 'medium' && name !== null) {
    if (!answers) add('item', `Matched to “${isolated(name)}” in the original.`);
    else if (assumes(review, line.key, 'name') && !plain)
      add('item', 'The original’s words may say more than this name.');
  }
  const nameGuessed = guesses.length > 0;
  if (guessed('unit', 'unit')) {
    if (line.unit === null) {
      if (!plain && !nameGuessed) add('unit', 'Read as a count, with no unit.');
    } else if (!MEASURES.has(line.unit) && !isMultiple(line.unit))
      add('unit', 'The original’s unit could mean another.');
  }
  if (guessed('quantity_text', 'quantity') && line.quantityText.trim() !== '' && !nameGuessed)
    add('quantity_text', 'Read from after the name.');
  return guesses;
}

/** The US measures read from a bare "cup" or "pint" on lines still so, each once. */
export function assumedMeasures(draft: RecipeDraft, facts: Facts): string[] {
  const units = draft.lines.flatMap((line) =>
    line.unit !== null &&
    MEASURES.has(line.unit) &&
    lineMarks(line, facts).get('unit') === 'medium' &&
    assumes(facts.review, line.key, 'unit')
      ? [line.unit]
      : [],
  );
  return [...new Set(units)];
}

/**
 * Who read the draft, for what can be said of the parts no question is on. model: a model, unless the import
 * does not say which: the draft may then be typed by hand and kept over its reading (#465). before: the
 * last reading by a model failed and left what was there: a model's, if the import says which (#462), or one
 * from before that was recorded, or our rules'. rules: ours, from typed text or a page's. data: the page's own recipe data.
 */
export type ReadBy = 'model' | 'before' | 'rules' | 'data';

export function readBy({
  source_kind,
  model_outcome,
  read_by,
  draft,
}: Pick<ImportJobOut, 'source_kind' | 'model_outcome' | 'read_by' | 'draft'>): ReadBy {
  if (model_outcome === 'ok') return 'model';
  if (read_by !== null) return 'before';
  if (source_kind === 'url' && !isLoose(draft)) return 'data';
  return model_outcome === null ? 'rules' : 'before';
}

/** Whether a draft is read from loose text or by a model: both cap at medium what a page's data does not. */
function isLoose(draft: ImportJobOut['draft']): boolean {
  const capped = (level: string | undefined) => level === 'medium' || level === 'low';
  const named = (draft?.lines ?? []).filter((line) => line.text !== '' && line.name);
  return (
    draft?.confidence?.title === 'medium' ||
    (draft?.steps ?? []).some((step) => step.confidence?.text === 'medium') ||
    (named.length > 0 && named.every((line) => capped(line.confidence?.name)))
  );
}

function fieldMarks(draft: RecipeDraft, { review, initial, checked }: Facts, level: string) {
  return Object.entries(activeMarks(review.marks, initial, draft, checked)).flatMap(
    ([path, own]) => (own === level && !path.startsWith('lines.') ? [path] : []),
  );
}

/** The fields other than the lines' that are written and were not read, by form path. */
export const fieldQuestions = (draft: RecipeDraft, facts: Facts): string[] =>
  fieldMarks(draft, facts, 'low');

/** The fields other than the lines' that were read with a small guess, by form path. */
export function guessedFields(draft: RecipeDraft, facts: Facts, byModel: boolean): string[] {
  if (byModel) return [];
  return fieldMarks(draft, facts, 'medium').filter((path) => {
    const [section, , field] = path.split('.');
    // A step's text is copied; another yield is one guess, said on its amount.
    return section !== 'steps' && (section !== 'extra_yields' || field === 'quantity');
  });
}

/** Things of one kind that need the cook, with where each is. */
export interface Things {
  /** One of them in words: "ingredient to pick". */
  what: string;
  count: number;
  items: { path: string; name: string }[];
}

const WHAT: Record<LineQuestion['kind'], string> = {
  ingredient: 'ingredient to pick',
  range: 'amount to check',
  unusual: 'amount to check',
  'no-amount': 'line with an unread amount',
  line: 'line to check',
  unsure: 'line to check',
  unread: 'line to check',
};

/** What to call a line: what is picked for it, else what the original calls it. */
export function lineName(line: LineDraft, { review, variantNames = NO_NAMES }: Facts): string {
  const imported = review.lines[line.key];
  const { item } = line;
  if (item !== null) return recipeWithVariant(item.name, item.variantId, variantNames);
  return imported?.name ?? imported?.text ?? 'a line with no ingredient';
}

/** Everything that needs the cook, grouped, in the order the page has it. */
export function openThings(
  draft: RecipeDraft,
  facts: Facts,
  fields: readonly string[] = fieldQuestions(draft, facts),
): Things[] {
  const groups = new Map<string, Things>();
  const group = (what: string) => {
    const found = groups.get(what) ?? { what, count: 0, items: [] };
    groups.set(what, found);
    return found;
  };
  const hinted = new Set<QuantityHintOut>();
  for (const line of draft.lines) {
    for (const question of lineQuestions(line, facts)) {
      const things = group(WHAT[question.kind]);
      const path = `lines.${line.key}`;
      if (!things.items.some((item) => item.path === path))
        things.items.push({ path, name: lineName(line, facts) });
      if (question.kind === 'unusual') {
        if (hinted.has(question.hint)) continue;
        hinted.add(question.hint);
      }
      things.count += 1;
    }
  }
  for (const path of fields) {
    const things = group('field to check');
    things.items.push({ path, name: path === 'step_photos' ? 'photos' : markLabel(path, draft) });
    things.count += 1;
  }
  return [...groups.values()];
}

/** The recipe's own fields that stand in the way of saving or were not read. */
export const openFields = (draft: RecipeDraft, facts: Facts, photosUnplaced: boolean): string[] => [
  ...new Set([
    ...(titleProblem(draft.title) === null ? [] : ['title']),
    ...fieldQuestions(draft, facts),
    ...(photosUnplaced ? ['step_photos'] : []),
  ]),
];

/** The lines before and after one, and it between them, as the original writes them; null for none. */
export function neighbours(review: Review, key: string): [string | null, string, string | null] {
  const keys = Object.keys(review.lines);
  const at = keys.indexOf(key);
  const text = (index: number) => review.lines[keys[index] ?? '']?.text ?? null;
  return [text(at - 1), text(at) ?? '', text(at + 1)];
}

const FRACTIONS: [number, string][] = [
  [1 / 8, '⅛'],
  [1 / 4, '¼'],
  [1 / 3, '⅓'],
  [1 / 2, '½'],
  [2 / 3, '⅔'],
  [3 / 4, '¾'],
];

/** A number as a cook writes one: "2", "1½", "0.3". */
export function numberText(value: number): string {
  const whole = Math.floor(value);
  const glyph = FRACTIONS.find(([size]) => Math.abs(value - whole - size) < 1e-6)?.[1];
  if (glyph === undefined) return String(Number(value.toPrecision(6)));
  return whole === 0 ? glyph : `${whole}${glyph}`;
}

/** An amount's text with one end of its range in place of both, and the words that close it, if any. */
export function rangeEnd(text: string, end: number): string {
  const words = /\p{L}[^\p{N}()]*$/u.exec(text.trim())?.[0].trim();
  return words ? `${numberText(end)} ${words}` : numberText(end);
}
