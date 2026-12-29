/**
 * The ingredient form's working copy (a draft) and the pure steps around it: building one from a
 * stored ingredient, checking it, turning it into the full PUT body, and placing a server's 422 on
 * the right inputs. Nothing here fetches.
 *
 * Saving is a full replacement, so everything the stored ingredient holds is carried in the draft,
 * including what no input edits yet: a GET followed by a PUT must give back what was stored.
 */
import { apiError, describeError } from '../api/errors';
import type {
  IngredientOut,
  IngredientReplace,
  ItemSize,
  ItemWeightModel,
  MeasuredAs,
  ValidationError,
} from '../api/generated/recipeasy.schemas';
import {
  ambiguousSeparator,
  FORM_ERROR,
  newKey,
  parseNumber,
  sentence,
  type FieldErrors,
} from '../recipe-form/draft';

export { FORM_ERROR, type FieldErrors };

/** The regions a weight can be recorded for, as the API names them. */
export type Region = keyof IngredientOut['regional_item_weights'];
/** Where a weight holds: every region, or one. */
export type WeightRegion = 'all' | Region;

export const REGIONS: readonly Region[] = ['us', 'eu'];
export const WEIGHT_REGIONS: readonly WeightRegion[] = ['all', ...REGIONS];
export const REGION_LABELS: Record<WeightRegion, string> = {
  all: 'Every region',
  us: 'US',
  eu: 'EU and UK',
};

const REGION_PHRASES: Record<WeightRegion, string> = {
  all: 'every region',
  us: 'the US',
  eu: 'the EU and UK',
};

export const ITEM_SIZES: readonly ItemSize[] = ['each', 's', 'm', 'l', 'xl'];
export const SIZE_LABELS: Record<ItemSize, string> = {
  each: 'Each (no size)',
  s: 'Small',
  m: 'Medium',
  l: 'Large',
  xl: 'Extra large',
};

/** How a baker measures an ingredient, as the "Measured as" control offers it, in order. */
export const MEASURED_AS_OPTIONS: readonly MeasuredAs[] = ['weigh', 'pour', 'count'];

export const MEASURED_AS_LABELS: Record<MeasuredAs, string> = {
  weigh: 'Weighed, in grams (flour, butter, honey)',
  pour: 'Poured, in millilitres (water, milk, oil)',
  count: 'Counted, with its grams (eggs: “3 large eggs (150 g)”)',
};

export interface AliasDraft {
  key: string;
  text: string;
}

/** A stored number and the text the form showed it as. */
export interface Known {
  text: string;
  value: number;
}

/** One weight per item: grams as typed. A source left untouched stays exactly as stored. */
export interface WeightDraft {
  key: string;
  region: WeightRegion;
  size: ItemSize;
  grams: string;
  /** The stored figure and the text it was shown as: while the text is unchanged, it is sent as is. */
  known?: Known;
  source: string | null;
}

/** The whole ingredient being edited. Numbers are kept as typed and checked on submit. */
export interface IngredientDraft {
  name: string;
  aliases: AliasDraft[];
  categoryId: string | null;
  /** g/ml, as typed. */
  density: string;
  densityKnown?: Known;
  densitySource: string | null;
  defaultItemSize: ItemSize | null;
  weights: WeightDraft[];
  /** Recorded flags only: true is yes, false is no, and a missing key is unknown (rule 7). */
  flags: Record<string, boolean>;
  /**
   * The flags recorded Depends (#234): no only with a suitable product, so recipes using it say to
   * check the label. Each is also false in `flags`; sorted, so the same list always compares equal.
   */
  depends: string[];
  leavening: boolean;
  measuredAs: MeasuredAs;
  /** As typed; blank sends null, which reads the plural by rule. */
  pluralName: string;
}

/** A flag as the form shows it; Depends is a no that holds only with a suitable product (#234). */
export type FlagValue = 'yes' | 'no' | 'depends' | 'unknown';

export function emptyIngredientDraft(): IngredientDraft {
  return {
    name: '',
    aliases: [],
    categoryId: null,
    density: '',
    densitySource: null,
    defaultItemSize: null,
    weights: [],
    flags: {},
    depends: [],
    leavening: false,
    measuredAs: 'weigh',
    pluralName: '',
  };
}

export function emptyWeight(): WeightDraft {
  return { key: newKey(), region: 'all', size: 'each', grams: '', source: null };
}

/** The form's copy of a stored ingredient: every field, weights ordered by region then size. */
export function draftFromIngredient(ingredient: IngredientOut): IngredientDraft {
  const weightsOf = (
    region: WeightRegion,
    weights: Partial<Record<ItemSize, ItemWeightModel>> | undefined,
  ): WeightDraft[] =>
    ITEM_SIZES.flatMap((size) => {
      const weight = weights?.[size];
      return weight === undefined
        ? []
        : [
            {
              key: newKey(),
              region,
              size,
              grams: String(weight.weight_g),
              known: { text: String(weight.weight_g), value: weight.weight_g },
              source: weight.source ?? null,
            },
          ];
    });
  return {
    name: ingredient.name,
    aliases: ingredient.aliases.map((text) => ({ key: newKey(), text })),
    categoryId: ingredient.category_id,
    density: ingredient.density_g_per_ml === null ? '' : String(ingredient.density_g_per_ml),
    ...(ingredient.density_g_per_ml !== null && {
      densityKnown: {
        text: String(ingredient.density_g_per_ml),
        value: ingredient.density_g_per_ml,
      },
    }),
    densitySource: ingredient.density_source,
    defaultItemSize: ingredient.default_item_size,
    weights: [
      ...weightsOf('all', ingredient.item_weights),
      ...REGIONS.flatMap((region) => weightsOf(region, ingredient.regional_item_weights[region])),
    ],
    flags: sortedFlags(ingredient.flags),
    depends: [...(ingredient.depends ?? [])].sort(),
    leavening: ingredient.leavening,
    measuredAs: ingredient.measured_as,
    pluralName: ingredient.plural_name ?? '',
  };
}

/** A flag's value: Depends only where it is also recorded no, as the server keeps it. */
export function flagValue(
  flags: Record<string, boolean>,
  key: string,
  depends: readonly string[] = [],
): FlagValue {
  const value = flags[key];
  if (value === false && depends.includes(key)) return 'depends';
  return value === undefined ? 'unknown' : value ? 'yes' : 'no';
}

/** The flags with one changed; unknown removes the key, so it is sent as absent; Depends is no. */
export function withFlag(
  flags: Record<string, boolean>,
  key: string,
  value: FlagValue,
): Record<string, boolean> {
  const next = { ...flags };
  if (value === 'unknown') delete next[key];
  else next[key] = value === 'yes';
  return sortedFlags(next);
}

/** The flags recorded Depends with one flag's choice applied: listed only while it is Depends. */
export function withDepends(depends: readonly string[], key: string, value: FlagValue): string[] {
  const rest = depends.filter((k) => k !== key);
  return (value === 'depends' ? [...rest, key] : rest).sort();
}

/**
 * The flags after picking a category (#233): the ones it implies fill those still unknown, for the
 * cook to check. `prefilled` is what an earlier pick filled and the cook has not touched since;
 * those go back to unknown first, so picking another category replaces only them. A value the cook
 * chose is never changed, nor a flag listed in `chosen` (one the cook set, unknown included).
 * The fill never argues with the cook's animal_derived, the guards the server's catalogue fill
 * uses (`curated_seed.fillable`): no animal flag yes beside their animal_derived no (a save would
 * be refused), no animal_derived no beside an animal flag yes, and no animal flag no beside their
 * animal_derived yes with no animal flag yes to explain it (bone-char sugar must not read vegan).
 * Returns the new flags and what this pick filled.
 */
export function prefillFromCategory(
  flags: Record<string, boolean>,
  prefilled: readonly string[],
  implied: Record<string, boolean>,
  chosen: readonly string[] = [],
): { flags: Record<string, boolean>; prefilled: string[] } {
  const next = { ...flags };
  for (const key of prefilled) delete next[key];
  const animal = (key: string) => ANIMAL_FLAGS.includes(key);
  const unexplained = !ANIMAL_FLAGS.some((key) => next[key] === true);
  const filled = Object.keys(implied).filter((key) => {
    if (key in next || chosen.includes(key)) return false;
    const value = implied[key] === true;
    if (value && animal(key) && next.animal_derived === false) return false;
    if (!value && key === 'animal_derived' && !unexplained) return false;
    return !(!value && animal(key) && next.animal_derived === true && unexplained);
  });
  for (const key of filled) next[key] = implied[key] === true;
  return { flags: sortedFlags(next), prefilled: filled.sort() };
}

/**
 * The flags with their keys in one order, so the same flags always compare equal as JSON (the
 * dirty check, `recipeEffects`) however they were set: unknown, then yes again, is no change.
 */
function sortedFlags(flags: Record<string, boolean>): Record<string, boolean> {
  return Object.fromEntries(Object.entries(flags).sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0)));
}

/**
 * The flags that make an ingredient animal-derived. Mirrors the server's save rule
 * (backend domain/catalogue.py, `with_animal_derived`), only to explain it before saving; the
 * server applies it.
 */
export const ANIMAL_FLAGS = ['meat', 'fish', 'shellfish', 'slaughter_byproduct', 'dairy', 'egg'];

/**
 * What saving will do to `animal_derived`: filled in as yes when an animal flag is yes and it is
 * unknown, refused when it is no. `because` lists the animal flags recorded yes.
 */
export function animalDerivedOnSave(
  flags: Record<string, boolean>,
): { outcome: 'filled' | 'refused'; because: string[] } | null {
  const because = ANIMAL_FLAGS.filter((flag) => flags[flag] === true);
  if (because.length === 0) return null;
  const stored = flags.animal_derived;
  if (stored === true) return null;
  return { outcome: stored === false ? 'refused' : 'filled', because };
}

/**
 * A positive number as typed, read as the recipe form reads one ("0,5" is 0.5); null when blank,
 * NaN when not one, or when its separator could mean a thousand or a decimal ("1,000").
 */
function readPositive(text: string): number | null {
  const value = parseNumber(text);
  return value === null || value > 0 ? value : Number.NaN;
}

/**
 * A number field: the stored figure while its text is as loaded (a stored 1.027 g/ml is not the
 * ambiguous "1.027" a cook might type), else the typed text read by `readPositive`.
 */
function readField(text: string, known: Known | undefined): number | null {
  return known !== undefined && text === known.text ? known.value : readPositive(text);
}

/** A weight row with nothing typed in it is left out, as if never added. */
const isBlankWeight = (weight: WeightDraft) =>
  weight.grams.trim() === '' && (weight.source ?? '').trim() === '';

const sentAliases = (draft: IngredientDraft) =>
  draft.aliases.filter((alias) => alias.text.trim() !== '');

const sentWeights = (draft: IngredientDraft) => draft.weights.filter((w) => !isBlankWeight(w));

/** What the form can tell before sending: a blank name, an unreadable number, a weight listed twice. */
export function validateIngredient(draft: IngredientDraft): FieldErrors {
  const errors: FieldErrors = {};
  if (draft.name.trim() === '') errors.name = 'Give the ingredient a name.';
  if (Number.isNaN(readField(draft.density, draft.densityKnown)))
    errors.density_g_per_ml =
      ambiguousSeparator(draft.density) ?? 'Density must be a number above 0, in grams per ml.';
  const seen = new Set<string>();
  for (const weight of sentWeights(draft)) {
    const grams = readField(weight.grams, weight.known);
    if (grams === null) errors[`weights.${weight.key}.weight_g`] = 'Give the weight in grams.';
    else if (Number.isNaN(grams))
      errors[`weights.${weight.key}.weight_g`] =
        ambiguousSeparator(weight.grams) ?? 'The weight must be a number of grams above 0.';
    const slot = `${weight.region}/${weight.size}`;
    if (seen.has(slot))
      errors[`weights.${weight.key}.size`] =
        `${SIZE_LABELS[weight.size]} is already listed for ${REGION_PHRASES[weight.region]}.`;
    seen.add(slot);
  }
  return errors;
}

/**
 * The full PUT body for a draft that passed `validateIngredient`. Blank aliases and empty weight
 * rows are left out; everything else is sent as stored or typed.
 */
export function ingredientRequest(draft: IngredientDraft): IngredientReplace {
  const itemWeights: IngredientReplace['item_weights'] = {};
  const regional: IngredientReplace['regional_item_weights'] = {};
  for (const weight of sentWeights(draft)) {
    const model: ItemWeightModel = {
      weight_g: readField(weight.grams, weight.known) ?? Number.NaN,
      source: weight.source,
    };
    if (weight.region === 'all') itemWeights[weight.size] = model;
    else (regional[weight.region] ??= {})[weight.size] = model;
  }
  return {
    name: draft.name,
    aliases: sentAliases(draft).map((alias) => alias.text),
    category_id: draft.categoryId,
    density_g_per_ml: readField(draft.density, draft.densityKnown),
    density_source: draft.densitySource,
    default_item_size: draft.defaultItemSize,
    item_weights: itemWeights,
    regional_item_weights: regional,
    flags: { ...draft.flags },
    // Always sent: left out, the server stores a plain no and the reminder to check is lost.
    depends: [...draft.depends],
    leavening: draft.leavening,
    measured_as: draft.measuredAs,
    plural_name: draft.pluralName.trim() === '' ? null : draft.pluralName,
  };
}

const TOP_FIELDS = new Set([
  'name',
  'category_id',
  'density_g_per_ml',
  'density_source',
  'default_item_size',
  'leavening',
  'measured_as',
  'plural_name',
]);

/**
 * Place a 422's errors on the form, by path. `submitted` is the draft the request was built from:
 * an alias's index is turned into its form key, a weight's region and size into its row's. An
 * error with no matching input is kept under FORM_ERROR, so it is shown rather than lost.
 */
export function mapIngredientErrors(
  detail: ValidationError[],
  submitted: IngredientDraft,
): FieldErrors {
  const errors: FieldErrors = {};
  const add = (path: string, message: string) => {
    errors[path] = errors[path] ? `${errors[path]} ${message}` : message;
  };
  const weightPath = (region: unknown, size: unknown, field: unknown) => {
    const row = sentWeights(submitted).find((w) => w.region === region && w.size === size);
    if (row === undefined) return null;
    return field === 'weight_g' || field === 'source'
      ? `weights.${row.key}.${field}`
      : `weights.${row.key}.weight_g`;
  };
  for (const error of detail) {
    const [where, section, ...rest] = error.loc;
    const message = sentence(error.msg);
    let path: string | null = null;
    if (where === 'body' && typeof section === 'string') {
      if (TOP_FIELDS.has(section)) path = section;
      else if (section === 'aliases') {
        const alias = typeof rest[0] === 'number' ? sentAliases(submitted)[rest[0]] : undefined;
        path = alias === undefined ? null : `aliases.${alias.key}`;
      } else if (section === 'item_weights') path = weightPath('all', rest[0], rest[1]);
      else if (section === 'regional_item_weights') path = weightPath(rest[0], rest[1], rest[2]);
      else if (section === 'flags' && typeof rest[0] === 'string') {
        path = `flags.${rest[0]}`;
        // The server names flags by key ("animal_derived"); read as words beside the flag.
        add(path, message.replaceAll('_', ' '));
        continue;
      } else if (section === 'depends' && typeof rest[0] === 'number') {
        // Depends is a choice on the flag's own control: said there.
        const key = submitted.depends[rest[0]];
        if (key !== undefined) {
          // Named by key, as for flags: read as words beside the flag.
          add(`flags.${key}`, message.replaceAll('_', ' '));
          continue;
        }
      }
    }
    add(path ?? FORM_ERROR, message);
  }
  return errors;
}

/** What a failed save means for the form: a 422 on its inputs, anything else at the top. */
export function ingredientSaveErrors(error: unknown, submitted: IngredientDraft): FieldErrors {
  const { status, problems } = apiError(error);
  if (status === 422 && problems !== null) return mapIngredientErrors(problems, submitted);
  const words = { action: 'save the ingredient', refused: 'save', say: sentence };
  return { [FORM_ERROR]: describeError(error, words) };
}

/**
 * What saving these changes redoes in the recipes that use the ingredient, for a short note; empty
 * when nothing a recipe shows has changed. The server redoes it in the same save.
 */
export function recipeEffects(initial: IngredientDraft, draft: IngredientDraft): string[] {
  const before = ingredientRequest(initial);
  const after = ingredientRequest(draft);
  const differ = (...keys: (keyof IngredientReplace)[]) =>
    keys.some((key) => JSON.stringify(before[key]) !== JSON.stringify(after[key]));
  const effects: string[] = [];
  if (differ('density_g_per_ml', 'default_item_size', 'item_weights', 'regional_item_weights'))
    effects.push('their grams are recalculated');
  if (differ('flags', 'depends')) effects.push('their diet and allergen tags are worked out again');
  if (differ('name', 'aliases')) effects.push('search finds them by the new names');
  if (differ('plural_name')) effects.push('their counted lines show the new plural');
  return effects;
}
