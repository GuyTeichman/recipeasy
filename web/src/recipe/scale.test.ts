import { describe, expect, it } from 'vitest';
import { parseAmount, scaleFromParams, scaleToParams, scaleToQuery } from './scale';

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
