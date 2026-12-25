import { describe, expect, it } from 'vitest';
import type { LineView, SubRecipeView } from '../api/generated/recipeasy.schemas';
import { lineView, stepView, subRecipeView } from '../test/builders';
import { subRecipeIssues } from './issues';

// Invented recipes; the flags are the backend's, so these only check how they are put into words.

const subLine = (id: string, sub: SubRecipeView, flags: LineView['flags'] = []) =>
  lineView({ id, name: sub.title, sub_recipe_id: sub.id, sub_recipe: sub, flags });

describe('subRecipeIssues', () => {
  it('says nothing when nothing inside is flagged', () => {
    const plain = subRecipeView({ id: 'r-jam', title: 'Plum jam', factor: 2 });
    expect(subRecipeIssues(subLine('l', plain), true)).toEqual([]);
    expect(subRecipeIssues(lineView({ id: 'l', name: 'Flour' }), true)).toEqual([]);
  });

  it('names every kind of thing to check', () => {
    const crumb = subRecipeView({ id: 'r-crumb', title: 'Crumb', factor: null });
    const cake = subRecipeView({
      id: 'r-cake',
      title: 'Plum cake',
      factor: 0.75,
      factor_text: '0.75×',
      has_flags: true,
      flags: ['fractional_count'],
      yield_text: '1.5 layers',
      extra_yields: [
        {
          quantity: 13.5,
          unit: 'cupcakes',
          note: null,
          tin: 'muffin tin',
          text: '13.5 cupcakes',
          flags: ['fractional_count', 'tin_size'],
        },
      ],
      lines: [
        lineView({
          id: 'eggs',
          name: 'Egg',
          display_name: 'eggs',
          text: '2½',
          flags: ['fractional_count'],
        }),
        lineView({ id: 'soda', name: 'Baking soda', flags: ['leavening'] }),
        lineView({ id: 'milk', name: 'Milk', flags: ['unreadable_range', 'portion_overused'] }),
        subLine('crumb', crumb, ['unknown_sub_recipe_factor']),
      ],
      steps: [
        stepView({ id: 's1', text: 'Bake 30 min.', flags: ['step_needs_review'] }),
        stepView({ id: 's2', text: 'Cool.', flags: ['portion_overused'] }),
        stepView({ id: 's3', text: 'Chill overnight.', flags: ['step_needs_review'] }),
      ],
    });
    expect(subRecipeIssues(subLine('l', cake), true)).toEqual([
      {
        id: 'l',
        name: 'Plum cake',
        to: '/recipes/r-cake?factor=0.75',
        scale: '0.75×',
        check:
          'the tin size, the yield (1.5 layers and 13.5 cupcakes: not a whole number), ' +
          'the leavening (Baking soda), 2½ eggs (not a whole number), ' +
          'Milk (its range could not be read), Milk (the method uses more than all of it), ' +
          'Crumb (not scaled), steps 1 and 3 (times, heat or amounts) and ' +
          'step 2 (the method uses more than all of it)',
      },
    ]);
  });

  it('names the recipe inside that has the issue, not the one around it', () => {
    const cream = subRecipeView({
      id: 'r-cream',
      title: 'Oat cream',
      variant: { id: 'v1', name: 'Thick' },
      factor: 0.5,
      factor_text: '0.5×',
      has_flags: true,
      steps: [stepView({ id: 's1', text: 'Whip 2 min.', flags: ['step_needs_review'] })],
    });
    const filling = subRecipeView({
      id: 'r-filling',
      title: 'Filling',
      has_flags: true,
      lines: [{ ...subLine('l-cream', cream), display_name: 'Oat cream (Thick)' }],
    });
    const found = {
      id: 'l-cream',
      name: 'Oat cream (Thick)',
      to: '/recipes/r-cream/variants/v1?factor=0.5',
      scale: '0.5×',
      check: 'step 1 (times, heat or amounts)',
    };
    expect(subRecipeIssues(subLine('l', filling), true)).toEqual([found]);
    // Offline, only the unscaled page is sure to open.
    expect(subRecipeIssues(subLine('l', filling), false)).toEqual([
      { ...found, to: '/recipes/r-cream/variants/v1', scale: null },
    ]);
  });
});
