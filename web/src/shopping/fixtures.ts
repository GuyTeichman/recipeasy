import type {
  ShoppingAmountsView,
  ShoppingListView,
  ShoppingPartView,
  ShoppingTotalView,
} from '../api/generated/recipeasy.schemas';

/** A total as the backend sends it; only what a test sets differs from a plain amount. */
export function total(fields: Partial<ShoppingTotalView> & Pick<ShoppingTotalView, 'text'>) {
  return {
    weight_text: null,
    item_size: null,
    note: null,
    region_tag: null,
    translation: null,
    assumed: null,
    has_range: false,
    not_scaled: false,
    ...fields,
  } satisfies ShoppingTotalView;
}

/** A line not added up, as the backend sends it. */
export function part(
  fields: Partial<ShoppingPartView> & Pick<ShoppingPartView, 'excluded' | 'recipe_title'>,
) {
  return {
    text: null,
    weight_text: null,
    quantity_text: null,
    item_size: null,
    note: null,
    ...fields,
  } satisfies ShoppingPartView;
}

export const NONE: ShoppingAmountsView = { totals: [], others: [] };

/** An invented layer cake's list at 1.5×, with a part of every kind. */
export function cakeList(): ShoppingListView {
  return {
    id: 'r1',
    title: 'Sample layer cake',
    variant: null,
    factor: 1.5,
    units: 'metric_weight',
    yield_quantity: null,
    yield_unit: null,
    yield_text: null,
    items: [
      {
        ingredient_id: 'egg',
        name: 'Egg',
        required: {
          totals: [total({ text: '6', item_size: 'l', weight_text: '300 g', has_range: true })],
          others: [],
        },
        optional: NONE,
      },
      {
        ingredient_id: 'butter',
        name: 'Sample butter',
        required: { totals: [total({ text: '563 g' })], others: [] },
        optional: NONE,
      },
      {
        ingredient_id: 'nuts',
        name: 'Sample hazelnuts',
        required: { totals: [total({ text: '40 g' })], others: [] },
        optional: {
          totals: [total({ text: '100 g' })],
          others: [
            part({
              text: '150 g',
              excluded: 'sub_recipe_amount_unknown',
              recipe_title: 'Sample praline',
            }),
          ],
        },
      },
      {
        ingredient_id: 'lemon',
        name: 'Sample lemon',
        required: {
          totals: [total({ text: '2', item_size: 'each', note: 'missing_weight_per_item' })],
          others: [],
        },
        optional: NONE,
      },
      {
        ingredient_id: 'milk',
        name: 'Sample milk',
        required: {
          totals: [total({ text: '100 g' }), total({ text: '3 tbsp', note: 'missing_density' })],
          others: [],
        },
        optional: NONE,
      },
      {
        ingredient_id: 'salt',
        name: 'Sample salt',
        required: {
          totals: [
            total({ text: '2 pinches', not_scaled: true }),
            total({ text: '1 dash', not_scaled: true }),
          ],
          others: [
            part({
              quantity_text: 'to taste',
              excluded: 'unmeasured',
              recipe_title: 'Sample tart',
            }),
          ],
        },
        optional: NONE,
      },
      {
        ingredient_id: 'vanilla',
        name: 'Sample vanilla',
        required: {
          totals: [],
          others: [
            part({
              quantity_text: 'to taste',
              excluded: 'unmeasured',
              recipe_title: 'Sample tart',
            }),
          ],
        },
        optional: NONE,
      },
    ],
    flagged: [{ line_id: 'l9', title: 'Sample mystery sauce', problem: 'no_lines' }],
    needs_review: [],
  };
}
