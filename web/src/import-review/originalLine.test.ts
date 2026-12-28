import { describe, expect, it } from 'vitest';
import { findLine, findLineOnPages } from './originalLine';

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

describe('a line on the pages of a PDF (#344)', () => {
  const pages = ['Invented shortbread\n200 g flour', '', '1 tsp salt\nIcing:\n200 g flour'];
  it('is found on its page, at its place there', () => {
    // "200 g flour" on page 1 starts after "Invented shortbread\n": 19 + 1 = 20.
    expect(findLineOnPages(pages, { text: '200  g flour', nth: 0 })).toEqual({
      page: 0,
      start: 20,
      end: 31,
    });
    expect(findLineOnPages(pages, { text: '1 tsp salt', nth: 0 })).toEqual({
      page: 2,
      start: 0,
      end: 10,
    });
  });

  it('is the right one of two that read the same across the pages, else the first', () => {
    // The second "200 g flour" is on page 3, after "1 tsp salt\nIcing:\n": 10 + 1 + 6 + 1 = 18.
    expect(findLineOnPages(pages, { text: '200 g flour', nth: 1 })).toEqual({
      page: 2,
      start: 18,
      end: 29,
    });
    expect(findLineOnPages(pages, { text: '200 g flour', nth: 5 })?.page).toBe(0);
  });

  it('is not found across two pages, nor where it is not', () => {
    expect(findLineOnPages(['Mix the', 'flour'], { text: 'the flour', nth: 0 })).toBeNull();
    expect(findLineOnPages(pages, { text: '3 eggs', nth: 0 })).toBeNull();
  });
});
