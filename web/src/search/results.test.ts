import { describe, expect, it } from 'vitest';
import type {
  DerivedTagGuideOut,
  DerivedTagsOut,
  SearchHitOut,
} from '../api/generated/recipeasy.schemas';
import {
  categoryPaths,
  derivedBadges,
  groupHits,
  KOSHER_LABELS,
  summarizeBadges,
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
  it('is left out of the badges and of the counts', () => {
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
    expect(summarizeBadges(badges)).toEqual({ yes: ['Vegan'], no: 1, unknown: 0 });
  });
});

describe('summarizeBadges', () => {
  it('names the yes tags and counts the rest', () => {
    const badges = derivedBadges(
      derived(
        [
          { key: 'vegan', value: 'yes', optional_only: false, implied: false },
          { key: 'tree_nut_free', value: 'no', optional_only: true, implied: false },
          { key: 'gluten_free', value: 'unknown', optional_only: false, implied: false },
          { key: 'kosher', value: 'unknown', optional_only: false, implied: false },
        ],
        'unknown',
      ),
      GUIDE,
    )!;
    expect(summarizeBadges(badges)).toEqual({ yes: ['Vegan'], no: 1, unknown: 2 });
  });

  it('marks a yes that assumes suitably sourced ingredients, even closed', () => {
    const badges = derivedBadges(
      derived([{ key: 'kosher', value: 'yes', optional_only: false, implied: false }], 'parve'),
      GUIDE,
    )!;
    expect(summarizeBadges(badges).yes).toEqual(['Kosher*']);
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
