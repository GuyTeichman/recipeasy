import { describe, expect, it } from 'vitest';
import type {
  DerivedTagGuideOut,
  DerivedTagsOut,
  SearchHitOut,
} from '../api/generated/recipeasy.schemas';
import { variantListEntry } from '../test/builders';
import {
  categoryPaths,
  derivedBadges,
  groupHits,
  type HitGroup,
  KOSHER_LABELS,
  moreVariantsLabel,
  otherVariants,
  valueWords,
} from './results';

const GUIDE: DerivedTagGuideOut = {
  tags: [
    { key: 'vegan', label: 'Vegan', reads: ['animal_derived'], assumes_sourcing: false },
    { key: 'tree_nut_free', label: 'Tree-nut free', reads: ['tree_nut'], assumes_sourcing: false },
    { key: 'gluten_free', label: 'Gluten free', reads: ['gluten'], assumes_sourcing: false },
    { key: 'kosher', label: 'Kosher', reads: ['not_kosher'], assumes_sourcing: true },
  ],
  flags: [],
  disclaimer: 'Worked out from how each ingredient is classified.',
  sourcing_note: 'Assumes suitably sourced ingredients.',
};

function derived(tags: DerivedTagsOut['tags'], kosher_label: DerivedTagsOut['kosher_label']) {
  return { tags, kosher_label };
}

describe('derivedBadges', () => {
  it('shows nothing when the derived tags are hidden', () => {
    expect(derivedBadges(null, GUIDE)).toBeNull();
  });

  it('shows each value exactly as the API gives it, labelled from the guide', () => {
    const badges = derivedBadges(
      derived(
        [
          { key: 'vegan', value: 'yes', optional_only: false, implied: false },
          { key: 'gluten_free', value: 'no', optional_only: false, implied: false },
          { key: 'kosher', value: 'unknown', optional_only: false, implied: false },
        ],
        'parve',
      ),
      GUIDE,
    );
    expect(badges).toEqual([
      { key: 'vegan', label: 'Vegan', value: 'yes', optionalOnly: false, assumesSourcing: false },
      {
        key: 'gluten_free',
        label: 'Gluten free',
        value: 'no',
        optionalOnly: false,
        assumesSourcing: false,
      },
      {
        key: 'kosher',
        label: 'Kosher',
        value: 'unknown',
        optionalOnly: false,
        assumesSourcing: true,
      },
    ]);
  });

  it('marks a no that comes only from optional lines', () => {
    const [badge] = derivedBadges(
      derived(
        [{ key: 'tree_nut_free', value: 'no', optional_only: true, implied: false }],
        'unknown',
      ),
      GUIDE,
    )!;
    expect(badge).toMatchObject({ value: 'no', optionalOnly: true });
  });

  it('never marks a yes or an unknown as optional only, whatever the flag says', () => {
    const badges = derivedBadges(
      derived(
        [
          { key: 'vegan', value: 'yes', optional_only: true, implied: false },
          { key: 'kosher', value: 'unknown', optional_only: true, implied: false },
        ],
        'unknown',
      ),
      GUIDE,
    )!;
    expect(badges.map((badge) => badge.optionalOnly)).toEqual([false, false]);
  });

  it('reads a value it does not recognise as unknown, never as yes', () => {
    const badges = derivedBadges(
      derived(
        [{ key: 'vegan', value: 'maybe' as 'yes', optional_only: false, implied: false }],
        'unknown',
      ),
      GUIDE,
    )!;
    expect(badges[0]!.value).toBe('unknown');
  });

  it('shows a tag the guide lacks as unknown, by its key, since its caveat is not known', () => {
    // A guide older than the result can't say whether a yes needs the sourcing caveat.
    const badges = derivedBadges(
      derived([{ key: 'halal', value: 'yes', optional_only: false, implied: false }], 'unknown'),
      GUIDE,
    )!;
    expect(badges[0]).toMatchObject({ label: 'halal', value: 'unknown', assumesSourcing: false });
  });
});

describe('an implied tag', () => {
  it('is left out of the badges', () => {
    const badges = derivedBadges(
      derived(
        [
          { key: 'vegetarian', value: 'yes', optional_only: false, implied: true },
          { key: 'vegan', value: 'yes', optional_only: false, implied: false },
          { key: 'gluten_free', value: 'no', optional_only: false, implied: false },
        ],
        'parve',
      ),
      GUIDE,
    )!;
    expect(badges.map((badge) => badge.key)).toEqual(['vegan', 'gluten_free']);
  });
});

describe('KOSHER_LABELS', () => {
  it('says unknown in words, never as parve', () => {
    expect(KOSHER_LABELS.unknown).toBe('unknown');
    expect(KOSHER_LABELS.parve).toBe('parve');
    expect(KOSHER_LABELS.meat_and_dairy).toBe('meat and dairy');
  });
});

function hit(fields: Partial<SearchHitOut>): SearchHitOut {
  return {
    recipe_id: 'r1',
    variant_id: null,
    title: 'Pound cake',
    variant_name: null,
    work_time_s: null,
    total_time_s: null,
    complexity: null,
    problem: null,
    tags: [],
    derived_tags: null,
    matched_alias: null,
    ...fields,
  };
}

describe('categoryPaths', () => {
  it('names each category after those above it, sorted by that name', () => {
    expect(
      categoryPaths([
        { id: 'tree', name: 'Tree nuts', parent_id: 'nuts', implied_flags: {} },
        { id: 'nuts', name: 'Nuts', parent_id: null, implied_flags: {} },
        { id: 'dairy', name: 'Dairy', parent_id: null, implied_flags: {} },
        { id: 'walnut', name: 'Walnuts', parent_id: 'tree', implied_flags: {} },
      ]),
    ).toEqual([
      { id: 'dairy', label: 'Dairy' },
      { id: 'nuts', label: 'Nuts' },
      { id: 'tree', label: 'Nuts / Tree nuts' },
      { id: 'walnut', label: 'Nuts / Tree nuts / Walnuts' },
    ]);
  });

  it('stops at a parent it cannot find or has already named', () => {
    expect(
      categoryPaths([
        { id: 'a', name: 'A', parent_id: 'b', implied_flags: {} },
        { id: 'b', name: 'B', parent_id: 'a', implied_flags: {} },
        { id: 'c', name: 'C', parent_id: 'gone', implied_flags: {} },
      ]),
    ).toEqual([
      { id: 'b', label: 'A / B' },
      { id: 'a', label: 'B / A' },
      { id: 'c', label: 'C' },
    ]);
  });
});

describe('groupHits', () => {
  it('is empty with no hits', () => {
    expect(groupHits([])).toEqual([]);
  });

  it('puts each variant under its base, groups in the order their first hit ranked', () => {
    const lemon = hit({ recipe_id: 'cake', variant_id: 'v-lemon', variant_name: 'Lemon' });
    const soup = hit({ recipe_id: 'soup', title: 'Leek soup' });
    const cake = hit({ recipe_id: 'cake' });
    const orange = hit({ recipe_id: 'cake', variant_id: 'v-orange', variant_name: 'Orange' });
    expect(groupHits([lemon, soup, cake, orange])).toEqual([
      { recipeId: 'cake', title: 'Pound cake', base: cake, variants: [lemon, orange] },
      { recipeId: 'soup', title: 'Leek soup', base: soup, variants: [] },
    ]);
  });

  it('leaves the base empty when only its variants matched', () => {
    const lemon = hit({ recipe_id: 'cake', variant_id: 'v-lemon', variant_name: 'Lemon' });
    expect(groupHits([lemon])).toEqual([
      { recipeId: 'cake', title: 'Pound cake', base: null, variants: [lemon] },
    ]);
  });
});

/** The one group the hits make. */
function onlyGroup(hits: SearchHitOut[]): HitGroup {
  const groups = groupHits(hits);
  if (groups.length !== 1) throw new Error(`expected one group, got ${groups.length}`);
  return groups[0] as HitGroup;
}

describe('otherVariants', () => {
  const lemon = hit({ recipe_id: 'cake', variant_id: 'v-lemon', variant_name: 'Lemon' });
  const all = [
    variantListEntry({ id: 'v-dairy-free', recipe_id: 'cake', name: 'Dairy free' }),
    variantListEntry({ id: 'v-leek', recipe_id: 'soup', name: 'Chunky' }),
    variantListEntry({ id: 'v-lemon', recipe_id: 'cake', name: 'Lemon' }),
    variantListEntry({ id: 'v-small', recipe_id: 'cake', name: 'Two small loaves' }),
  ];

  it("lists the base's variants the search did not find, in the order given", () => {
    const group = onlyGroup([lemon]);
    expect(otherVariants(group, all).map((variant) => variant.id)).toEqual([
      'v-dairy-free',
      'v-small',
    ]);
  });

  it('lists every variant when only the base matched', () => {
    const group = onlyGroup([hit({ recipe_id: 'cake' })]);
    expect(otherVariants(group, all).map((variant) => variant.id)).toEqual([
      'v-dairy-free',
      'v-lemon',
      'v-small',
    ]);
  });

  it('is empty when every variant matched, or the recipe has none', () => {
    const cake = onlyGroup([lemon]);
    expect(otherVariants(cake, all.slice(2, 3))).toEqual([]);
    const plain = onlyGroup([hit({ recipe_id: 'bread', title: 'Soda bread' })]);
    expect(otherVariants(plain, all)).toEqual([]);
  });
});

describe('moreVariantsLabel', () => {
  it('counts the others, one in the singular', () => {
    expect(moreVariantsLabel(1, 0)).toBe('1 more variant that doesn’t match');
    expect(moreVariantsLabel(2, 0)).toBe('2 more variants that don’t match');
  });

  it('counts apart those it could not read, which it never says do not match', () => {
    expect(moreVariantsLabel(0, 1)).toBe('1 more variant that couldn’t be read');
    expect(moreVariantsLabel(0, 2)).toBe('2 more variants that couldn’t be read');
    expect(moreVariantsLabel(2, 1)).toBe('3 more variants: 2 don’t match, 1 couldn’t be read');
    expect(moreVariantsLabel(1, 1)).toBe('2 more variants: 1 doesn’t match, 1 couldn’t be read');
  });
});

describe('valueWords', () => {
  it('says each value in words, the optional-only no in full', () => {
    const badges = derivedBadges(
      derived(
        [
          { key: 'vegan', value: 'yes', optional_only: false, implied: false },
          { key: 'tree_nut_free', value: 'no', optional_only: true, implied: false },
          { key: 'gluten_free', value: 'no', optional_only: false, implied: false },
          { key: 'kosher', value: 'unknown', optional_only: false, implied: false },
        ],
        'unknown',
      ),
      GUIDE,
    )!;
    expect(badges.map(valueWords)).toEqual([
      'yes',
      'no, optional ingredients only',
      'no',
      'unknown',
    ]);
  });
});
