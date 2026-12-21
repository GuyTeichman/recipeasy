import { describe, expect, it } from 'vitest';
import {
  baseScale,
  isValidScale,
  parseAmount,
  scaleFromParams,
  scaleToParams,
  scaleToQuery,
  viewParams,
  weightBase,
} from './scale';

describe('parseAmount', () => {
  it.each([
    ['2', 2],
    ['1.5', 1.5],
    ['1,5', 1.5],
    [' .5 ', 0.5],
    ['3.', 3],
  ])('reads %j as %d', (text, expected) => {
    expect(parseAmount(text)).toBe(expected);
  });

  it.each(['', '0', '-1', 'abc', '1e3', 'Infinity', '1.2.3', '½'])('refuses %j', (text) => {
    expect(parseAmount(text)).toBeNull();
  });
});

describe('scaleFromParams', () => {
  it('reads a factor or a target yield', () => {
    expect(scaleFromParams(new URLSearchParams('factor=1.5'))).toEqual({
      kind: 'factor',
      value: 1.5,
    });
    expect(scaleFromParams(new URLSearchParams('yield=36'))).toEqual({ kind: 'yield', value: 36 });
  });

  it('ignores a bad or out-of-range factor rather than sending it', () => {
    expect(scaleFromParams(new URLSearchParams('factor=0'))).toBeNull();
    expect(scaleFromParams(new URLSearchParams('factor=1001'))).toBeNull();
    expect(scaleFromParams(new URLSearchParams('factor=abc'))).toBeNull();
    expect(scaleFromParams(new URLSearchParams(''))).toBeNull();
  });
});

describe('scaleToParams', () => {
  it('replaces the scale and keeps other params', () => {
    const current = new URLSearchParams('factor=2&tab=steps');
    expect(scaleToParams({ kind: 'yield', value: 12 }, current).toString()).toBe(
      'tab=steps&yield=12',
    );
    expect(scaleToParams(null, current).toString()).toBe('tab=steps');
  });
});

describe('scaleToQuery', () => {
  it('maps to the view endpoint parameters', () => {
    expect(scaleToQuery({ kind: 'factor', value: 2 })).toEqual({ factor: 2 });
    expect(scaleToQuery({ kind: 'yield', value: 36 })).toEqual({ yield_amount: 36 });
    expect(scaleToQuery(null)).toEqual({});
  });
});

describe('isValidScale', () => {
  it('checks a factor against 1/1000..1000', () => {
    expect(isValidScale('factor', 0.001)).toBe(true);
    expect(isValidScale('factor', 1000)).toBe(true);
    expect(isValidScale('factor', 0.0009)).toBe(false);
    expect(isValidScale('factor', 1001)).toBe(false);
    expect(isValidScale('factor', null)).toBe(false);
  });

  it('checks a target yield through the factor it implies', () => {
    // 24 biscuits: from 0.024 (factor 1/1000) to 24 000 (factor 1000).
    expect(isValidScale('yield', 3, 24)).toBe(true);
    expect(isValidScale('yield', 24000, 24)).toBe(true);
    expect(isValidScale('yield', 24001, 24)).toBe(false);
    expect(isValidScale('yield', 0.02, 24)).toBe(false);
  });

  it('accepts any positive target when the unscaled yield is not known', () => {
    expect(isValidScale('yield', 5)).toBe(true);
  });
});

// A 2-layer sponge weighed at 1.2 kg (#175). By hand: 1.5 kg = 1500 g, 1500 / 1200 = 1.25.
describe('a target weight', () => {
  it('round-trips through the URL with its unit, so it can be bookmarked', () => {
    const scale = { kind: 'weight', value: 1.5, unit: 'kg' } as const;
    const params = scaleToParams(scale, new URLSearchParams('factor=2&tab=steps'));
    expect(params.toString()).toBe('tab=steps&weight=1.5&weight_unit=kg');
    expect(scaleFromParams(params)).toEqual(scale);
    expect(scaleToParams(null, params).toString()).toBe('tab=steps');
  });

  it('is ignored in the URL without a unit the control offers', () => {
    expect(scaleFromParams(new URLSearchParams('weight=1.5'))).toBeNull();
    expect(scaleFromParams(new URLSearchParams('weight=1.5&weight_unit=stone'))).toBeNull();
    expect(scaleFromParams(new URLSearchParams('weight=0&weight_unit=kg'))).toBeNull();
  });

  it('is asked of the backend as a yield in a weight unit', () => {
    expect(scaleToQuery({ kind: 'weight', value: 1.5, unit: 'kg' })).toEqual({
      yield_amount: 1.5,
      yield_unit: 'kg',
    });
    expect(viewParams({ kind: 'weight', value: 3, unit: 'lb' }, 'as_entered')).toEqual({
      yield_amount: 3,
      yield_unit: 'lb',
      units: 'as_entered',
    });
  });

  it('is checked in grams against the unscaled measured weight', () => {
    // 1200 g: from 1.2 g (factor 1/1000) to 1200 kg (factor 1000).
    expect(isValidScale('weight', 1.5, 1200, 'kg')).toBe(true);
    expect(isValidScale('weight', 1200, 1200, 'kg')).toBe(true);
    expect(isValidScale('weight', 1201, 1200, 'kg')).toBe(false);
    expect(isValidScale('weight', 1.1, 1200, 'g')).toBe(false);
    // 1 lb = 453.59237 g: 2700 lb is 1 224 699 g, over 1000 x 1200 g.
    expect(isValidScale('weight', 2645, 1200, 'lb')).toBe(true);
    expect(isValidScale('weight', 2700, 1200, 'lb')).toBe(false);
  });
});

describe('baseScale', () => {
  it("reads a variant page's base at the variant's own factor for a target yield or weight", () => {
    // A variant weighed at 1200 g scaled to 1.5 kg is x1.25 (1500 / 1200); its base, weighed at
    // 450 g, would be x3.33 at the same target, so the base is read at x1.25, not at 1.5 kg.
    expect(baseScale({ kind: 'weight', value: 1.5, unit: 'kg' }, 1.25)).toEqual({
      kind: 'factor',
      value: 1.25,
    });
    // A variant yielding 16 fingers scaled to 24 is x1.5; its base yields 12, so 24 would be x2.
    expect(baseScale({ kind: 'yield', value: 24 }, 1.5)).toEqual({ kind: 'factor', value: 1.5 });
  });

  it('keeps a factor or no scale as it is, the same for the base and the variant', () => {
    // Kept as typed, so the base's URL is the one the offline copy saved.
    expect(baseScale({ kind: 'factor', value: 1 / 3 }, 0.3333333333)).toEqual({
      kind: 'factor',
      value: 1 / 3,
    });
    expect(baseScale(null, 1)).toBeNull();
  });

  it("is not known until the variant's factor is", () => {
    expect(baseScale({ kind: 'yield', value: 24 }, undefined)).toBeUndefined();
    expect(baseScale({ kind: 'factor', value: 2 }, undefined)).toEqual({
      kind: 'factor',
      value: 2,
    });
  });
});

describe('weightBase', () => {
  it('is the unscaled measured weight of a recipe whose yield is not a weight', () => {
    // Shown at x1.25 the sponge weighs 1500 g, so unscaled it is 1200 g.
    expect(weightBase(1500, true, 1.25)).toBe(1200);
  });

  it('is null when the backend says a target weight does not go through the measured weight', () => {
    expect(weightBase(null, false, 1)).toBeNull(); // never weighed
    expect(weightBase(900, false, 1)).toBeNull(); // its yield is a weight: scaled through "To yield"
  });
});

describe('a target in an extra yield (#257)', () => {
  it('reads and writes the yield unit beside the amount', () => {
    const scale = scaleFromParams(new URLSearchParams('yield=36&yield_unit=cupcakes'));
    expect(scale).toEqual({ kind: 'yield', value: 36, unit: 'cupcakes' });
    expect(scaleToParams(scale, new URLSearchParams('view=list')).toString()).toBe(
      'view=list&yield=36&yield_unit=cupcakes',
    );
    expect(scaleToQuery(scale)).toEqual({ yield_amount: 36, yield_unit: 'cupcakes' });
  });

  it('drops the yield unit with the scale, and sends none for the main yield', () => {
    expect(
      scaleToParams(null, new URLSearchParams('yield=36&yield_unit=cupcakes')).toString(),
    ).toBe('');
    expect(scaleToQuery({ kind: 'yield', value: 4 })).toEqual({ yield_amount: 4 });
  });
});
