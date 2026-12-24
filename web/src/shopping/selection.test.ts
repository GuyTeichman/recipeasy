import { beforeEach, describe, expect, it } from 'vitest';
import {
  addChosen,
  type Chosen,
  chosenFromParams,
  chosenToParams,
  decodeChosen,
  encodeChosen,
  loadChosen,
  MAX_CHOSEN,
  saveChosen,
  toRequest,
} from './selection';

const R1 = '00000000-0000-4000-8000-000000000001';
const R2 = '00000000-0000-4000-8000-000000000002';
const V1 = '00000000-0000-4000-8000-0000000000a1';

const cake: Chosen = { recipeId: R1, variantId: null, scale: { kind: 'factor', value: 1.5 } };
const vegan: Chosen = { recipeId: R2, variantId: V1, scale: { kind: 'factor', value: 2 } };
const dip: Chosen = { recipeId: R2, variantId: null, scale: null };

beforeEach(() => {
  localStorage.clear();
});

describe('one chosen recipe in a URL', () => {
  it('reads back what it wrote, with a variant, a factor or a target yield', () => {
    for (const chosen of [
      cake,
      vegan,
      dip,
      { recipeId: R1, variantId: null, scale: { kind: 'yield', value: 36 } } as Chosen,
    ]) {
      expect(decodeChosen(encodeChosen(chosen))).toEqual(chosen);
    }
  });

  it('is short and readable: the ids, then x for a factor or y for a target yield', () => {
    expect(encodeChosen(cake)).toBe(`${R1}_x1.5`);
    expect(encodeChosen(vegan)).toBe(`${R2}_${V1}_x2`);
    expect(encodeChosen(dip)).toBe(R2);
  });

  it('refuses what it cannot read rather than guessing', () => {
    expect(decodeChosen('')).toBeNull();
    expect(decodeChosen('not-an-id')).toBeNull();
    expect(decodeChosen(`${R1}_x0`)).toBeNull(); // no factor of 0
    expect(decodeChosen(`${R1}_x5000`)).toBeNull(); // past what the backend takes
    expect(decodeChosen(`${R1}_zz`)).toBeNull();
    expect(decodeChosen(`${R1}_x2_y3`)).toBeNull(); // a factor and a yield
    expect(decodeChosen(`${R1}_${V1}_${V1}`)).toBeNull(); // two variants
    expect(decodeChosen(`${R1}_w1.5`)).toBeNull(); // a weight with no unit
    expect(decodeChosen(`${R1}_w1.5st`)).toBeNull(); // a unit the control does not offer
    expect(decodeChosen(`${R1}_x2_w1kg`)).toBeNull(); // a factor and a weight
  });

  it('holds a target weight with its unit, for a recipe or one of its variants (#175)', () => {
    const sponge: Chosen = {
      recipeId: R1,
      variantId: V1,
      scale: { kind: 'weight', value: 1.5, unit: 'kg' },
    };
    expect(encodeChosen(sponge)).toBe(`${R1}_${V1}_w1.5kg`);
    expect(decodeChosen(encodeChosen(sponge))).toEqual(sponge);
    expect(decodeChosen(`${R1}_w3lb`)?.scale).toEqual({ kind: 'weight', value: 3, unit: 'lb' });
    expect(decodeChosen(`${R1}_w12oz`)?.scale).toEqual({ kind: 'weight', value: 12, unit: 'oz' });
    expect(toRequest([sponge], 'metric_weight').recipes).toEqual([
      { recipe_id: R1, variant_id: V1, yield_amount: 1.5, yield_unit: 'kg' },
    ]);
  });
});

describe('a target in one of the extra yields (#342)', () => {
  const target = (unit: string): Chosen => ({
    recipeId: R1,
    variantId: V1,
    scale: { kind: 'yield', value: 36, unit },
  });

  it('is kept with its unit, whatever the unit is written with', () => {
    expect(encodeChosen(target('cupcakes'))).toBe(`${R1}_${V1}_y36_ucupcakes`);
    for (const unit of ['cupcakes', 'big cookies', '9_inch_x2', '8″ layers', 'עוגיות', V1]) {
      const params = chosenToParams([target(unit), dip], new URLSearchParams());
      expect(chosenFromParams(new URLSearchParams(params.toString()))).toEqual([target(unit), dip]);
    }
    expect(toRequest([target('cupcakes')], 'metric_weight').recipes).toEqual([
      { recipe_id: R1, variant_id: V1, yield_amount: 36, yield_unit: 'cupcakes' },
    ]);
  });

  it('is refused when it is not whole, never read as the main yield', () => {
    expect(decodeChosen(`${R1}_y36_u`)).toBeNull();
    expect(decodeChosen(`${R1}_y36_u `)).toBeNull();
    expect(decodeChosen(`${R1}_y36_cupcakes`)).toBeNull();
    expect(decodeChosen(`${R1}_x2_ucupcakes`)).toBeNull(); // a unit for a factor
    expect(decodeChosen(`${R1}_ucupcakes`)).toBeNull();
  });
});

describe('the chosen recipes in a page URL', () => {
  it('keeps their order and repeats, and drops only the unreadable ones', () => {
    const params = new URLSearchParams();
    params.append('r', encodeChosen(cake));
    params.append('r', 'nonsense');
    params.append('r', encodeChosen(cake));
    expect(chosenFromParams(params)).toEqual([cake, cake]);
  });

  it('writes them as repeated r parameters, keeping the others', () => {
    const params = chosenToParams([cake, vegan], new URLSearchParams('r=old&add=x'));
    expect(params.getAll('r')).toEqual([encodeChosen(cake), encodeChosen(vegan)]);
    expect(params.get('add')).toBe('x');
  });

  it('reads no more than the most a list takes', () => {
    const params = chosenToParams(Array(MAX_CHOSEN + 5).fill(dip), new URLSearchParams());
    expect(chosenFromParams(params)).toHaveLength(MAX_CHOSEN);
  });
});

describe('adding a recipe', () => {
  it('keeps the ones already chosen and adds it last, even a second time', () => {
    expect(addChosen([cake, vegan], dip)).toEqual([cake, vegan, dip]);
    expect(addChosen([cake], cake)).toEqual([cake, cake]);
  });

  it('adds nothing to a full list', () => {
    const full = Array<Chosen>(MAX_CHOSEN).fill(dip);
    expect(addChosen(full, cake)).toBe(full);
  });
});

describe('the remembered list', () => {
  it('is what was saved last', () => {
    expect(loadChosen()).toEqual([]);
    saveChosen([cake, vegan]);
    expect(loadChosen()).toEqual([cake, vegan]);
    saveChosen([]);
    expect(loadChosen()).toEqual([]);
  });

  it('ignores a stored value it cannot read', () => {
    localStorage.setItem('recipeasy.shopping', '{not json');
    expect(loadChosen()).toEqual([]);
    localStorage.setItem('recipeasy.shopping', JSON.stringify(['nonsense', encodeChosen(dip)]));
    expect(loadChosen()).toEqual([dip]);
  });
});

describe('the request', () => {
  it('asks for each recipe at its own scale, in the units chosen', () => {
    const yieldOf: Chosen = { recipeId: R1, variantId: null, scale: { kind: 'yield', value: 36 } };
    expect(toRequest([cake, vegan, dip, yieldOf], 'as_entered')).toEqual({
      recipes: [
        { recipe_id: R1, variant_id: null, factor: 1.5 },
        { recipe_id: R2, variant_id: V1, factor: 2 },
        { recipe_id: R2, variant_id: null },
        { recipe_id: R1, variant_id: null, yield_amount: 36 },
      ],
      units: 'as_entered',
    });
  });
});
