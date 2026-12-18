import { describe, expect, it } from 'vitest';
import type { ShoppingItemView } from '../api/generated/recipeasy.schemas';
import { cakeList, part, total } from './fixtures';
import { excludedLabel, itemText, listText, partText, totalText, untranslatedText } from './format';

describe('totalText', () => {
  it('shows a plain amount as sent', () => {
    expect(totalText(total({ text: '563 g' }))).toBe('563 g');
  });

  it('shows a count first, with its size and grams', () => {
    expect(totalText(total({ text: '6', item_size: 'l', weight_text: '300 g' }))).toBe(
      '6 large (300 g)',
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
      translation: { count: 5, item_size: 'l', display_name: 'eggs', weight_text: '300 g' },
    });
    expect(totalText(translated)).toBe('≈ 5 large (300 g)');
    expect(untranslatedText(translated)).toBe('6 large (US) (300 g)');
    expect(untranslatedText(total({ text: '563 g' }))).toBeNull();
  });
});

describe('partText', () => {
  it('shows the amount, or the typed text of an unmeasured line', () => {
    expect(partText(part({ text: '2 cans', excluded: 'unknown_unit', recipe_title: 'Tart' }))).toBe(
      '2 cans',
    );
    expect(
      partText(part({ quantity_text: 'to taste', excluded: 'unmeasured', recipe_title: 'Tart' })),
    ).toBe('to taste');
    expect(
      partText(part({ text: '2', item_size: 'l', excluded: 'no_weight', recipe_title: 'Tart' })),
    ).toBe('2 large');
  });
});

describe('excludedLabel', () => {
  it('says when a count has no weight because its recipe region is unknown', () => {
    const egg = part({
      text: '3',
      excluded: 'no_weight',
      note: 'region_unknown',
      recipe_title: 'Curd',
    });
    expect(excludedLabel(egg)).toBe(
      "its recipe's region is unknown, so its weight is too: not added up",
    );
    expect(excludedLabel({ ...egg, note: 'missing_weight_per_item' })).toBe(
      'no weight per item recorded, so it is not added up',
    );
  });
});

describe('itemText', () => {
  it('joins totals and lists what was not added up, with where it is from', () => {
    const [, , nuts, lemon, milk, vanilla] = cakeList().items as [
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
    expect(itemText(lemon)).toBe(
      'Sample lemon: 2 (Sample tart: no weight per item recorded, so it is not added up)',
    );
    expect(itemText(vanilla)).toBe('Sample vanilla: to taste (Sample tart: no amount given)');
    expect(itemText(nuts)).toBe(
      'Sample hazelnuts: 40 g; optional: 100 g + 150 g ' +
        '(Sample praline: as written: how much of its recipe is needed is unknown)',
    );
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
      '- Sample lemon: 2 (Sample tart: no weight per item recorded, so it is not added up)',
      '- Sample milk: 100 g + 3 tbsp (No density recorded: shown as entered)',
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
