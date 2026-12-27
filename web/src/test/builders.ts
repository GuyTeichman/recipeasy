import type {
  ImportJobOut,
  ReadingOut,
  LineOut,
  LineView,
  RecipeOut,
  RecipeSummaryOut,
  RecipeView,
  StepOut,
  StepView,
  SubRecipeView,
  TagOut,
  VariantListEntryOut,
  VariantSummaryOut,
} from '../api/generated/recipeasy.schemas';

/*
 * Complete API objects for tests: each builder fills in every required field, plainly (nothing
 * set, nothing flagged), and takes the ones the test is about. A new required field then needs its
 * default here, not an edit in every test file. Write whatever a test's assertions read in the test.
 */

const AT = '2026-01-01T00:00:00Z';

/** A tag on a recipe. */
export function tagOut(fields: Partial<TagOut> = {}): TagOut {
  return { id: 't1', name: 'Test tag', kind: 'type', ...fields };
}

/** A recipe in the list, as GET /api/recipes sends it. */
export function recipeSummary(fields: Partial<RecipeSummaryOut> = {}): RecipeSummaryOut {
  return {
    id: 'r1',
    title: 'Test recipe',
    description: null,
    yield_quantity: null,
    yield_unit: null,
    yield_label: null,
    extra_yields: [],
    aliases: [],
    work_time_s: null,
    total_time_s: null,
    complexity: null,
    tin_size: null,
    servings_low: null,
    servings_high: null,
    measured_weight_g: null,
    region: null,
    region_inferred: false,
    photo_url: null,
    tags: [],
    created_at: AT,
    updated_at: AT,
    ...fields,
  };
}

/** A stored recipe, as GET /api/recipes/:id sends it: a summary's fields and what only the recipe has. */
export function recipeOut(fields: Partial<RecipeOut> = {}): RecipeOut {
  return {
    ...recipeSummary(),
    revision: 1,
    source: null,
    notes: null,
    lines: [],
    steps: [],
    warnings: [],
    ...fields,
  };
}

/** A stored recipe's ingredient line. */
export function lineOut(fields: Partial<LineOut> = {}): LineOut {
  return {
    id: 'l1',
    group_label: null,
    quantity_text: null,
    quantity: null,
    unit: null,
    item_size: null,
    ingredient_id: 'i1',
    ingredient_name: 'Test ingredient',
    sub_recipe_id: null,
    sub_recipe_variant_id: null,
    optional: false,
    prep_note: null,
    normalised_quantity: null,
    normalised_unit: null,
    sub_recipe_factor: null,
    scaled_by: 1,
    ...fields,
  };
}

/** A stored recipe's step. */
export function stepOut(fields: Partial<StepOut> = {}): StepOut {
  return {
    id: 's1',
    text: 'Test step.',
    duration_s: null,
    temperature: null,
    temperature_unit: null,
    input_line_ids: [],
    input_step_ids: [],
    portions: {},
    photos: [],
    ...fields,
  };
}

/** A recipe as its page shows it, from GET /api/recipes/:id/view. */
export function recipeView(fields: Partial<RecipeView> = {}): RecipeView {
  return {
    id: 'r1',
    title: 'Test recipe',
    description: null,
    factor: 1,
    units: 'as_entered',
    yield_quantity: null,
    yield_unit: null,
    yield_label: null,
    yield_text: null,
    extra_yields: [],
    aliases: [],
    work_time_s: null,
    total_time_s: null,
    complexity: null,
    tin_size: null,
    servings_low: null,
    servings_high: null,
    servings_text: null,
    measured_weight_g: null,
    measured_weight_text: null,
    targets_measured_weight: false,
    photo_url: null,
    source: null,
    notes: null,
    region: null,
    region_inferred: false,
    region_suggestion: { region: null, clues: [] },
    tags: [],
    derived_tags: null, // hidden, as for a variant that needs review; not "nothing recorded"
    unrecorded_flags: [],
    flags: [],
    lines: [],
    steps: [],
    ...fields,
  };
}

/** An ingredient line of a recipe view. */
export function lineView(fields: Partial<LineView> = {}): LineView {
  return {
    id: 'l1',
    group_label: null,
    text: null,
    weight_text: null,
    quantity_text: null,
    name: 'Test ingredient',
    display_name: null, // the page then shows `name`
    ingredient_id: 'i1',
    sub_recipe_id: null,
    item_size: null,
    optional: false,
    prep_note: null,
    note: null,
    region_tag: null,
    translation: null,
    flags: [],
    sub_recipe: null,
    ...fields,
  };
}

/** A step of a recipe view. */
export function stepView(fields: Partial<StepView> = {}): StepView {
  return { ...stepOut(), portions: {}, flags: [], ...fields };
}

/** What a sub-recipe line opens into. */
export function subRecipeView(fields: Partial<SubRecipeView> = {}): SubRecipeView {
  return {
    id: 'r-sub',
    title: 'Test sub-recipe',
    variant: null,
    factor: 1,
    factor_text: '1×',
    has_flags: false,
    yield_text: null,
    tin_size: null,
    extra_yields: [],
    flags: [],
    lines: [],
    steps: [],
    ...fields,
  };
}

/** A variant in the recipe list, as GET /api/variants sends it. */
export function variantListEntry(fields: Partial<VariantListEntryOut> = {}): VariantListEntryOut {
  return {
    id: 'v1',
    recipe_id: 'r1',
    name: 'Test variant',
    base_title: 'Test recipe',
    work_time_s: null,
    total_time_s: null,
    complexity: null,
    problem: null,
    photo_url: null,
    tags: [],
    created_at: AT,
    updated_at: AT,
    ...fields,
  };
}

/** A variant in its recipe's own list, as GET /api/recipes/:id/variants sends it. */
export function variantSummary(fields: Partial<VariantSummaryOut> = {}): VariantSummaryOut {
  return {
    id: 'v1',
    name: 'Test variant',
    status: 'ok',
    stale_operation_count: 0,
    change_count: 0,
    derived_tags: null,
    unreadable_reason: null,
    photo_url: null,
    created_at: AT,
    updated_at: AT,
    ...fields,
  };
}

/** An import waiting for review, with no draft and no model set up. */
export function importJob(fields: Partial<ImportJobOut> = {}): ImportJobOut {
  return {
    id: 'j1',
    status: 'review',
    source_kind: 'file',
    source_url: null,
    final_url: null,
    original_name: null,
    original_url: `/api/imports/${fields.id ?? 'j1'}/original`,
    media_type: 'application/pdf',
    charset: null,
    size_bytes: 1200,
    sha256: 'a'.repeat(64),
    draft_version: 1,
    draft: null,
    draft_raw: null,
    draft_problem: null,
    recipe_id: null,
    created_at: AT,
    updated_at: AT,
    duplicates: [],
    extracted_from: null,
    model_outcome: null,
    model_read_at: null,
    read_by: null,
    extraction: { state: 'off', provider: null, model: null, local: null, translate: null },
    reading: NO_READING,
    ...fields,
  };
}

/** No reading run as a background job (#360), as an import that was never read by a model has. */
export const NO_READING: ReadingOut = {
  state: null,
  provider: null,
  error: null,
  error_code: null,
  started_at: null,
  finished_at: null,
  reply_kept: false,
};
