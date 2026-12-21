import { describe, expect, it } from 'vitest';
import type { ShoppingItemView } from '../api/generated/recipeasy.schemas';
import { cakeList, combinedList, part, source, total } from './fixtures';
import {
  assumedText,
  combinedListText,
  groupItems,
  itemText,
  listText,
  partText,
  sharesText,
  sourceLabels,
  totalText,
  untranslatedText,
} from './format';

describe('totalText', () => {
  it('shows a plain amount as sent', () => {
    expect(totalText(total({ text: '563 g' }))).toBe('563 g');
  });

  it('shows a count first, with its size and grams', () => {
    expect(totalText(total({ text: '6', item_size: 'l', weight_text: '300 g' }))).toBe(
      '6 large (300 g)',
    );
  });

  it('shows a summed count with no weight as a count alone, of any size', () => {
    expect(totalText(total({ text: '7½', item_size: 'each' }))).toBe('7½');
    expect(totalText(total({ text: '2', item_size: 's' }))).toBe('2 small');
  });

  it('shows amount words as summed, saying they are not scaled', () => {
    expect(totalText(total({ text: '2 pinches', not_scaled: true }))).toBe(
      '2 pinches (not scaled)',
    );
  });

  it('says a range was counted at its high end', () => {
    expect(totalText(total({ text: '6', item_size: 'l', has_range: true }))).toBe('up to 6 large');
  });

  it("shows the kitchen's own eggs in place of the count, and keeps the original", () => {
    const translated = total({
      text: '6',
      item_size: 'l',
      weight_text: '300 g',
      region_tag: 'us',
      translation: {
        count: 5,
        count_text: '5',
        item_size: 'l',
        display_name: 'eggs',
        weight_text: '300 g',
      },
    });
    expect(totalText(translated)).toBe('≈ 5 large (300 g)');
    expect(untranslatedText(translated)).toBe('6 large (US) (300 g)');
    expect(untranslatedText(total({ text: '563 g' }))).toBeNull();
  });

  it("shows eggs merged across regions as a half or one decimal of the kitchen's own", () => {
    const half = total({
      text: '75 g',
      translation: {
        count: 1.5,
        count_text: '1½',
        item_size: 'm',
        display_name: 'eggs',
        weight_text: '75 g',
      },
    });
    expect(totalText(half)).toBe('≈ 1½ medium (75 g)');
    expect(untranslatedText(half)).toBe('75 g');
    const tenth = total({
      text: '110 g',
      translation: {
        count: 1.8,
        count_text: '1.8',
        item_size: 'l',
        display_name: 'eggs',
        weight_text: '110 g',
      },
    });
    expect(totalText(tenth)).toBe('≈ 1.8 large (110 g)');
  });

  it('shows a free-text unit summed as sent', () => {
    expect(totalText(total({ text: '6 cans' }))).toBe('6 cans');
  });
});

describe('assumedText', () => {
  it("says how many eggs of no region were taken as the kitchen region's sizes", () => {
    expect(
      assumedText(total({ text: '160 g', assumed: { count: 1, text: '1', region: 'eu' } })),
    ).toBe('1 assumed to be EU/UK sizes');
    expect(assumedText(total({ text: '160 g' }))).toBeNull();
  });
});

describe('partText', () => {
  it('shows the amount, or the typed text of an unmeasured line', () => {
    expect(
      partText(
        part({ text: '2 cans', excluded: 'sub_recipe_amount_unknown', recipe_title: 'Tart' }),
      ),
    ).toBe('2 cans');
    expect(
      partText(part({ quantity_text: 'to taste', excluded: 'unmeasured', recipe_title: 'Tart' })),
    ).toBe('to taste');
    expect(
      partText(
        part({
          text: '2',
          item_size: 'l',
          excluded: 'sub_recipe_amount_unknown',
          recipe_title: 'Tart',
        }),
      ),
    ).toBe('2 large');
  });
});

describe('itemText', () => {
  it('joins totals and lists what was not added up, with where it is from', () => {
    const [, , nuts, lemon, milk, salt, vanilla] = cakeList().items as [
      ShoppingItemView,
      ShoppingItemView,
      ShoppingItemView,
      ShoppingItemView,
      ShoppingItemView,
      ShoppingItemView,
      ShoppingItemView,
    ];
    expect(itemText(milk)).toBe(
      'Sample milk: 100 g + 3 tbsp (No density recorded: shown as entered)',
    );
    expect(itemText(lemon)).toBe('Sample lemon: 2 (No weight per item recorded: shown as entered)');
    expect(itemText(salt)).toBe(
      'Sample salt: 2 pinches (not scaled) + 1 dash (not scaled) + to taste (Sample tart: no amount given)',
    );
    expect(itemText(vanilla)).toBe('Sample vanilla: to taste (Sample tart: no amount given)');
    expect(itemText(nuts)).toBe(
      'Sample hazelnuts: 40 g; optional: 100 g + 150 g ' +
        '(Sample praline: as written: how much of its recipe is needed is unknown)',
    );
  });

  it("says which eggs were taken as the kitchen region's sizes, beside the total", () => {
    const eggs: ShoppingItemView = {
      ingredient_id: 'egg',
      name: 'Egg',
      category: null,
      required: {
        totals: [
          total({
            text: '160 g',
            translation: {
              count: 3,
              count_text: '3',
              item_size: 'm',
              display_name: 'eggs',
              weight_text: '160 g',
            },
            assumed: { count: 1, text: '1', region: 'eu' },
          }),
        ],
        others: [],
      },
      optional: { totals: [], others: [] },
    };
    expect(itemText(eggs)).toBe('Egg: ≈ 3 medium (160 g) (1 assumed to be EU/UK sizes)');
  });

  it('shows an item needed only optionally as optional', () => {
    const nuts = cakeList().items[2]!;
    expect(itemText({ ...nuts, required: { totals: [], others: [] } })).toBe(
      'Sample hazelnuts: optional: 100 g + 150 g ' +
        '(Sample praline: as written: how much of its recipe is needed is unknown)',
    );
  });
});

describe('listText', () => {
  it('is a titled list, one item a line, then what needs checking', () => {
    const text = listText(cakeList(), 'Sample layer cake');
    expect(text.split('\n')).toEqual([
      'Shopping list: Sample layer cake (1.5×)',
      '',
      '- Egg: up to 6 large (300 g)',
      '- Sample butter: 563 g',
      '- Sample hazelnuts: 40 g; optional: 100 g + 150 g (Sample praline: as written: how much of its recipe is needed is unknown)',
      '- Sample lemon: 2 (No weight per item recorded: shown as entered)',
      '- Sample milk: 100 g + 3 tbsp (No density recorded: shown as entered)',
      '- Sample salt: 2 pinches (not scaled) + 1 dash (not scaled) + to taste (Sample tart: no amount given)',
      '- Sample vanilla: to taste (Sample tart: no amount given)',
      '',
      'Check:',
      '- Sample mystery sauce: it has no ingredients listed, so what it needs is unknown',
    ]);
  });

  it('warns about each variant that needs review', () => {
    const list = {
      ...cakeList(),
      needs_review: [
        { variant_id: 'v2', variant_name: 'Oily', recipe_id: 'r2', recipe_title: 'Sample sponge' },
      ],
    };
    expect(listText(list, 'Sample layer cake').split('\n').slice(0, 3)).toEqual([
      'Shopping list: Sample layer cake (1.5×)',
      'Sample sponge · Oily needs review: some of its changes no longer apply, so check the list.',
      '',
    ]);
  });

  it('leaves the factor out when unscaled', () => {
    const text = listText({ ...cakeList(), factor: 1, flagged: [] }, 'Sample layer cake');
    expect(text.split('\n')[0]).toBe('Shopping list: Sample layer cake');
    expect(text).not.toContain('Check:');
  });
});

describe('grouped by category (#178)', () => {
  const DAIRY = { id: 'c-dairy', name: 'Dairy' };
  const BAKING = { id: 'c-baking', name: 'Baking' };
  // The server sends the items in group order: Baking, Dairy, then the uncategorised.
  const grouped = () => {
    const list = cakeList();
    const named = (name: string) => list.items.find((i) => i.name === name)!;
    return {
      ...list,
      flagged: [],
      items: [
        { ...named('Sample hazelnuts'), category: BAKING },
        { ...named('Sample butter'), category: DAIRY },
        { ...named('Sample milk'), category: DAIRY },
        named('Egg'),
        named('Sample salt'),
      ],
    };
  };

  it('groups consecutive items of one category, the uncategorised as one group', () => {
    const groups = groupItems(grouped().items);
    expect(groups.map((g) => [g.category?.name ?? null, g.items.map((i) => i.name)])).toEqual([
      ['Baking', ['Sample hazelnuts']],
      ['Dairy', ['Sample butter', 'Sample milk']],
      [null, ['Egg', 'Sample salt']],
    ]);
    expect(groupItems([])).toEqual([]);
  });

  it('copies each group under its category, the uncategorised under Other', () => {
    expect(listText({ ...grouped(), factor: 1 }, 'Sample layer cake').split('\n')).toEqual([
      'Shopping list: Sample layer cake',
      '',
      'Baking:',
      '- Sample hazelnuts: 40 g; optional: 100 g + 150 g (Sample praline: as written: how much of its recipe is needed is unknown)',
      '',
      'Dairy:',
      '- Sample butter: 563 g',
      '- Sample milk: 100 g + 3 tbsp (No density recorded: shown as entered)',
      '',
      'Other:',
      '- Egg: up to 6 large (300 g)',
      '- Sample salt: 2 pinches (not scaled) + 1 dash (not scaled) + to taste (Sample tart: no amount given)',
    ]);
  });

  it('copies a list with no categories at all as one list, with no heading', () => {
    const text = listText({ ...cakeList(), factor: 1, flagged: [] }, 'Sample layer cake');
    expect(text).not.toContain('Other:');
  });

  it('groups a list across several recipes the same way', () => {
    const list = combinedList();
    const items = list.items.map((item) =>
      item.name === 'Sample lemon' ? { ...item, category: { id: 'c-fruit', name: 'Fruit' } } : item,
    );
    // The server would put Fruit first; sent so, the text follows it.
    const lemon = items.find((i) => i.name === 'Sample lemon')!;
    const text = combinedListText({
      ...list,
      flagged: [],
      items: [lemon, ...items.filter((i) => i !== lemon)],
    });
    expect(text.split('\n').slice(2, 6)).toEqual([
      'Fruit:',
      '- Sample lemon: 7½ (Sample cake 3, Sample tart 4½)',
      '',
      'Other:',
    ]);
  });
});

describe('a list across several recipes', () => {
  it('names each chosen recipe, telling the same one chosen twice apart by its scale', () => {
    const list = combinedList();
    expect(sourceLabels(list.sources)).toEqual([
      'Sample cake',
      'Vegan sample cookies',
      'Sample tart',
    ]);
    const twice = [
      source({ title: 'Cookies' }),
      source({ title: 'Cookies', factor: 0.5 }),
      source({ title: 'Cookies', factor: 0.5 }),
      source({ title: 'Dip' }),
    ];
    expect(sourceLabels(twice)).toEqual([
      'Cookies (1×)',
      'Cookies (0.5×, #2)',
      'Cookies (0.5×, #3)',
      'Dip',
    ]);
  });

  it("names a variant by its own name, with its base's only when another chosen recipe shares it (#283)", () => {
    const vegan = (recipe_id: string, title: string, id: string) =>
      source({ recipe_id, title, variant: { id, name: 'Vegan', status: 'ok' } });
    // Variant names are unique within a base only: two bases' "Vegan" need their bases to tell apart.
    expect(
      sourceLabels([
        vegan('r1', 'Cake', 'v1'),
        vegan('r2', 'Cookies', 'v2'),
        source({ title: 'Dip' }),
      ]),
    ).toEqual(['Cake · Vegan', 'Cookies · Vegan', 'Dip']);
    // A recipe titled the same as a variant's name, too.
    expect(
      sourceLabels([vegan('r1', 'Cake', 'v1'), source({ recipe_id: 'r3', title: 'Vegan' })]),
    ).toEqual(['Cake · Vegan', 'Vegan']);
    // The same variant chosen twice is still told apart by its scale, under its own name.
    expect(
      sourceLabels([vegan('r1', 'Cake', 'v1'), { ...vegan('r1', 'Cake', 'v1'), factor: 2 }]),
    ).toEqual(['Vegan (1×)', 'Vegan (2×)']);
  });

  it("shows where an item's totals come from, each chosen recipe's share", () => {
    const list = combinedList();
    const labels = sourceLabels(list.sources);
    const [butter, tomatoes, nuts] = list.items;
    expect(sharesText(butter!.by_source, labels, 'required')).toBe(
      'Sample cake 375 g, Vegan sample cookies 100 g',
    );
    // The tart's tomatoes are in a free-text unit, summed by that unit: a share of its own.
    expect(sharesText(tomatoes!.by_source, labels, 'required')).toBe(
      'Sample cake 400 g, Sample tart 2 cans',
    );
    // A total from one recipe alone names only that recipe.
    expect(sharesText(nuts!.by_source, labels, 'required')).toBe('');
    expect(sharesText(nuts!.by_source, labels, 'optional')).toBe('Sample tart');
  });

  it('shows the shares of a summed count and of amount words alike', () => {
    const list = combinedList();
    const labels = sourceLabels(list.sources);
    const [, , , lemon, salt] = list.items;
    expect(sharesText(lemon!.by_source, labels, 'required')).toBe('Sample cake 3, Sample tart 4½');
    expect(sharesText(salt!.by_source, labels, 'required')).toBe(
      'Sample cake 1 pinch, Sample tart 1 pinch',
    );
  });

  it('copies as text with the shares of a total from several recipes, and where each unsummed line is from', () => {
    expect(combinedListText(combinedList())).toBe(
      [
        'Shopping list: Sample cake 1.5×, Vegan sample cookies 2×, Sample tart',
        '',
        '- Sample butter: 475 g (Sample cake 375 g, Vegan sample cookies 100 g)',
        '- Sample tomatoes: 400 g + 2 cans (Sample cake 400 g, Sample tart 2 cans) + to taste (Sample cake › Sample sauce: no amount given)',
        '- Sample hazelnuts: optional: 50 g',
        '- Sample lemon: 7½ (Sample cake 3, Sample tart 4½)',
        '- Sample salt: 2 pinches (not scaled) (Sample cake 1 pinch, Sample tart 1 pinch)',
        '',
        'Check:',
        '- Sample tart › Sample mystery sauce: it has no ingredients listed, so what it needs is unknown',
      ].join('\n'),
    );
  });
});
