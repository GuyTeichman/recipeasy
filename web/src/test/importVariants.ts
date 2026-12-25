import type {
  Draft,
  ImportJobOut,
  ImportSummaryOut,
  VariantProposalOut,
} from '../api/generated/recipeasy.schemas';
import { importJob } from './builders';
import type { Routes } from './fakeApi';
import { UNITS } from './units';

/**
 * An invented sponge in review with its lemon and cocoa variants, read beside it as their changes only.
 * The server is faked; every proposal is what it would answer.
 */

export const INGREDIENTS = [
  { id: 'i-flour', name: 'Plain flour', aliases: [] },
  { id: 'i-butter', name: 'Butter', aliases: [] },
  { id: 'i-sugar', name: 'Caster sugar', aliases: [] },
  { id: 'i-cocoa', name: 'Cocoa powder', aliases: [] },
  { id: 'i-lemon', name: 'Lemon', aliases: [] },
];
export const SPONGE_RECIPE = { id: 'r-old', title: 'Invented old sponge' };

const line = (text: string, quantity: string, ingredient: string) => ({
  text,
  quantity_text: quantity,
  quantity: Number.parseFloat(quantity),
  unit: quantity.endsWith(' g') ? 'g' : null, // "2" lemons have none
  name: text.split(' ').at(-1),
  ingredient_id: ingredient,
  checked: ['ingredient' as const],
});

export function spongeDraft(): Draft {
  return {
    title: 'Invented sponge',
    lines: [
      line('200 g flour', '200 g', 'i-flour'),
      line('100 g butter', '100 g', 'i-butter'),
      line('150 g sugar', '150 g', 'i-sugar'),
    ],
    steps: [{ text: 'Cream the butter and sugar.' }, { text: 'Fold in the flour and bake.' }],
  };
}

export function lemonDraft(): Draft {
  return {
    title: 'Invented lemon sponge',
    variant_of_import: 'j-base',
    lines: [line('2 lemon', '2', 'i-lemon')],
    steps: [],
    variant_changes: ['Add the zest of 2 lemons.'],
  };
}

export function cocoaDraft(): Draft {
  return {
    title: 'Invented cocoa sponge',
    variant_of_import: 'j-base',
    lines: [line('250 g flour', '250 g', 'i-flour'), line('30 g cocoa', '30 g', 'i-cocoa')],
    steps: [],
  };
}

export function job(id: string, draft: Draft): ImportJobOut {
  return importJob({
    id,
    status: 'review',
    source_kind: 'file',
    original_name: 'card.pdf',
    original_url: `/api/imports/${id}/original`,
    media_type: 'application/pdf',
    draft_version: 1,
    draft,
    recipe_id: null,
    created_at: '2026-12-01T10:00:00Z',
    updated_at: `2026-12-01T10:00:0${id.length % 10}Z`,
    extracted_from: id === 'j-base' ? null : 'j-base',
  });
}

export const BASE_JOB = job('j-base', spongeDraft());
export const LEMON_AT = job('j-lemon', lemonDraft()).updated_at;
export const COCOA_AT = job('j-cocoa', cocoaDraft()).updated_at;
export const STAND_IN = {
  kind: 'import' as const,
  recipe_id: 'r-sponge',
  title: 'Invented sponge',
  import_id: 'j-base',
  import_updated_at: BASE_JOB.updated_at,
  problems: [],
  unread_lines: [],
};
export const BASE_LINES = [
  {
    id: 'b-flour',
    text: '200 g Plain flour',
    group_label: null,
    ingredient_id: 'i-flour',
    sub_recipe_id: null,
  },
  {
    id: 'b-butter',
    text: '100 g Butter',
    group_label: null,
    ingredient_id: 'i-butter',
    sub_recipe_id: null,
  },
  {
    id: 'b-sugar',
    text: '150 g Caster sugar',
    group_label: null,
    ingredient_id: 'i-sugar',
    sub_recipe_id: null,
  },
];
export const BASE_STEPS = [
  { id: 'b-cream', text: 'Cream the butter and sugar.' },
  { id: 'b-bake', text: 'Fold in the flour and bake.' },
];

/** The lemon sponge's proposal: the lemon added at a guessed place, and the card's words to check. */
export function lemonProposal(overrides: Partial<VariantProposalOut> = {}): VariantProposalOut {
  return {
    base: STAND_IN,
    base_lines: BASE_LINES,
    base_steps: BASE_STEPS,
    draft_updated_at: LEMON_AT,
    draft_holds: 'changes_only',
    name: 'Invented lemon sponge',
    operations: [
      {
        op: 'add_line',
        after_line_id: 'b-sugar',
        line: { id: 'n-lemon', quantity_text: '2', quantity: 2, ingredient_id: 'i-lemon' },
      },
    ],
    lines: [
      { base_line_id: null, draft_line: 0, change: 'add', certain: false, basis: null },
      ...BASE_LINES.map((b) => ({
        base_line_id: b.id,
        draft_line: null,
        change: 'kept' as const,
        certain: true,
        basis: null,
      })),
    ],
    steps: BASE_STEPS.map((b) => ({
      base_step_id: b.id,
      draft_step: null,
      change: 'kept' as const,
      certain: true,
      basis: null,
    })),
    problems: [
      {
        part: 'recipe',
        index: null,
        reason: 'changes_text',
        message: 'the source says "Add the zest of 2 lemons.": check the proposal does this',
        field: 'variant_changes',
      },
    ],
    not_expressed: ['notes'],
    new_tags: [],
    complete: false,
    ...overrides,
  };
}

/** The cocoa sponge's: ×1.25 flour, the cocoa added. Complete. */
export function cocoaProposal(): VariantProposalOut {
  return {
    base: STAND_IN,
    base_lines: BASE_LINES,
    base_steps: BASE_STEPS,
    draft_updated_at: COCOA_AT,
    draft_holds: 'changes_only',
    name: 'Invented cocoa sponge',
    operations: [
      { op: 'rescale_line', line_id: 'b-flour', factor: 1.25 },
      {
        op: 'add_line',
        after_line_id: 'b-flour',
        line: {
          id: 'n-cocoa',
          quantity_text: '30 g',
          quantity: 30,
          unit: 'g',
          ingredient_id: 'i-cocoa',
        },
      },
    ],
    lines: [
      {
        base_line_id: 'b-flour',
        draft_line: 0,
        change: 'rescale',
        certain: true,
        basis: 'ingredient',
      },
      { base_line_id: null, draft_line: 1, change: 'add', certain: true, basis: null },
      { base_line_id: 'b-butter', draft_line: null, change: 'kept', certain: true, basis: null },
      { base_line_id: 'b-sugar', draft_line: null, change: 'kept', certain: true, basis: null },
    ],
    steps: [],
    problems: [],
    not_expressed: [],
    new_tags: [],
    complete: true,
  };
}

export const summary = (id: string, title: string, of: string | null): ImportSummaryOut => ({
  id,
  source_kind: 'file',
  title,
  created_at: '2026-12-01T10:00:00Z',
  duplicates: 0,
  variant_of_import: of,
});

export const IMPORTS = [
  summary('j-base', 'Invented sponge', null),
  summary('j-lemon', 'Invented lemon sponge', 'j-base'),
  summary('j-cocoa', 'Invented cocoa sponge', 'j-base'),
];

export function routes(extra: Routes = {}): Routes {
  return {
    'GET /api/units': () => [200, UNITS],
    'GET /api/ingredients': () => [200, INGREDIENTS],
    'GET /api/recipes': () => [200, [SPONGE_RECIPE]],
    'GET /api/imports': () => [200, IMPORTS],
    'GET /api/imports/j-base': () => [200, BASE_JOB],
    'GET /api/imports/j-lemon': () => [200, job('j-lemon', lemonDraft())],
    'GET /api/imports/j-cocoa': () => [200, job('j-cocoa', cocoaDraft())],
    'POST /api/quantity-checks': () => [
      200,
      { flour_g: null, checked: [], not_checked_reason: null, hints: [], unweighed: [] },
    ],
    'POST /api/imports/j-lemon/variant-proposal': () => [200, lemonProposal()],
    'POST /api/imports/j-cocoa/variant-proposal': () => [200, cocoaProposal()],
    ...extra,
  };
}
