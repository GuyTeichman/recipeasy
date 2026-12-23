import { expect, it } from 'vitest';
import { isolated } from './text';

it('sets apart a name with Hebrew or Arabic in it, and leaves any other as it is', () => {
  expect(isolated('עוגה 2')).toBe('\u2068עוגה 2\u2069');
  expect(isolated('Challah חלה')).toBe('\u2068Challah חלה\u2069');
  expect(isolated('كعكة')).toBe('\u2068كعكة\u2069');
  expect(isolated('Crème brûlée')).toBe('Crème brûlée');
  expect(isolated('')).toBe('');
});
