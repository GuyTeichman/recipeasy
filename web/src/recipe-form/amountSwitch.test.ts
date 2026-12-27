import { describe, expect, it } from 'vitest';
import { UNITS } from '../test/units';
import {
  amountMode,
  otherWay,
  type SizeFacts,
  type SubRecipeSize,
  subRecipeSize,
  switchAmount,
} from './amountSwitch';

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

const BUTTERCREAM: SubRecipeSize = { makes: 'makes 600 g', batchGrams: 600, yieldUnit: 'g' };
const UNWEIGHED: SubRecipeSize = { makes: 'makes 2 layers', batchGrams: null, yieldUnit: 'layers' };

describe('subRecipeSize', () => {
  it('weighs a batch by a yield in a weight unit', () => {
    expect(subRecipeSize(facts(), UNITS)).toEqual(BUTTERCREAM);
    // 2 lb is 2 × 453.59237 g.
    expect(
      subRecipeSize(facts({ yield_quantity: 2, yield_unit: 'pound', yield_text: '2 lb' }), UNITS),
    ).toEqual({ makes: 'makes 2 lb', batchGrams: 907.18474, yieldUnit: 'pound' });
  });

  it('weighs a batch by its measured weight when its yield is not a weight', () => {
    const loaf = facts({
      yield_quantity: 1,
      yield_unit: 'loaf',
      yield_text: '1 loaf',
      measured_weight_g: 900,
      measured_weight_text: '900 g',
      targets_measured_weight: true,
    });
    expect(subRecipeSize(loaf, UNITS)).toEqual({
      makes: 'makes 1 loaf · weighs 900 g',
      batchGrams: 900,
      yieldUnit: 'loaf',
    });
  });

  it('weighs a batch by an extra yield in a weight unit, when nothing before it does', () => {
    const batter = facts({
      yield_quantity: 2,
      yield_unit: 'layers',
      yield_text: '2 layers',
      extra_yields: [
        { quantity: 18, unit: 'cupcakes' },
        { quantity: 1.2, unit: 'lb' },
      ],
    });
    // 1.2 lb is 1.2 × 453.59237 = 544.310844 g.
    expect(subRecipeSize(batter, UNITS).batchGrams).toBeCloseTo(544.310844, 6);
  });

  it('has no weight for a recipe never weighed whose yields are not weights', () => {
    const sponge = facts({ yield_quantity: 2, yield_unit: 'layers', yield_text: '2 layers' });
    expect(subRecipeSize(sponge, UNITS)).toEqual(UNWEIGHED);
    expect(
      subRecipeSize(facts({ yield_quantity: null, yield_unit: null, yield_text: null }), UNITS),
    ).toEqual({ makes: null, batchGrams: null, yieldUnit: null });
  });
});

describe('amountMode', () => {
  it.each([
    [null, 'batches'],
    ['', 'batches'],
    ['x', 'batches'],
    ['batches', 'batches'],
    ['g', 'weight'],
    ['us_cup', 'weight'],
  ] as const)('counts a line in %s by %s', (unit, mode) => {
    expect(amountMode(unit)).toBe(mode);
  });
});

describe('switchAmount', () => {
  it('turns batches into grams of a weighed recipe', () => {
    // 1½ batches of 600 g is 900 g; ½ is 300 g; 2 is 1200 g.
    expect(switchAmount('1 1/2', 'x', 'weight', BUTTERCREAM, 'Buttercream', UNITS)).toEqual({
      quantityText: '900',
      unit: 'g',
    });
    expect(switchAmount('½', null, 'weight', BUTTERCREAM, 'Buttercream', UNITS)).toEqual({
      quantityText: '300',
      unit: 'g',
    });
    expect(switchAmount('2', 'x', 'weight', BUTTERCREAM, 'Buttercream', UNITS)).toEqual({
      quantityText: '1200',
      unit: 'g',
    });
  });

  it('turns a weight into batches, as a fraction where one fits', () => {
    // 300 g of 600 g is ½; 200 g is ⅓; 900 g is 1½; 1 lb (453.59237 g) is 0.756 of a batch.
    const batches = (text: string, unit = 'g') =>
      switchAmount(text, unit, 'batches', BUTTERCREAM, 'Buttercream', UNITS);
    expect(batches('300')).toEqual({ quantityText: '1/2', unit: 'x' });
    expect(batches('200 g')).toEqual({ quantityText: '1/3', unit: 'x' });
    expect(batches('900')).toEqual({ quantityText: '1 1/2', unit: 'x' });
    expect(batches('600')).toEqual({ quantityText: '1', unit: 'x' });
    expect(batches('1', 'lb')).toEqual({ quantityText: '0.756', unit: 'x' });
  });

  it('switches an empty amount without converting anything', () => {
    expect(switchAmount('', 'x', 'weight', BUTTERCREAM, 'Buttercream', UNITS)).toEqual({
      quantityText: '',
      unit: 'g',
    });
    expect(switchAmount(' ', 'g', 'batches', 'unavailable', 'Buttercream', UNITS)).toEqual({
      quantityText: '',
      unit: 'x',
    });
  });

  it('says what is missing to take an unweighed recipe by weight', () => {
    const problem =
      'Sponge has no weight yet: give it one in its own recipe (More details, Weighs) to count it by weight.';
    expect(switchAmount('2', 'x', 'weight', UNWEIGHED, 'Sponge', UNITS)).toEqual({ problem });
    expect(switchAmount('', null, 'weight', UNWEIGHED, 'Sponge', UNITS)).toEqual({ problem });
    expect(switchAmount('400', 'g', 'batches', UNWEIGHED, 'Sponge', UNITS)).toEqual({
      problem:
        'Sponge has no weight yet: give it one in its own recipe (More details, Weighs) to work out the batches, or clear the amount.',
    });
  });

  it('says why an amount it cannot read, or a unit that is no weight, is not converted', () => {
    expect(switchAmount('1-2', 'x', 'weight', BUTTERCREAM, 'Buttercream', UNITS)).toEqual({
      problem: 'Type a single number to convert it, or clear the amount.',
    });
    expect(switchAmount('3', 'us_cup', 'batches', BUTTERCREAM, 'Buttercream', UNITS)).toEqual({
      problem: 'An amount in cup (US) can’t be worked out in batches here: clear it to switch.',
    });
  });

  it('waits for what the sub-recipe makes before converting', () => {
    expect(switchAmount('2', 'x', 'weight', 'loading', 'Sponge', UNITS)).toEqual({
      problem: 'Still loading what Sponge makes: try again in a moment.',
    });
    expect(switchAmount('2', 'x', 'weight', 'unavailable', 'Sponge', UNITS)).toEqual({
      problem: 'Couldn’t load what Sponge makes, so the amount can’t be converted.',
    });
  });

  it('does not take a share of a yield counted in batches for a multiple', () => {
    // "1 batch" of a recipe making 2 batches is half of it, not one whole recipe.
    const twoBatches: SubRecipeSize = {
      makes: 'makes 2 batches',
      batchGrams: 600,
      yieldUnit: 'batches',
    };
    expect(switchAmount('1', 'batch', 'weight', twoBatches, 'Dough', UNITS)).toEqual({
      problem: 'Type a single number to convert it, or clear the amount.',
    });
    expect(otherWay('1', 'batch', twoBatches, UNITS)).toBeNull();
  });
});

describe('otherWay', () => {
  it('reads batches back as a weight, and a weight as batches', () => {
    expect(otherWay('1/2', 'x', BUTTERCREAM, UNITS)).toBe('= 300 g');
    expect(otherWay('3', null, BUTTERCREAM, UNITS)).toBe('= 1.8 kg');
    expect(otherWay('300', 'g', BUTTERCREAM, UNITS)).toBe('= ½ batch');
    expect(otherWay('900 g', 'g', BUTTERCREAM, UNITS)).toBe('= 1 ½ batches');
    expect(otherWay('600', 'g', BUTTERCREAM, UNITS)).toBe('= 1 batch');
  });

  it('says nothing it cannot work out', () => {
    expect(otherWay('', 'x', BUTTERCREAM, UNITS)).toBeNull();
    expect(otherWay('2', 'x', UNWEIGHED, UNITS)).toBeNull();
    expect(otherWay('2', 'x', 'loading', UNITS)).toBeNull();
    expect(otherWay('1-2', 'x', BUTTERCREAM, UNITS)).toBeNull();
    expect(otherWay('3', 'us_cup', BUTTERCREAM, UNITS)).toBeNull();
  });
});
