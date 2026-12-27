import { describe, expect, it } from 'vitest';
import type { UnitOut } from '../api/generated/recipeasy.schemas';
import { UNITS } from '../test/units';
import {
  amountChoices,
  amountMode,
  batchWord,
  otherWay,
  type SizeFacts,
  type SizeState,
  subRecipeSize,
  switchAmount,
} from './amountSwitch';

const WITH_MG: UnitOut[] = [
  ...UNITS,
  { name: 'mg', label: 'mg', system: 'metric', dimension: 'mass', aliases: ['milligram'] },
];

/** What a recipe's view says of its size, unscaled: an invented 600 g buttercream unless told. */
function facts(fields: Partial<SizeFacts> = {}): SizeFacts {
  return {
    yield_quantity: 600,
    yield_unit: 'g',
    yield_text: '600 g',
    measured_weight_g: null,
    measured_weight_text: null,
    targets_measured_weight: false,
    extra_yields: [],
    ...fields,
  };
}

const size = (fields: Partial<SizeFacts> = {}) => subRecipeSize(facts(fields), WITH_MG);
const BUTTERCREAM = size();
// 16 biscuits, never weighed.
const BISCUITS = size({ yield_quantity: 16, yield_unit: 'biscuits', yield_text: '16 biscuits' });
// 2 layers weighed at 900 g.
const SPONGE = size({
  yield_quantity: 2,
  yield_unit: 'layers',
  yield_text: '2 layers',
  measured_weight_g: 900,
  measured_weight_text: '900 g',
  targets_measured_weight: true,
});
// A dough counted in its own batches: "1 batch" of it is half of it (the server's names_yield_unit).
const DOUGH = size({
  yield_quantity: 2,
  yield_unit: 'batches',
  yield_text: '2 batches',
  measured_weight_g: 600,
  measured_weight_text: '600 g',
  targets_measured_weight: true,
});

const sw = (
  text: string,
  unit: string | null,
  to: Parameters<typeof switchAmount>[2],
  of: SizeState,
) => switchAmount(text, unit, to, of, 'Test cake', WITH_MG);

describe('subRecipeSize', () => {
  it('weighs a batch by a yield in a weight unit, and has no counted yield then', () => {
    expect(BUTTERCREAM).toEqual({ makes: 'makes 600 g', batchGrams: 600, counted: null });
    // 2 lb is 2 × 453.59237 g.
    expect(size({ yield_quantity: 2, yield_unit: 'pound', yield_text: '2 lb' }).batchGrams).toBe(
      907.18474,
    );
  });

  it('weighs a batch by its measured weight, and counts in its yield’s own word', () => {
    expect(SPONGE).toEqual({
      makes: 'makes 2 layers · weighs 900 g',
      batchGrams: 900,
      counted: { quantity: 2, unit: 'layers' },
    });
  });

  it('takes an extra yield by weight, and the first extra yield in a word when the main one is not', () => {
    const batter = size({
      yield_quantity: 2,
      yield_unit: 'layers',
      extra_yields: [
        { quantity: 18, unit: 'cupcakes' },
        { quantity: 1.2, unit: 'lb' },
      ],
    });
    // 1.2 lb is 1.2 × 453.59237 = 544.310844 g; the main yield counts first.
    expect(batter.batchGrams).toBeCloseTo(544.310844, 6);
    expect(batter.counted).toEqual({ quantity: 2, unit: 'layers' });
    const sauce = size({
      yield_quantity: 1500,
      yield_unit: 'ml',
      extra_yields: [{ quantity: 6, unit: 'cupcakes' }],
    });
    expect(sauce).toMatchObject({ batchGrams: null, counted: { quantity: 6, unit: 'cupcakes' } });
    expect(size({ yield_quantity: 12, yield_unit: 'eggs' }).counted).toEqual({
      quantity: 12,
      unit: 'eggs',
    });
  });

  it('has neither for a recipe with only a label', () => {
    expect(size({ yield_quantity: null, yield_unit: null, yield_text: null })).toEqual({
      makes: null,
      batchGrams: null,
      counted: null,
    });
  });
});

describe('amountMode', () => {
  it.each([
    [null, BUTTERCREAM, 'batches'],
    ['x', BUTTERCREAM, 'batches'],
    ['batches', BUTTERCREAM, 'batches'],
    ['biscuit', BISCUITS, 'counted'],
    ['Biscuits', BISCUITS, 'counted'],
    ['batch', DOUGH, 'counted'],
    ['x', DOUGH, 'batches'],
    ['g', BUTTERCREAM, 'weight'],
    ['mg', BUTTERCREAM, 'weight'],
    ['us_cup', BUTTERCREAM, 'other'],
    ['biscuits', 'loading', 'other'],
  ] as const)('counts a line in %s by %s', (unit, of, mode) => {
    expect(amountMode(unit, of, WITH_MG)).toBe(mode);
  });
});

describe('amountChoices', () => {
  it('offers the counted yield by its word, and Weight only where a weight can be worked out', () => {
    expect(amountChoices('4', 'biscuits', BISCUITS, WITH_MG)).toEqual([
      ['batches', 'Batches'],
      ['counted', 'Biscuits'],
    ]);
    // An empty amount offers Weight, to say what is missing.
    expect(amountChoices('', 'x', BISCUITS, WITH_MG).map(([mode]) => mode)).toEqual([
      'batches',
      'counted',
      'weight',
    ]);
    expect(amountChoices('2', 'x', SPONGE, WITH_MG)).toEqual([
      ['batches', 'Batches'],
      ['counted', 'Layers'],
      ['weight', 'Weight'],
    ]);
    expect(amountChoices('1', 'batch', DOUGH, WITH_MG)[1]).toEqual(['counted', 'Of 2 batches']);
    expect(amountChoices('2', 'x', 'unavailable', WITH_MG)).toEqual([['batches', 'Batches']]);
  });
});

describe('switchAmount', () => {
  it('turns batches into grams of a weighed recipe, reading numbers as the form does', () => {
    // 1½ batches of 600 g is 900 g; ½ is 300 g; .5 is 300 g; 2 is 1200 g.
    expect(sw('1 1/2', 'x', 'weight', BUTTERCREAM)).toEqual({ quantityText: '900', unit: 'g' });
    expect(sw('1½', 'x', 'weight', BUTTERCREAM)).toEqual({ quantityText: '900', unit: 'g' });
    expect(sw('½', null, 'weight', BUTTERCREAM)).toEqual({ quantityText: '300', unit: 'g' });
    expect(sw('.5', 'x', 'weight', BUTTERCREAM)).toEqual({ quantityText: '300', unit: 'g' });
    expect(sw('2', 'x', 'weight', BUTTERCREAM)).toEqual({ quantityText: '1200', unit: 'g' });
  });

  it('turns a weight into batches, as a fraction where one fits, never 0', () => {
    // 300 g of 600 g is ½; 200 g is ⅓; 900 g is 1½; 1 lb (453.59237 g) is 0.756; 500 mg is 0.000833.
    expect(sw('300', 'g', 'batches', BUTTERCREAM)).toEqual({ quantityText: '1/2', unit: 'x' });
    expect(sw('200 g', 'g', 'batches', BUTTERCREAM)).toEqual({ quantityText: '1/3', unit: 'x' });
    expect(sw('900', 'g', 'batches', BUTTERCREAM)).toEqual({ quantityText: '1 1/2', unit: 'x' });
    expect(sw('600', 'g', 'batches', BUTTERCREAM)).toEqual({ quantityText: '1', unit: 'x' });
    expect(sw('1', 'lb', 'batches', BUTTERCREAM)).toEqual({ quantityText: '0.756', unit: 'x' });
    expect(sw('500', 'mg', 'batches', BUTTERCREAM)).toEqual({
      quantityText: '0.000833',
      unit: 'x',
    });
  });

  it('counts in the yield’s own word, through the yield, with no weight needed', () => {
    // ¼ of 16 biscuits is 4; 4 biscuits are ¼; 6 are ⅜.
    expect(sw('1/4', 'x', 'counted', BISCUITS)).toEqual({ quantityText: '4', unit: 'biscuits' });
    expect(sw('4', 'biscuits', 'batches', BISCUITS)).toEqual({ quantityText: '1/4', unit: 'x' });
    expect(sw('6 biscuits', 'biscuits', 'batches', BISCUITS)).toEqual({
      quantityText: '3/8',
      unit: 'x',
    });
    // Between the word and a weight through the batch: 1 layer of 2 is ½, 450 g of 900 g.
    expect(sw('1', 'layers', 'weight', SPONGE)).toEqual({ quantityText: '450', unit: 'g' });
    expect(sw('450', 'g', 'counted', SPONGE)).toEqual({ quantityText: '1', unit: 'layers' });
    // "1 batch" of 2 batches is half of the dough: as a multiple it is 1/2 x.
    expect(sw('1', 'batch', 'batches', DOUGH)).toEqual({ quantityText: '1/2', unit: 'x' });
  });

  it('switches an empty amount without converting anything', () => {
    expect(sw('', 'x', 'weight', BUTTERCREAM)).toEqual({ quantityText: '', unit: 'g' });
    expect(sw(' ', 'g', 'batches', 'unavailable')).toEqual({ quantityText: '', unit: 'x' });
    expect(sw('', 'x', 'counted', BISCUITS)).toEqual({ quantityText: '', unit: 'biscuits' });
  });

  it('says what is missing to take an unweighed recipe by weight', () => {
    expect(sw('', null, 'weight', BISCUITS)).toEqual({
      problem:
        'Test cake has no weight yet: give it one in its own recipe (More details, Weighs) to count it by weight.',
    });
    // A weight line of a recipe weighed no longer.
    expect(sw('400', 'g', 'batches', BISCUITS)).toEqual({
      problem:
        'Test cake has no weight yet: give it one in its own recipe (More details, Weighs) to work it out, or clear the amount.',
    });
  });

  it('says why an amount it cannot read, or a unit it cannot convert, is not converted', () => {
    expect(sw('1-2', 'x', 'weight', BUTTERCREAM)).toEqual({
      problem: 'Type a single number to convert it, or clear the amount.',
    });
    expect(sw('3', 'us_cup', 'batches', BUTTERCREAM)).toEqual({
      problem: 'An amount in cup (US) can’t be worked out here: clear it to switch.',
    });
    expect(sw('2', 'x', 'weight', 'loading')).toEqual({
      problem: 'Still loading what Test cake makes: try again in a moment.',
    });
    expect(sw('2', 'x', 'counted', 'unavailable')).toEqual({
      problem: 'That way of counting is not offered here.',
    });
  });
});

describe('otherWay', () => {
  it('reads the amount back every other way, rounded as a switch would write it', () => {
    expect(otherWay('1/2', 'x', BUTTERCREAM, WITH_MG)).toBe('= 300 g');
    expect(otherWay('3', null, BUTTERCREAM, WITH_MG)).toBe('= 1800 g');
    expect(otherWay('300', 'g', BUTTERCREAM, WITH_MG)).toBe('= ½ batch');
    expect(otherWay('900 g', 'g', BUTTERCREAM, WITH_MG)).toBe('= 1 ½ batches');
    expect(otherWay('1', 'lb', BUTTERCREAM, WITH_MG)).toBe('= 0.756 batch');
    expect(otherWay('500', 'mg', BUTTERCREAM, WITH_MG)).toBe('= 0.000833 batch');
    expect(otherWay('4', 'biscuits', BISCUITS, WITH_MG)).toBe('= ¼ batch');
    expect(otherWay('2', 'x', BISCUITS, WITH_MG)).toBe('= 32 biscuits');
    expect(otherWay('1/2', 'x', SPONGE, WITH_MG)).toBe('= 1 layers · 450 g');
    expect(otherWay('1', 'batch', DOUGH, WITH_MG)).toBe('= ½ batch · 300 g');
  });

  it('says nothing it cannot work out', () => {
    expect(otherWay('', 'x', BUTTERCREAM, WITH_MG)).toBeNull();
    // A volume yield, never weighed: no weight, and no word to count in.
    expect(
      otherWay('2', 'x', size({ yield_unit: 'ml', yield_quantity: 1000 }), WITH_MG),
    ).toBeNull();
    expect(otherWay('2', 'x', 'loading', WITH_MG)).toBeNull();
    expect(otherWay('1-2', 'x', BUTTERCREAM, WITH_MG)).toBeNull();
    expect(otherWay('3', 'us_cup', BUTTERCREAM, WITH_MG)).toBeNull();
  });
});

describe('batchWord', () => {
  it.each([
    [1, 'batch'],
    [0.5, 'batch'],
    [2, 'batches'],
    [null, 'batches'],
  ] as const)('says %s %s', (n, word) => {
    expect(batchWord(n)).toBe(word);
  });
});
