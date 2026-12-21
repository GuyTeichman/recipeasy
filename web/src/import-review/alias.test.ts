import { describe, expect, it } from 'vitest';
import type { IngredientOut } from '../api/generated/recipeasy.schemas';
import { aliasOffer, aliasRefusal, withAlias } from './alias';
import type { ImportedLine } from './review';

// Invented: an imported "unsalted butter" line the import matched to nothing, or to Margarine.
const line = (overrides: Partial<ImportedLine> = {}): ImportedLine => ({
  text: '100 g unsalted butter',
  unparsed: false,
  nameUnsure: false,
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
