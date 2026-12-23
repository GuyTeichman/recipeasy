import { describe, expect, it } from 'vitest';
import type { ShoppingItemView } from '../api/generated/recipeasy.schemas';
import { cakeList, combinedList, NONE, part, source, total } from './fixtures';
import {
  amountText,
  assumedText,
  combinedListText,
  footnotes,
  groupItems,
  itemRow,
  itemText,
  listText,
  partText,
  sharesText,
  sourceLabels,
  sourceLines,
  totalNotes,
  totalText,
  unsummedLines,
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

describe('a row: what to buy, and what goes beside it (#380)', () => {
  const eggs = (count_text: string, buy_text: string | null = null) =>
    total({
      text: '6',
      item_size: 'l',
      weight_text: '220 g',
      region_tag: 'us',
      buy_text,
      translation: {
        count: 3.5,
        count_text,
        item_size: 'm',
        display_name: 'eggs',
        weight_text: '220 g',
      },
    });

  it.each([
    ['563 g', [], total({ text: '563 g' })],
    ['6 large', ['300 g'], total({ text: '6', item_size: 'l', weight_text: '300 g' })],
    ['6 large (US)', [], total({ text: '6', item_size: 'l', region_tag: 'us' })],
    ['2', ['needs 1½'], total({ text: '1½', item_size: 'each', buy_text: '2' })],
    ['2 cloves', ['needs 1½ cloves'], total({ text: '1½ cloves', buy_text: '2 cloves' })],
    [
      '5 large',
      ['needs 4½ large (270 g)'],
      total({ text: '4½', item_size: 'l', weight_text: '270 g', buy_text: '5' }),
    ],
    ['3', ['needs up to 2½'], total({ text: '2½', has_range: true, buy_text: '3' })],
    ['≈ 4 medium', ['220 g'], eggs('4')],
    // What to buy is in the kitchen's own size, and no estimate.
    ['4 medium', ['needs ≈ 3½ medium (220 g)'], eggs('3½', '4')],
    ['6', ['the most needed, from a range'], total({ text: '6', has_range: true })],
    ['2 pinches', ['not scaled'], total({ text: '2 pinches', not_scaled: true })],
    ['1 large', ['region unknown'], total({ text: '1', item_size: 'l', note: 'region_unknown' })],
    ['3 tbsp', [], total({ text: '3 tbsp', note: 'missing_density' })],
    [
      '120 g',
      ['2 assumed to be EU/UK sizes'],
      total({ text: '120 g', assumed: { count: 2, text: '2', region: 'eu' } }),
    ],
  ])('%s %j', (amount, notes, shown) => {
    expect(amountText(shown)).toBe(amount);
    expect(totalNotes(shown)).toEqual(notes);
  });

  const written = part({
    text: '150 g',
    excluded: 'sub_recipe_amount_unknown',
    recipe_title: 'Sample praline',
  });
  const taste = part({
    quantity_text: 'to taste',
    excluded: 'unmeasured',
    recipe_title: 'Sample tart',
  });
  const row = (required = NONE, optional = NONE) =>
    itemRow({ name: 'Sample thing', required, optional });

  it('never shows an amount of unknown share as an amount to buy', () => {
    expect(row({ totals: [], others: [written] })).toEqual({
      amount: 'amount unknown',
      notes: ['150 g as written'],
    });
    expect(row({ totals: [total({ text: '40 g' })], others: [written] })).toEqual({
      amount: '40 g',
      notes: ['+ an unknown amount', '150 g as written'],
    });
  });

  it('says what a line with no amount asks for, alone or beside a total', () => {
    expect(row({ totals: [], others: [taste, taste] })).toEqual({ amount: 'to taste', notes: [] });
    expect(row({ totals: [total({ text: '5 g' })], others: [taste] })).toEqual({
      amount: '5 g',
      notes: ['+ to taste'],
    });
    const bare = { ...taste, quantity_text: null };
    expect(row({ totals: [], others: [bare] }).amount).toBe('no amount given');
    expect(row({ totals: [total({ text: '5 g' })], others: [bare] }).notes).toEqual([
      '+ some, no amount given',
    ]);
  });

  it('keeps optional amounts apart from what is needed', () => {
    const optional = { totals: [total({ text: '1½', buy_text: '2' })], others: [] };
    expect(row(NONE, optional)).toEqual({ amount: '2', notes: ['optional', 'needs 1½'] });
    expect(row({ totals: [total({ text: '40 g' })], others: [] }, optional)).toEqual({
      amount: '40 g',
      notes: ['optional: 2 (needs 1½)'],
    });
  });

  it('says so where a little more is needed than the number to buy', () => {
    const over = (parts: Parameters<typeof total>[0]) =>
      row({ totals: [total({ needs_over: true, ...parts })], others: [] });
    expect(over({ text: '2' })).toEqual({ amount: '2', notes: ['needs a little over 2'] });
    expect(over({ text: '2', weight_text: '124 g', has_range: true })).toEqual({
      amount: '2',
      notes: ['needs a little over 2 (124 g)', 'the most needed, from a range'],
    });
  });

  it('says once for the list why some amounts are as entered, naming them', () => {
    expect(footnotes(cakeList().items)).toEqual([
      'Shown as entered, with no density recorded: Sample milk.',
      'Shown as entered, with no weight per item recorded: Sample lemon.',
    ]);
    expect(footnotes(combinedList().items)).toEqual([
      'Some amounts are rounded up to whole items, with what is needed beside them.',
    ]);
    expect(footnotes([])).toEqual([]);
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

describe('what is left out of the copied text', () => {
  it('names what is probably at home, last, and has no such line for nothing', () => {
    const [butter, tomatoes] = combinedList().items;
    const last = 'Not listed, probably at home: Sample butter, Sample tomatoes';
    const all = combinedListText(combinedList(), [butter!, tomatoes!]).split('\n');
    expect(all.slice(-2)).toEqual(['', last]);
    expect(listText(cakeList(), 'Sample cake', [butter!, tomatoes!]).split('\n').at(-1)).toBe(last);
    expect(combinedListText(combinedList(), [])).not.toContain('at home');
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
    expect(itemText(milk)).toBe('Sample milk: 100 g + 3 tbsp');
    expect(itemText(lemon)).toBe('Sample lemon: 2');
    expect(itemText(salt)).toBe('Sample salt: 2 pinches + 1 dash (not scaled; + to taste)');
    expect(itemText(vanilla)).toBe('Sample vanilla: to taste');
    expect(itemText(nuts)).toBe(
      'Sample hazelnuts: 40 g (optional: 100 g (+ an unknown amount; 150 g as written))',
    );
  });

  it("says which eggs were taken as the kitchen region's sizes, beside the total", () => {
    const eggs: ShoppingItemView = {
      ingredient_id: 'egg',
      name: 'Egg',
      category: null,
      staple: false,
      needs: [{ what: 'g', amount: 160 }],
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
    expect(itemText(eggs)).toBe('Egg: ≈ 3 medium (160 g; 1 assumed to be EU/UK sizes)');
  });

  it('shows an item needed only optionally as optional', () => {
    const nuts = cakeList().items[2]!;
    expect(itemText({ ...nuts, required: { totals: [], others: [] } })).toBe(
      'Sample hazelnuts: 100 g (optional; + an unknown amount; 150 g as written)',
    );
  });
});

describe('listText', () => {
  it('is a titled list, one item a line, then what needs checking', () => {
    const text = listText(cakeList(), 'Sample layer cake');
    expect(text.split('\n')).toEqual([
      'Shopping list: Sample layer cake (1.5×)',
      '',
      '- Egg: 6 large (300 g; the most needed, from a range)',
      '- Sample butter: 563 g',
      '- Sample hazelnuts: 40 g (optional: 100 g (+ an unknown amount; 150 g as written))',
      '- Sample lemon: 2',
      '- Sample milk: 100 g + 3 tbsp',
      '- Sample salt: 2 pinches + 1 dash (not scaled; + to taste)',
      '- Sample vanilla: to taste',
      '',
      'Shown as entered, with no density recorded: Sample milk.',
      'Shown as entered, with no weight per item recorded: Sample lemon.',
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
      '- Sample hazelnuts: 40 g (optional: 100 g (+ an unknown amount; 150 g as written))',
      '',
      'Dairy:',
      '- Sample butter: 563 g',
      '- Sample milk: 100 g + 3 tbsp',
      '',
      'Other:',
      '- Egg: 6 large (300 g; the most needed, from a range)',
      '- Sample salt: 2 pinches + 1 dash (not scaled; + to taste)',
      '',
      'Shown as entered, with no density recorded: Sample milk.',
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
      '- Sample lemon: 8 (needs 7½; Sample cake 3, Sample tart 4½)',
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
        '- Sample tomatoes: 400 g + 2 cans (+ to taste; Sample cake 400 g, Sample tart 2 cans)',
        '- Sample hazelnuts: 50 g (optional)',
        '- Sample lemon: 8 (needs 7½; Sample cake 3, Sample tart 4½)',
        '- Sample salt: 2 pinches (not scaled; Sample cake 1 pinch, Sample tart 1 pinch)',
        '',
        'Some amounts are rounded up to whole items, with what is needed beside them.',
        '',
        'Check:',
        '- Sample tart › Sample mystery sauce: it has no ingredients listed, so what it needs is unknown',
      ].join('\n'),
    );
  });

  it('says what each chosen recipe asks of an item, with what could not be added up and where it is', () => {
    const list = combinedList();
    const [butter, tomatoes, nuts] = list.items;
    const lines = (of: (typeof list.items)[number]) =>
      sourceLines(of, list.sources, sourceLabels(list.sources)).map((l) => `${l.label}: ${l.text}`);
    expect(lines(butter!)).toEqual(['Sample cake: 375 g', 'Vegan sample cookies: 100 g']);
    expect(lines(tomatoes!)).toEqual([
      'Sample cake: 400 g + to taste (no amount given, in Sample sauce)',
      'Sample tart: 2 cans',
    ]);
    expect(lines(nuts!)).toEqual(['Sample tart: optional 50 g']);
  });

  it('says which recipe each unsummed line of one recipe’s list is in', () => {
    const [, , nuts, , , salt] = cakeList().items;
    expect(unsummedLines(nuts!)).toEqual([
      {
        label: 'Sample praline',
        text: 'optional 150 g (as written: how much of its recipe is needed is unknown)',
      },
    ]);
    expect(unsummedLines(salt!)).toEqual([
      { label: 'Sample tart', text: 'to taste (no amount given)' },
    ]);
  });

  it('claims nothing about buying when nothing is left to copy', () => {
    const text = combinedListText({ ...combinedList(), items: [], flagged: [] });
    expect(text.split('\n').slice(1)).toEqual(['', 'Nothing left on the list.']);
  });
});
