/**
 * The import review's pure steps: an import's draft turned into the recipe form's draft, with what
 * the review shows beside it (how sure each field is, each line as written and its match), which
 * marks still apply as the cook edits, and what saving refuses. Nothing here fetches.
 */
import type {
  Draft,
  DraftCheckedItem,
  DraftExtraYield,
  DraftExtraYieldCheckedItem,
  DraftLine,
  DraftLineCheckedItem,
  DraftStep,
  DraftStepCheckedItem,
  DraftSuggestedInputPortion,
  OfferedRecipeOut,
} from '../api/generated/recipeasy.schemas';
import {
  emptyAlias,
  emptyDraft,
  parseNumber,
  toRequest,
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
 * more to choose between when the text could mean any of them ("sugar" beside two sugars). Or an
 * earlier step a model read the step as using ("the egg mixture", #230). One of the two is filled.
 */
export interface StepSuggestion {
  key: string;
  /** By the lines' form keys. */
  lineKeys: string[];
  /** By the steps' form keys: earlier steps whose output it uses. */
  stepKeys: string[];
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
  /**
   * The import's own draft, and each line and step of it by form key: what the form does not show
   * (each line as written, its candidates, how sure the import was), kept for saving progress.
   */
  imported: Draft | null;
  lineSources: Record<string, DraftLine>;
  stepSources: Record<string, DraftStep>;
  /** Each extra yield the import read, by form key (#259). */
  extraYieldSources: Record<string, DraftExtraYield>;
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
  recipeTitles: ReadonlyMap<string, string> = new Map(),
): { draft: RecipeDraft; review: Review } {
  const review: Review = {
    marks: {},
    lines: {},
    regionClues: [],
    suggestions: {},
    imported: imported ?? null,
    lineSources: {},
    stepSources: {},
    extraYieldSources: {},
  };
  if (!imported) return { draft: emptyDraft(), review };
  const titles = new Map(offered.map((o) => [offerKey(o.recipe_id, o.import_id), o.title]));

  // A part the cook checked in an earlier visit (#220) is theirs: it carries no mark.
  const topChecked = new Set<string>(imported.checked ?? []);
  for (const path of RECIPE_PATHS) {
    if (!topChecked.has(path)) mark(review.marks, path, below(imported.confidence?.[path]));
  }
  review.regionClues = imported.region ? [...(imported.region_clues ?? [])] : [];

  // Each extra yield as the import read it (#259): a range leaves its quantity empty, its text the note.
  const extraYields = (imported.extra_yields ?? []).map((extra) => {
    const key = newKey();
    review.extraYieldSources[key] = extra;
    const extraChecked = new Set<string>(extra.checked ?? []);
    for (const [part, level] of Object.entries(extra.confidence ?? {})) {
      if (!extraChecked.has(part)) mark(review.marks, `extra_yields.${key}.${part}`, below(level));
    }
    return {
      key,
      quantity: number(extra.quantity),
      unit: text(extra.unit),
      note: text(extra.note),
      tin: text(extra.tin),
    };
  });

  const lines = (imported.lines ?? []).map((line) =>
    importLine(line, ingredientNames, titles, recipeTitles, review),
  );
  const stepKeys = (imported.steps ?? []).map(() => newKey());
  const steps = (imported.steps ?? []).map((step, index): StepDraft => {
    const key = stepKeys[index] ?? newKey();
    review.stepSources[key] = step;
    const stepChecked = new Set<string>(step.checked ?? []);
    for (const [part, level] of Object.entries(step.confidence ?? {})) {
      const field = STEP_PATHS[part];
      if (field && !stepChecked.has(part)) {
        mark(review.marks, `steps.${key}.${field}`, below(level));
      }
    }
    const suggestions = (step.suggested_inputs ?? []).flatMap((suggested): StepSuggestion[] => {
      // By index into the draft's lines and steps: one the draft does not have names nothing, and
      // a step names only an earlier one.
      const lineIndexes = suggested.lines ?? [];
      const stepIndexes = suggested.steps ?? [];
      const lineKeys = lineIndexes.flatMap((i) => lines[i]?.key ?? []);
      const usedStepKeys = stepIndexes.flatMap((i) => (i < index ? (stepKeys[i] ?? []) : []));
      const named = lineKeys.length + usedStepKeys.length;
      return named > 0 && named === lineIndexes.length + stepIndexes.length
        ? [
            {
              key: newKey(),
              lineKeys,
              stepKeys: usedStepKeys,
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
      // What the cook made it use in an earlier visit (#220), by index into this draft's lists.
      inputLineKeys: (step.input_lines ?? []).flatMap((i) => lines[i]?.key ?? []),
      inputStepKeys: (step.input_steps ?? []).flatMap((i) => stepKeys[i] ?? []),
      portions: Object.fromEntries(
        (step.portions ?? []).flatMap((portion) => {
          const inputKey =
            portion.line !== null && portion.line !== undefined
              ? lines[portion.line]?.key
              : portion.step !== null && portion.step !== undefined
                ? stepKeys[portion.step]
                : undefined;
          return inputKey === undefined ? [] : [[inputKey, portion.text]];
        }),
      ),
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
      extraYields,
      // Other names the cook added before saving progress (#268); a draft from before them has none.
      aliases: (imported.aliases ?? []).map((name) => emptyAlias(name)),
      workTime: minutes(imported.work_time_s),
      totalTime: minutes(imported.total_time_s),
      complexity: number(imported.complexity),
      tinSize: text(imported.tin_size),
      servingsLow: number(imported.servings_low),
      servingsHigh: number(imported.servings_high),
      measuredWeight: number(imported.measured_weight_g),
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
  recipeTitles: ReadonlyMap<string, string>,
  review: Review,
): LineDraft {
  const key = newKey();
  const path = `lines.${key}`;
  review.lineSources[key] = line;
  const unparsed = line.status === 'unparsed';
  const matchedName = line.ingredient_id ? ingredientNames.get(line.ingredient_id) : undefined;
  const matchedId = matchedName === undefined ? null : (line.ingredient_id ?? null);
  // A sub-recipe only the cook can have picked: an import offers recipes, never links one.
  const item: LineItem | null =
    matchedId !== null && matchedName !== undefined
      ? { kind: 'ingredient', id: matchedId, name: matchedName }
      : line.sub_recipe_id
        ? {
            kind: 'recipe',
            id: line.sub_recipe_id,
            name: recipeTitles.get(line.sub_recipe_id) ?? 'Recipe',
            ...(line.sub_recipe_variant_id && { variantId: line.sub_recipe_variant_id }),
          }
        : null;
  const checked = new Set<string>(line.checked ?? []);
  const itemChecked = checked.has('ingredient');

  if (unparsed) {
    // Nothing was read: the amount and the ingredient are each the cook's to fill in (or, for an
    // amount the line truly has none of, to mark checked), so neither is saved on the import's word.
    if (!checked.has('quantity')) mark(review.marks, `${path}.quantity_text`, 'low');
    // A checked mark never outlives what it confirmed: with nothing picked (since deleted), it is low.
    if (item === null || !itemChecked) mark(review.marks, `${path}.item`, 'low');
  } else {
    for (const [part, level] of Object.entries(line.confidence ?? {})) {
      const field = LINE_PATHS[part];
      if (field && !checked.has(part)) mark(review.marks, `${path}.${field}`, below(level));
    }
    // A line with nothing picked, whatever the import said or the cook once checked: a match or a
    // pick since deleted, or none.
    if (item === null) mark(review.marks, `${path}.item`, 'low');
  }

  // The import kept the text's bracketed amount in the line's unit, not its leading number ("1/2
  // tsp (3g)" as 3 g): the precise measure becomes the amount, the text a note beside it. Only a
  // number that writes short and exactly ("3", "113.4"); "⅓ cup" kept as 0.3333… stays as written.
  const precise =
    line.amount_in_brackets &&
    line.quantity !== null &&
    line.quantity !== undefined &&
    Number(line.quantity.toPrecision(6)) === line.quantity
      ? line.quantity
      : null;

  // A line the cook added in an earlier visit has nothing as written, so nothing is shown beside it.
  if (line.text !== '')
    review.lines[key] = {
      text: line.text,
      unparsed,
      nameUnsure: below(line.confidence?.name) !== null,
      name: line.name ?? null,
      // An ingredient the cook picked or confirmed in an earlier visit (#220) is theirs, never "matched
      // by the import": the review says they picked it, and offers its name as an alias as for a pick.
      matchedId: itemChecked ? null : matchedId,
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
      ? { known: { quantityText, quantity: line.quantity, unit: line.unit ?? null } }
      : {}),
    unit: line.unit ?? null,
    itemSize: line.item_size ?? null,
    item,
    optional: line.optional ?? false,
    prepNote: text(line.prep_note),
  };
}

/**
 * A step's inputs and portions once `inputKey` (a line, or an earlier step, #230) is confirmed as
 * one of its inputs, as ticking it in the form would make them, with the suggested portion as its
 * "how much" unless one is typed.
 */
export function confirmedInputs(
  step: StepDraft,
  inputKey: string,
  portion: string | null,
  kind: 'line' | 'step' = 'line',
): Pick<StepDraft, 'inputLineKeys' | 'inputStepKeys' | 'portions'> {
  const typed = (step.portions[inputKey] ?? '').trim() !== '';
  const add = (keys: string[]) => (keys.includes(inputKey) ? keys : [...keys, inputKey]);
  return {
    inputLineKeys: kind === 'line' ? add(step.inputLineKeys) : step.inputLineKeys,
    inputStepKeys: kind === 'step' ? add(step.inputStepKeys) : step.inputStepKeys,
    portions: portion === null || typed ? step.portions : { ...step.portions, [inputKey]: portion },
  };
}

/**
 * A step's suggestions still to show: each without its lines and steps that are settled (removed
 * since, already an input of the step, confirmed or ticked by hand, or a step no longer before it),
 * and none with nothing left. A choice keeps its other lines: "the sugar" may still mean the one
 * not yet used.
 */
export function openSuggestions(
  suggestions: Readonly<Record<string, StepSuggestion[]>>,
  draft: RecipeDraft,
  stepKey: string,
): StepSuggestion[] {
  const step = draft.steps.find((s) => s.key === stepKey);
  if (step === undefined) return [];
  const lineKeys = new Set(draft.lines.map((line) => line.key));
  const at = draft.steps.indexOf(step);
  const earlier = new Set(draft.steps.slice(0, at).map((s) => s.key));
  return (suggestions[stepKey] ?? []).flatMap((suggestion) => {
    const kept = suggestion.lineKeys.filter(
      (key) => lineKeys.has(key) && !step.inputLineKeys.includes(key),
    );
    const keptSteps = suggestion.stepKeys.filter(
      (key) => earlier.has(key) && !step.inputStepKeys.includes(key),
    );
    return kept.length + keptSteps.length === 0
      ? []
      : [{ ...suggestion, lineKeys: kept, stepKeys: keptSteps }];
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
  if (section === 'extra_yields') {
    const extra = draft.extraYields?.find((e) => e.key === key);
    if (extra === undefined) return undefined;
    if (field === undefined) return JSON.stringify(extra);
    return Object.hasOwn(EXTRA_YIELD_PARTS, field)
      ? JSON.stringify(extra[field as keyof typeof EXTRA_YIELD_PARTS])
      : undefined;
  }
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
  if (section === 'extra_yields') {
    const item = `other yield ${(draft.extraYields ?? []).findIndex((e) => e.key === key) + 1}`;
    return field === undefined ? item : `the ${EXTRA_YIELD_NAMES[field] ?? field} of ${item}`;
  }
  if (section === 'lines' || section === 'steps') {
    const items: { key: string }[] = draft[section];
    const item = `${section === 'lines' ? 'line' : 'step'} ${items.findIndex((i) => i.key === key) + 1}`;
    return field === undefined ? item : `the ${FIELD_NAMES[field] ?? field} of ${item}`;
  }
  return FIELD_NAMES[path] ?? path;
}

/** Each form field a mark can be on, and the draft parts it stands for (#220). */
const TOP_PARTS: Record<string, DraftCheckedItem[]> = Object.fromEntries(
  RECIPE_PATHS.map((path) => [path, [path]]),
);
const LINE_PARTS: Record<string, DraftLineCheckedItem[]> = {
  quantity_text: ['quantity'],
  unit: ['unit'],
  item_size: ['item_size'],
  item: ['name', 'ingredient'],
  prep_note: ['prep_note'],
  optional: ['optional'],
};
const STEP_PARTS: Record<string, DraftStepCheckedItem[]> = {
  text: ['text'],
  duration_s: ['duration_s'],
  temperature: ['temperature', 'temperature_unit'],
};
/** An extra yield's form fields, each its own draft part (#259). */
const EXTRA_YIELD_PARTS: Record<
  'quantity' | 'unit' | 'note' | 'tin',
  DraftExtraYieldCheckedItem[]
> = {
  quantity: ['quantity'],
  unit: ['unit'],
  note: ['note'],
  tin: ['tin'],
};
const EXTRA_YIELD_NAMES: Record<string, string> = {
  quantity: 'amount',
  unit: 'unit',
  note: 'note',
  tin: 'tin',
};
const ALL_EXTRA_YIELD_PARTS = Object.values(EXTRA_YIELD_PARTS).flat();
const ALL_LINE_PARTS = Object.values(LINE_PARTS).flat();
const ALL_STEP_PARTS = Object.values(STEP_PARTS).flat();

/** A form field's value to compare: `valueAt`'s, and a line's "optional", which no mark is on. */
function fieldValue(draft: RecipeDraft, path: string): string | undefined {
  const [section, key, field] = path.split('.');
  if (section === 'lines' && field === 'optional') {
    const line = draft.lines.find((l) => l.key === key);
    return line === undefined ? undefined : JSON.stringify(line.optional);
  }
  return valueAt(draft, path);
}

/**
 * The parts the cook has confirmed: those checked in an earlier visit, those marked checked now, and
 * those changed since the import's draft was loaded. Each is the cook's word; none raises the
 * import's confidence, which the saved draft keeps as the import read it. In the schema's order.
 */
function checkedParts<T extends string>(
  previous: readonly T[] | undefined,
  fields: Record<string, T[]>,
  prefix: string,
  initial: RecipeDraft,
  current: RecipeDraft,
  checked: ReadonlySet<string>,
): T[] {
  const parts = new Set<T>(previous ?? []);
  for (const [field, named] of Object.entries(fields)) {
    const path = `${prefix}${field}`;
    if (checked.has(path) || fieldValue(current, path) !== fieldValue(initial, path)) {
      for (const part of named) parts.add(part);
    }
  }
  return Object.values(fields)
    .flat()
    .filter((part) => parts.has(part));
}

const NUMBER_NAMES: Record<string, string> = {
  yield_quantity: 'the yield',
  work_time_s: 'the work time',
  total_time_s: 'the total time',
  complexity: 'the complexity',
  servings_low: 'the servings',
  servings_high: 'the servings, high end',
  measured_weight_g: 'the measured weight',
};

type Fits = (value: number | null | undefined) => boolean;
const whole: Fits = (value) =>
  value === null || value === undefined || (Number.isInteger(value) && value >= 0);
const nonNegative: Fits = (value) =>
  value === null || value === undefined || (Number.isFinite(value) && value >= 0);

/**
 * The import's draft as the review stands (#220), to store with "Save progress": the form's values,
 * what the import read that the form does not show, the suggestions still open, and the parts the
 * cook has confirmed. A number the draft cannot hold (not a number, below zero, or not whole where
 * it must be) is named in `problem` instead, for the cook to fix or clear first.
 */
export function progressDraft(
  review: Review,
  initial: RecipeDraft,
  current: RecipeDraft,
  checked: ReadonlySet<string>,
  suggestions: Readonly<Record<string, StepSuggestion[]>>,
): { draft: Draft } | { problem: string } {
  const body = toRequest(current);
  const unreadable: string[] = [];
  const numbers: [string, number | null | undefined, Fits][] = [
    ['yield_quantity', body.yield_quantity, nonNegative],
    ['work_time_s', body.work_time_s, whole],
    ['total_time_s', body.total_time_s, whole],
    ['complexity', body.complexity, whole],
    ['servings_low', body.servings_low, whole],
    ['servings_high', body.servings_high, whole],
    ['measured_weight_g', body.measured_weight_g, nonNegative],
  ];
  for (const [field, value, fits] of numbers) {
    if (!fits(value)) unreadable.push(NUMBER_NAMES[field] ?? field);
  }
  body.steps.forEach((step, index) => {
    if (!whole(step.duration_s)) unreadable.push(`the time of step ${index + 1}`);
    const temperature = parseNumber(current.steps[index]?.temperature ?? '');
    if (temperature !== null && !Number.isFinite(temperature)) {
      unreadable.push(`the temperature of step ${index + 1}`);
    }
  });
  if (unreadable.length > 0) {
    return {
      problem: `To save progress, fix or clear ${unreadable.join(', ')}: ${
        unreadable.length > 1 ? 'they are not numbers' : 'it is not a number'
      } the draft can keep (never below zero, and whole for times, servings and complexity).`,
    };
  }

  const imported = review.imported;
  const lineIndex = new Map(current.lines.map((line, index) => [line.key, index]));
  const stepIndex = new Map(current.steps.map((step, index) => [step.key, index]));
  const draft: Draft = {
    title: body.title === '' ? null : body.title,
    description: body.description ?? null,
    yield_quantity: body.yield_quantity ?? null,
    yield_unit: body.yield_unit ?? null,
    yield_label: body.yield_label ?? null,
    servings_low: body.servings_low ?? null,
    servings_high: body.servings_high ?? null,
    work_time_s: body.work_time_s ?? null,
    total_time_s: body.total_time_s ?? null,
    complexity: body.complexity ?? null,
    tin_size: body.tin_size ?? null,
    source: body.source ?? null,
    notes: body.notes ?? null,
    region: current.region,
    region_inferred: current.regionInferred,
    region_clues: imported?.region_clues ?? [],
    image_url: imported?.image_url ?? null,
    variant_of_import: imported?.variant_of_import ?? null,
    variant_changes: imported?.variant_changes ?? [],
    // Still only offered (#270): kept as the import read them, whichever the cook added.
    alias_suggestions: imported?.alias_suggestions ?? [],
    // What a model translated it from (#294): kept for the review's note, never saved with the recipe.
    source_language: imported?.source_language ?? null,
    measured_weight_g: body.measured_weight_g ?? null,
    confidence: imported?.confidence ?? {},
    checked: checkedParts(imported?.checked, TOP_PARTS, '', initial, current, checked),
    tags: body.tags.map((tag) => ({ name: tag.name, kind: tag.kind })),
    aliases: body.aliases ?? [],
    // As the cook left them; an amount not yet a number (a range to set) is kept empty, never guessed.
    extra_yields: (current.extraYields ?? []).map((extra): DraftExtraYield => {
      const source = review.extraYieldSources[extra.key];
      const quantity = parseNumber(extra.quantity);
      return {
        quantity: quantity !== null && Number.isFinite(quantity) && quantity > 0 ? quantity : null,
        unit: extra.unit.trim() || null,
        note: extra.note.trim() || null,
        tin: extra.tin.trim() || null,
        confidence: source?.confidence ?? {},
        // One the cook added is theirs throughout.
        checked:
          source === undefined
            ? ALL_EXTRA_YIELD_PARTS
            : checkedParts(
                source.checked,
                EXTRA_YIELD_PARTS,
                `extra_yields.${extra.key}.`,
                initial,
                current,
                checked,
              ),
      };
    }),
    lines: current.lines.map((line, index): DraftLine => {
      const sent = body.lines[index];
      const source = review.lineSources[line.key];
      return {
        ...(source ?? { text: '', confidence: {} }),
        name: source?.name ?? line.item?.name ?? null,
        group_label: sent?.group_label ?? null,
        quantity_text: sent?.quantity_text ?? null,
        quantity: sent?.quantity ?? null,
        unit: sent?.unit ?? null,
        item_size: sent?.item_size ?? null,
        ingredient_id: sent?.ingredient_id ?? null,
        sub_recipe_id: sent?.sub_recipe_id ?? null,
        sub_recipe_variant_id: sent?.sub_recipe_variant_id ?? null,
        optional: line.optional,
        prep_note: sent?.prep_note ?? null,
        // A line the cook added is theirs throughout.
        checked:
          source === undefined
            ? ALL_LINE_PARTS
            : checkedParts(
                source.checked,
                LINE_PARTS,
                `lines.${line.key}.`,
                initial,
                current,
                checked,
              ),
      };
    }),
    steps: current.steps.map((step, index): DraftStep => {
      const sent = body.steps[index];
      const source = review.stepSources[step.key];
      return {
        ...(source ?? { confidence: {} }),
        text: sent?.text ?? '',
        duration_s: sent?.duration_s ?? null,
        temperature: sent?.temperature ?? null,
        temperature_unit: sent?.temperature_unit ?? null,
        input_lines: sent?.input_lines ?? [],
        input_steps: sent?.input_steps ?? [],
        portions: (sent?.portions ?? []).map((portion) => ({
          line: portion.line ?? null,
          step: portion.step ?? null,
          text: portion.text,
        })),
        // The suggestions still open, by the lines' and steps' places now; one confirmed is an
        // input above.
        suggested_inputs: openSuggestions(suggestions, current, step.key).map((suggestion) => ({
          lines: suggestion.lineKeys.flatMap((key) => lineIndex.get(key) ?? []),
          steps: suggestion.stepKeys.flatMap((key) => stepIndex.get(key) ?? []),
          mention: suggestion.mention,
          portion: suggestion.portion as DraftSuggestedInputPortion,
          confidence: suggestion.confidence,
        })),
        checked:
          source === undefined
            ? ALL_STEP_PARTS
            : checkedParts(
                source.checked,
                STEP_PARTS,
                `steps.${step.key}.`,
                initial,
                current,
                checked,
              ),
      };
    }),
  };
  return { draft };
}
