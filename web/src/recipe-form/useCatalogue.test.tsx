import { QueryClientProvider } from '@tanstack/react-query';
import { renderHook } from '@testing-library/react';
import type { ReactNode } from 'react';
import { describe, expect, it } from 'vitest';
import { createQueryClient } from '../queryClient';
import { recipeSummary, variantListEntry } from '../test/builders';
import { type Answer, fakeApi } from '../test/fakeApi';
import { useCatalogue } from './useCatalogue';

const GANACHE = recipeSummary({ id: 'r-ganache', title: 'Ganache', aliases: ['Truffle glaze'] });
const CAKE = recipeSummary({ id: 'r-cake', title: 'Layer cake', aliases: ['Birthday stack'] });

const variant = (id: string, name: string, recipe = GANACHE) =>
  variantListEntry({ id, name, recipe_id: recipe.id, base_title: recipe.title });
const VEGAN = variant('v-vegan', 'Vegan ganache');
const RUM = variant('v-rum', 'With rum');
const TALL = variant('v-tall', 'Tall vegan cake', CAKE);

/** The matches for a query, as a page's picker asks for them. */
function searching(...options: Parameters<typeof useCatalogue>) {
  return searchingWith({}, ...options);
}

function searchingWith(
  routes: Record<string, () => Answer>,
  ...options: Parameters<typeof useCatalogue>
) {
  const unreadable = { ...variant('v-new', 'Vegan, from later'), problem: 'unreadable' as const };
  const deep = { ...variant('v-deep', 'Deep one'), problem: 'unresolvable' as const };
  const calls = fakeApi({
    'GET /api/ingredients': () => [200, []],
    'GET /api/recipes': () => [200, [GANACHE, CAKE]],
    'GET /api/variants': () => [200, [VEGAN, RUM, TALL, unreadable, deep]],
    ...routes,
  });
  const client = createQueryClient();
  const { result } = renderHook(() => useCatalogue(...options), {
    wrapper: ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    ),
  });
  return { calls, search: result.current.search, offersVariants: result.current.offersVariants };
}

const ganache = { kind: 'recipe', id: 'r-ganache', name: 'Ganache' };
const veganGanache = { ...ganache, variantId: 'v-vegan', variantName: 'Vegan ganache' };
const rumGanache = { ...ganache, variantId: 'v-rum', variantName: 'With rum' };

describe('useCatalogue', () => {
  it('finds a recipe by another name it is known by', async () => {
    const { search } = searching();
    expect(await search('truffle')).toEqual([{ ...ganache, matchedAlias: 'Truffle glaze' }]);
  });

  const ingredient = (id: string, name: string, aliases: string[] = []) => ({ id, name, aliases });
  const found = (items: Awaited<ReturnType<ReturnType<typeof searching>['search']>>) =>
    items.map(({ name, variantName, matchedAlias }) =>
      [name, variantName && `(${variantName})`, matchedAlias && `also ${matchedAlias}`]
        .filter(Boolean)
        .join(' '),
    );

  it('puts an exact name or alias first, then what starts with it, then what contains it', async () => {
    const { search } = searchingWith({
      'GET /api/ingredients': () => [
        200,
        [
          ingredient('i-butter', 'Buttermilk'),
          ingredient('i-choc', 'Milk chocolate'),
          ingredient('i-whole', 'Whole milk', ['Milk', 'full-fat milk']),
          ingredient('i-oat', 'Oat drink', ['oat milk']),
          ingredient('i-flour', 'Plain flour'),
        ],
      ],
    });
    expect(found(await search('milk'))).toEqual([
      'Whole milk also Milk',
      'Milk chocolate',
      'Buttermilk',
      'Oat drink also oat milk',
    ]);
    // The name says it as well as the alias does: nothing to add.
    expect(found(await search('whole'))).toEqual(['Whole milk']);
  });

  it('ranks ingredients, recipes and variants together', async () => {
    const { search } = searchingWith(
      {
        'GET /api/ingredients': () => [
          200,
          [ingredient('i-gum', 'Vegan ganache gum'), ingredient('i-mix', 'Ganache mix')],
        ],
      },
      undefined,
      { variants: true },
    );
    expect(found(await search('vegan ganache'))).toEqual([
      'Ganache (Vegan ganache)',
      'Vegan ganache gum',
    ]);
    expect(found(await search('ganache')).slice(0, 3)).toEqual([
      'Ganache',
      'Ganache mix',
      'Ganache (Deep one)',
    ]);
  });

  it('finds a recipe’s variants by the recipe’s other name, which it says', async () => {
    const { search } = searching(undefined, { variants: true });
    expect(found(await search('truffle glaze'))).toEqual([
      'Ganache also Truffle glaze',
      'Ganache (Deep one) also Truffle glaze',
      'Ganache (Vegan ganache) also Truffle glaze',
      'Ganache (With rum) also Truffle glaze',
    ]);
  });

  it('finds a variant by its name, as its base recipe with that variant', async () => {
    const { search } = searching(undefined, { variants: true });
    expect(await search('vegan ganache')).toEqual([veganGanache]);
  });

  it('finds a variant by its name and its base’s together, either first', async () => {
    const { search } = searching(undefined, { variants: true });
    expect(await search('with rum ganache')).toEqual([rumGanache]);
    expect(await search('ganache with rum')).toEqual([rumGanache]);
  });

  it('lists a recipe’s variants after it when the recipe is what was typed', async () => {
    const { search } = searching(undefined, { variants: true });
    const deep = { ...ganache, variantId: 'v-deep', variantName: 'Deep one' };
    expect(await search('ganache')).toEqual([ganache, deep, veganGanache, rumGanache]);
  });

  it('never offers a variant that cannot be read', async () => {
    const { search } = searching(undefined, { variants: true });
    expect(await search('from later')).toEqual([]);
  });

  it('offers neither the recipe being edited nor its variants', async () => {
    const { search } = searching('r-cake', { variants: true });
    expect(await search('cake')).toEqual([]);
    expect(await search('birthday')).toEqual([]);
    expect(await search('vegan')).toEqual([veganGanache]);
  });

  it('still finds ingredients and recipes when only the variants cannot be read', async () => {
    const { calls, search } = searchingWith(
      {
        'GET /api/variants': () => [500, { detail: 'broken' }],
        'GET /api/ingredients': () => [200, [{ id: 'i-gum', name: 'Ganache gum', aliases: [] }]],
      },
      undefined,
      { variants: true },
    );
    expect(await search('ganache')).toEqual([
      ganache,
      { kind: 'ingredient', id: 'i-gum', name: 'Ganache gum', aliases: [] },
    ]);
    // Asked once: retrying would hold back the results it has.
    expect(calls.filter((call) => call.path === '/api/variants')).toHaveLength(1);
  });

  it('says whether it offers variants, so a recipe picked beside them means the recipe itself', () => {
    expect(searching(undefined, { variants: true }).offersVariants).toBe(true);
    expect(searching().offersVariants).toBe(false);
  });

  it('leaves variants out, unasked for, where a form cannot show which one a line uses', async () => {
    const { calls, search } = searching();
    expect(await search('ganache')).toEqual([ganache]);
    expect(calls.map((call) => call.path)).not.toContain('/api/variants');
  });
});
