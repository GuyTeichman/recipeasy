import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { getGetDerivedTagGuideQueryKey } from '../api/generated/recipeasy';
import { MemoryRouter } from 'react-router';
import { describe, expect, it } from 'vitest';
import type {
  DerivedTagGuideOut,
  DerivedTagOut,
  DerivedTagsOut,
  UnrecordedFlagsOut,
} from '../api/generated/recipeasy.schemas';
import { fakeApi } from '../test/fakeApi';
import { checkLines, containsLine, dietDifference, dietSummary, fewOf, labelChecks } from './diet';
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

const NOTHING = { contains: [], not: [], unknown: [], canBe: [], sourced: [] };

/** An invented ingredient to check, as the API names one (#234). */
const checked = (id: string, name: string, flags: string[], optional = false) => ({
  ingredient_id: id,
  name,
  flags,
  optional,
});
const CHOCOLATE_DAIRY = checked('i-dc', 'dark chocolate', ['dairy']);
const CHOCOLATE_SOY = checked('i-dc', 'dark chocolate', ['soy']);
const MARGARINE = checked('i-mg', 'margarine', ['dairy']);

/**
 * Invented olive-oil brownies (#234): flour, olive oil, dark chocolate (dairy and soy recorded
 * Depends) and margarine (dairy Depends). Every tag reads as plain no would make it: gluten free
 * is no; each yes tag that reads dairy or soy names what it rests on, worked out by hand from what
 * each tag reads (TAGS above): Vegan and Dairy free both, Soy free the chocolate, Kosher none
 * (milk fails Kosher only beside meat), and the parve label both.
 */
function brownies(): DerivedTagsOut {
  const base = derived('yes', { gluten_free: 'no' }, ['vegetarian', 'pescatarian']);
  const checks: Record<string, DerivedTagOut['check']> = {
    vegan: [CHOCOLATE_DAIRY, MARGARINE],
    dairy_free: [CHOCOLATE_DAIRY, MARGARINE],
    soy_free: [CHOCOLATE_SOY],
  };
  return {
    tags: base.tags.map((tag) => ({ ...tag, check: checks[tag.key] ?? [] })),
    kosher_label: 'parve',
    kosher_label_check: [CHOCOLATE_DAIRY, MARGARINE],
  };
}

describe('labelChecks', () => {
  it('names each ingredient to check once, with all its flags in the guide’s order', () => {
    expect(labelChecks(brownies(), GUIDE)).toEqual([
      {
        ingredientId: 'i-dc',
        name: 'dark chocolate',
        flags: ['dairy', 'soy'],
        optional: false,
        for: ['Vegan', 'Dairy free', 'Soy free', 'parve'],
      },
      {
        ingredientId: 'i-mg',
        name: 'margarine',
        flags: ['dairy'],
        optional: false,
        for: ['Vegan', 'Dairy free', 'parve'],
      },
    ]);
  });

  it('names nothing for a tag that is not yes, nor one the guide does not describe (rule 7)', () => {
    const cake = brownies();
    // A no or an unknown never rests on a product choice; a stray check on one is not shown.
    const tags = cake.tags.map((tag) =>
      tag.key === 'soy_free' ? { ...tag, value: 'unknown' as const } : tag,
    );
    const guide = { ...GUIDE, tags: GUIDE.tags.filter((tag) => tag.key !== 'dairy_free') };
    expect(
      labelChecks({ ...cake, tags, kosher_label: 'unknown' }, guide).map((c) => [
        c.name,
        c.flags,
        c.for,
      ]),
    ).toEqual([
      ['dark chocolate', ['dairy'], ['Vegan']],
      ['margarine', ['dairy'], ['Vegan']],
    ]);
  });

  it('marks an ingredient optional only when every use of it is', () => {
    const cake = brownies();
    const tags = cake.tags.map((tag) =>
      tag.key === 'vegan' ? { ...tag, check: [{ ...MARGARINE, optional: true }] } : tag,
    );
    const marked = labelChecks({ ...cake, tags, kosher_label_check: [] }, GUIDE);
    expect(marked.find((c) => c.name === 'margarine')?.optional).toBe(false);
    const onlyOptional = labelChecks(
      {
        tags: tags.map((tag) => (tag.key === 'vegan' ? tag : { ...tag, check: [] })),
        kosher_label: 'parve',
      },
      GUIDE,
    );
    expect(onlyOptional).toEqual([
      { ingredientId: 'i-mg', name: 'margarine', flags: ['dairy'], optional: true, for: ['Vegan'] },
    ]);
  });

  it('is empty when nothing rests on a product choice, or for a copy kept from before (#234)', () => {
    expect(labelChecks(derived('yes'), GUIDE)).toEqual([]);
  });
});

describe('checkLines', () => {
  const CHOC = { ingredientId: 'i-dc', name: 'dark chocolate', optional: false };
  const MARG = { ingredientId: 'i-mg', name: 'margarine', optional: false };

  it('names, for each diet filter on, what its yes rests on', () => {
    expect(checkLines(brownies(), GUIDE, ['dairy_free'])).toEqual([
      { key: 'dairy_free', label: 'Dairy free', items: [CHOC, MARG] },
    ]);
    expect(checkLines(brownies(), GUIDE, ['soy_free', 'vegan'])).toEqual([
      { key: 'soy_free', label: 'Soy free', items: [CHOC] },
      { key: 'vegan', label: 'Vegan', items: [CHOC, MARG] },
    ]);
  });

  it('marks an ingredient used only on optional lines, as the recipe card does', () => {
    const cake = brownies();
    const tags = cake.tags.map((tag) =>
      tag.key === 'dairy_free' ? { ...tag, check: [{ ...MARGARINE, optional: true }] } : tag,
    );
    expect(checkLines({ ...cake, tags }, GUIDE, ['dairy_free'])).toEqual([
      { key: 'dairy_free', label: 'Dairy free', items: [{ ...MARG, optional: true }] },
    ]);
  });

  it('says nothing without a diet filter, for a filter with nothing to check, or hidden tags', () => {
    expect(checkLines(brownies(), GUIDE, [])).toEqual([]);
    expect(checkLines(brownies(), GUIDE, ['egg_free'])).toEqual([]);
    expect(checkLines(null, GUIDE, ['dairy_free'])).toEqual([]);
    expect(checkLines(brownies(), undefined, ['dairy_free'])).toEqual([]);
  });
});

describe('dietSummary', () => {
  it('names what it contains, and what it can be', () => {
    // A pound cake: flour, butter, eggs, vanilla extract; every flag recorded.
    const cake = derived(
      'yes',
      { vegan: 'no', gluten_free: 'no', dairy_free: 'no', egg_free: 'no', alcohol_free: 'no' },
      ['pescatarian'],
    );
    expect(dietSummary({ ...cake }, GUIDE)).toEqual({
      contains: ['gluten', 'dairy', 'egg', 'alcohol'],
      not: [], // that it is vegetarian says enough of vegan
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
      unknown: [
        'dairy',
        'tree nuts',
        'peanuts',
        'soy',
        'sesame',
        'fish',
        'shellfish',
        'whether vegetarian',
        'whether alcohol free',
      ],
      canBe: ['Egg free'],
    });
  });

  // Diets by hand. V vegan, G vegetarian, P pescatarian; y yes, n no, ? unknown, o no for optional
  // lines only. Whoever fails a looser diet fails the stricter ones, so no other mix can come up.
  it.each([
    // V, G, P: what it is not, and what is not known
    ['y', 'y', 'y', [], []],
    ['n', 'y', 'y', [], []], // Vegetarian is among what it can be
    ['?', 'y', 'y', [], ['whether vegan']],
    ['n', '?', '?', ['Not vegan'], ['whether vegetarian']],
    ['?', '?', '?', [], ['whether vegetarian']],
    ['?', '?', 'y', [], ['whether vegetarian']],
    ['n', '?', 'y', ['Not vegan'], ['whether vegetarian']],
    ['n', 'n', 'n', ['Not vegetarian'], []], // lard
    ['n', 'n', 'y', ['Not vegetarian'], []], // fish
    ['n', 'n', '?', ['Not vegetarian'], ['whether pescatarian']],
    ['o', 'y', 'y', [], []],
    ['o', 'o', 'o', ['Not vegetarian with its optional ingredients'], []], // bacon bits on top
    ['n', 'o', 'o', ['Not vegan', 'Not vegetarian with its optional ingredients'], []],
  ] as const)(
    'of vegan %s, vegetarian %s, pescatarian %s says %j and %j',
    (v, g, p, not, unknown) => {
      const VALUES = { y: 'yes', n: 'no', '?': 'unknown', o: 'no*' } as const;
      const tags = { vegan: VALUES[v], vegetarian: VALUES[g], pescatarian: VALUES[p] };
      const summary = dietSummary(derived('yes', tags), GUIDE)!;
      expect(summary.not).toEqual(not);
      expect(summary.unknown).toEqual(unknown);
    },
  );

  it('names alcohol as what it contains, for optional lines too, or as not known', () => {
    const of = (value: 'no' | 'no*' | 'unknown') =>
      dietSummary(derived('yes', { alcohol_free: value }), GUIDE)!;
    expect(of('no').contains).toEqual(['alcohol']);
    expect(of('no*').contains).toEqual(['optional alcohol']);
    expect(of('unknown').unknown).toEqual(['whether alcohol free']);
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

describe('containsLine', () => {
  const line = (...args: Parameters<typeof derived>) => containsLine(derived(...args), GUIDE);

  it('names what a recorded fact says it contains, and no tag that reads yes', () => {
    expect(line('yes', { gluten_free: 'no', egg_free: 'no', vegan: 'no' })).toBe(
      'Contains: gluten, egg',
    );
    expect(line('yes', { tree_nut_free: 'no*', alcohol_free: 'no' })).toBe(
      'Contains: optional tree nuts, alcohol',
    );
  });

  it('says what is not known, so what it leaves out is never taken for absent', () => {
    expect(line('yes', { gluten_free: 'no', soy_free: 'unknown' })).toBe(
      'Contains: gluten · Not known: soy',
    );
    // Nine allergens and alcohol, less gluten: nine not known, two of them named.
    expect(line('unknown', { gluten_free: 'no' })).toBe(
      'Contains: gluten · Not known: dairy, egg and 7 more',
    );
    expect(line('yes', { sesame_free: 'unknown' })).toBe('Not known: sesame');
    expect(line('unknown')).toBe('Contains: not known');
  });

  it('says hidden tags are not known, never the silence of a recipe that contains none', () => {
    expect(containsLine(null, GUIDE)).toBe('Contains: not known');
    expect(containsLine(null, undefined)).toBe('Contains: not known');
    // Without the guide a claim could not carry its caveat, so none is made.
    expect(containsLine(derived('no'), undefined)).toBeNull();
  });

  it('says nothing when it contains none, rather than claim it is free of all', () => {
    expect(line('yes')).toBeNull();
  });

  it('takes a tag that is missing, or that the guide does not describe, as not known', () => {
    const all = derived('yes', { gluten_free: 'no' });
    const tags = all.tags.filter((tag) => tag.key !== 'egg_free');
    const guide = { ...GUIDE, tags: GUIDE.tags.filter((tag) => tag.key !== 'soy_free') };
    expect(containsLine({ ...all, tags }, guide)).toBe('Contains: gluten · Not known: egg, soy');
  });
});

describe('fewOf', () => {
  it('counts what does not fit, but never "1 more"', () => {
    expect(fewOf(['a', 'b', 'c'], 2)).toBe('a, b, c');
    expect(fewOf(['a', 'b', 'c', 'd'], 2)).toBe('a, b and 2 more');
  });
});

describe('dietDifference', () => {
  const between = (base: DerivedTagsOut | null, variant: DerivedTagsOut | null) =>
    dietDifference(variant, base, GUIDE);

  it('gains what reads yes for the variant and no for the base', () => {
    const base = derived('unknown', { dairy_free: 'no', vegan: 'no', egg_free: 'no', halal: 'no' });
    const variant = derived('unknown', { dairy_free: 'yes', soy_free: 'yes', halal: 'yes' });
    // Soy free: the base's was not known, so it is no difference. Halal needs its sourcing note.
    expect(between(base, variant)).toEqual({ gained: ['Dairy free'], lost: [] });
    expect(between(base, null)).toEqual({ gained: [], lost: [] });
    expect(between(null, variant)).toEqual({ gained: [], lost: [] });
  });

  it('loses what reads yes for the base and no for the variant, as the fact it is', () => {
    const lost = (but: Parameters<typeof derived>[1]) =>
      between(derived('yes', {}, ['vegetarian', 'pescatarian']), derived('yes', but)).lost;
    expect(lost({ tree_nut_free: 'no' })).toEqual(['contains tree nuts']);
    expect(lost({ tree_nut_free: 'no*' })).toEqual(['contains optional tree nuts']);
    expect(lost({ vegan: 'no', dairy_free: 'no' })).toEqual(['contains dairy', 'not vegan']);
    expect(
      lost({ vegan: 'no', vegetarian: 'no', pescatarian: 'no', kosher: 'no', halal: 'no' }),
    ).toEqual(['not vegetarian', 'not kosher', 'not halal']);
    expect(lost({ alcohol_free: 'no' })).toEqual(['contains alcohol']);
    // Bacon in a dish of fish: neither was vegetarian.
    const fish = { vegan: 'no', vegetarian: 'no' } as const;
    expect(
      between(derived('yes', fish), derived('yes', { ...fish, pescatarian: 'no' })).lost,
    ).toEqual(['not pescatarian']);
  });

  it('is no difference where either is not known', () => {
    expect(between(derived('yes'), derived('unknown'))).toEqual({ gained: [], lost: [] });
    expect(between(derived('unknown'), derived('no')).lost).toEqual([]);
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

  it('reads the tag guide afresh, since another device may have changed what a tag reads (#477)', async () => {
    // The guide this device read before kitniyot were excluded elsewhere: Passover read no kitniyot.
    const passover = {
      key: 'kosher_for_passover',
      label: 'Kosher for Passover',
      assumes_sourcing: true,
    };
    const flags = [...GUIDE.flags, { key: 'kitniyot', label: 'Kitniyot' }];
    const before = { ...GUIDE, flags, tags: [...GUIDE.tags, { ...passover, reads: ['chametz'] }] };
    const now = {
      ...GUIDE,
      flags,
      tags: [...GUIDE.tags, { ...passover, reads: ['chametz', 'kitniyot'] }],
    };
    const calls = fakeApi({ 'GET /api/derived-tags': () => [200, now] });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    client.setQueryData(getGetDerivedTagGuideQueryKey(), before);
    // Invented: a millet whose kitniyot are not recorded leaves Passover unknown.
    const tags = derived('yes');
    tags.tags.push({
      key: 'kosher_for_passover',
      value: 'unknown',
      optional_only: false,
      implied: false,
    });
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <DietCard
            recipe={{
              derived_tags: tags,
              unrecorded_flags: [{ ingredient_id: 'i1', name: 'Test millet', flags: ['kitniyot'] }],
            }}
            needsReview={false}
          />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    const card = screen.getByRole('region', { name: 'Diet and allergens' });
    fireEvent.click(await within(card).findByRole('button', { name: /^Details/ }));
    // Not "its ingredients are not all listed", as the guide read before would have it.
    expect(await within(card).findByText('Unknown because of what is not recorded:')).toBeVisible();
    expect(card.querySelector('.diet-gaps')).toHaveTextContent('Test millet: kitniyot');
    expect(calls).toEqual([{ method: 'GET', path: '/api/derived-tags', body: undefined }]);
  });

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

  it('says what it is not beside what it contains, and names everything not known', async () => {
    // Lard and flour, nothing else recorded.
    const card = await show(
      derived('unknown', { vegan: 'no', vegetarian: 'no', pescatarian: 'no', gluten_free: 'no' }),
    );
    expect(lines(card)).toEqual([
      'Contains: gluten · Not vegetarian',
      'Not known: dairy, egg, tree nuts, peanuts, soy, sesame, fish, shellfish, whether alcohol free',
    ]);
  });

  it('says what it is not when it contains no allergen', async () => {
    const no = { vegan: 'no', vegetarian: 'no', pescatarian: 'no' } as const;
    const card = await show(derived('yes', no));
    expect(lines(card)[0]).toBe('Not vegetarian');
  });

  it('explains in the details an unknown that no ingredient accounts for', async () => {
    // A classified flour, and a sub-recipe with no lines.
    const card = await show(derived('unknown', { gluten_free: 'no' }));
    fireEvent.click(within(card).getByRole('button', { name: /^Details/ }));
    expect(
      within(card).getByText('Unknown because its ingredients are not all listed.'),
    ).toBeVisible();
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

  it('names what to check on the label, each ingredient once, under the best case (#234)', async () => {
    const card = await show(brownies());
    expect(lines(card)).toEqual([
      'Contains: gluten',
      'Vegan · Dairy free · Egg free · Nut free and 5 more with suitable products',
      'Check the label: dark chocolate (dairy, soy), margarine (dairy)',
      'Kosher · Halal: assumes suitably sourced ingredients.',
    ]);
  });

  it('says an ingredient to check is optional, and shows a right-to-left name as itself', async () => {
    const cake = brownies();
    const hebrew = checked('i-he', 'שוקולד מריר', ['dairy'], true);
    const tags = cake.tags.map((tag) =>
      tag.key === 'dairy_free' ? { ...tag, check: [hebrew] } : { ...tag, check: [] },
    );
    const card = await show({ tags, kosher_label: 'parve' });
    const line = card.querySelector('.check-line')!;
    expect(line).toHaveTextContent('Check the label: optional שוקולד מריר (dairy)');
    expect(within(line as HTMLElement).getByText('שוקולד מריר').tagName).toBe('BDI');
  });

  it('reads a view kept offline from before #234, with no check lists, as nothing to check', async () => {
    // As the offline copy holds it: the tags without `check`, the label without its checks.
    const old = derived('yes', { gluten_free: 'no' });
    expect(old.tags.every((tag) => !('check' in tag))).toBe(true);
    expect('kosher_label_check' in old).toBe(false);
    expect(checkLines({ ...old, kosher_label: 'parve' }, GUIDE, ['dairy_free'])).toEqual([]);
    const card = await show({ ...old, kosher_label: 'parve' });
    expect(card.querySelector('.check-line')).toBeNull();
    fireEvent.click(within(card).getByRole('button', { name: /^Details/ }));
    expect(card).not.toHaveTextContent('check');
    expect(within(card).getByText(/^Meat, dairy or parve/)).toHaveTextContent(
      /^Meat, dairy or parve: parve$/,
    );
  });

  it('has no check line when nothing rests on a product choice', async () => {
    const card = await show(derived('yes'));
    expect(card.querySelector('.check-line')).toBeNull();
    expect(card).not.toHaveTextContent('Check the label');
  });

  it('marks the yes tags that rest on a check, and lists what to check in the details', async () => {
    const card = await show(brownies());
    fireEvent.click(within(card).getByRole('button', { name: /^Details/ }));
    const tags = within(card).getByRole('list', { name: 'Diet and allergen tags' });
    expect(within(tags).getByText(/^Dairy free/)).toHaveTextContent(
      'Dairy free !: yes, check 2 ingredients',
    );
    expect(within(tags).getByText(/^Soy free/)).toHaveTextContent(
      'Soy free !: yes, check 1 ingredient',
    );
    expect(within(tags).getByText(/^Egg free/)).toHaveTextContent('Egg free: yes');
    expect(card).toHaveTextContent('! yes if the product is suitable: check it');
    expect(within(card).getByText(/^Meat, dairy or parve/)).toHaveTextContent(
      'Meat, dairy or parve: parve (check: dark chocolate, margarine)',
    );
    const list = within(card).getByRole('list', { name: 'To check on the label' });
    expect(
      within(list)
        .getAllByRole('listitem')
        .map((item) => item.textContent),
    ).toEqual([
      'dark chocolate: dairy, soy — for Vegan, Dairy free, Soy free, parve',
      'margarine: dairy — for Vegan, Dairy free, parve',
    ]);
    expect(within(list).getByRole('link', { name: 'margarine' })).toHaveAttribute(
      'href',
      '/ingredients/i-mg',
    );
  });

  it('adds no check mark or list to the details when nothing rests on a product choice', async () => {
    const card = await show(derived('yes'));
    fireEvent.click(within(card).getByRole('button', { name: /^Details/ }));
    expect(card).not.toHaveTextContent('check it');
    expect(within(card).queryByRole('list', { name: 'To check on the label' })).toBeNull();
    expect(within(card).getByText(/^Meat, dairy or parve/)).toHaveTextContent(
      /^Meat, dairy or parve: unknown$/,
    );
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
