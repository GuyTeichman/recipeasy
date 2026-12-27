/**
 * The recipe form's working copy (a draft) and the pure steps around it: building one from a stored
 * recipe, moving items, checking it, turning it into a request body, and placing a server's 422 on
 * the right inputs. Nothing here fetches; the import review screen builds drafts the same way.
 */
import type {
  Draft,
  ItemSize,
  RecipeOut,
  RecipeOutRegion,
  RecipeReplace,
  TagInKind,
  UnitOut,
  ValidationError,
} from '../api/generated/recipeasy.schemas';
import { RECIPE_FIELDS, RECIPE_PATHS, type RecipePath, type RecipeProp } from './fields';
import { recipeNameKey, type TakenNames } from './names';
import { findUnit } from './units';

/** What an ingredient line uses: a catalogue ingredient or another recipe (a sub-recipe). */
export interface LineItem {
  kind: 'ingredient' | 'recipe';
  id: string;
  name: string;
  /**
   * The recipe's variant a sub-recipe line uses. It belongs to this item, so picking another
   * one drops it, and saving sends it back unchanged (a PUT without it would switch the line back).
   */
  variantId?: string;
}

/**
 * One ingredient line being edited. `key` names it inside the form (React keys, step inputs,
 * errors) and never changes; `id` is the stored id, absent until the line is first saved.
 */
export interface LineDraft {
  key: string;
  id?: string;
  groupLabel: string;
  /** As typed. The server reads the quantity from it (domain/ranges.py), so the form sends the text alone. */
  quantityText: string;
  /**
   * A quantity known to go with one exact text, in one unit: a stored line's, or an import's reading.
   * It is sent while both are unchanged, so text the server can't read ("2 to about 3") keeps its
   * number. Dropped once the cook types in text that may hold two amounts (`typedAmount`). Another unit makes it no longer that number's ("2 cups" is not 2 ml): the server reads it.
   */
  known?: { quantityText: string; quantity: number | null; unit?: string | null };
  /**
   * What the server last read from typed text that may hold two amounts. Never sent: it tells a
   * variant whether the base's text typed back is the base's amount too (`againstBase`).
   */
  reading?: { quantityText: string; quantity: number; unit: string | null };
  unit: string | null;
  itemSize: ItemSize | null;
  item: LineItem | null;
  optional: boolean;
  prepNote: string;
}

/** One method step being edited; its inputs name lines and earlier steps by form key. */
export interface StepDraft {
  key: string;
  id?: string;
  text: string;
  /** Minutes, as typed. */
  duration: string;
  temperature: string;
  temperatureUnit: 'C' | 'F';
  inputLineKeys: string[];
  inputStepKeys: string[];
  /**
   * How much of an input the step uses, as typed ("½", "1/3", "½ cup"), by the input's form key. The
   * server reads it (domain/portions.py), as it reads a line's amount. Blank, or missing, is the whole.
   */
  portions: Record<string, string>;
}

/**
 * One extra yield being edited (#257): the same batch in other terms ("18 cupcakes", muffin tin). As
 * typed; the quantity is checked on submit. `key` names it inside the form.
 */
export interface ExtraYieldDraft {
  key: string;
  quantity: string;
  unit: string;
  note: string;
  tin: string;
}

/**
 * The longest recipe title or variant name: the backend's MAX_TITLE (domain/limits.py), which its
 * schema states only in words, since a longer one stored before may be sent back unchanged.
 */
export const MAX_TITLE = 50;

/**
 * Why a title or a variant's name is too long, as the server says it; null if it is not, or is still the
 * `stored` one. Characters are counted as the server does (code points), where an input's maxLength
 * would count an emoji as two.
 */
export function titleProblem(title: string, stored?: string): string | null {
  if (title.trim() === stored?.trim()) return null;
  const length = [...title.trim()].length;
  return length > MAX_TITLE
    ? `At most ${MAX_TITLE} characters, and this is ${length}: shorten it.`
    : null;
}

/**
 * The caps on a recipe's other free text (#365): the backend's domain/limits.py, which checks them on
 * what is typed or changed, so a longer value stored before is sent back unchanged. No input has a
 * maxLength: it would cut a pasted text short without a word.
 */
export const TEXT_CAPS = {
  description: { cap: 5000, name: 'the description' },
  yield_unit: { cap: 200, name: 'the yield unit' },
  yield_label: { cap: 200, name: 'the yield label' },
  tin_size: { cap: 200, name: 'the tin size' },
  source: { cap: 2048, name: 'the source' },
  notes: { cap: 10000, name: 'the notes' },
} as const satisfies Partial<Record<RecipePath, { cap: number; name: string }>>;
const LINE_TEXT_CAPS = {
  group_label: { prop: 'groupLabel', cap: 200, name: "a group's name" },
  unit: { prop: 'unit', cap: 200, name: "a line's unit" },
  prep_note: { prop: 'prepNote', cap: 500, name: 'a prep note' },
} as const satisfies Record<string, { prop: keyof LineDraft; cap: number; name: string }>;
export const MAX_STEP_TEXT = 5000;

/**
 * Why `text` is too long for its field, as the server says it; null if it is not, or is one of the
 * `kept` (stored) values. Characters are counted as the server counts them, and values compared as it
 * compares them, without the spaces around: a stored step ending in a newline is sent back trimmed.
 */
export function lengthProblem(
  text: string | null | undefined,
  cap: number,
  name: string,
  kept: ReadonlySet<string | null | undefined> = new Set(),
): string | null {
  if (text === null || text === undefined) return null;
  const length = [...text.trim()].length;
  const stored = [...kept].some((old) => old?.trim() === text.trim());
  return length > cap && !stored
    ? `At most ${cap.toLocaleString('en')} characters for ${name}, and this is ${length.toLocaleString('en')}: shorten it.`
    : null;
}

/**
 * The draft's free text past its caps, by field path; a value as `stored` has it (the recipe's field,
 * or any of its lines' or steps') is left alone, as the server leaves it.
 */
export function textLengthProblems(draft: RecipeDraft, stored?: RecipeDraft): FieldErrors {
  const errors: FieldErrors = {};
  for (const [path, { cap, name }] of Object.entries(TEXT_CAPS) as [
    keyof typeof TEXT_CAPS,
    { cap: number; name: string },
  ][]) {
    const prop = RECIPE_FIELDS[path].prop;
    const problem = lengthProblem(draft[prop], cap, name, new Set(stored && [stored[prop]]));
    if (problem !== null) errors[path] = problem;
  }
  for (const [field, { prop, cap, name }] of Object.entries(LINE_TEXT_CAPS)) {
    const kept = new Set(stored?.lines.map((line) => line[prop] as string | null));
    for (const line of draft.lines) {
      const problem = lengthProblem(line[prop] as string | null, cap, name, kept);
      if (problem !== null) errors[`lines.${line.key}.${field}`] = problem;
    }
  }
  const texts = new Set(stored?.steps.map((step) => step.text));
  for (const step of draft.steps) {
    const problem = lengthProblem(step.text, MAX_STEP_TEXT, 'a step', texts);
    if (problem !== null) errors[`steps.${step.key}.text`] = problem;
  }
  return errors;
}

/** How many extra yields a recipe may have, as the backend allows (MAX_EXTRA_YIELDS). */
export const MAX_EXTRA_YIELDS = 5;

/** One other name the recipe is known by (#268), as typed. `key` names it inside the form. */
export interface AliasDraft {
  key: string;
  name: string;
}

/** How many other names a recipe may have, and how long each, as the backend allows. */
export const MAX_ALIASES = 10;
export const MAX_ALIAS_LENGTH = 200;

export interface TagDraft {
  key: string;
  name: string;
  kind: TagInKind;
}

/**
 * The whole recipe being edited: its one-input fields as typed (`RECIPE_FIELDS`), numbers checked on
 * submit, and the rest below.
 */
export interface RecipeDraft extends Record<RecipeProp, string> {
  /**
   * The same batch in other terms, in order. Undefined in a draft kept on the device from before extra
   * yields (#257): such a draft knows nothing of them, so saving it leaves the stored ones alone.
   */
  extraYields?: ExtraYieldDraft[];
  /**
   * Other names it is known by, in order (#268). Undefined in a draft kept on the device from
   * before aliases: saving it leaves the stored ones alone.
   */
  aliases?: AliasDraft[];
  /**
   * Where the recipe's text comes from (what its egg sizes mean), and whether the app inferred it.
   * A stored region is sent back as stored, inferred or not, so an edit never drops it; one not set
   * asks the server to infer it from the recipe as saved (`toRequest`).
   */
  region: RecipeOutRegion;
  regionInferred: boolean;
  lines: LineDraft[];
  steps: StepDraft[];
  tags: TagDraft[];
}

/**
 * Field errors by path: "title", "lines.<key>.quantity_text", "steps.<key>.input_steps". Lines,
 * steps and tags are named by form key, not position, so an error stays on its item when the user
 * moves things before fixing it.
 */
export type FieldErrors = Record<string, string>;

/** The key of form-level errors that belong to no input. */
export const FORM_ERROR = 'form';

let counter = 0;
/** A form key for an item that has no stored id yet. */
export function newKey(): string {
  counter += 1;
  return `new-${counter}`;
}

/**
 * Make `newKey` mint keys past every "new-N" key in a draft kept from an earlier visit (a draft on
 * the device, #106): its counter starts again at each page load, and a repeated key would merge two
 * lines.
 */
export function reserveKeys(draft: RecipeDraft): void {
  for (const item of [
    ...draft.lines,
    ...draft.steps,
    ...draft.tags,
    ...(draft.extraYields ?? []),
    ...(draft.aliases ?? []),
  ]) {
    const n = /^new-(\d+)$/.exec(item.key)?.[1];
    if (n !== undefined) counter = Math.max(counter, Number(n));
  }
}

/**
 * The item a line has once `picked` is chosen in its picker. A variant picked with its recipe is the
 * one it has. Picking the recipe alone means the recipe itself where its variants are offered beside
 * it (`variantsOffered`); where they are not, picking the recipe the line already has keeps its
 * variant. Any other choice starts without one, since a variant belongs to one recipe.
 */
export function pickedItem(
  previous: LineItem | null,
  picked: LineItem,
  variantsOffered = false,
): LineItem {
  const same = previous?.kind === 'recipe' && picked.kind === 'recipe' && previous.id === picked.id;
  return !variantsOffered &&
    same &&
    picked.variantId === undefined &&
    previous.variantId !== undefined
    ? { ...picked, variantId: previous.variantId }
    : picked;
}

export function emptyLine(): LineDraft {
  return {
    key: newKey(),
    groupLabel: '',
    quantityText: '',
    unit: null,
    itemSize: null,
    item: null,
    optional: false,
    prepNote: '',
  };
}

export function emptyStep(): StepDraft {
  return {
    key: newKey(),
    text: '',
    duration: '',
    temperature: '',
    temperatureUnit: 'C',
    inputLineKeys: [],
    inputStepKeys: [],
    portions: {},
  };
}

export function emptyExtraYield(): ExtraYieldDraft {
  return { key: newKey(), quantity: '', unit: '', note: '', tin: '' };
}

export function emptyAlias(name = ''): AliasDraft {
  return { key: newKey(), name };
}

export function emptyTag(): TagDraft {
  return { key: newKey(), name: '', kind: 'type' };
}

/** A blank recipe, for /recipes/new. */
export function emptyDraft(): RecipeDraft {
  return {
    ...typedFields({}),
    extraYields: [],
    aliases: [],
    region: null,
    regionInferred: false,
    lines: [],
    steps: [],
    tags: [],
  };
}

/** Stored values as the form's text: a missing one is blank. */
export const text = (value: string | null | undefined) => value ?? '';
/**
 * Stored seconds as the minutes the form shows, to at most two decimals ("1.67"): the fewest that read
 * back as the same whole seconds, so saving an untouched time never changes it.
 */
export const minutes = (seconds: number | null | undefined) =>
  seconds === null || seconds === undefined ? '' : String(Number((seconds / 60).toFixed(2)));
export const number = (value: number | null | undefined) =>
  value === null || value === undefined ? '' : String(value);

/** The one-input fields of a stored recipe or an import's draft, as the form's text. */
export function typedFields(
  values: Pick<RecipeOut, RecipePath> | Pick<Draft, RecipePath>,
): Record<RecipeProp, string> {
  return Object.fromEntries(
    RECIPE_PATHS.map((path) => {
      const { prop, kind } = RECIPE_FIELDS[path];
      const value = values[path];
      return [
        prop,
        typeof value === 'number' && kind === 'minutes' ? minutes(value) : String(value ?? ''),
      ];
    }),
  ) as Record<RecipeProp, string>;
}

/**
 * The draft for a stored recipe. A line's stored id is its form key. `recipeTitles` names the
 * sub-recipes its lines use; a missing title shows as "Recipe".
 */
export function draftFromRecipe(
  recipe: RecipeOut,
  recipeTitles: ReadonlyMap<string, string> = new Map(),
): RecipeDraft {
  return {
    ...typedFields(recipe),
    extraYields: recipe.extra_yields.map((extra) => ({
      key: newKey(),
      quantity: String(extra.quantity),
      unit: extra.unit,
      note: text(extra.note),
      tin: text(extra.tin),
    })),
    aliases: recipe.aliases.map((name) => ({ key: newKey(), name })),
    region: recipe.region,
    regionInferred: recipe.region_inferred,
    lines: recipe.lines.map((line) => {
      // A line saved without typed text (by the API) shows an empty amount, and keeps sending its
      // stored quantity until the user types one; the form never invents text it was not given.
      const quantityText = line.quantity_text ?? '';
      return {
        key: line.id,
        id: line.id,
        groupLabel: text(line.group_label),
        quantityText,
        known: { quantityText, quantity: line.quantity, unit: line.unit },
        unit: line.unit,
        itemSize: line.item_size,
        item:
          line.sub_recipe_id !== null
            ? {
                kind: 'recipe',
                id: line.sub_recipe_id,
                name: recipeTitles.get(line.sub_recipe_id) ?? 'Recipe',
                ...(line.sub_recipe_variant_id !== null && {
                  variantId: line.sub_recipe_variant_id,
                }),
              }
            : line.ingredient_id !== null
              ? { kind: 'ingredient', id: line.ingredient_id, name: line.ingredient_name ?? '' }
              : null,
        optional: line.optional,
        prepNote: text(line.prep_note),
      };
    }),
    steps: recipe.steps.map((step) => ({
      key: step.id,
      id: step.id,
      text: step.text,
      duration: minutes(step.duration_s),
      temperature: number(step.temperature),
      temperatureUnit: step.temperature_unit ?? 'C',
      inputLineKeys: [...step.input_line_ids],
      inputStepKeys: [...step.input_step_ids],
      portions: Object.fromEntries(
        Object.entries(step.portions).map(([inputId, portion]) => [inputId, portion.text]),
      ),
    })),
    tags: recipe.tags.map((tag) => ({ key: tag.id, name: tag.name, kind: tag.kind })),
  };
}

/** The list with the item at `index` moved by `delta` places; out of range leaves it as is. */
export function moveItem<T>(items: readonly T[], index: number, delta: number): T[] {
  const target = index + delta;
  if (index < 0 || index >= items.length || target < 0 || target >= items.length) return [...items];
  const moved = [...items];
  moved.splice(target, 0, ...moved.splice(index, 1));
  return moved;
}

/**
 * The draft with an empty step inserted at `index` (0 puts it first, the step count last). Steps
 * name their inputs by key, so every other step keeps the inputs it had.
 */
export function insertStep(draft: RecipeDraft, index: number): RecipeDraft {
  const steps = [...draft.steps];
  steps.splice(index, 0, emptyStep());
  return { ...draft, steps };
}

/**
 * The draft with an empty line just above or below the line `key`, in its group, and the new line's
 * key; an unknown key leaves the draft as it is. Steps name their inputs by key, so each keeps its own.
 */
export function insertLine(
  draft: RecipeDraft,
  key: string,
  where: 'above' | 'below',
): { draft: RecipeDraft; key: string } {
  const index = draft.lines.findIndex((line) => line.key === key);
  const line = { ...emptyLine(), groupLabel: draft.lines[index]?.groupLabel ?? '' };
  if (index === -1) return { draft, key: line.key };
  const lines = [...draft.lines];
  lines.splice(where === 'above' ? index : index + 1, 0, line);
  return { draft: { ...draft, lines }, key: line.key };
}

/**
 * Whether text may hold two amounts, "1 lb 2 oz": a number, words and another number, outside brackets
 * and not a range. A line saved before those were summed can hold only the first (1 lb), so such text
 * is read again once the cook has typed in it, even back to what it was. Only the server reads it.
 */
export function maybeTwoAmounts(text: string): boolean {
  return /^[^(]*\p{N}\s*(?!(?:to|or|about)\b)\p{L}[^(]*\p{N}/u.test(text);
}

/** The change that typing `quantityText` makes to a line. */
export function typedAmount(line: LineDraft, quantityText: string): Partial<LineDraft> {
  return line.known !== undefined && maybeTwoAmounts(line.known.quantityText)
    ? { quantityText, known: undefined, reading: undefined }
    : { quantityText, reading: undefined };
}

/** Whether the line's text, and its unit, are still the ones its known quantity goes with. */
export function textUnchanged(line: LineDraft): boolean {
  return (
    line.known !== undefined &&
    line.known.quantityText === line.quantityText &&
    (line.known.unit === undefined || line.known.unit === line.unit)
  );
}

/** The draft without the line `key`, dropped from every step's inputs too. */
export function removeLine(draft: RecipeDraft, key: string): RecipeDraft {
  return {
    ...draft,
    lines: draft.lines.filter((line) => line.key !== key),
    steps: draft.steps.map((step) => ({
      ...step,
      inputLineKeys: step.inputLineKeys.filter((k) => k !== key),
      portions: without(step.portions, key),
    })),
  };
}

/** The draft without the step `key`, dropped from later steps' inputs too. */
export function removeStep(draft: RecipeDraft, key: string): RecipeDraft {
  return {
    ...draft,
    steps: draft.steps
      .filter((step) => step.key !== key)
      .map((step) => ({
        ...step,
        inputStepKeys: step.inputStepKeys.filter((k) => k !== key),
        portions: without(step.portions, key),
      })),
  };
}

function without(portions: Record<string, string>, key: string): Record<string, string> {
  return Object.fromEntries(Object.entries(portions).filter(([k]) => k !== key));
}

/**
 * The inputs whose portion a step sends, in request order: used lines, then used earlier steps, each
 * with a portion typed. A server error on `portions.<k>` is about the k-th of these.
 */
export function portionedInputs(step: StepDraft): { key: string; kind: 'line' | 'step' }[] {
  const typed = (key: string) => !blank(step.portions[key] ?? '');
  return [
    ...step.inputLineKeys.filter(typed).map((key) => ({ key, kind: 'line' as const })),
    ...step.inputStepKeys.filter(typed).map((key) => ({ key, kind: 'step' as const })),
  ];
}

const blank = (value: string) => value.trim() === '';
const orNull = (value: string) => (blank(value) ? null : value.trim());

/**
 * "1,000" or "1.000": a thousand, or one with three decimals, depending on where the recipe is
 * from. The backend never guesses (domain/ranges.py), so neither does the form. A zero whole part
 * ("0,125") is clear.
 */
export function ambiguousSeparator(value: string): string | null {
  const match = /^(\d+)[.,](\d{3})$/.exec(value.trim());
  if (match === null || Number(match[1]) === 0) return null;
  const thousands = Number(`${match[1]}${match[2]}`);
  const decimal = Number(`${match[1]}.${match[2]}`);
  return `Could mean ${thousands} or ${decimal}: write it without the separator, as one of those.`;
}

/** A typed number: a comma is a decimal point, except where it may be a thousands separator (NaN). */
export function parseNumber(value: string): number | null {
  if (blank(value)) return null;
  if (ambiguousSeparator(value) !== null) return Number.NaN;
  const parsed = Number(value.trim().replace(',', '.'));
  return Number.isFinite(parsed) ? parsed : Number.NaN;
}

/** Every number field's ambiguous separator, by error path; these replace the field's other errors. */
function separatorErrors(fields: Record<string, string>): FieldErrors {
  return Object.fromEntries(
    Object.entries(fields).flatMap(([path, value]) => {
      const problem = ambiguousSeparator(value);
      return problem === null ? [] : [[path, problem]];
    }),
  );
}

// The backend's bound (api/recipe_fields.py MAX_SERVINGS); checking here too keeps a typo off the network.
const MAX_SERVINGS = 10_000;

/**
 * Whether to ask the cook to weigh what the recipe makes: its yield is not a weight or a volume
 * ("2 layers", a label, none), so another recipe can take it by weight only through a measured weight.
 */
export function wantsMeasuredWeight(draft: RecipeDraft, units: readonly UnitOut[]): boolean {
  if (!blank(draft.measuredWeight)) return false;
  if (blank(draft.yieldQuantity) || blank(draft.yieldUnit)) return true;
  const unit = findUnit(units, draft.yieldUnit);
  return unit === null || unit.dimension === 'count';
}

const toSeconds = (value: string) => {
  const parsed = parseNumber(value);
  return parsed === null || Number.isNaN(parsed) ? parsed : Math.round(parsed * 60);
};

/** Problems the browser can find before sending: required fields, numbers, step order. */
/**
 * Why `name` cannot be one of the draft's other names (#268), or null if it can: no letter or digit,
 * too long, the title, one of `others` (the draft's other aliases), or a name another recipe has
 * (`taken`). Compared as the server compares them (`recipeNameKey`); the server has the last word.
 */
export function aliasProblem(
  name: string,
  title: string,
  others: readonly string[],
  taken?: TakenNames,
): string | null {
  const key = recipeNameKey(name);
  if (key === '') return 'Type a name with a letter or a digit, or remove it.';
  if (name.trim().length > MAX_ALIAS_LENGTH)
    return `Keep it to ${MAX_ALIAS_LENGTH} characters or fewer.`;
  if (key === recipeNameKey(title)) return 'That is the title already.';
  if (others.some((other) => recipeNameKey(other) === key)) return 'That name is listed already.';
  const owner = taken?.aliases.get(key);
  if (owner !== undefined) return `Already another name of “${owner}”.`;
  const titled = taken?.titles.get(key);
  if (titled !== undefined) return `Already the title of “${titled}”.`;
  return null;
}

/** A tag box left empty, or with text that is no tag: the box keeps such text out of the draft (#383). */
const NO_TAG = 'Pick a tag from the list or create it, or remove this one.';

/**
 * The form's own checks before saving. `taken` names other recipes' titles and aliases, so a name
 * another recipe has is caught here as well as by the server.
 */
export function validateDraft(draft: RecipeDraft, taken?: TakenNames): FieldErrors {
  const errors: FieldErrors = {};
  if (blank(draft.title)) errors.title = 'Give the recipe a title.';
  const titleOwner = taken?.aliases.get(recipeNameKey(draft.title));
  if (titleOwner !== undefined)
    errors.title = `Already another name of “${titleOwner}”: pick another title.`;
  const aliases = draft.aliases ?? [];
  aliases.forEach((alias, index) => {
    const earlier = aliases.slice(0, index).map((other) => other.name);
    const problem = aliasProblem(alias.name, draft.title, earlier, taken);
    if (problem !== null) errors[`aliases.${alias.key}`] = problem;
  });
  if (aliases.length > MAX_ALIASES)
    errors.aliases = `A recipe has at most ${MAX_ALIASES} other names.`;

  const yieldQuantity = parseNumber(draft.yieldQuantity);
  if (yieldQuantity !== null && !(yieldQuantity > 0)) {
    errors.yield_quantity = 'Enter a number above zero.';
  } else if (yieldQuantity !== null && blank(draft.yieldUnit)) {
    errors.yield_unit = 'Say what the yield counts: g, cookies, slices…';
  }
  const extraYields = draft.extraYields ?? [];
  extraYields.forEach((extra) => {
    const path = `extra_yields.${extra.key}`;
    const quantity = parseNumber(extra.quantity);
    if (quantity === null || !(quantity > 0))
      errors[`${path}.quantity`] = 'Enter a number above zero.';
    if (blank(extra.unit)) errors[`${path}.unit`] = 'Say what it counts: cups, cupcakes, g…';
  });
  if (
    extraYields.length > 0 &&
    blank(draft.yieldLabel) &&
    (blank(draft.yieldQuantity) || blank(draft.yieldUnit))
  ) {
    errors.yield_quantity ??= 'Give the main yield first: another yield goes beside it.';
  }
  const work = parseNumber(draft.workTime);
  const total = parseNumber(draft.totalTime);
  if (work !== null && !(work >= 0)) errors.work_time_s = 'Enter minutes, 0 or more.';
  if (total !== null && !(total >= 0)) errors.total_time_s = 'Enter minutes, 0 or more.';
  else if (total !== null && work !== null && work >= 0 && total < work) {
    errors.total_time_s = 'Total time includes the work time, so it cannot be shorter.';
  }
  const complexity = parseNumber(draft.complexity);
  if (
    complexity !== null &&
    !(Number.isInteger(complexity) && complexity >= 1 && complexity <= 10)
  ) {
    errors.complexity = 'Enter a whole number from 1 to 10.';
  }

  const servingsLow = parseNumber(draft.servingsLow);
  const servingsHigh = parseNumber(draft.servingsHigh);
  const wholeServings = (value: number | null) =>
    value === null || (Number.isInteger(value) && value >= 1 && value <= MAX_SERVINGS);
  if (!wholeServings(servingsLow)) errors.servings_low = 'Enter a whole number of servings.';
  if (!wholeServings(servingsHigh)) errors.servings_high = 'Enter a whole number of servings.';
  else if (servingsHigh !== null && servingsLow === null) {
    errors.servings_low = 'Enter the low end too, or move this number there.';
  } else if (servingsHigh !== null && servingsLow !== null && servingsHigh < servingsLow) {
    if (!errors.servings_low) errors.servings_high = `The high end cannot be below ${servingsLow}.`;
  }
  const measuredWeight = parseNumber(draft.measuredWeight);
  if (measuredWeight !== null && !(measuredWeight > 0)) {
    errors.measured_weight_g = 'Enter the weight in grams, above zero.';
  }

  // The amount's text is read by the server, which says what it can't store (a 422 on quantity_text).
  draft.lines.forEach((line) => {
    if (line.item === null) errors[`lines.${line.key}.item`] = 'Choose an ingredient or recipe.';
  });

  const lineKeys = new Set(draft.lines.map((line) => line.key));
  const earlier = new Set<string>();
  draft.steps.forEach((step, index) => {
    const path = `steps.${step.key}`;
    if (blank(step.text)) errors[`${path}.text`] = 'Describe the step, or remove it.';
    const duration = parseNumber(step.duration);
    if (duration !== null && !(duration >= 0))
      errors[`${path}.duration_s`] = 'Enter minutes, 0 or more.';
    if (Number.isNaN(parseNumber(step.temperature)))
      errors[`${path}.temperature`] = 'Enter a number.';
    if (step.inputLineKeys.some((key) => !lineKeys.has(key))) {
      errors[`${path}.input_lines`] = 'Uses a line that is no longer in the recipe.';
    }
    const later = step.inputStepKeys.filter((key) => !earlier.has(key));
    if (later.length > 0) {
      const numbers = later.map((key) => draft.steps.findIndex((s) => s.key === key) + 1);
      errors[`${path}.input_steps`] =
        `Step ${index + 1} can only use earlier steps; untick step ${numbers.join(', ')} or move it up.`;
    }
    earlier.add(step.key);
  });

  draft.tags.forEach((tag) => {
    if (blank(tag.name)) errors[`tags.${tag.key}.name`] = NO_TAG;
  });
  return {
    ...errors,
    ...separatorErrors({
      ...Object.fromEntries(
        RECIPE_PATHS.filter((path) => RECIPE_FIELDS[path].kind !== 'text').map((path) => [
          path,
          draft[RECIPE_FIELDS[path].prop],
        ]),
      ),
      ...Object.fromEntries(
        (draft.extraYields ?? []).map((extra) => [
          `extra_yields.${extra.key}.quantity`,
          extra.quantity,
        ]),
      ),
      ...Object.fromEntries(
        draft.steps.flatMap((step) => [
          [`steps.${step.key}.duration_s`, step.duration],
          [`steps.${step.key}.temperature`, step.temperature],
        ]),
      ),
    }),
  };
}

/** What the form's region picker shows: the stored or picked region, else unknown (left to the app). */
export type RegionChoice = 'unknown' | NonNullable<RecipeOutRegion>;

export function regionChoice(draft: RecipeDraft): RegionChoice {
  return draft.region ?? 'unknown';
}

/**
 * The draft with the region picker set to `choice`: a region the cook picks is theirs, and unknown
 * leaves it to the app. Picking what was stored brings back what was stored, inferred or not, so
 * picking and un-picking changes nothing.
 */
export function chooseRegion(
  draft: RecipeDraft,
  initial: RecipeDraft,
  choice: RegionChoice,
): RecipeDraft {
  if (choice === regionChoice(initial)) {
    return { ...draft, region: initial.region, regionInferred: initial.regionInferred };
  }
  return choice === 'unknown'
    ? { ...draft, region: null, regionInferred: true }
    : { ...draft, region: choice, regionInferred: false };
}

/** The one-input fields as a request sends them; a blank one is null, but for the title. */
function sentFields(draft: RecipeDraft): Pick<RecipeReplace, RecipePath> {
  const read = { text: orNull, number: parseNumber, whole: parseNumber, minutes: toSeconds };
  const sent = RECIPE_PATHS.map((path) => {
    const { prop, kind } = RECIPE_FIELDS[path];
    return [path, read[kind](draft[prop])];
  });
  return { ...Object.fromEntries(sent), title: draft.title.trim() };
}

/**
 * The request body for a draft that passed `validateDraft`: a full PUT body, which is also a valid
 * POST body for a draft with no stored ids. Lines and steps keep their stored id (wherever they were
 * moved); new ones are sent without one. Step inputs become indexes into this body's lists. A
 * line's quantity is left out for the server to read from its text, unless the text is unchanged
 * from the one its known quantity goes with.
 */
export function toRequest(draft: RecipeDraft): RecipeReplace {
  const lineIndex = new Map(draft.lines.map((line, index) => [line.key, index]));
  const stepIndex = new Map(draft.steps.map((step, index) => [step.key, index]));
  return {
    ...sentFields(draft),
    // Left out by a draft from before extra yields, so the server keeps the stored ones.
    ...(draft.extraYields !== undefined && {
      extra_yields: draft.extraYields.map((extra) => ({
        quantity: parseNumber(extra.quantity) ?? 0,
        unit: extra.unit.trim(),
        note: orNull(extra.note),
        tin: orNull(extra.tin),
      })),
    }),
    // Likewise left out by a draft from before aliases (#268).
    ...(draft.aliases !== undefined && {
      aliases: draft.aliases.map((alias) => alias.name.trim()),
    }),
    // A region with no value is the app's to work out from this text; any other is kept as it is.
    region: draft.region,
    region_inferred: draft.region === null || draft.regionInferred,
    lines: draft.lines.map((line) => ({
      ...(line.id !== undefined && { id: line.id }),
      group_label: orNull(line.groupLabel),
      quantity_text: orNull(line.quantityText),
      ...(line.known !== undefined && textUnchanged(line) && { quantity: line.known.quantity }),
      unit: line.unit,
      item_size: line.item?.kind === 'ingredient' ? line.itemSize : null,
      ingredient_id: line.item?.kind === 'ingredient' ? line.item.id : null,
      sub_recipe_id: line.item?.kind === 'recipe' ? line.item.id : null,
      sub_recipe_variant_id: line.item?.kind === 'recipe' ? (line.item.variantId ?? null) : null,
      optional: line.optional,
      prep_note: orNull(line.prepNote),
    })),
    steps: draft.steps.map((step) => {
      const temperature = parseNumber(step.temperature);
      return {
        ...(step.id !== undefined && { id: step.id }),
        text: step.text.trim(),
        duration_s: toSeconds(step.duration),
        temperature,
        temperature_unit: temperature === null ? null : step.temperatureUnit,
        input_lines: step.inputLineKeys.flatMap((key) => lineIndex.get(key) ?? []),
        input_steps: step.inputStepKeys.flatMap((key) => stepIndex.get(key) ?? []),
        portions: portionedInputs(step).flatMap(({ key, kind }) => {
          const index = (kind === 'line' ? lineIndex : stepIndex).get(key);
          const text = (step.portions[key] ?? '').trim();
          return index === undefined
            ? []
            : [kind === 'line' ? { line: index, text } : { step: index, text }];
        }),
      };
    }),
    tags: draft.tags.map((tag) => ({ name: tag.name.trim(), kind: tag.kind })),
  };
}

// A server field that has no input of its own is shown on the input it comes from.
const LINE_FIELDS: Record<string, string> = {
  quantity: 'quantity_text', // read from the typed text
  ingredient_id: 'item',
  sub_recipe_id: 'item',
  sub_recipe_variant_id: 'item',
};
const STEP_FIELDS: Record<string, string> = {
  input_line_ids: 'input_lines', // the domain's names for the request's input indexes
  input_step_ids: 'input_steps',
  temperature_unit: 'temperature',
};

/**
 * Place a 422's errors on the form, by path. `submitted` is the draft the request was built from:
 * a path's index ("body.lines.1.quantity_text") is turned into that line's form key. An error with
 * no matching input is kept under FORM_ERROR, so it is shown rather than lost.
 */
export function mapServerErrors(detail: ValidationError[], submitted: RecipeDraft): FieldErrors {
  const errors: FieldErrors = {};
  const add = (path: string, message: string) => {
    errors[path] = errors[path] ? `${errors[path]} ${message}` : message;
  };
  for (const error of detail) {
    const [where, ...loc] = error.loc;
    const message = sentence(error.msg);
    const [section, index, field] = loc;
    if (where !== 'body' || loc.length === 0) {
      add(FORM_ERROR, message);
      continue;
    }
    if (section === 'extra_yields' && typeof index === 'number') {
      const item = submitted.extraYields?.[index];
      add(
        item === undefined
          ? 'extra_yields'
          : typeof field === 'string'
            ? `extra_yields.${item.key}.${field}`
            : `extra_yields.${item.key}`,
        message,
      );
      continue;
    }
    if (section === 'aliases') {
      const item = typeof index === 'number' ? submitted.aliases?.[index] : undefined;
      add(item === undefined ? 'aliases' : `aliases.${item.key}`, message);
      continue;
    }
    if (section === 'lines' || section === 'steps' || section === 'tags') {
      const items: { key: string }[] = submitted[section];
      const item = typeof index === 'number' ? items[index] : undefined;
      if (item === undefined) {
        add(FORM_ERROR, message);
        continue;
      }
      // A portion's error names its place among the step's sent portions; show it on that input's field.
      if (section === 'steps' && field === 'portions') {
        const input = portionedInputs(item as StepDraft)[Number(loc[3])];
        add(input ? `steps.${item.key}.portion.${input.key}` : `steps.${item.key}`, message);
        continue;
      }
      const fields = section === 'lines' ? LINE_FIELDS : section === 'steps' ? STEP_FIELDS : {};
      const name = typeof field === 'string' ? (fields[field] ?? field) : null;
      add(name === null ? `${section}.${item.key}` : `${section}.${item.key}.${name}`, message);
      continue;
    }
    add(String(section), message);
  }
  return errors;
}

/** A server message as a sentence: capitalised, with a full stop. */
export function sentence(message: string): string {
  const trimmed = message.replace(/^Value error, /, '').trim();
  const capital = trimmed.charAt(0).toUpperCase() + trimmed.slice(1);
  return /[.!?]$/.test(capital) ? capital : `${capital}.`;
}
