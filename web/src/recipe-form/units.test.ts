import { describe, expect, it } from 'vitest';

import type { UnitOut } from '../api/generated/recipeasy.schemas';
import { UNITS } from '../test/units';
import { findUnit, groupUnits, unitKey } from './units';

const IL_CUP: UnitOut = {
  name: 'il_cup',
  label: 'cup (IL)',
  system: 'il',
  dimension: 'volume',
  aliases: ['כוס', 'כוסות'],
};

describe('groupUnits', () => {
  it('lists the Israeli cup in a group of its own, apart from the US and UK cups', () => {
    const groups = groupUnits([...UNITS, IL_CUP]);

    expect(groups.map((g) => g.label)).toEqual([
      'Weight',
      'Metric volume',
      'US measures',
      'UK (imperial) measures',
      'Israeli cup, 15 and 5 ml spoons',
      'Count',
    ]);
    expect(groups.find((g) => g.label === 'Israeli cup, 15 and 5 ml spoons')?.units).toEqual([
      IL_CUP,
    ]);
  });
});

describe('unitKey', () => {
  it.each([
    ['Cuillère à Soupe', 'cuillere a soupe'],
    ['c. a\u0300 s.', 'c a s'], // the accent as a mark of its own
    ['fl._oz', 'fl oz'],
    ['ק״ג', 'ק"ג'],
    ['ג׳', "ג'"],
  ])('reads %s as the backend does', (name, key) => {
    expect(unitKey(name)).toBe(key);
  });

  it('finds a unit by an accented spelling of its name', () => {
    expect(findUnit(UNITS, 'Égg')?.name).toBe('egg');
  });
});
