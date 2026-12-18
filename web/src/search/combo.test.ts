import { describe, expect, it } from 'vitest';
import { matchedAlias, matchOptions, type ComboOption } from './combo';

const OPTIONS: ComboOption[] = [
  { id: 'almond', label: 'Almond' },
  { id: 'hazelnut', label: 'Hazelnut', names: ['filbert', 'cobnut'] },
  { id: 'butter', label: 'Butter' },
  { id: 'nut-oil', label: 'Walnut oil' },
  { id: 'creme', label: 'Crème fraîche' },
];

describe('matchOptions', () => {
  it('offers every option not yet chosen, in the order given, when nothing is typed', () => {
    expect(matchOptions(OPTIONS, '', ['butter']).map((o) => o.id)).toEqual([
      'almond',
      'hazelnut',
      'nut-oil',
      'creme',
    ]);
  });

  it('puts names that start with the typed text before names that only contain it', () => {
    // "al" starts "Almond" and is inside "Walnut oil", which comes first in the options.
    const reordered = [OPTIONS[3]!, OPTIONS[0]!];
    expect(matchOptions(reordered, 'al', []).map((o) => o.id)).toEqual(['almond', 'nut-oil']);
    // Contained only: kept in the order given.
    expect(matchOptions(OPTIONS, 'nut', []).map((o) => o.id)).toEqual(['hazelnut', 'nut-oil']);
  });

  it('matches another name (an alias), ignoring case, accents and extra spaces', () => {
    expect(matchOptions(OPTIONS, '  FILB ', []).map((o) => o.id)).toEqual(['hazelnut']);
    expect(matchOptions(OPTIONS, 'creme', []).map((o) => o.id)).toEqual(['creme']);
  });

  it('never offers an option already chosen, even when it matches', () => {
    expect(matchOptions(OPTIONS, 'haz', ['hazelnut'])).toEqual([]);
  });

  it('offers every match, not only the first few', () => {
    const many = Array.from({ length: 30 }, (_, i) => ({ id: `t${i}`, label: `Tag ${i}` }));
    expect(matchOptions(many, 'tag', [])).toHaveLength(30);
  });
});

describe('matchedAlias', () => {
  const hazelnut = OPTIONS[1]!;

  it('names the other name a match came through', () => {
    expect(matchedAlias(hazelnut, 'filb')).toBe('filbert');
    expect(matchedAlias(hazelnut, 'COB')).toBe('cobnut');
  });

  it('is null when the shown name holds the text, or nothing is typed', () => {
    expect(matchedAlias(hazelnut, 'hazel')).toBeNull();
    expect(matchedAlias(hazelnut, '')).toBeNull();
    expect(matchedAlias(OPTIONS[0]!, 'zz')).toBeNull();
  });
});
