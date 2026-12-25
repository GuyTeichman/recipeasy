import type {
  CombinedShoppingListView,
  ShoppingAmountsView,
  ShoppingSourceView,
  ShoppingListView,
  ShoppingPartView,
  ShoppingTotalView,
} from '../api/generated/recipeasy.schemas';
import { CHOSEN_KEY } from './lists';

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
    buy_text: null,
    needs_over: false,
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
    extra_yields: [],
    measured_weight_g: null,
    targets_measured_weight: false,
    yield_text: null,
    items: [
      {
        ingredient_id: 'egg',
        staple: false,
        needs: [{ what: 'g', amount: 1 }],
        name: 'Egg',
        category: null,
        required: {
          totals: [total({ text: '6', item_size: 'l', weight_text: '300 g', has_range: true })],
          others: [],
        },
        optional: NONE,
      },
      {
        ingredient_id: 'butter',
        staple: false,
        needs: [{ what: 'g', amount: 1 }],
        name: 'Sample butter',
        category: null,
        required: { totals: [total({ text: '563 g' })], others: [] },
        optional: NONE,
      },
      {
        ingredient_id: 'nuts',
        staple: false,
        needs: [{ what: 'g', amount: 1 }],
        name: 'Sample hazelnuts',
        category: null,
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
        staple: false,
        needs: [{ what: 'g', amount: 1 }],
        name: 'Sample lemon',
        category: null,
        required: {
          totals: [total({ text: '2', item_size: 'each', note: 'missing_weight_per_item' })],
          others: [],
        },
        optional: NONE,
      },
      {
        ingredient_id: 'milk',
        staple: false,
        needs: [{ what: 'g', amount: 1 }],
        name: 'Sample milk',
        category: null,
        required: {
          totals: [total({ text: '100 g' }), total({ text: '3 tbsp', note: 'missing_density' })],
          others: [],
        },
        optional: NONE,
      },
      {
        ingredient_id: 'salt',
        staple: false,
        needs: [{ what: 'g', amount: 1 }],
        name: 'Sample salt',
        category: null,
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
        staple: false,
        needs: [{ what: 'g', amount: 1 }],
        name: 'Sample vanilla',
        category: null,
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

/** A chosen recipe as the backend lists it, unscaled unless a test says otherwise. */
export function source(fields: Partial<ShoppingSourceView> & Pick<ShoppingSourceView, 'title'>) {
  return {
    recipe_id: 'r1',
    variant: null,
    factor: 1,
    yield_quantity: null,
    yield_unit: null,
    yield_text: null,
    extra_yields: [],
    measured_weight_g: null,
    targets_measured_weight: false,
    ...fields,
  } satisfies ShoppingSourceView;
}

/** An invented list across a cake at 1.5×, the vegan variant of some cookies at 2× and a tart. */
export function combinedList(): CombinedShoppingListView {
  return {
    units: 'metric_weight',
    sources: [
      source({ recipe_id: 'r1', title: 'Sample cake', factor: 1.5 }),
      source({
        recipe_id: 'r2',
        title: 'Sample cookies',
        variant: { id: 'v2', name: 'Vegan sample cookies', status: 'ok' },
        factor: 2,
        yield_quantity: 24,
        yield_unit: 'cookies',
        yield_text: '24 cookies',
      }),
      source({ recipe_id: 'r3', title: 'Sample tart' }),
    ],
    items: [
      {
        ingredient_id: 'butter',
        staple: false,
        needs: [{ what: 'g', amount: 475 }],
        name: 'Sample butter',
        category: null,
        required: { totals: [total({ text: '475 g' })], others: [] },
        optional: { totals: [], others: [] },
        by_source: [
          {
            source: 0,
            required: [total({ text: '375 g' })],
            optional: [],
            needs: [{ what: 'g', amount: 375 }],
          },
          {
            source: 1,
            required: [total({ text: '100 g' })],
            optional: [],
            needs: [{ what: 'g', amount: 100 }],
          },
        ],
      },
      {
        ingredient_id: 'tomatoes',
        staple: false,
        needs: [
          { what: 'g', amount: 400 },
          { what: 'unit can', amount: 2 },
          { what: 'line Sample sauce: to taste', amount: 1 },
        ],
        name: 'Sample tomatoes',
        category: null,
        required: {
          // The tart's "2 cans" is in a free-text unit: summed by its unit, beside the grams.
          totals: [total({ text: '400 g' }), total({ text: '2 cans' })],
          others: [
            {
              ...part({
                quantity_text: 'to taste',
                excluded: 'unmeasured',
                recipe_title: 'Sample sauce',
              }),
              source: 0,
            },
          ],
        },
        optional: { totals: [], others: [] },
        by_source: [
          {
            source: 0,
            required: [total({ text: '400 g' })],
            optional: [],
            needs: [
              { what: 'g', amount: 400 },
              { what: 'line Sample sauce: to taste', amount: 1 },
            ],
          },
          {
            source: 2,
            required: [total({ text: '2 cans' })],
            optional: [],
            needs: [{ what: 'unit can', amount: 2 }],
          },
        ],
      },
      {
        ingredient_id: 'nuts',
        staple: false,
        needs: [{ what: 'optional g', amount: 50 }],
        name: 'Sample hazelnuts',
        category: null,
        required: { totals: [], others: [] },
        optional: { totals: [total({ text: '50 g' })], others: [] },
        by_source: [
          {
            source: 2,
            required: [],
            optional: [total({ text: '50 g' })],
            needs: [{ what: 'optional g', amount: 50 }],
          },
        ],
      },
      {
        // 3 lemons in the cake + 4½ in the tart, with no weight per item: a count, as is each share.
        ingredient_id: 'lemon',
        staple: false,
        needs: [{ what: 'count piece each', amount: 7.5 }],
        name: 'Sample lemon',
        category: null,
        required: { totals: [total({ text: '7½', item_size: 'each', buy_text: '8' })], others: [] },
        optional: { totals: [], others: [] },
        by_source: [
          {
            source: 0,
            required: [total({ text: '3', item_size: 'each' })],
            optional: [],
            needs: [{ what: 'count piece each', amount: 3 }],
          },
          {
            source: 2,
            required: [total({ text: '4½', item_size: 'each' })],
            optional: [],
            needs: [{ what: 'count piece each', amount: 4.5 }],
          },
        ],
      },
      {
        ingredient_id: 'salt',
        staple: false,
        needs: [{ what: 'word pinch', amount: 2 }],
        name: 'Sample salt',
        category: null,
        required: { totals: [total({ text: '2 pinches', not_scaled: true })], others: [] },
        optional: { totals: [], others: [] },
        by_source: [
          {
            source: 0,
            required: [total({ text: '1 pinch', not_scaled: true })],
            optional: [],
            needs: [{ what: 'word pinch', amount: 1 }],
          },
          {
            source: 2,
            required: [total({ text: '1 pinch', not_scaled: true })],
            optional: [],
            needs: [{ what: 'word pinch', amount: 1 }],
          },
        ],
      },
    ],
    flagged: [{ line_id: 'l9', title: 'Sample mystery sauce', problem: 'no_lines', source: 2 }],
    needs_review: [],
  };
}

/** Leave the current list with these entries (URL values), as another tab does: this one is not told. */
export function asInAnotherTab(entries: string[]) {
  const lists = JSON.parse(localStorage.getItem(CHOSEN_KEY)!) as {
    current: string;
    kept: Record<string, { chosen: string[]; revision: number }>;
  };
  const list = lists.kept[lists.current]!;
  list.chosen = entries;
  list.revision += 1;
  localStorage.setItem(CHOSEN_KEY, JSON.stringify(lists));
}

/** Tell this tab that another changed the lists. */
export const tellOfAnotherTab = () =>
  void window.dispatchEvent(new StorageEvent('storage', { key: CHOSEN_KEY }));
