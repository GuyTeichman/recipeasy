import { describe, expect, it } from 'vitest';
import type { IngredientOut } from '../api/generated/recipeasy.schemas';
import { UNITS } from '../test/units';
import { aliasOffer, aliasRefusal, unitWords, withAlias } from './alias';
import type { ImportedLine } from './review';

// Invented: an imported "unsalted butter" line the import matched to nothing, or to Margarine.
const line = (overrides: Partial<ImportedLine> = {}): ImportedLine => ({
  text: '100 g unsalted butter',
  unparsed: false,
  name: 'unsalted butter',
  matchedId: null,
  candidates: [],
  newIngredientName: null,
  originalAmount: null,
  recipeOffers: [],
  ...overrides,
});
const BUTTER = { id: 'i-butter', name: 'Butter', aliases: ['beurre'] };
const butter = { kind: 'ingredient', id: 'i-butter', name: 'Butter' } as const;

describe('aliasOffer', () => {
  it("offers the line's name for the ingredient the cook picked instead of the match, or of none", () => {
    expect(aliasOffer(line(), butter, BUTTER)).toBe('unsalted butter');
    expect(aliasOffer(line({ matchedId: 'i-margarine' }), butter, BUTTER)).toBe('unsalted butter');
  });

  it('offers nothing for the match itself, no pick, a sub-recipe, or an unread line', () => {
    expect(aliasOffer(line({ matchedId: 'i-butter' }), butter, BUTTER)).toBeNull();
    expect(aliasOffer(line(), null, BUTTER)).toBeNull();
    expect(aliasOffer(line(), { kind: 'recipe', id: 'r1', name: 'Butter' }, undefined)).toBeNull();
    expect(aliasOffer(line({ unparsed: true, name: null }), butter, BUTTER)).toBeNull();
    expect(aliasOffer(line({ name: '   ' }), butter, BUTTER)).toBeNull();
  });

  it('offers nothing the ingredient already answers to, case and spacing aside', () => {
    expect(aliasOffer(line({ name: 'BUTTER' }), butter, BUTTER)).toBeNull();
    expect(aliasOffer(line({ name: ' Beurre ' }), butter, BUTTER)).toBeNull();
  });

  it('compares names as the server keys them: invisible characters, case folding and compatibility forms', () => {
    // The server's name key: NFKC, format characters dropped, casefold, spacing collapsed. Offering a name
    // it reads as the same would only be refused on save.
    expect(aliasOffer(line({ name: 'but\u00adter' }), butter, BUTTER)).toBeNull(); // a soft hyphen
    expect(aliasOffer(line({ name: 'butter\u200b' }), butter, BUTTER)).toBeNull(); // a zero-width space
    expect(aliasOffer(line({ name: 'ＢＵＴＴＥＲ' }), butter, BUTTER)).toBeNull(); // full-width letters
    const strasse = { id: 'i-s', name: 'Straße', aliases: [] };
    const picked = { kind: 'ingredient', id: 'i-s', name: 'Straße' } as const;
    expect(aliasOffer(line({ name: 'STRASSE' }), picked, strasse)).toBeNull(); // casefold: ß is ss
  });

  it('offers the name without invisible characters', () => {
    expect(aliasOffer(line({ name: 'clarified\u00ad butter' }), butter, BUTTER)).toBe(
      'clarified butter',
    );
  });

  it('trims what it offers', () => {
    expect(aliasOffer(line({ name: '  unsalted  butter ' }), butter, BUTTER)).toBe(
      'unsalted butter',
    );
  });
});

describe('aliasOffer and how much a name says (#384)', () => {
  // The test units, a tablespoon (a spoon's name is never a food's first word), and plurals.
  const words = unitWords([
    ...UNITS,
    { name: 'us_tbsp', label: 'tbsp (US)', system: 'us', dimension: 'volume', aliases: ['tbsp'] },
    { name: 'lb', label: 'lb', system: null, dimension: 'mass', aliases: ['pound', 'pounds'] },
    {
      name: 'il_cup',
      label: 'cup (IL)',
      system: 'il',
      dimension: 'volume',
      aliases: ['כוס', 'כוסות'],
    },
  ]);
  const offer = (name: string) => aliasOffer(line({ name }), butter, BUTTER, words);

  it('offers no name that starts with an amount, as the proposed name leaves it out', () => {
    expect(offer('200 g unsalted butter')).toBeNull();
    expect(offer('2 x 250 unsalted butter')).toBeNull();
    expect(offer('200g unsalted butter')).toBeNull();
    expect(offer('½ cup unsalted butter')).toBeNull();
    expect(offer('2 eggs unsalted butter')).toBeNull(); // a count unit after a number is an amount too
    expect(offer('Heaped tbsp unsalted butter')).toBeNull();
    expect(offer('a heaped cup of unsalted butter')).toBeNull();
    expect(offer('tbsp unsalted butter')).toBeNull();
    expect(offer('pound of unsalted butter')).toBeNull();
    // A unit in the plural is a measure, its number lost: "cup cakes" may be a food, "Cups butter" is not.
    expect(offer('Cups unsalted butter')).toBeNull();
    expect(offer('Grams unsalted butter')).toBeNull();
    expect(offer('Pounds unsalted butter')).toBeNull();
    expect(offer('כוסות חמאה')).toBeNull();
    expect(offer('גדושה חמאה')).toBeNull(); // "heaped", after a spoon already read
  });

  it('offers no name with a bracketed amount anywhere in it', () => {
    expect(offer('(400 g) unsalted butter')).toBeNull();
    expect(offer('unsalted butter (about 250 g)')).toBeNull();
  });

  it('still offers names whose number or unit word is the food’s own', () => {
    for (const name of [
      'gram flour',
      'pound cake',
      'cup cakes',
      '00 flour',
      '5-spice powder',
      '7up',
      'T55 flour',
      '80/20 ground beef',
      'egg butter', // a count unit with no number before it
      'unsalted butter 82%',
      'butter (optional)',
      'level best butter',
    ]) {
      expect(offer(name)).toBe(name);
    }
  });
});

describe('withAlias', () => {
  const stored: IngredientOut = {
    id: 'i-butter',
    name: 'Butter',
    aliases: ['beurre'],
    category_id: 'c-dairy',
    density_g_per_ml: 0.911,
    density_source: 'USDA',
    default_item_size: null,
    item_weights: { each: { weight_g: 113, source: 'stick' } },
    regional_item_weights: {},
    flags: { dairy: true },
    leavening: false,
    measured_as: 'weigh',
    display_as_count: false,
    plural_name: null,
  };

  it('is the stored ingredient as a PUT sends it, the alias added last and nothing else changed', () => {
    const { id: _id, display_as_count: _count, ...rest } = stored;
    expect(withAlias(stored, 'unsalted butter')).toEqual({
      ...rest,
      aliases: ['beurre', 'unsalted butter'],
    });
  });

  it('keeps a flag recorded Depends, so adding a name never turns it into a plain no (#234)', () => {
    const chocolate: IngredientOut = {
      ...stored,
      id: 'i-dc',
      name: 'Test dark chocolate',
      aliases: [],
      flags: { dairy: false, gluten: false },
      depends: ['dairy'],
    };
    const body = withAlias(chocolate, 'Test bittersweet chocolate');
    expect(body?.aliases).toEqual(['Test bittersweet chocolate']);
    expect(body?.flags).toEqual({ dairy: false, gluten: false });
    expect(body?.depends).toEqual(['dairy']);
  });

  it('is null when the ingredient already has it (saved by an earlier try)', () => {
    expect(withAlias(stored, 'Beurre')).toBeNull();
    expect(withAlias(stored, 'butter')).toBeNull();
  });
});

describe('aliasRefusal', () => {
  it("gives the server's reason, from a conflict or a refused field", () => {
    expect(
      aliasRefusal({
        status: 409,
        info: { detail: "'unsalted butter' is already an alias of 'Margarine'" },
      }),
    ).toBe("'unsalted butter' is already an alias of 'Margarine'");
    expect(
      aliasRefusal({
        status: 422,
        info: {
          detail: [
            {
              loc: ['body', 'aliases', 1],
              msg: "'eggs' is already the plural of ingredient 'Egg'",
            },
          ],
        },
      }),
    ).toBe("'eggs' is already the plural of ingredient 'Egg'");
  });

  it('says the server could not be reached otherwise', () => {
    expect(aliasRefusal(new TypeError('Failed to fetch'))).toBe('the server could not be reached');
  });
});
