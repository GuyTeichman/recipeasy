import { describe, expect, it } from 'vitest';
import type { StaleOperationOut } from '../api/generated/recipeasy.schemas';
import {
  describeStale,
  retarget,
  retargetKind,
  variantChanges,
  variantTitle,
  withRemoved,
} from './changes';
import type { Operation } from './patch';

describe('variantChanges', () => {
  it('marks each line, step, tag and time the applied operations touch', () => {
    const ops: Operation[] = [
      { op: 'replace_line', line_id: 'l-butter', line: { ingredient_id: 'i-margarine' } },
      { op: 'rescale_line', line_id: 'l-sugar', factor: 0.5 },
      { op: 'add_line', after_line_id: null, line: { id: 'a-oil', ingredient_id: 'i-oil' } },
      // A switch on a line the patch added leaves it marked as added.
      { op: 'switch_sub_variant', line_id: 'a-oil', variant_id: 'v-1' },
      { op: 'remove_line', line_id: 'l-egg' },
      { op: 'replace_step', step_id: 's-1', step: { text: 'Mix.' } },
      { op: 'add_step', after_step_id: 's-1', step: { id: 'a-rest', text: 'Rest.' } },
      { op: 'remove_step', step_id: 's-2' },
      { op: 'add_tag', tag_id: 't-vegan' },
      { op: 'remove_tag', tag_id: 't-biscuit' },
      { op: 'set_meta', work_time_s: 600, complexity: null },
      // Stale: not applied, so not shown as a difference.
      { op: 'remove_line', line_id: 'l-gone' },
    ];
    expect(variantChanges(ops, new Set([11]))).toEqual({
      lines: new Map([
        ['l-butter', 'changed'],
        ['l-sugar', 'changed'],
        ['a-oil', 'added'],
        ['l-egg', 'removed'],
      ]),
      steps: new Map([
        ['s-1', 'changed'],
        ['a-rest', 'added'],
        ['s-2', 'removed'],
      ]),
      tagsAdded: new Set(['t-vegan']),
      tagsRemoved: new Set(['t-biscuit']),
      meta: new Set(['work_time_s', 'complexity']),
    });
  });

  it('marks the servings (as one fact) and the measured weight a set_meta overrides', () => {
    const ops: Operation[] = [
      { op: 'set_meta', servings_low: 10, servings_high: null, measured_weight_g: null },
    ];
    expect(variantChanges(ops, new Set()).meta).toEqual(new Set(['servings', 'measured_weight_g']));
  });

  it('forgets a line the patch added and then removed', () => {
    const ops: Operation[] = [
      { op: 'add_line', after_line_id: null, line: { id: 'a-oil', ingredient_id: 'i-oil' } },
      { op: 'remove_line', line_id: 'a-oil' },
    ];
    expect(variantChanges(ops, new Set()).lines).toEqual(new Map());
  });
});

describe('withRemoved', () => {
  const item = (id: string) => ({ id });

  it('puts each removed base item back where it stood: after the nearest base item still there', () => {
    // Base a b c d e; the variant removed b and d, and added x after a. b stood right after a.
    const current = ['a', 'x', 'c', 'e'].map(item);
    const base = ['a', 'b', 'c', 'd', 'e'].map(item);
    const removed = new Set(['b', 'd']);
    expect(withRemoved(current, base, removed).map((i) => i.id)).toEqual([
      'a',
      'b',
      'x',
      'c',
      'd',
      'e',
    ]);
  });

  it('puts removed leading items first, in base order', () => {
    const current = ['c'].map(item);
    const base = ['a', 'b', 'c'].map(item);
    expect(withRemoved(current, base, new Set(['a', 'b'])).map((i) => i.id)).toEqual([
      'a',
      'b',
      'c',
    ]);
  });

  it('skips a removed id the base no longer has', () => {
    expect(withRemoved([item('a')], [item('a')], new Set(['zz'])).map((i) => i.id)).toEqual(['a']);
  });
});

const names = {
  ingredient: (id: string) => ({ 'i-margarine': 'margarine', 'i-nibs': 'cocoa nibs' })[id] ?? null,
  recipe: (id: string) => ({ 'r-curd': 'Lemon curd' })[id] ?? null,
};

function stale(
  operation: Operation,
  missing_id: string,
  reason: StaleOperationOut['reason'] = 'missing',
): StaleOperationOut {
  return { index: 0, operation, missing_id, reason };
}

describe('describeStale', () => {
  it('says in plain words what each kind of broken operation wanted', () => {
    const cases: [StaleOperationOut, string][] = [
      [
        stale(
          {
            op: 'replace_line',
            line_id: 'l-1',
            line: { quantity_text: '120 g', ingredient_id: 'i-margarine' },
          },
          'l-1',
        ),
        'Changes a line the original no longer has, to “120 g margarine”.',
      ],
      [
        stale(
          {
            op: 'replace_line',
            line_id: 'l-1',
            line: { quantity_text: '120', unit: 'g', ingredient_id: 'i-margarine' },
          },
          'l-1',
        ),
        'Changes a line the original no longer has, to “120 g margarine”.',
      ],
      [
        stale(
          {
            op: 'replace_line',
            line_id: 'l-1',
            line: { quantity_text: '120 g', ingredient_id: 'i-deleted' },
          },
          'i-deleted',
        ),
        'Uses an ingredient that has been deleted, in the line “120 g”.',
      ],
      [
        stale(
          {
            op: 'add_line',
            after_line_id: 'l-0',
            line: { id: 'a', quantity: 30, unit: 'g', ingredient_id: 'i-nibs' },
          },
          'l-0',
        ),
        'Adds “30 g cocoa nibs” after a line the original no longer has.',
      ],
      [
        stale(
          { op: 'add_line', after_line_id: null, line: { id: 'a', sub_recipe_id: 'r-gone' } },
          'r-gone',
        ),
        'Uses a recipe that has been deleted, in an added line.',
      ],
      [
        stale({ op: 'remove_line', line_id: 'l-1' }, 'l-1'),
        'Removes a line the original no longer has.',
      ],
      [
        stale({ op: 'rescale_line', line_id: 'l-1', factor: 0.5 }, 'l-1'),
        'Scales a line the original no longer has (×0.5).',
      ],
      [
        stale({ op: 'rescale_line', line_id: 'l-1', factor: 1000 }, 'l-1', 'out_of_range'),
        'Scales a line ×1000, beyond the largest amount Recipeasy can hold.',
      ],
      [
        stale({ op: 'switch_sub_variant', line_id: 'l-1', variant_id: 'v' }, 'v'),
        'Picks a sub-recipe variant that has been deleted.',
      ],
      [
        stale(
          { op: 'switch_sub_variant', line_id: 'l-1', variant_id: 'v' },
          'l-1',
          'not_a_sub_recipe_line',
        ),
        'Picks a sub-recipe variant for a line that no longer uses a sub-recipe.',
      ],
      [
        stale(
          { op: 'switch_sub_variant', line_id: 'l-1', variant_id: 'v' },
          'v',
          'not_a_variant_of_the_sub_recipe',
        ),
        'Picks a variant of another recipe than the one the line uses.',
      ],
      [
        stale({ op: 'switch_sub_variant', line_id: 'l-1', variant_id: 'v' }, 'l-1'),
        'Picks a sub-recipe variant for a line the original no longer has.',
      ],
      [
        stale({ op: 'replace_step', step_id: 's-1', step: { text: 'Bake 25 min.' } }, 's-1'),
        'Changes a step the original no longer has, to “Bake 25 min.”',
      ],
      [
        stale(
          { op: 'replace_step', step_id: 's-1', step: { text: 'Bake.', input_line_ids: ['l-9'] } },
          'l-9',
        ),
        'Changes the step “Bake.” to use a line or step the original no longer has.',
      ],
      [
        stale(
          { op: 'add_step', after_step_id: 's-1', step: { id: 'a', text: 'Rest.' } },
          's-0',
          'input_not_earlier',
        ),
        'Adds the step “Rest.”, using a step that no longer comes before it.',
      ],
      [
        stale({ op: 'add_step', after_step_id: 's-0', step: { id: 'a', text: 'Rest.' } }, 's-0'),
        'Adds the step “Rest.” after a step the original no longer has.',
      ],
      [
        stale({ op: 'remove_step', step_id: 's-1' }, 's-1'),
        'Removes a step the original no longer has.',
      ],
      [stale({ op: 'add_tag', tag_id: 't' }, 't'), 'Adds a tag that has been deleted.'],
      [
        stale(
          { op: 'add_line', after_line_id: null, line: { id: 'a', sub_recipe_id: 'r-curd' } },
          'a',
          'already_present',
        ),
        'Adds “Lemon curd”, but the original already has a line with the same id.',
      ],
    ];
    for (const [input, expected] of cases) expect(describeStale(input, names)).toBe(expected);
  });

  it('says when a step’s amount of a line cannot follow the line, or would be no amount (#76)', () => {
    const margarine = { quantity_text: '1 cup', unit: 'cup', ingredient_id: 'i-margarine' };
    const step = { text: 'Cream.', input_line_ids: ['l-1'] };
    const cases: [StaleOperationOut, string][] = [
      [
        stale(
          { op: 'replace_line', line_id: 'l-1', line: margarine },
          'l-1',
          'amount_not_convertible',
        ),
        'Changes the line “1 cup margarine”, but a step takes an amount of it that cannot be put in its new unit.',
      ],
      [
        stale({ op: 'replace_line', line_id: 'l-1', line: margarine }, 'l-1', 'out_of_range'),
        'Changes the line “1 cup margarine”, but a step’s amount of it would then be too large or too small.',
      ],
      [
        stale({ op: 'replace_step', step_id: 's-1', step }, 'l-1', 'amount_not_convertible'),
        'Changes the step “Cream.” to take an amount of a line that cannot be put in the line’s unit.',
      ],
      [
        stale(
          { op: 'add_step', after_step_id: null, step: { id: 'a', ...step } },
          'l-1',
          'out_of_range',
        ),
        'Adds the step “Cream.”, taking an amount of a line that would be too large or too small.',
      ],
    ];
    for (const [input, expected] of cases) expect(describeStale(input, names)).toBe(expected);
  });

  it('shortens a long step text', () => {
    const text = 'Whisk the eggs with the sugar until pale, thick and tripled in volume.';
    expect(describeStale(stale({ op: 'remove_step', step_id: 's' }, 's'), names)).toBe(
      'Removes a step the original no longer has.',
    );
    expect(
      describeStale(stale({ op: 'replace_step', step_id: 's', step: { text } }, 's'), names),
    ).toBe(
      'Changes a step the original no longer has, to “Whisk the eggs with the sugar until pale…”',
    );
  });
});

describe('retargetKind and retarget', () => {
  it('offers another line or step only when the missing target is the operation’s own', () => {
    expect(retargetKind(stale({ op: 'remove_line', line_id: 'l' }, 'l'))).toBe('line');
    expect(retargetKind(stale({ op: 'rescale_line', line_id: 'l', factor: 2 }, 'l'))).toBe('line');
    expect(
      retargetKind(stale({ op: 'replace_step', step_id: 's', step: { text: 'x' } }, 's')),
    ).toBe('step');
    expect(retargetKind(stale({ op: 'remove_step', step_id: 's' }, 's'))).toBe('step');
    // The variant is gone, not the line: pointing at another line would not help.
    expect(
      retargetKind(stale({ op: 'switch_sub_variant', line_id: 'l', variant_id: 'v' }, 'v')),
    ).toBe(null);
    expect(retargetKind(stale({ op: 'add_tag', tag_id: 't' }, 't'))).toBe(null);
  });

  it('points the operation at the chosen line or step, changing nothing else', () => {
    expect(retarget({ op: 'rescale_line', line_id: 'l', factor: 2 }, 'l-new')).toEqual({
      op: 'rescale_line',
      line_id: 'l-new',
      factor: 2,
    });
    expect(retarget({ op: 'remove_step', step_id: 's' }, 's-new')).toEqual({
      op: 'remove_step',
      step_id: 's-new',
    });
  });
});

describe('variantTitle', () => {
  it('shows the base title with the variant name, as decided in #77', () => {
    expect(variantTitle('Shortbread', 'vegan')).toBe('Shortbread · vegan');
  });
});
