import { describe, expect, it } from 'vitest';
import { quantityFor, quantityProblem, readQuantity } from './quantity';

describe('readQuantity', () => {
  it.each([
    ['2', 2],
    ['250 g', 250],
    ['1.5', 1.5],
    ['1,5', 1.5], // decimal comma
    ['0,125', 0.125], // a zero whole part is no thousands separator
    ['1/2', 0.5],
    ['1 1/2 cups', 1.5],
    ['1-1/2', 1.5], // a US hyphenated mixed number, not the range 1 to 1/2
    ['½', 0.5],
    ['1½', 1.5],
    ['2 ¾', 2.75],
    ['1⁄4', 0.25], // the fraction slash
  ])('reads %j as %d', (typed, value) => {
    expect(readQuantity(typed)).toEqual({ kind: 'number', value, low: null });
  });

  it.each([
    ['2-3', 2, 3],
    ['2–3', 2, 3], // en dash
    ['1 to 2', 1, 2],
    ['250g-300g', 250, 300],
    ['1½-2 cups', 1.5, 2],
    ['1-1 1/2', 1, 1.5],
  ])('reads the range %j as its high end, %d to %d', (typed, low, high) => {
    expect(readQuantity(typed)).toEqual({ kind: 'number', value: high, low });
  });

  it.each(['a pinch', 'to taste', 'some', '2 to about 3', '1/0'])(
    'reads %j as free text',
    (typed) => {
      expect(readQuantity(typed)).toEqual({ kind: 'free' });
    },
  );

  it('reads blank text as empty', () => {
    expect(readQuantity('  ')).toEqual({ kind: 'empty' });
  });

  it('never guesses at a possible thousands separator', () => {
    expect(readQuantity('1,000 g')).toEqual({ kind: 'ambiguous', readings: [1000, 1] });
    expect(readQuantity('1-1.500')).toEqual({ kind: 'ambiguous', readings: [1500, 1.5] });
  });

  it('notices a range that runs backwards', () => {
    expect(readQuantity('3-2')).toEqual({ kind: 'backwards', low: 3, high: 2 });
  });
});

describe('quantityFor', () => {
  it('stores the number, a range high end, or nothing', () => {
    expect(quantityFor('1 1/2')).toBe(1.5);
    expect(quantityFor('2-3')).toBe(3);
    expect(quantityFor('a pinch')).toBeNull();
    expect(quantityFor('')).toBeNull();
    expect(quantityFor('1,000')).toBeNull();
    expect(quantityFor('0')).toBeNull();
  });
});

describe('quantityProblem', () => {
  it('accepts text that agrees with the quantity, and free text with none', () => {
    expect(quantityProblem('2-3', 3)).toBeNull();
    expect(quantityProblem('1/3', 0.333333333)).toBeNull(); // within the backend's tolerance
    expect(quantityProblem('a pinch', null)).toBeNull();
    expect(quantityProblem('', null)).toBeNull();
    // A stored "1,000" that the quantity settles is fine as it is.
    expect(quantityProblem('1,000', 1000)).toBeNull();
  });

  it('explains text the form cannot save', () => {
    expect(quantityProblem('1,000', null)).toMatch(/could mean 1000 or 1/i);
    expect(quantityProblem('3-2', null)).toMatch(/starts above/);
    expect(quantityProblem('0', null)).toMatch(/more than zero/);
    expect(quantityProblem('2', 3)).toMatch(/reads 2/i);
  });
});
