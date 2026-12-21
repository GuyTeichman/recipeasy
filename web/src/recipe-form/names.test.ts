import { describe, expect, it } from 'vitest';
import { recipeNameKey, takenNames } from './names';

describe('recipeNameKey (#268)', () => {
  it('folds as the backend folds recipe names: case, spacing, punctuation and accents', () => {
    // Worked out by hand from domain/names.py `fold`.
    expect(recipeNameKey('  Crème-Brûlée ')).toBe('creme brulee');
    expect(recipeNameKey("Mom's  SMBC")).toBe('moms smbc');
    expect(recipeNameKey('WACKY-cake!')).toBe('wacky cake');
    expect(recipeNameKey('Straße')).toBe('strasse');
    expect(recipeNameKey('עוגת שוקולד')).toBe('עוגת שוקולד');
  });

  it('keeps plurals apart and is empty without a letter or digit', () => {
    expect(recipeNameKey('Wacky cakes')).not.toBe(recipeNameKey('Wacky cake'));
    expect(recipeNameKey('!?')).toBe('');
    expect(recipeNameKey('​')).toBe('');
  });
});

describe('takenNames', () => {
  it("names every other recipe's title and aliases by key, leaving out the one being edited", () => {
    const taken = takenNames(
      [
        { id: 'a', title: 'Vegan chocolate cake', aliases: ['Wacky cake'] },
        { id: 'b', title: 'Brown soda bread', aliases: ['Farl'] },
      ],
      'b',
    );
    expect([...taken.titles]).toEqual([['vegan chocolate cake', 'Vegan chocolate cake']]);
    expect([...taken.aliases]).toEqual([['wacky cake', 'Vegan chocolate cake']]);
  });
});
