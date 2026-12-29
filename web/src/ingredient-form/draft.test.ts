import { describe, expect, it } from 'vitest';
import type { IngredientOut } from '../api/generated/recipeasy.schemas';
import {
  animalDerivedOnSave,
  draftFromIngredient,
  emptyIngredientDraft,
  emptyWeight,
  flagValue,
  FORM_ERROR,
  ingredientRequest,
  ingredientSaveErrors,
  mapIngredientErrors,
  prefillFromCategory,
  recipeEffects,
  validateIngredient,
  withDepends,
  withFlag,
  type IngredientDraft,
} from './draft';

/** An invented ingredient that uses every field the API has. */
function duckEgg(): IngredientOut {
  return {
    id: 'ing-1',
    name: 'Duck egg',
    aliases: ['Egg (duck)', 'Ente-Ei'],
    category_id: 'cat-eggs',
    density_g_per_ml: 1.035,
    density_source: 'Weighed 250 ml',
    default_item_size: 'l',
    item_weights: { each: { weight_g: 70, source: null }, s: { weight_g: 55.5, source: '' } },
    regional_item_weights: {
      us: { l: { weight_g: 68, source: 'Box label' } },
      eu: { m: { weight_g: 63, source: null }, l: { weight_g: 73, source: 'Scale' } },
    },
    flags: { egg: true, animal_derived: true, gluten: false },
    depends: [],
    leavening: true,
    measured_as: 'count',
    display_as_count: true,
    plural_name: 'Duck eggs (test)',
  };
}

describe('draftFromIngredient and ingredientRequest', () => {
  it('give back every stored field unchanged after a load and a save', () => {
    const body = ingredientRequest(draftFromIngredient(duckEgg()));
    // Written out by hand: the stored ingredient without its id, nothing dropped or reshaped.
    expect(body).toEqual({
      name: 'Duck egg',
      aliases: ['Egg (duck)', 'Ente-Ei'],
      category_id: 'cat-eggs',
      density_g_per_ml: 1.035,
      density_source: 'Weighed 250 ml',
      default_item_size: 'l',
      item_weights: { each: { weight_g: 70, source: null }, s: { weight_g: 55.5, source: '' } },
      regional_item_weights: {
        us: { l: { weight_g: 68, source: 'Box label' } },
        eu: { m: { weight_g: 63, source: null }, l: { weight_g: 73, source: 'Scale' } },
      },
      flags: { egg: true, animal_derived: true, gluten: false },
      depends: [],
      leavening: true,
      measured_as: 'count',
      plural_name: 'Duck eggs (test)',
    });
  });

  it('keep a flag recorded Depends, so a load and a save never turn it into a plain no (#234)', () => {
    // An invented dark chocolate: dairy and soy depend on the brand, gluten is no whatever it is.
    const stored: IngredientOut = {
      ...duckEgg(),
      flags: { dairy: false, soy: false, gluten: false, animal_derived: false },
      depends: ['dairy', 'soy'],
    };
    const draft = draftFromIngredient(stored);
    expect(flagValue(draft.flags, 'dairy', draft.depends)).toBe('depends');
    expect(flagValue(draft.flags, 'gluten', draft.depends)).toBe('no');
    const body = ingredientRequest(draft);
    expect(body.flags).toEqual({ animal_derived: false, dairy: false, gluten: false, soy: false });
    expect(body.depends).toEqual(['dairy', 'soy']);
  });

  it('keep a density source with no density, and empty fields as empty', () => {
    const stored: IngredientOut = {
      ...duckEgg(),
      aliases: [],
      category_id: null,
      density_g_per_ml: null,
      density_source: 'Not measured yet',
      default_item_size: null,
      item_weights: {},
      regional_item_weights: {},
      flags: {},
      leavening: false,
      measured_as: 'weigh',
      display_as_count: false,
      plural_name: null,
    };
    expect(ingredientRequest(draftFromIngredient(stored))).toEqual({
      name: 'Duck egg',
      aliases: [],
      category_id: null,
      density_g_per_ml: null,
      density_source: 'Not measured yet',
      default_item_size: null,
      item_weights: {},
      regional_item_weights: {},
      flags: {},
      depends: [],
      leavening: false,
      measured_as: 'weigh',
      plural_name: null,
    });
  });

  it('sends a blank plural as null, which reads it by rule, and a typed one as typed', () => {
    const draft = { ...emptyIngredientDraft(), name: 'Test loaf' };
    expect(ingredientRequest({ ...draft, pluralName: '   ' }).plural_name).toBeNull();
    expect(ingredientRequest({ ...draft, pluralName: 'loaves (test)' }).plural_name).toBe(
      'loaves (test)',
    );
  });

  it('lists weights for every region first, then US, then EU, each by size', () => {
    const draft = draftFromIngredient(duckEgg());
    expect(draft.weights.map((w) => [w.region, w.size, w.grams, w.source])).toEqual([
      ['all', 'each', '70', null],
      ['all', 's', '55.5', ''],
      ['us', 'l', '68', 'Box label'],
      ['eu', 'm', '63', null],
      ['eu', 'l', '73', 'Scale'],
    ]);
  });

  it('sends a new ingredient with nothing recorded as unknown everywhere', () => {
    expect(ingredientRequest({ ...emptyIngredientDraft(), name: 'Quince' })).toEqual({
      name: 'Quince',
      aliases: [],
      category_id: null,
      density_g_per_ml: null,
      density_source: null,
      default_item_size: null,
      item_weights: {},
      regional_item_weights: {},
      flags: {},
      depends: [],
      leavening: false,
      measured_as: 'weigh',
      plural_name: null,
    });
  });

  it('reads typed numbers, a decimal comma included, and leaves out blank aliases and empty weight rows', () => {
    const draft: IngredientDraft = {
      ...emptyIngredientDraft(),
      name: 'Quince',
      aliases: [
        { key: 'a1', text: 'Coing' },
        { key: 'a2', text: '   ' },
      ],
      density: '0,62',
      weights: [
        { key: 'w1', region: 'eu', size: 'm', grams: ' 210 ', source: null },
        { key: 'w2', region: 'all', size: 'l', grams: '', source: '' },
      ],
    };
    const body = ingredientRequest(draft);
    expect(body.aliases).toEqual(['Coing']);
    expect(body.density_g_per_ml).toBe(0.62);
    expect(body.item_weights).toEqual({});
    expect(body.regional_item_weights).toEqual({ eu: { m: { weight_g: 210, source: null } } });
  });
});

describe('flags', () => {
  it('can be Depends: sent as no in flags, and named in depends (#234)', () => {
    const flags = { dairy: true, gluten: false };
    // Choosing Depends records the flag false, and lists it in depends.
    expect(withFlag(flags, 'dairy', 'depends')).toEqual({ dairy: false, gluten: false });
    expect(withDepends([], 'dairy', 'depends')).toEqual(['dairy']);
    expect(withDepends(['soy'], 'dairy', 'depends')).toEqual(['dairy', 'soy']);
    // Any other choice takes it off the list, whatever it was.
    for (const value of ['yes', 'no', 'unknown'] as const) {
      expect(withDepends(['dairy', 'soy'], 'dairy', value)).toEqual(['soy']);
    }
    // Depends only while the flag reads no: a stray name beside yes or unknown is not shown as it.
    expect(flagValue({ dairy: false }, 'dairy', ['dairy'])).toBe('depends');
    expect(flagValue({ dairy: true }, 'dairy', ['dairy'])).toBe('yes');
    expect(flagValue({}, 'dairy', ['dairy'])).toBe('unknown');
    const draft = {
      ...emptyIngredientDraft(),
      name: 'Test carob chips',
      flags: withFlag({}, 'dairy', 'depends'),
      depends: withDepends([], 'dairy', 'depends'),
    };
    const body = ingredientRequest(draft);
    expect(body.flags).toEqual({ dairy: false });
    expect(body.depends).toEqual(['dairy']);
  });

  it('are yes, no or unknown, and unknown is sent as absent', () => {
    const flags = { dairy: true, gluten: false };
    expect(flagValue(flags, 'dairy')).toBe('yes');
    expect(flagValue(flags, 'gluten')).toBe('no');
    expect(flagValue(flags, 'soy')).toBe('unknown');
    expect(withFlag(flags, 'soy', 'no')).toEqual({ dairy: true, gluten: false, soy: false });
    expect(withFlag(flags, 'dairy', 'unknown')).toEqual({ gluten: false });
    expect(withFlag(flags, 'gluten', 'yes')).toEqual({ dairy: true, gluten: true });
    // The flags passed in are not changed.
    expect(flags).toEqual({ dairy: true, gluten: false });
    const draft = {
      ...emptyIngredientDraft(),
      name: 'Rye',
      flags: withFlag(flags, 'dairy', 'unknown'),
    };
    expect(ingredientRequest(draft).flags).toEqual({ gluten: false });
  });

  it('say what saving does to animal_derived beside an animal flag recorded yes', () => {
    expect(animalDerivedOnSave({})).toBeNull();
    expect(animalDerivedOnSave({ gluten: true, dairy: false })).toBeNull();
    expect(animalDerivedOnSave({ dairy: true, egg: true })).toEqual({
      outcome: 'filled',
      because: ['dairy', 'egg'],
    });
    expect(animalDerivedOnSave({ fish: true, animal_derived: false })).toEqual({
      outcome: 'refused',
      because: ['fish'],
    });
    expect(animalDerivedOnSave({ meat: true, animal_derived: true })).toBeNull();
    // Honey: animal-derived with no animal flag; the rule runs one way only.
    expect(animalDerivedOnSave({ animal_derived: true })).toBeNull();
  });
});

describe('validateIngredient', () => {
  it('passes a stored ingredient as loaded', () => {
    expect(validateIngredient(draftFromIngredient(duckEgg()))).toEqual({});
  });

  it('refuses a blank name, an unreadable density and unreadable or missing grams', () => {
    const draft: IngredientDraft = {
      ...emptyIngredientDraft(),
      name: '  ',
      density: 'heavy',
      weights: [
        { key: 'w1', region: 'all', size: 'l', grams: '0', source: null },
        { key: 'w2', region: 'us', size: 'm', grams: '', source: 'Box label' },
        { key: 'w3', region: 'eu', size: 'm', grams: 'abc', source: null },
        { ...emptyWeight(), key: 'w4' },
      ],
    };
    expect(validateIngredient(draft)).toEqual({
      name: 'Give the ingredient a name.',
      density_g_per_ml: 'Density must be a number above 0, in grams per ml.',
      'weights.w1.weight_g': 'The weight must be a number of grams above 0.',
      'weights.w2.weight_g': 'Give the weight in grams.',
      'weights.w3.weight_g': 'The weight must be a number of grams above 0.',
    });
  });

  it('refuses a separator that could mean a thousand or a decimal, as the recipe form does', () => {
    const draft: IngredientDraft = {
      ...emptyIngredientDraft(),
      name: 'Pumpkin',
      density: '1.000',
      weights: [
        { key: 'w1', region: 'all', size: 'l', grams: '1,000', source: null },
        // A zero whole part is clear: 0,125 is a decimal.
        { key: 'w2', region: 'all', size: 's', grams: '0,125', source: null },
      ],
    };
    expect(validateIngredient(draft)).toEqual({
      density_g_per_ml: 'Could mean 1000 or 1: write it without the separator, as one of those.',
      'weights.w1.weight_g':
        'Could mean 1000 or 1: write it without the separator, as one of those.',
    });
  });

  it('sends a stored figure with three decimals as is, but reads the same text typed anew', () => {
    // 1.035 g/ml came from the server as a number: it is not the ambiguous "1.035" a cook types.
    const loaded = draftFromIngredient(duckEgg());
    expect(validateIngredient(loaded)).toEqual({});
    expect(ingredientRequest(loaded).density_g_per_ml).toBe(1.035);
    const typed = { ...loaded, density: '1.035', densityKnown: undefined };
    expect(validateIngredient(typed)).toEqual({
      density_g_per_ml:
        'Could mean 1035 or 1.035: write it without the separator, as one of those.',
    });
  });

  it('refuses the same size twice for one region, but not for two', () => {
    const draft: IngredientDraft = {
      ...emptyIngredientDraft(),
      name: 'Egg',
      weights: [
        { key: 'w1', region: 'us', size: 'l', grams: '50', source: null },
        { key: 'w2', region: 'eu', size: 'l', grams: '60', source: null },
        { key: 'w3', region: 'us', size: 'l', grams: '52', source: null },
      ],
    };
    expect(validateIngredient(draft)).toEqual({
      'weights.w3.size': 'Large is already listed for the US.',
    });
  });
});

describe('mapIngredientErrors', () => {
  const submitted: IngredientDraft = {
    ...draftFromIngredient(duckEgg()),
    aliases: [
      { key: 'a1', text: 'Egg (duck)' },
      { key: 'a2', text: '' },
      { key: 'a3', text: 'Duck egg' },
    ],
    weights: [
      { key: 'w1', region: 'all', size: 'each', grams: '70', source: null },
      { key: 'w2', region: 'us', size: 'l', grams: '68', source: 'Box label' },
    ],
  };

  it('places each error on its input, aliases and weights by their form key', () => {
    const errors = mapIngredientErrors(
      [
        { loc: ['body', 'name'], msg: 'Value error, must not be blank', type: 'value_error' },
        // Index 1 of the sent aliases: the blank one was left out, so it is the third row.
        { loc: ['body', 'aliases', 1], msg: "alias 'Duck egg' is the same as the name", type: 'x' },
        { loc: ['body', 'item_weights', 'each', 'weight_g'], msg: 'too big', type: 'x' },
        {
          loc: ['body', 'regional_item_weights', 'us', 'l', 'source'],
          msg: 'bad source',
          type: 'x',
        },
        {
          loc: ['body', 'flags', 'animal_derived'],
          msg: 'animal_derived cannot be no while egg is yes',
          type: 'value_error',
        },
        { loc: ['body', 'density_g_per_ml'], msg: 'Input should be greater than 0', type: 'x' },
      ],
      submitted,
    );
    expect(errors).toEqual({
      name: 'Must not be blank.',
      'aliases.a3': "Alias 'Duck egg' is the same as the name.",
      'weights.w1.weight_g': 'Too big.',
      'weights.w2.source': 'Bad source.',
      'flags.animal_derived': 'Animal derived cannot be no while egg is yes.',
      density_g_per_ml: 'Input should be greater than 0.',
    });
  });

  it('places a refused Depends on its flag (#234)', () => {
    const chocolate = {
      ...submitted,
      flags: { dairy: false, soy: false, animal_derived: false },
      depends: ['animal_derived', 'dairy', 'soy'],
    };
    const errors = mapIngredientErrors(
      [
        { loc: ['body', 'depends', 2], msg: 'Value error, soy is listed twice', type: 'x' },
        { loc: ['body', 'depends', 0], msg: 'animal_derived is not recorded no', type: 'x' },
      ],
      chocolate,
    );
    // Keys read as words, as a flag's own error does.
    expect(errors).toEqual({
      'flags.soy': 'Soy is listed twice.',
      'flags.animal_derived': 'Animal derived is not recorded no.',
    });
  });

  it('keeps an error with no matching input at the top of the form', () => {
    const errors = mapIngredientErrors(
      [
        { loc: ['body', 'regional_item_weights', 'eu', 'xl', 'weight_g'], msg: 'gone', type: 'x' },
        { loc: ['body', 'aliases', 5], msg: 'no such alias', type: 'x' },
        { loc: ['query', 'x'], msg: 'odd', type: 'x' },
      ],
      submitted,
    );
    expect(errors).toEqual({ [FORM_ERROR]: 'Gone. No such alias. Odd.' });
  });
});

describe('ingredientSaveErrors', () => {
  const draft = draftFromIngredient(duckEgg());

  it('maps a 422 onto the fields', () => {
    const error = Object.assign(new Error(), {
      status: 422,
      info: {
        detail: [{ loc: ['body', 'flags', 'animal_derived'], msg: 'contradicts', type: 'x' }],
      },
    });
    expect(ingredientSaveErrors(error, draft)).toEqual({ 'flags.animal_derived': 'Contradicts.' });
  });

  it("shows a 409's reason at the top, and a failed request as a server problem", () => {
    const taken = Object.assign(new Error(), {
      status: 409,
      info: { detail: "name 'Duck egg' is already taken" },
    });
    expect(ingredientSaveErrors(taken, draft)).toEqual({
      [FORM_ERROR]: "Could not save: Name 'Duck egg' is already taken.",
    });
    expect(ingredientSaveErrors(new TypeError('Failed to fetch'), draft)).toEqual({
      [FORM_ERROR]:
        'Could not save the ingredient. Check that the server is running, then try again.',
    });
  });
});

describe('recipeEffects', () => {
  const initial = draftFromIngredient(duckEgg());

  it('is empty when nothing a recipe shows has changed', () => {
    expect(recipeEffects(initial, initial)).toEqual([]);
    expect(recipeEffects(initial, { ...initial, leavening: false, categoryId: null })).toEqual([]);
    // A flag set to unknown and back is no change, whatever order its key comes back in.
    const roundAbout = withFlag(withFlag(initial.flags, 'egg', 'unknown'), 'egg', 'yes');
    expect(JSON.stringify(roundAbout)).toBe(JSON.stringify(initial.flags));
    expect(recipeEffects(initial, { ...initial, flags: roundAbout })).toEqual([]);
  });

  it('says the tags are worked out again when a no becomes Depends (#234)', () => {
    const chocolate = { ...initial, flags: { ...initial.flags, dairy: false } };
    expect(
      recipeEffects(chocolate, { ...chocolate, depends: withDepends([], 'dairy', 'depends') }),
    ).toEqual(['their diet and allergen tags are worked out again']);
  });

  it('names what saving redoes in the recipes that use the ingredient', () => {
    expect(recipeEffects(initial, { ...initial, density: '1.1' })).toEqual([
      'their grams are recalculated',
    ]);
    const weights = initial.weights.map((w) => (w.size === 'each' ? { ...w, grams: '72' } : w));
    expect(recipeEffects(initial, { ...initial, weights })).toEqual([
      'their grams are recalculated',
    ]);
    expect(
      recipeEffects(initial, {
        ...initial,
        name: 'Duck eggs',
        flags: withFlag(initial.flags, 'soy', 'no'),
        defaultItemSize: 'm',
      }),
    ).toEqual([
      'their grams are recalculated',
      'their diet and allergen tags are worked out again',
      'search finds them by the new names',
    ]);
  });
});

describe('prefillFromCategory', () => {
  const dairy = { dairy: true, animal_derived: true, meat: false, fish: false };
  const meat = { meat: true, animal_derived: true, dairy: false };

  it('fills only the flags still unknown, and never changes what the cook chose', () => {
    const picked = prefillFromCategory({ dairy: false }, [], dairy);
    expect(picked.flags).toEqual({ dairy: false, animal_derived: true, meat: false, fish: false });
    expect(picked.prefilled).toEqual(['animal_derived', 'fish', 'meat']);
  });

  it('on another pick, replaces only what the last pick filled and the cook left alone', () => {
    const first = prefillFromCategory({}, [], dairy);
    // The cook then sets fish to yes themselves: it is theirs now, no longer the prefill's.
    const touched = { ...first.flags, fish: true };
    const prefilled = first.prefilled.filter((key) => key !== 'fish');
    const second = prefillFromCategory(touched, prefilled, meat);
    expect(second.flags).toEqual({ meat: true, animal_derived: true, dairy: false, fish: true });
    expect(second.prefilled).toEqual(['animal_derived', 'dairy', 'meat']);
  });

  it('leaves a flag the cook set to unknown by hand unknown', () => {
    expect(prefillFromCategory({}, [], dairy, ['meat']).flags).toEqual({
      dairy: true,
      animal_derived: true,
      fish: false,
    });
  });

  it('clears the earlier pick when the new category implies nothing', () => {
    const first = prefillFromCategory({ gluten: true }, [], dairy);
    expect(prefillFromCategory(first.flags, first.prefilled, {})).toEqual({
      flags: { gluten: true },
      prefilled: [],
    });
  });

  it("never fills against the cook's animal_derived", () => {
    const flour = { meat: false, dairy: false, egg: false, animal_derived: false, gluten: true };
    // Dairy yes, then a plant category: animal_derived is not filled no beside it (the save would fail).
    const dairyFirst = prefillFromCategory({ dairy: true }, [], flour);
    expect(dairyFirst.flags).toEqual({ dairy: true, meat: false, egg: false, gluten: true });
    expect(dairyFirst.prefilled).toEqual(['egg', 'gluten', 'meat']);
    // animal_derived no, then Dairy: dairy is not filled yes beside it.
    const plantFirst = prefillFromCategory({ animal_derived: false }, [], {
      dairy: true,
      animal_derived: true,
      meat: false,
    });
    expect(plantFirst.flags).toEqual({ animal_derived: false, meat: false });
    expect(plantFirst.prefilled).toEqual(['meat']);
    // animal_derived yes with no animal flag named (bone-char sugar): no animal flag is filled no.
    const boneChar = prefillFromCategory({ animal_derived: true }, [], flour);
    expect(boneChar.flags).toEqual({ animal_derived: true, gluten: true });
    expect(boneChar.prefilled).toEqual(['gluten']);
  });
});
