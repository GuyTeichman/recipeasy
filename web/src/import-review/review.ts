/**
 * The import review's pure steps: an import's draft turned into the recipe form's draft, with what
 * the review shows beside it (how sure each field is, each line as written and its match), which
 * marks still apply as the cook edits, and what saving refuses. Nothing here fetches.
 */
import type { Draft, DraftLine, OfferedRecipeOut } from '../api/generated/recipeasy.schemas';
import {
  emptyDraft,
  type FieldErrors,
  type LineDraft,
  type LineItem,
  newKey,
  type RecipeDraft,
  type StepDraft,
} from '../recipe-form/draft';

/** How sure the import is of a field, below high (a field with no mark is high). */
export type Level = 'medium' | 'low';

/** An ingredient offered for a line whose name matched none. */
export interface Candidate {
  id: string;
  name: string;
  /** 0 to 1: how alike the names are. 1 for each of several that fold to the same text. */
  score: number;
}

/**
 * A recipe a line's name may be, offered and never picked by itself: a saved recipe, picked with
 * one tap, or another import still in review, to save first.
 */
export interface RecipeOffer {
  kind: 'recipe' | 'import';
  id: string;
  title: string;
}

/** What the review keeps of an imported ingredient line, beside the form's line. */
export interface ImportedLine {
  /** The line as the original writes it. */
  text: string;
  /** Not read at all: every part is left for the cook to fill in. */
  unparsed: boolean;
  /**
   * The name itself was read with an assumption (a bare count, digits left in it), so a match on it
   * is no surer than the name, however exact.
   */
  nameUnsure: boolean;
  /** The ingredient as the original names it. */
  name: string | null;
  /** The catalogue ingredient the import matched, if any. */
  matchedId: string | null;
  candidates: Candidate[];
  /** The name proposed for a new ingredient; never created without the cook. */
  newIngredientName: string | null;
  /**
   * The amount as the original writes it, when the form shows the precise measure in its place
   * ("1/2 tsp (3g)" shown as 3 g); null when the amount is shown as written.
   */
  originalAmount: string | null;
  /** Recipes the name may be, exact matches first, as the server worked them out on reading. */
  recipeOffers: RecipeOffer[];
}

/**
 * A line a step's text seems to use, for the cook to confirm or remove (#46): one line, or two or
 * more to choose between when the text could mean any of them ("sugar" beside two sugars).
 */
export interface StepSuggestion {
  key: string;
  /** By the lines' form keys. */
  lineKeys: string[];
  /** The step's words that named it. */
  mention: string;
  /** A fraction the text says ("half the butter"), else null: the whole, or what is left. */
  portion: string | null;
  /** How sure the import is; low is a choice between lines. */
  confidence: 'high' | 'medium' | 'low';
}

export interface Review {
  /** Marks by form path ("title", "lines.<key>.unit", "steps.<key>.text"). */
  marks: Record<string, Level>;
  /** By the line's form key. */
  lines: Record<string, ImportedLine>;
  /** What an inferred region was inferred from ("cups", "°F"). */
  regionClues: string[];
  /** By the step's form key: only steps with any. None is an input until the cook confirms it. */
  suggestions: Record<string, StepSuggestion[]>;
}

/** A draft's recipe fields as the form names them (the form's error paths). */
const RECIPE_PATHS = [
  'title',
  'description',
  'yield_quantity',
  'yield_unit',
  'yield_label',
  'servings_low',
  'servings_high',
  'work_time_s',
  'total_time_s',
  'complexity',
  'tin_size',
  'source',
  'notes',
] as const;

/** A line part's form field: the name and the match both concern the ingredient picked. */
const LINE_PATHS: Record<string, string> = {
  quantity: 'quantity_text',
  unit: 'unit',
  item_size: 'item_size',
  name: 'item',
  ingredient: 'item',
  prep_note: 'prep_note',
};
const STEP_PATHS: Record<string, string> = {
  text: 'text',
  duration_s: 'duration_s',
  temperature: 'temperature',
  temperature_unit: 'temperature',
};

const below = (level: string | undefined): Level | null =>
  level === 'low' ? 'low' : level === 'medium' ? 'medium' : null;

/** Add a mark, keeping the lower of two on one path. */
function mark(marks: Record<string, Level>, path: string, level: Level | null) {
  if (level !== null && marks[path] !== 'low') marks[path] = level;
}

const text = (value: string | null | undefined) => value ?? '';
const number = (value: number | null | undefined) =>
  value === null || value === undefined ? '' : String(value);
const minutes = (seconds: number | null | undefined) =>
  seconds === null || seconds === undefined ? '' : String(seconds / 60);

/**
 * The form's draft for an import's draft, and what the review shows beside it. `ingredientNames`
 * names the catalogue's ingredients by id: a match or candidate it does not hold (deleted since) is
 * left out, so the line reads as unmatched. `offered` titles the recipes and imports the lines are
 * offered; an offer it does not title is left out. No draft (none was read) is an empty form.
 */
export function reviewFromImport(
  imported: Draft | null | undefined,
  ingredientNames: ReadonlyMap<string, string>,
  offered: readonly OfferedRecipeOut[] = [],
): { draft: RecipeDraft; review: Review } {
  const review: Review = { marks: {}, lines: {}, regionClues: [], suggestions: {} };
  if (!imported) return { draft: emptyDraft(), review };
  const titles = new Map(offered.map((o) => [offerKey(o.recipe_id, o.import_id), o.title]));

  for (const path of RECIPE_PATHS) mark(review.marks, path, below(imported.confidence?.[path]));
  review.regionClues = imported.region ? [...(imported.region_clues ?? [])] : [];

  const lines = (imported.lines ?? []).map((line) =>
    importLine(line, ingredientNames, titles, review),
  );
  const steps = (imported.steps ?? []).map((step): StepDraft => {
    const key = newKey();
    for (const [part, level] of Object.entries(step.confidence ?? {})) {
      const field = STEP_PATHS[part];
      if (field) mark(review.marks, `steps.${key}.${field}`, below(level));
    }
    const suggestions = (step.suggested_inputs ?? []).flatMap((suggested): StepSuggestion[] => {
      // By index into the draft's lines: one the draft does not have names nothing.
      const lineKeys = suggested.lines.flatMap((index) => lines[index]?.key ?? []);
      return lineKeys.length === suggested.lines.length
        ? [
            {
              key: newKey(),
              lineKeys,
              mention: suggested.mention,
              portion: suggested.portion ?? null,
              confidence: suggested.confidence ?? 'high',
            },
          ]
        : [];
    });
    if (suggestions.length > 0) review.suggestions[key] = suggestions;
    return {
      key,
      text: step.text,
      duration: minutes(step.duration_s),
      temperature: number(step.temperature),
      temperatureUnit: step.temperature_unit ?? 'C',
      inputLineKeys: [],
      inputStepKeys: [],
      portions: {},
    };
  });

  return {
    draft: {
      ...emptyDraft(),
      title: text(imported.title),
      description: text(imported.description),
      yieldQuantity: number(imported.yield_quantity),
      yieldUnit: text(imported.yield_unit),
      yieldLabel: text(imported.yield_label),
      workTime: minutes(imported.work_time_s),
      totalTime: minutes(imported.total_time_s),
      complexity: number(imported.complexity),
      tinSize: text(imported.tin_size),
      servingsLow: number(imported.servings_low),
      servingsHigh: number(imported.servings_high),
      source: text(imported.source),
      notes: text(imported.notes),
      region: imported.region ?? null,
      regionInferred: imported.region_inferred ?? false,
      lines,
      steps,
      tags: (imported.tags ?? []).map((tag) => ({ key: newKey(), name: tag.name, kind: tag.kind })),
    },
    review,
  };
}

const offerKey = (recipeId: string | null | undefined, importId: string | null | undefined) =>
  recipeId ? `recipe:${recipeId}` : `import:${importId ?? ''}`;

function importLine(
  line: DraftLine,
  ingredientNames: ReadonlyMap<string, string>,
  offerTitles: ReadonlyMap<string, string>,
  review: Review,
): LineDraft {
  const key = newKey();
  const path = `lines.${key}`;
  const unparsed = line.status === 'unparsed';
  const matchedName = line.ingredient_id ? ingredientNames.get(line.ingredient_id) : undefined;
  const matchedId = matchedName === undefined ? null : (line.ingredient_id ?? null);
  const item: LineItem | null =
    matchedId !== null && matchedName !== undefined
      ? { kind: 'ingredient', id: matchedId, name: matchedName }
      : null;

  if (unparsed) {
    // Nothing was read: the amount and the ingredient are each the cook's to fill in (or, for an
    // amount the line truly has none of, to mark checked), so neither is saved on the import's word.
    mark(review.marks, `${path}.quantity_text`, 'low');
    mark(review.marks, `${path}.item`, 'low');
  } else {
    for (const [part, level] of Object.entries(line.confidence ?? {})) {
      const field = LINE_PATHS[part];
      if (field) mark(review.marks, `${path}.${field}`, below(level));
    }
    // A line with nothing picked, whatever the import said: a match since deleted, or none.
    if (item === null) mark(review.marks, `${path}.item`, 'low');
  }

  // Text that alone reads another number than the import's ("1/2 tsp (3g)" is ½, the import kept
  // the 3 g in brackets): the precise measure becomes the amount, the text a note beside it.
  const precise =
    line.quantity_text &&
    line.quantity !== null &&
    line.quantity !== undefined &&
    line.quantity_text_reads !== null &&
    line.quantity_text_reads !== undefined &&
    !sameNumber(line.quantity_text_reads, line.quantity)
      ? line.quantity
      : null;

  review.lines[key] = {
    text: line.text,
    unparsed,
    nameUnsure: below(line.confidence?.name) !== null,
    name: line.name ?? null,
    matchedId,
    candidates: (line.candidates ?? []).flatMap((candidate) => {
      const name = ingredientNames.get(candidate.ingredient_id);
      return name === undefined
        ? []
        : [{ id: candidate.ingredient_id, name, score: candidate.score }];
    }),
    newIngredientName: line.new_ingredient_name ?? null,
    originalAmount: precise === null ? null : text(line.quantity_text),
    recipeOffers: (line.recipe_offers ?? []).flatMap((offer): RecipeOffer[] => {
      const title = offerTitles.get(offerKey(offer.recipe_id, offer.import_id));
      if (title === undefined) return [];
      if (offer.recipe_id) return [{ kind: 'recipe', id: offer.recipe_id, title }];
      return offer.import_id ? [{ kind: 'import', id: offer.import_id, title }] : [];
    }),
  };

  // Written in full, so the text reads back as exactly the number it is sent with.
  const quantityText = precise === null ? text(line.quantity_text) : String(precise);
  return {
    key,
    groupLabel: text(line.group_label),
    quantityText,
    // The import's number goes with its text while that is unchanged; with no number, the server
    // reads the text itself, and refuses what it cannot read rather than store no amount.
    ...(line.quantity_text && line.quantity !== null && line.quantity !== undefined
      ? { known: { quantityText, quantity: line.quantity } }
      : {}),
    unit: line.unit ?? null,
    itemSize: line.item_size ?? null,
    item,
    optional: line.optional ?? false,
    prepNote: text(line.prep_note),
  };
}

// Equal within the server's tolerance for typed text against a quantity (domain/ranges.py).
const sameNumber = (a: number, b: number) =>
  Math.abs(a - b) <= 1e-6 * Math.max(Math.abs(a), Math.abs(b));

/**
 * A step's inputs and portions once `lineKey` is confirmed as one of its inputs, as ticking the line
 * in the form would make them, with the suggested portion as its "how much" unless one is typed.
 */
export function confirmedInputs(
  step: StepDraft,
  lineKey: string,
  portion: string | null,
): Pick<StepDraft, 'inputLineKeys' | 'portions'> {
  const typed = (step.portions[lineKey] ?? '').trim() !== '';
  return {
    inputLineKeys: step.inputLineKeys.includes(lineKey)
      ? step.inputLineKeys
      : [...step.inputLineKeys, lineKey],
    portions: portion === null || typed ? step.portions : { ...step.portions, [lineKey]: portion },
  };
}

/**
 * A step's suggestions still to show: each without its lines that are settled (removed since, or
 * already an input of the step, confirmed or ticked by hand), and none with no line left. A
 * choice keeps its other lines: "the sugar" may still mean the one not yet used.
 */
export function openSuggestions(
  suggestions: Readonly<Record<string, StepSuggestion[]>>,
  draft: RecipeDraft,
  stepKey: string,
): StepSuggestion[] {
  const step = draft.steps.find((s) => s.key === stepKey);
  if (step === undefined) return [];
  const lineKeys = new Set(draft.lines.map((line) => line.key));
  return (suggestions[stepKey] ?? []).flatMap((suggestion) => {
    const kept = suggestion.lineKeys.filter(
      (key) => lineKeys.has(key) && !step.inputLineKeys.includes(key),
    );
    return kept.length === 0 ? [] : [{ ...suggestion, lineKeys: kept }];
  });
}

/** Whether the candidates tie: several that fold to the very same text as the line's name. */
export function tied(candidates: readonly Candidate[]): boolean {
  return candidates.length > 1 && candidates.every((candidate) => candidate.score === 1);
}

const TOP_FIELDS: Record<string, (draft: RecipeDraft) => unknown> = {
  title: (d) => d.title,
  description: (d) => d.description,
  yield_quantity: (d) => d.yieldQuantity,
  yield_unit: (d) => d.yieldUnit,
  yield_label: (d) => d.yieldLabel,
  servings_low: (d) => d.servingsLow,
  servings_high: (d) => d.servingsHigh,
  work_time_s: (d) => d.workTime,
  total_time_s: (d) => d.totalTime,
  complexity: (d) => d.complexity,
  tin_size: (d) => d.tinSize,
  source: (d) => d.source,
  notes: (d) => d.notes,
};
const LINE_FIELDS: Record<string, (line: LineDraft) => unknown> = {
  quantity_text: (l) => l.quantityText,
  unit: (l) => l.unit,
  item: (l) => l.item?.id ?? null,
  item_size: (l) => l.itemSize,
  prep_note: (l) => l.prepNote,
};
const STEP_FIELDS: Record<string, (step: StepDraft) => unknown> = {
  text: (s) => s.text,
  duration_s: (s) => s.duration,
  temperature: (s) => [s.temperature, s.temperatureUnit],
};

/**
 * The value a mark's path names in a draft, as JSON to compare; undefined once its line or step is
 * gone. A whole line ("lines.<key>") is all of its fields.
 */
export function valueAt(draft: RecipeDraft, path: string): string | undefined {
  const [section, key, field] = path.split('.');
  if (section === 'lines' || section === 'steps') {
    const items: { key: string }[] = draft[section];
    const item = items.find((i) => i.key === key);
    if (item === undefined) return undefined;
    if (field === undefined) return JSON.stringify({ ...item, known: undefined });
    const read = (section === 'lines' ? LINE_FIELDS : STEP_FIELDS)[field] as
      ((value: unknown) => unknown) | undefined;
    return read === undefined ? undefined : JSON.stringify(read(item));
  }
  const read = TOP_FIELDS[path];
  return read === undefined ? undefined : JSON.stringify(read(draft));
}

/**
 * The marks that still apply: a field the cook has changed, or marked as checked, is theirs now;
 * one whose line or step was removed is gone.
 */
export function activeMarks(
  marks: Record<string, Level>,
  initial: RecipeDraft,
  current: RecipeDraft,
  checked: ReadonlySet<string>,
): Record<string, Level> {
  return Object.fromEntries(
    Object.entries(marks).filter(([path]) => {
      if (checked.has(path)) return false;
      const now = valueAt(current, path);
      return now !== undefined && now === valueAt(initial, path);
    }),
  );
}

export const NOT_READ_ERROR = 'Not read from the original: fill it in, or mark it checked.';

/**
 * What saving refuses: a field the import could not read (low) is left empty or wrong until the
 * cook fills it in or says it is right, so it is never saved on the import's word.
 */
export function reviewErrors(active: Record<string, Level>): FieldErrors {
  return Object.fromEntries(
    Object.entries(active)
      .filter(([, level]) => level === 'low')
      .map(([path]) => [path, NOT_READ_ERROR]),
  );
}

/**
 * What a mark says, in the confidence's own words. `nameUnsure`: the line's name was itself read
 * with an assumption, so a medium match says that, not that the match was loose.
 */
export function markText(path: string, level: Level, nameUnsure = false): string {
  if (path.split('.')[2] === 'item') {
    if (level === 'low') return 'Low confidence: no ingredient matched. Pick one, or create it.';
    return nameUnsure
      ? 'Medium confidence: the name was read with an assumption (it may still hold part of the amount), so the match may be off. Check it is the right ingredient.'
      : 'Medium confidence: matched loosely, with accents or words such as “chopped” left out. Check it is the right ingredient.';
  }
  return level === 'medium'
    ? 'Medium confidence: read with an assumption the original does not state. Check it.'
    : 'Low confidence: in the original but not read. Fill it in.';
}

/**
 * An address safe to link to, and the host to show for it: http(s) only, so a "javascript:" or
 * "data:" value from a page is never a link. Null for anything else.
 */
export function externalLink(
  url: string | null | undefined,
): { href: string; host: string } | null {
  if (!url) return null;
  try {
    const parsed = new URL(url);
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return null;
    return { href: parsed.href, host: parsed.host };
  } catch {
    return null;
  }
}

const FIELD_NAMES: Record<string, string> = {
  title: 'title',
  description: 'description',
  yield_quantity: 'yield',
  yield_unit: 'yield unit',
  yield_label: 'yield label',
  servings_low: 'servings',
  servings_high: 'servings, high end',
  work_time_s: 'work time',
  total_time_s: 'total time',
  complexity: 'complexity',
  tin_size: 'tin size',
  source: 'source',
  notes: 'notes',
  quantity_text: 'amount',
  unit: 'unit',
  item: 'ingredient',
  item_size: 'size',
  prep_note: 'prep note',
  text: 'text',
  duration_s: 'time',
  temperature: 'temperature',
};

/** What a mark is on, in words, to name it on a control: "work time", "the unit of line 2", "line 5". */
export function markLabel(path: string, draft: RecipeDraft): string {
  const [section, key, field] = path.split('.');
  if (section === 'lines' || section === 'steps') {
    const items: { key: string }[] = draft[section];
    const item = `${section === 'lines' ? 'line' : 'step'} ${items.findIndex((i) => i.key === key) + 1}`;
    return field === undefined ? item : `the ${FIELD_NAMES[field] ?? field} of ${item}`;
  }
  return FIELD_NAMES[path] ?? path;
}
