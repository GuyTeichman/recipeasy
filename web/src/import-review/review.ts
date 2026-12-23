/**
 * The import review's pure steps: an import's draft turned into the recipe form's draft, with what
 * the review shows beside it (how sure each field is, each line as written and its match), which
 * marks still apply as the cook edits, and what saving refuses. Nothing here fetches.
 */
import {
  type Draft,
  DraftCheckedItem,
  type DraftExtraYield,
  type DraftExtraYieldCheckedItem,
  type DraftLine,
  type DraftLineCheckedItem,
  type DraftStep,
  type DraftStepCheckedItem,
  type DraftSuggestedInputPortion,
  type ImportStepPhotoOut,
  type OfferedRecipeOut,
} from '../api/generated/recipeasy.schemas';
import {
  emptyAlias,
  emptyDraft,
  parseNumber,
  toRequest,
  type ExtraYieldDraft,
  type FieldErrors,
  type LineDraft,
  type LineItem,
  minutes,
  newKey,
  number,
  type RecipeDraft,
  type StepDraft,
  text,
  textUnchanged,
  typedFields,
  titleProblem,
  validateDraft,
} from '../recipe-form/draft';
import { RECIPE_FIELDS, RECIPE_PATHS, type RecipePath } from '../recipe-form/fields';
import type { TakenNames } from '../recipe-form/names';
import { onNoStep, type Placement, PLACE_BEFORE_SAVING, unplacedText } from './stepPhotos';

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
  /** The suggested photos on each step (#310), by the step's form key: only steps with any. */
  photos: Record<string, readonly string[]>;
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

/** A part of an import's draft that the import can be unsure of and the cook can check (#220). */
interface ReviewPart<Item> {
  /** The form's input for it, by the last piece of its path. */
  field: string;
  /** What to call it: "the amount of line 2". */
  name: string;
  /** Its value in the form, to tell whether the cook changed it. */
  read: (item: Item) => unknown;
  /** The form shows no note on it, so it is never marked; the cook changing it still counts. */
  unmarked?: true;
}

// Every part the API's draft names has a row, or it is a type error; in the order `checked` is sent.
// The recipe's region has no part: its note says what it was inferred from, not how sure it is.
const RECIPE_PARTS = Object.fromEntries(
  Object.values(DraftCheckedItem)
    .filter((path) => path !== 'region')
    .map((path) => {
      const { prop, name } = RECIPE_FIELDS[path];
      return [path, { field: path, name, read: (draft: RecipeDraft) => draft[prop] }];
    }),
) as Record<Exclude<DraftCheckedItem, 'region'>, ReviewPart<RecipeDraft>>;

/** A line's name and its match both concern the ingredient picked. */
const LINE_ITEM: ReviewPart<LineDraft> = {
  field: 'item',
  name: 'ingredient',
  read: (line) => line.item?.id ?? null,
};
const LINE_PARTS: Record<DraftLineCheckedItem, ReviewPart<LineDraft>> = {
  quantity: { field: 'quantity_text', name: 'amount', read: (line) => line.quantityText },
  unit: { field: 'unit', name: 'unit', read: (line) => line.unit },
  item_size: { field: 'item_size', name: 'size', read: (line) => line.itemSize },
  name: LINE_ITEM,
  ingredient: LINE_ITEM,
  prep_note: { field: 'prep_note', name: 'prep note', read: (line) => line.prepNote },
  optional: { field: 'optional', name: 'optional', read: (line) => line.optional, unmarked: true },
};

const STEP_TEMPERATURE: ReviewPart<StepDraft> = {
  field: 'temperature',
  name: 'temperature',
  read: (step) => [step.temperature, step.temperatureUnit],
};
const STEP_PARTS: Record<DraftStepCheckedItem, ReviewPart<StepDraft>> = {
  text: { field: 'text', name: 'text', read: (step) => step.text },
  duration_s: { field: 'duration_s', name: 'time', read: (step) => step.duration },
  temperature: STEP_TEMPERATURE,
  temperature_unit: STEP_TEMPERATURE,
};

const EXTRA_YIELD_PARTS: Record<DraftExtraYieldCheckedItem, ReviewPart<ExtraYieldDraft>> = {
  quantity: { field: 'quantity', name: 'amount', read: (extra) => extra.quantity },
  unit: { field: 'unit', name: 'unit', read: (extra) => extra.unit },
  note: { field: 'note', name: 'note', read: (extra) => extra.note },
  tin: { field: 'tin', name: 'tin', read: (extra) => extra.tin },
};

/** The parts of one item, or of the recipe: `never` lets one lookup serve every kind of item. */
type Parts<Name extends string = string> = Readonly<Record<Name, ReviewPart<never>>>;

const partNames = <Name extends string>(parts: Parts<Name>) => Object.keys(parts) as Name[];

const partFor = (parts: Parts, field: string) =>
  Object.values(parts).find((part) => part.field === field);

/** The list a path's section names, with its items' parts; undefined for a field of the recipe. */
function listAt(
  draft: RecipeDraft,
  section: string | undefined,
): { noun: string; items: readonly { key: string }[]; parts: Parts } | undefined {
  if (section === 'lines') return { noun: 'line', items: draft.lines, parts: LINE_PARTS };
  if (section === 'steps') return { noun: 'step', items: draft.steps, parts: STEP_PARTS };
  if (section === 'extra_yields')
    return { noun: 'other yield', items: draft.extraYields ?? [], parts: EXTRA_YIELD_PARTS };
  return undefined;
}

const below = (level: string | undefined): Level | null =>
  level === 'low' ? 'low' : level === 'medium' ? 'medium' : null;

/** Add a mark, keeping the lower of two on one path. */
function mark(marks: Record<string, Level>, path: string, level: Level | null) {
  if (level !== null && marks[path] !== 'low') marks[path] = level;
}

/** Mark each part of a list's item the import was unsure of, but for those the cook has checked. */
function markParts<Name extends string>(
  marks: Record<string, Level>,
  path: string,
  parts: Parts<Name>,
  confidence: Partial<Record<Name, string>> | undefined,
  checked: ReadonlySet<string>,
) {
  for (const name of partNames(parts)) {
    const part = parts[name];
    if (!part.unmarked && !checked.has(name))
      mark(marks, `${path}.${part.field}`, below(confidence?.[name]));
  }
}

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
    photos: {},
    imported: imported ?? null,
    lineSources: {},
    stepSources: {},
    extraYieldSources: {},
  };
  if (!imported) return { draft: emptyDraft(), review };
  const titles = new Map(offered.map((o) => [offerKey(o.recipe_id, o.import_id), o.title]));

  // A part the cook checked in an earlier visit (#220) is theirs: it carries no mark.
  const topChecked = new Set<string>(imported.checked ?? []);
  for (const path of partNames(RECIPE_PARTS)) {
    if (!topChecked.has(path)) mark(review.marks, path, below(imported.confidence?.[path]));
  }
  review.regionClues = imported.region ? [...(imported.region_clues ?? [])] : [];

  // Each extra yield as the import read it (#259): a range leaves its quantity empty, its text the note.
  const extraYields = (imported.extra_yields ?? []).map((extra) => {
    const key = newKey();
    review.extraYieldSources[key] = extra;
    const extraChecked = new Set<string>(extra.checked ?? []);
    markParts(
      review.marks,
      `extra_yields.${key}`,
      EXTRA_YIELD_PARTS,
      extra.confidence,
      extraChecked,
    );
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
    markParts(review.marks, `steps.${key}`, STEP_PARTS, step.confidence, stepChecked);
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
    if (step.photos?.length) review.photos[key] = step.photos;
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
      ...typedFields(imported),
      extraYields,
      // Other names the cook added before saving progress (#268); a draft from before them has none.
      aliases: (imported.aliases ?? []).map((name) => emptyAlias(name)),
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
    markParts(review.marks, path, LINE_PARTS, line.confidence, checked);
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
      // The number alone says nothing more than the form does (progress saved before its text was kept).
      originalAmount:
        precise === null || line.quantity_text === String(precise)
          ? null
          : text(line.quantity_text),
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

/**
 * The value a mark's path names in a draft, as JSON to compare; undefined once its line or step is
 * gone. A whole line ("lines.<key>") is all of its fields.
 */
export function valueAt(draft: RecipeDraft, path: string): string | undefined {
  const [section, key, field] = path.split('.');
  const list = listAt(draft, section);
  if (list === undefined) {
    const part = partFor(RECIPE_PARTS, path);
    return part && JSON.stringify(part.read(draft as never));
  }
  const item = list.items.find((i) => i.key === key);
  if (item === undefined) return undefined;
  if (field === undefined) return JSON.stringify({ ...item, known: undefined });
  const part = partFor(list.parts, field);
  return part && JSON.stringify(part.read(item as never));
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

/** The title's error when it is longer than a title may be, for the cook to shorten. */
export function titleErrors(title: string): FieldErrors {
  const problem = titleProblem(title);
  return problem === null ? {} : { title: problem };
}

/**
 * What stands in the way of saving a draft as a recipe, by form path: the form's own checks, what the
 * import could not read, and photos chosen that are on no step.
 */
export function savingErrors(
  { marks }: Review,
  initial: RecipeDraft,
  draft: RecipeDraft,
  photos: { placement: Placement; suggested: readonly ImportStepPhotoOut[] },
  taken?: TakenNames,
): FieldErrors {
  const unplaced = unplacedText(onNoStep(photos.placement, photos.suggested, draft.steps));
  return {
    ...titleErrors(draft.title),
    ...reviewErrors(activeMarks(marks, initial, draft, new Set())),
    ...(unplaced !== null && { step_photos: PLACE_BEFORE_SAVING }),
    ...validateDraft(draft, taken),
  };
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

/** What a mark is on, in words, to name it on a control: "work time", "the unit of line 2", "line 5". */
export function markLabel(path: string, draft: RecipeDraft): string {
  const [section, key, field] = path.split('.');
  const list = listAt(draft, section);
  if (list === undefined) return partFor(RECIPE_PARTS, path)?.name ?? path;
  const item = `${list.noun} ${list.items.findIndex((i) => i.key === key) + 1}`;
  return field === undefined ? item : `the ${partFor(list.parts, field)?.name ?? field} of ${item}`;
}

/**
 * The parts the cook has confirmed: those checked in an earlier visit, those marked checked now, and
 * those changed since the import's draft was loaded. Each is the cook's word; none raises the
 * import's confidence, which the saved draft keeps as the import read it. In the table's order.
 */
function checkedParts<Name extends string>(
  previous: readonly string[] | undefined,
  parts: Parts<Name>,
  prefix: string,
  initial: RecipeDraft,
  current: RecipeDraft,
  checked: ReadonlySet<string>,
): Name[] {
  return partNames(parts).filter((name) => {
    const path = `${prefix}${parts[name].field}`;
    return (
      previous?.includes(name) ||
      checked.has(path) ||
      valueAt(current, path) !== valueAt(initial, path)
    );
  });
}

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
  photos: Placement = review.photos,
): { draft: Draft } | { problem: string } {
  const body = toRequest(current);
  const unreadable: string[] = [];
  for (const path of RECIPE_PATHS) {
    const { kind, name } = RECIPE_FIELDS[path];
    const value = body[path];
    if (typeof value !== 'number') continue;
    if (!(kind === 'number' ? nonNegative : whole)(value)) unreadable.push(`the ${name}`);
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
    ...(Object.fromEntries(
      RECIPE_PATHS.map((path) => [path, body[path] === '' ? null : (body[path] ?? null)]),
    ) as Pick<Draft, RecipePath>),
    region: current.region,
    region_inferred: current.regionInferred,
    region_clues: imported?.region_clues ?? [],
    image_url: imported?.image_url ?? null,
    variant_of_import: imported?.variant_of_import ?? null,
    variant_changes: imported?.variant_changes ?? [],
    variant_complete: imported?.variant_complete ?? false,
    variant_cut_off: imported?.variant_cut_off ?? false,
    // Still only offered (#270): kept as the import read them, whichever the cook added.
    alias_suggestions: imported?.alias_suggestions ?? [],
    // What a model translated it from (#294): kept for the review's note, never saved with the recipe.
    source_language: imported?.source_language ?? null,
    confidence: imported?.confidence ?? {},
    checked: checkedParts(imported?.checked, RECIPE_PARTS, '', initial, current, checked),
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
            ? partNames(EXTRA_YIELD_PARTS)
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
      const original = review.lines[line.key]?.originalAmount ?? null;
      return {
        ...(source ?? { text: '', confidence: {} }),
        name: source?.name ?? line.item?.name ?? null,
        group_label: sent?.group_label ?? null,
        // Shown as its precise measure and left so: kept as the original gives it, to show beside it again.
        quantity_text:
          original !== null && textUnchanged(line) ? original : (sent?.quantity_text ?? null),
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
            ? partNames(LINE_PARTS)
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
        photos: [...(photos[step.key] ?? [])],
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
            ? partNames(STEP_PARTS)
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
