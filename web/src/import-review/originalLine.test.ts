import { describe, expect, it } from 'vitest';
import { findLine } from './originalLine';

const found = (text: string, line: string, nth = 0) => {
  const at = findLine(text, { text: line, nth });
  return at === null ? null : [text.slice(at.start, at.end), at.start];
};

describe('a line in the original’s text', () => {
  it('is found however its spaces are laid out, in whole words only', () => {
    expect(found('11 eggs\n1  egg\u00a0white\n', '1 egg white')).toEqual(['1  egg\u00a0white', 8]);
    expect(found('11 eggs', '1 egg')).toBeNull();
  });

  it('is the right one of two that read the same, else the first', () => {
    expect(found('1 tsp salt\nIcing\n1 tsp salt', '1 tsp salt', 1)).toEqual(['1 tsp salt', 17]);
    expect(found('1 tsp salt', '1 tsp salt', 1)).toEqual(['1 tsp salt', 0]);
  });

  it('is read as text, whatever signs it holds', () => {
    expect(found('Mix (a+b)* [c] well', '(a+b)* [c]')).toEqual(['(a+b)* [c]', 4]);
    expect(found('anything', '   ')).toBeNull();
  });
});
