import { describe, expect, it } from 'vitest';
import { pluralByRule } from './plural';

// The same cases as the backend's tests/domain/test_inflection.py, worked out by hand from the rules on #124.
describe('pluralByRule', () => {
  it.each([
    ['Egg', 'eggs'],
    ['Raspberry', 'raspberries'],
    ['Turkey', 'turkeys'],
    ['Peach', 'peaches'],
    ['Radish', 'radishes'],
    ['Bay leaf', 'bay leaves'],
    ['Knife', 'knives'],
    ['Tomato', 'tomatoes'],
    ['Avocado', 'avocados'],
    ['Garlic clove', 'garlic cloves'],
    ['Walnuts', 'walnuts'],
    ['Granny Smith apple', 'Granny Smith apples'],
    ['UHT milk', 'UHT milks'],
    ['BERRY', 'BERRIES'],
    ['LEAF', 'LEAVES'],
    ['ביצה', 'ביצה'],
  ])('%s → %s', (name, expected) => {
    expect(pluralByRule(name)).toBe(expected);
  });

  it('gives nothing for a blank name', () => {
    expect(pluralByRule('  ')).toBe('');
  });
});
