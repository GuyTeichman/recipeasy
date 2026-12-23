import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { describe, expect, it } from 'vitest';
import type {
  DerivedTagGuideOut,
  DerivedTagOut,
  DerivedTagsOut,
  UnrecordedFlagsOut,
} from '../api/generated/recipeasy.schemas';
import { fakeApi } from '../test/fakeApi';
import { dietGained, dietSummary, fewOf } from './diet';
import { DietCard } from './DietCard';

// The backend's tags in its order (domain/derived_tags.py), the kosher ones assuming sourcing.
const TAGS: [string, string, string[]][] = [
  ['vegetarian', 'Vegetarian', ['meat', 'fish']],
  ['pescatarian', 'Pescatarian', ['meat']],
  ['vegan', 'Vegan', ['meat', 'fish', 'dairy', 'egg']],
  ['gluten_free', 'Gluten free', ['gluten']],
  ['dairy_free', 'Dairy free', ['dairy']],
  ['egg_free', 'Egg free', ['egg']],
  ['peanut_free', 'Peanut free', ['peanut']],
  ['tree_nut_free', 'Tree-nut free', ['tree_nut']],
  ['soy_free', 'Soy free', ['soy']],
  ['sesame_free', 'Sesame free', ['sesame']],
  ['fish_free', 'Fish free', ['fish']],
  ['shellfish_free', 'Shellfish free', ['shellfish']],
  ['alcohol_free', 'Alcohol free', ['alcohol']],
  ['kosher', 'Kosher', ['meat', 'dairy', 'fish']],
  ['halal', 'Halal', ['alcohol']],
];
const FLAGS = ['meat', 'fish', 'dairy', 'egg', 'gluten', 'peanut', 'tree_nut', 'soy', 'sesame'];
const GUIDE: DerivedTagGuideOut = {
  tags: TAGS.map(([key, label, reads]) => ({
    key,
    label,
    reads,
    assumes_sourcing: key === 'kosher' || key === 'halal',
  })),
  flags: [...FLAGS, 'shellfish', 'alcohol'].map((key) => ({
    key,
    label: key.charAt(0).toUpperCase() + key.slice(1).replace('_', ' '),
  })),
  disclaimer: 'Check that the brands you buy are.',
  sourcing_note: 'Assumes suitably sourced ingredients.',
};

/** Every tag `rest`, but these. "no*": only because of optional lines. */
function derived(
  rest: 'yes' | 'no' | 'unknown',
  but: Record<string, 'yes' | 'no' | 'no*' | 'unknown'> = {},
  implied: string[] = [],
): DerivedTagsOut {
  return {
    tags: TAGS.map(([key]): DerivedTagOut => {
      const value = but[key] ?? rest;
      return {
        key,
        value: value === 'no*' ? 'no' : value,
        optional_only: value === 'no*',
        implied: implied.includes(key),
      };
    }),
    kosher_label: 'unknown',
  };
}

const NOTHING = { contains: [], unknown: [], canBe: [], sourced: [] };

describe('dietSummary', () => {
  it('names what it contains, and what it can be', () => {
    // A pound cake: flour, butter, eggs, vanilla extract; every flag recorded.
    const cake = derived(
      'yes',
      { vegan: 'no', gluten_free: 'no', dairy_free: 'no', egg_free: 'no', alcohol_free: 'no' },
      ['pescatarian'],
    );
    expect(dietSummary({ ...cake }, GUIDE)).toEqual({
      contains: ['gluten', 'dairy', 'egg'],
      unknown: [],
      canBe: ['Vegetarian', 'Nut free', 'Soy free', 'Sesame free', 'Fish free', 'Shellfish free'],
      sourced: ['Kosher', 'Halal'],
    });
  });

  it('is null when every tag is unknown', () => {
    expect(dietSummary(derived('unknown'), GUIDE)).toBeNull();
  });

  it('never names an unknown as something it can be, nor leaves it out', () => {
    expect(dietSummary(derived('unknown', { gluten_free: 'no', egg_free: 'yes' }), GUIDE)).toEqual({
      ...NOTHING,
      contains: ['gluten'],
      unknown: ['dairy', 'tree nuts', 'peanuts', 'soy', 'sesame', 'fish', 'shellfish'],
      canBe: ['Egg free'],
    });
  });

  it('says when only optional ingredients make it contain something', () => {
    const summary = dietSummary(derived('yes', { tree_nut_free: 'no*' }), GUIDE)!;
    expect(summary.contains).toEqual(['optional tree nuts']);
    expect(summary.canBe).toContain('Peanut free');
    expect(summary.canBe).not.toContain('Nut free');
  });

  it('claims nothing for a tag the guide does not describe', () => {
    const short = { ...GUIDE, tags: GUIDE.tags.filter((tag) => tag.key !== 'halal') };
    const all = derived('unknown', { halal: 'yes', soy_free: 'no' });
    expect(dietSummary(all, short)!.sourced).toEqual([]);
  });
});

describe('fewOf', () => {
  it('counts what does not fit, but never "1 more"', () => {
    expect(fewOf(['a', 'b', 'c'], 2)).toBe('a, b, c');
    expect(fewOf(['a', 'b', 'c', 'd'], 2)).toBe('a, b and 2 more');
  });
});

describe('dietGained', () => {
  it('is what reads yes for the variant and no for the base', () => {
    const base = derived('unknown', { dairy_free: 'no', vegan: 'no', egg_free: 'no', halal: 'no' });
    const variant = derived('unknown', { dairy_free: 'yes', soy_free: 'yes', halal: 'yes' });
    // Soy free: the base's was not known, so it is no difference. Halal needs its sourcing note.
    expect(dietGained(variant, base, GUIDE)).toEqual(['Dairy free']);
    expect(dietGained(null, base, GUIDE)).toEqual([]);
    expect(dietGained(variant, null, GUIDE)).toEqual([]);
  });
});

describe('DietCard', () => {
  async function show(
    derived_tags: DerivedTagsOut | null,
    unrecorded_flags: UnrecordedFlagsOut[] = [],
    { needsReview = false, guide = [200, GUIDE] as [number, unknown] } = {},
  ) {
    fakeApi({ 'GET /api/derived-tags': () => guide });
    render(
      <QueryClientProvider
        client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
      >
        <MemoryRouter>
          <DietCard recipe={{ derived_tags, unrecorded_flags }} needsReview={needsReview} />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    const card = screen.getByRole('region', { name: 'Diet and allergens' });
    if (derived_tags !== null && guide[0] === 200) {
      await within(card).findByRole('button', { name: /^Details/ });
    }
    return card;
  }
  const lines = (card: HTMLElement) =>
    [...card.querySelectorAll('.diet-lines p')].map((line) => line.textContent);

  it('sums the tags up, the best case said as such', async () => {
    const card = await show(
      derived('yes', { vegan: 'no', gluten_free: 'no', dairy_free: 'no', egg_free: 'no' }, [
        'pescatarian',
      ]),
    );
    expect(lines(card)).toEqual([
      'Contains: gluten, dairy, egg',
      'Vegetarian · Nut free · Soy free · Sesame free and 3 more with suitable products',
      'Kosher · Halal: assumes suitably sourced ingredients.',
    ]);
  });

  it('says plainly when nothing is known', async () => {
    const all = [...FLAGS, 'shellfish', 'alcohol'];
    const card = await show(derived('unknown'), [
      { ingredient_id: 'i1', name: 'Test millet', flags: all },
    ]);
    expect(lines(card)).toEqual([
      'Diet and allergens: unknown. Not all its ingredients are classified yet.',
    ]);
  });

  it('says so when it is unknown for want of ingredients', async () => {
    const card = await show(derived('unknown'));
    expect(lines(card)).toEqual([
      'Diet and allergens: unknown. Its ingredients are not all listed.',
    ]);
  });

  it('lists every tag with its state in the details, and what is not recorded', async () => {
    const card = await show(
      derived('yes', { vegan: 'yes', egg_free: 'unknown', gluten_free: 'no*' }, ['vegetarian']),
      [
        // Soy free is yes whatever this says, so its soy is no reason for anything unknown.
        { ingredient_id: 'i1', name: 'Test noodles', flags: ['egg', 'soy'] },
        { ingredient_id: 'i2', name: 'Test soy sauce', flags: ['soy'] },
      ],
    );
    expect(lines(card)[1]).toBe('Not known: egg');
    const button = within(card).getByRole('button', { name: /^Details/ });
    expect(button).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(button);
    expect(button).toHaveAttribute('aria-expanded', 'true');
    const tags = within(card).getByRole('list', { name: 'Diet and allergen tags' });
    expect(within(tags).getAllByRole('listitem')).toHaveLength(TAGS.length);
    // The one a stricter tag implies is listed here too.
    expect(within(tags).getByText(/^Vegetarian/)).toHaveTextContent('Vegetarian: yes');
    expect(within(tags).getByText(/^Egg free/)).toHaveTextContent('Egg free: unknown');
    expect(within(tags).getByText(/^Gluten free/)).toHaveTextContent('(optional only)');
    const gap = within(card).getByRole('link', { name: 'Test noodles' });
    expect(gap).toHaveAttribute('href', '/ingredients/i1');
    expect(gap.closest('li')).toHaveTextContent('Test noodles: egg');
    expect(within(card).queryByText('Test soy sauce')).toBeNull();
    expect(within(card).getByText(GUIDE.disclaimer)).toBeVisible();
  });

  it('says why hidden tags are hidden, never the base’s', async () => {
    const card = await show(null, [], { needsReview: true });
    expect(card).toHaveTextContent('Diet and allergens: not shown until this variant is reviewed.');
  });

  it('claims nothing when the names of the tags cannot be loaded', async () => {
    const card = await show(derived('yes'), [], { guide: [500, { detail: 'boom' }] });
    expect(await within(card).findByText(/could not be loaded/)).toBeVisible();
    expect(card).not.toHaveTextContent('Vegan');
  });
});
