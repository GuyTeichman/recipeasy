import { describe, expect, it } from 'vitest';
import table from '../../../backend/tests/fixtures/amounts/tidied.json';
import type { UnitOut } from '../api/generated/recipeasy.schemas';
import { UNITS } from '../test/units';
import {
  amountAsTyped,
  amountInWords,
  tidyAmount,
  unitAfterTyping,
  unitInAmount,
} from './amountText';

describe('unitInAmount', () => {
  it.each([
    ['250 g', 'g'],
    ['250g', 'g'],
    ['1 1/2 cups', 'us_cup'],
    ['½ cup', 'us_cup'],
    ['2-3 uk cup', 'uk_cup'],
    ['1 lb 200 g', 'lb'], // one amount in two units: the first, larger one
  ])('%s is in %s', (text, unit) => {
    expect(unitInAmount(text, UNITS)?.name).toBe(unit);
  });

  it.each([
    '250',
    'g',
    '',
    '2 eggs', // a count says what is counted: the line needs no unit for it
    '2 large',
    '1/2 cup (120 g)', // two readings: the server decides
    '1 lb 2 cups',
    '250 g flour',
  ])('%s names none', (text) => {
    expect(unitInAmount(text, UNITS)).toBeNull();
  });
});

describe('unitAfterTyping', () => {
  /** What the unit is after each text typed in turn, on a line that starts in `unit`. */
  const typing = (unit: string | null, ...texts: string[]) => {
    let line = { quantityText: '', unit };
    let typed: string | null = null;
    return texts.map((text) => {
      const next = unitAfterTyping(line, text, UNITS, typed);
      typed = next.typed;
      line = { quantityText: text, unit: next.unit };
      return line.unit;
    });
  };

  it('is the one the amount names, on a line with none', () => {
    expect(typing(null, '2', '25', '250', '250 ', '250 g')).toEqual([null, null, null, null, 'g']);
  });

  it('is never changed where the cook chose one', () => {
    expect(typing('ml', '250 g')).toEqual(['ml']);
  });

  it('follows the text while it is the text’s: another unit, or a word that is none', () => {
    expect(typing(null, '1 g', '1 ga', '1 cup')).toEqual(['g', null, 'us_cup']);
  });

  it('stays when only the unit’s word is taken out, and the number is then changed', () => {
    expect(typing(null, '250 g', '250 ', '250', '25', '255')).toEqual(['g', 'g', 'g', 'g', 'g']);
  });

  it('stays while the text still starts with a number and that unit, whatever is typed after', () => {
    expect(typing(null, '250 g', '250 g (', '250 g (about 1 cup)', '300 g (about 1 cup)')).toEqual([
      'g',
      'g',
      'g',
      'g',
    ]);
    expect(typing(null, '2 cups', '2 cups,', '2 cups, packed')).toEqual([
      'us_cup',
      'us_cup',
      'us_cup',
    ]);
    expect(typing(null, '250 g', '250 ml (about 1 cup)')).toEqual(['g', null]);
  });

  it('leaves a one-letter cup with words after it to the server: "c. de miel" is a spoon', () => {
    expect(typing(null, '1 c', '1 c. de miel')).toEqual(['us_cup', null]);
  });

  it('goes with an amount typed over, so 2 eggs are not 2 g', () => {
    expect(typing(null, '250 g', '2')).toEqual(['g', null]);
    expect(typing(null, '250 g', '', '2')).toEqual(['g', null, null]);
  });
});

describe('tidyAmount', () => {
  const unit = (
    name: string,
    label: string,
    dimension: UnitOut['dimension'],
    ...aliases: string[]
  ): UnitOut => ({ name, label, system: null, dimension, aliases });
  /** The units of the table, labelled as GET /api/units labels them. */
  const units = [
    ...UNITS.filter(({ name }) => !['g', 'lb', 'uk_pint'].includes(name)),
    unit('g', 'g', 'mass', 'grams'),
    unit('kg', 'kg', 'mass'),
    unit('lb', 'lb', 'mass', 'lbs', 'pounds'),
    unit('oz', 'oz', 'mass'),
    unit('l', 'l', 'volume'),
    unit('us_tsp', 'tsp (US)', 'volume', 'tsp'),
    unit('us_tbsp', 'tbsp (US)', 'volume', 'tbsp', 'tablespoons'),
    unit('us_fl_oz', 'fl oz (US)', 'volume', 'fl oz'),
    unit('uk_pint', 'pint (UK)', 'volume', 'uk pint', 'uk pints'),
    unit('il_tbsp', 'tbsp (15 ml)', 'volume', 'כפות'),
  ];

  // The server's side of the table: backend/tests/integration/test_flow_tidied_amount.py.
  it.each(table.same)('takes the unit out of $text', ({ text, unit, number }) => {
    expect(tidyAmount(text, unit, units)).toBe(number);
    expect(tidyAmount(` ${text} `, unit, units)).toBe(number);
  });

  it.each(table.differs)('leaves $text, which an export writes otherwise', ({ text, unit }) => {
    expect(tidyAmount(text, unit, units)).toBe(text);
  });

  it.each([
    ['175 g', 'kg'],
    ['175 g', null],
    ['2 cups', 'uk_cup'],
    ['1 lb 2 oz', 'lb'],
    ['250 g (about 1 cup)', 'g'],
    ['250 g flour', 'g'],
    ['2-3 cups', 'us_cup'],
    ['2 to 3 cups', 'us_cup'],
    ['1,5 kg', 'kg'],
    ['1.125 kg', 'kg'], // may be 1125: the server asks
    ['0 g', 'g'],
    ['1/0 g', 'g'],
    ['2 eggs', 'egg'], // a count's word says what is counted
    ['2 tbsp (15 ml)', 'il_tbsp'],
    ['3 medium', null],
    ['3 jar', 'jar'],
    ['a pinch', null],
    ['175', 'g'],
    ['', 'g'],
  ])('leaves %s in %s', (text, unit) => {
    expect(tidyAmount(text, unit, units)).toBe(text);
  });
});

describe('amountInWords', () => {
  it.each([
    ['175', 'g', '175 g'], // as "175 g" is, which the form tidies to this
    ['175 g', 'g', '175 g'],
    ['2', 'us_cup', '2 cups'],
    ['½', 'us_cup', '½ cup'],
    ['1-2', 'uk_pint', '1-2 UK pints'],
    ['2', 'jar', '2 jar'],
    ['2', null, '2'],
    ['2', 'x', '2'],
    ['3', 'egg', '3'], // of eggs: the name says it
    ['a pinch', 'g', 'a pinch'],
  ])('%s in %s is %s', (text, unit, words) => {
    expect(amountInWords(text, unit)).toBe(words);
  });
});

describe('amountAsTyped', () => {
  it.each([
    ['250', 250, 'g'],
    ['250 g', 250, 'g'],
    ['2 cups', 2, 'us_cup'],
    ['1 1/2', 1.5, 'us_cup'],
    ['1½ cup', 1.5, 'cup'],
    ['2/3', 0.6666666667, null],
    ['2', 2, 'x'],
    ['3 medium', 3, null],
    ['3 cloves', 3, null], // counted, whatever they are
  ])('%s says %s in %s', (text, quantity, unit) => {
    expect(amountAsTyped(text, quantity, unit, UNITS)).toBe(true);
  });

  it.each([
    ['1/2 cup (120 g)', 120, 'g'],
    ['2-3', 3, 'g'],
    ['3', 4, 'g'],
    ['1,5', 1.5, 'g'], // how a comma was read is worth saying
    ['2 cup', 2, 'uk_cup'], // "cup" alone is the US one
    ['2 (6 oz)', 2, null],
    ['250 g', 250, null], // stored before such text was refused: 250 pieces, not 250 g
    ['2 heaped cups', 2, null],
    ['1/0', 1, 'g'],
  ])('%s does not say %s in %s', (text, quantity, unit) => {
    expect(amountAsTyped(text, quantity, unit, UNITS)).toBe(false);
  });
});
