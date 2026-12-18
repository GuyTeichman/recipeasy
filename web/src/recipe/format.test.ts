import { describe, expect, it } from 'vitest';
import type { LineView } from '../api/generated/recipeasy.schemas';
import {
  formatDuration,
  formatFactor,
  formatTemperature,
  groupLines,
  itemSizeLabel,
  sourceUrl,
} from './format';

describe('formatDuration', () => {
  it.each([
    [0, '0 min'],
    [10, '<1 min'],
    [45 * 60, '45 min'],
    [60 * 60, '1 h'],
    [90 * 60, '1 h 30 min'],
    [89 * 60 + 40, '1 h 30 min'], // 89 min 40 s rounds to 90 min
    [24 * 3600, '1 d'],
    [27 * 3600 + 20 * 60, '1 d 3 h'], // minutes are dropped once there are days
  ])('%i s reads %s', (seconds, expected) => {
    expect(formatDuration(seconds)).toBe(expected);
  });
});

describe('formatTemperature', () => {
  it('keeps the unit as written', () => {
    expect(formatTemperature(180, 'C')).toBe('180 °C');
    expect(formatTemperature(350, 'F')).toBe('350 °F');
  });
});

describe('itemSizeLabel', () => {
  it('names sizes worth saying and drops "each"', () => {
    expect(itemSizeLabel('l')).toBe('large');
    expect(itemSizeLabel('xl')).toBe('extra large');
    expect(itemSizeLabel('each')).toBeNull();
    expect(itemSizeLabel(null)).toBeNull();
  });
});

describe('formatFactor', () => {
  it('shows at most two decimals and no trailing zeros', () => {
    expect(formatFactor(2)).toBe('2×');
    expect(formatFactor(1.5)).toBe('1.5×');
    expect(formatFactor(1 / 3)).toBe('0.33×');
  });
});

describe('sourceUrl', () => {
  it('links only http and https sources', () => {
    expect(sourceUrl('https://example.com/tart')).toBe('https://example.com/tart');
    expect(sourceUrl('javascript:alert(1)')).toBeNull();
    expect(sourceUrl("Aunt Ida's notebook")).toBeNull();
  });
});

function line(id: string, group_label: string | null): LineView {
  return {
    id,
    group_label,
    text: '1 g',
    weight_text: null,
    quantity_text: null,
    name: id,
    display_name: null,
    ingredient_id: null,
    sub_recipe_id: null,
    item_size: null,
    optional: false,
    prep_note: null,
    note: null,
    region_tag: null,
    translation: null,
    flags: [],
    sub_recipe: null,
  };
}

describe('groupLines', () => {
  it('groups by label in order of first appearance, keeping recipe order inside a group', () => {
    const groups = groupLines([
      line('a', 'Dough'),
      line('b', 'Glaze'),
      line('c', 'Dough'),
      line('d', null),
      line('e', '  '),
    ]);
    expect(groups.map((g) => [g.label, g.lines.map((l) => l.id)])).toEqual([
      ['Dough', ['a', 'c']],
      ['Glaze', ['b']],
      [null, ['d', 'e']],
    ]);
  });

  it('gives an empty list for a recipe without lines', () => {
    expect(groupLines([])).toEqual([]);
  });
});
