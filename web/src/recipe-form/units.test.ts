import { describe, expect, it } from 'vitest';

import type { UnitOut } from '../api/generated/recipeasy.schemas';
import { UNITS } from '../test/units';
import { groupUnits } from './units';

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
