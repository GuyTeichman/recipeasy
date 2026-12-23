import { describe, expect, it } from 'vitest';
import type { LineView, PortionView } from '../api/generated/recipeasy.schemas';
import {
  formatDuration,
  formatFactor,
  scaleLabel,
  formatTemperature,
  groupLines,
  itemSizeLabel,
  portionText,
  sourceUrl,
  yieldWithAside,
} from './format';
import { lineView } from '../test/builders';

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

describe('scaleLabel', () => {
  it.each([
    [null, '1×'],
    [{ kind: 'factor', value: 0.5 }, '½×'],
    [{ kind: 'factor', value: 0.75 }, '0.75×'],
    [{ kind: 'factor', value: 3 }, '3×'],
    [{ kind: 'yield', value: 18 }, 'to 18 cookies'],
    [{ kind: 'yield', value: 2, unit: 'layers' }, 'to 2 layers'],
    [{ kind: 'weight', value: 1.5, unit: 'kg' }, 'to 1.5 kg'],
  ] as const)('reads %o as %s', (scale, label) => {
    expect(scaleLabel(scale, 'cookies')).toBe(label);
  });

  it('gives a target alone when the recipe’s yield has no unit', () => {
    expect(scaleLabel({ kind: 'yield', value: 18 }, null)).toBe('to 18');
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
  return lineView({
    id,
    group_label,
    text: '1 g',
    name: id,
    ingredient_id: null,
  });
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

describe('portionText', () => {
  const portion = (fields: Partial<PortionView>): PortionView => ({
    kind: 'amount',
    value: 1,
    text: '',
    display_name: null,
    amount_text: null,
    weight_text: null,
    ...fields,
  });

  it('puts a spoon amount’s grams after the name, as the line does', () => {
    expect(portionText(portion({ text: '½ tsp', weight_text: '2 g' }), 'baking powder')).toBe(
      '½ tsp baking powder (2 g)',
    );
    expect(portionText(portion({ text: '120 ml' }), 'milk')).toBe('120 ml milk');
  });

  it('gives a fraction what it comes to, with a spoon’s grams beside it', () => {
    const half = portion({ kind: 'fraction', value: 0.5, text: '½' });
    expect(portionText({ ...half, amount_text: '½ tsp', weight_text: '2 g' }, 'vanilla')).toBe(
      '½ of vanilla (≈ ½ tsp, 2 g)',
    );
    expect(portionText({ ...half, amount_text: '300 g' }, 'jam')).toBe('½ of jam (≈ 300 g)');
    expect(portionText(half, 'step 2')).toBe('½ of step 2');
  });
});

describe('yieldWithAside', () => {
  it('puts a note and a tin in brackets after the amount', () => {
    expect(yieldWithAside('18 cupcakes', null, 'muffin tin')).toBe('18 cupcakes (muffin tin)');
    expect(yieldWithAside('30 cupcakes', 'to frost', null)).toBe('30 cupcakes (to frost)');
    expect(yieldWithAside('1.5 l', 'to fill', 'loaf tin')).toBe('1.5 l (to fill; loaf tin)');
    expect(yieldWithAside('6 cups', null, null)).toBe('6 cups');
  });
});
