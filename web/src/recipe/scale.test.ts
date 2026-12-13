import { describe, expect, it } from 'vitest';
import { isValidScale, parseAmount, scaleFromParams, scaleToParams, scaleToQuery } from './scale';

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
