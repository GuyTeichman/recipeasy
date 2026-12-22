/**
 * The recipe's own one-input fields, each declared once: the draft's shape, reading and sending it,
 * the form's checks, the import review and what a variant may change all work from this table. A
 * field added to the API is a type error here until it has a row. Its input (in one of the form's
 * sections) and its line in the conflict view (conflict.ts) are written by hand: a test and a type
 * ask for them.
 */
import type { RecipeCreate } from '../api/generated/recipeasy.schemas';

/** A recipe field with a row below, by its API name, which is also its form (error) path. */
export type RecipePath = Exclude<
  keyof RecipeCreate,
  // The id a device may give it. Lists, and the region with its "inferred" flag: each has its own
  // shape in the draft.
  'id' | 'lines' | 'steps' | 'tags' | 'extra_yields' | 'aliases' | 'region' | 'region_inferred'
>;

interface RecipeField<Value> {
  /** Its name in the draft, where it is text as typed. */
  prop: string;
  /** How the text is read; `minutes` are typed, and seconds are stored. */
  kind: NonNullable<Value> extends string ? 'text' : 'number' | 'whole' | 'minutes';
  /** What to call it in a sentence: "the work time". */
  name: string;
  /** Whether a variant can change it; if not, it is the base recipe's (ADR-0003). */
  inVariant: boolean;
}

/** In the form's order, which is also the order problems are named in. */
export const RECIPE_FIELDS = {
  title: { prop: 'title', kind: 'text', name: 'title', inVariant: false },
  description: { prop: 'description', kind: 'text', name: 'description', inVariant: false },
  yield_quantity: { prop: 'yieldQuantity', kind: 'number', name: 'yield', inVariant: false },
  yield_unit: { prop: 'yieldUnit', kind: 'text', name: 'yield unit', inVariant: false },
  yield_label: { prop: 'yieldLabel', kind: 'text', name: 'yield label', inVariant: false },
  work_time_s: { prop: 'workTime', kind: 'minutes', name: 'work time', inVariant: true },
  total_time_s: { prop: 'totalTime', kind: 'minutes', name: 'total time', inVariant: true },
  complexity: { prop: 'complexity', kind: 'whole', name: 'complexity', inVariant: true },
  tin_size: { prop: 'tinSize', kind: 'text', name: 'tin size', inVariant: false },
  // How many it serves: the low end alone is one number, with the high end a range.
  servings_low: { prop: 'servingsLow', kind: 'whole', name: 'servings', inVariant: true },
  servings_high: {
    prop: 'servingsHigh',
    kind: 'whole',
    name: 'servings, high end',
    inVariant: true,
  },
  // What the whole recipe weighs, in grams.
  measured_weight_g: {
    prop: 'measuredWeight',
    kind: 'number',
    name: 'measured weight',
    inVariant: true,
  },
  source: { prop: 'source', kind: 'text', name: 'source', inVariant: false },
  notes: { prop: 'notes', kind: 'text', name: 'notes', inVariant: false },
} as const satisfies { [Path in RecipePath]: RecipeField<RecipeCreate[Path]> };

export const RECIPE_PATHS = Object.keys(RECIPE_FIELDS) as RecipePath[];

/** The draft's own names for these fields, each text as typed. */
export type RecipeProp = (typeof RECIPE_FIELDS)[RecipePath]['prop'];
