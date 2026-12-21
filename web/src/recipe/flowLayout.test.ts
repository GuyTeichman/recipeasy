import { describe, expect, it } from 'vitest';
import type {
  LineView,
  PortionView,
  StepView,
  SubRecipeView,
} from '../api/generated/recipeasy.schemas';
import { type FlowChart, type FlowStepCell, layoutFlowChart } from './flowLayout';

function line(id: string, fields: Partial<LineView> = {}): LineView {
  return {
    id,
    group_label: null,
    text: null,
    weight_text: null,
    quantity_text: null,
    name: id,
    display_name: null,
    ingredient_id: 'i-' + id,
    sub_recipe_id: null,
    item_size: null,
    optional: false,
    prep_note: null,
    note: null,
    region_tag: null,
    translation: null,
    flags: [],
    sub_recipe: null,
    ...fields,
  };
}

function step(
  id: string,
  lines: string[] = [],
  steps: string[] = [],
  portions: Record<string, PortionView> = {},
): StepView {
  return {
    id,
    text: `Step ${id}`,
    duration_s: null,
    temperature: null,
    temperature_unit: null,
    input_line_ids: lines,
    input_step_ids: steps,
    portions,
    photos: [],
    flags: [],
  };
}

/**
 * The chart as a hand-checkable grid: one entry per row, the row's label then, for each step
 * column, the id of the step whose cell covers it ('' for an empty cell). A line row is labelled by
 * its key, a row using the rest or part of an input another step already took by `ref:`, and the
 * row of a step with no inputs by `none`.
 */
/** The chart's step cells, in reading order. */
function stepCells(chart: FlowChart): FlowStepCell[] {
  return chart.cells.filter((cell): cell is FlowStepCell => cell.kind === 'step');
}

function grid(chart: FlowChart): string[][] {
  const rows = chart.rows.map((row) => {
    const label =
      row.kind === 'line'
        ? row.key
        : row.kind === 'line-ref'
          ? `ref:${row.line.id}`
          : row.kind === 'step-ref'
            ? `ref:step ${row.stepNumber}`
            : 'none';
    return [label, ...Array<string>(chart.width).fill('')];
  });
  for (const cell of chart.cells) {
    for (let r = cell.row; r < cell.row + cell.rowSpan; r++) {
      const target = rows[r]!;
      // Two cells claiming one slot would be a broken table.
      expect(target[cell.col + 1]).toBe('');
      target[cell.col + 1] = cell.kind === 'step' ? cell.step.id : 'method';
    }
  }
  return rows;
}

const HALF: PortionView = {
  kind: 'fraction',
  value: 0.5,
  text: '½',
  amount_text: null,
  weight_text: null,
  display_name: null,
};
const HALF_CUP: PortionView = {
  kind: 'amount',
  value: 0.5,
  text: '½ cup',
  amount_text: null,
  weight_text: null,
  display_name: null,
};

describe('layoutFlowChart', () => {
  it('lays a linear recipe out as a staircase, ingredients in order of first use', () => {
    // Listed butter, sugar, egg, flour; first used: butter and sugar (1), egg (2), flour (3).
    const lines = [line('flour'), line('butter'), line('sugar'), line('egg')];
    const steps = [step('cream', ['sugar', 'butter']), step('beat', ['egg'], ['cream'])];
    steps.push(step('fold', ['flour'], ['beat']));
    const chart = layoutFlowChart(lines, steps);

    expect(chart.charted).toBe(true);
    expect(chart.width).toBe(3);
    expect(grid(chart)).toEqual([
      ['butter', 'cream', 'beat', 'fold'],
      ['sugar', 'cream', 'beat', 'fold'],
      ['egg', '', 'beat', 'fold'],
      ['flour', '', '', 'fold'],
    ]);
    expect(
      stepCells(chart).map(({ step, number, row, col, rowSpan }) => [
        step.id,
        number,
        row,
        col,
        rowSpan,
      ]),
    ).toEqual([
      ['cream', 1, 0, 0, 2],
      ['beat', 2, 0, 1, 3],
      ['fold', 3, 0, 2, 4],
    ]);
  });

  it('merges two branches in a later step, to the right of both', () => {
    const lines = [
      line('flour'),
      line('sugar'),
      line('butter'),
      line('eggs'),
      line('milk'),
      line('salt'),
    ];
    const steps = [
      step('preheat'), // no inputs: its own row, with no ingredient
      step('dry', ['flour', 'sugar']),
      step('wet', ['butter', 'eggs']),
      step('combine', ['milk'], ['dry', 'wet']),
      step('bake', [], ['combine']),
    ];
    const chart = layoutFlowChart(lines, steps);

    expect(chart.width).toBe(3);
    expect(grid(chart)).toEqual([
      ['none', 'preheat', '', ''],
      ['flour', 'dry', 'combine', 'bake'],
      ['sugar', 'dry', 'combine', 'bake'],
      ['butter', 'wet', 'combine', 'bake'],
      ['eggs', 'wet', 'combine', 'bake'],
      ['milk', '', 'combine', 'bake'],
      // Used by no step: still a row, at the end.
      ['salt', '', '', ''],
    ]);
  });

  it('pushes a shallow branch right with empty cells when merged with a deeper one', () => {
    const lines = [line('a'), line('b'), line('c')];
    const steps = [
      step('s1', ['a']),
      step('s2', [], ['s1']),
      step('s3', ['b']),
      step('s4', ['c'], ['s2', 's3']),
    ];
    expect(grid(layoutFlowChart(lines, steps))).toEqual([
      ['a', 's1', 's2', 's4'],
      ['b', 's3', '', 's4'],
      ['c', '', '', 's4'],
    ]);
  });

  describe('a sub-recipe', () => {
    const sponge: SubRecipeView = {
      id: 'r-sponge',
      title: 'Sponge',
      factor: 2,
      factor_text: '2×',
      has_flags: false,
      yield_text: null,
      tin_size: null,
      extra_yields: [],
      flags: [],
      lines: [line('s-flour'), line('s-eggs')],
      steps: [step('whisk', ['s-eggs', 's-flour']), step('bake-sponge', [], ['whisk'])],
    };
    const lines = [
      line('cake', { sub_recipe_id: 'r-sponge', ingredient_id: null, sub_recipe: sponge }),
      line('cream'),
    ];
    const steps = [step('layer', ['cake', 'cream'])];

    it('is one row while closed', () => {
      const chart = layoutFlowChart(lines, steps);
      expect(grid(chart)).toEqual([
        ['cake', 'layer'],
        ['cream', 'layer'],
      ]);
      const cake = chart.rows[0]!;
      expect(cake.kind === 'line' && cake.expandable && !cake.expanded).toBe(true);
    });

    it('opens into its own ingredients and steps, to the left of the step that uses it', () => {
      const chart = layoutFlowChart(lines, steps, new Set(['cake']));
      expect(chart.width).toBe(3);
      expect(grid(chart)).toEqual([
        ['cake', '', '', 'layer'],
        ['cake/s-flour', 'whisk', 'bake-sponge', 'layer'],
        ['cake/s-eggs', 'whisk', 'bake-sponge', 'layer'],
        ['cream', '', '', 'layer'],
      ]);
      expect(chart.rows.map((row) => row.depth)).toEqual([0, 1, 1, 0]);
      // In reading order, as the table holds them: row by row, left to right.
      expect(stepCells(chart).map((cell) => [cell.step.id, cell.number, cell.recipe])).toEqual([
        ['layer', 1, null],
        ['whisk', 1, 'Sponge'],
        ['bake-sponge', 2, 'Sponge'],
      ]);
    });
  });

  it('opens a sub-recipe whose steps record no inputs into its lines and its written method', () => {
    const biscuits: SubRecipeView = {
      id: 'r-biscuits',
      title: 'Oat biscuits',
      factor: 1,
      factor_text: '1×',
      has_flags: false,
      yield_text: null,
      tin_size: null,
      extra_yields: [],
      flags: [],
      lines: [line('b-oats'), line('b-butter')],
      steps: [step('b-mix'), step('b-bake')],
    };
    const lines = [
      line('biscuits', { sub_recipe_id: 'r-biscuits', ingredient_id: null, sub_recipe: biscuits }),
      line('curd'),
    ];
    const chart = layoutFlowChart(
      lines,
      [step('sandwich', ['biscuits', 'curd'])],
      new Set(['biscuits']),
    );

    expect(grid(chart)).toEqual([
      ['biscuits', '', 'sandwich'],
      ['biscuits/b-oats', 'method', 'sandwich'],
      ['biscuits/b-butter', 'method', 'sandwich'],
      ['curd', '', 'sandwich'],
    ]);
    const method = chart.cells.find((cell) => cell.kind === 'method');
    expect(method?.kind === 'method' && method.steps.map((s) => s.id)).toEqual(['b-mix', 'b-bake']);
    expect(method?.recipe).toBe('Oat biscuits');
  });

  it('gives a second use of a line or step its own row, with its portion', () => {
    const lines = [line('milk'), line('sugar'), line('eggs'), line('flour')];
    const steps = [
      step('warm', ['milk', 'sugar'], [], { milk: HALF_CUP }),
      step('temper', ['eggs'], ['warm'], { warm: HALF }),
      // The rest of the warm milk and of the milk: neither has a portion.
      step('stir', ['milk', 'flour'], ['warm']),
    ];
    const chart = layoutFlowChart(lines, steps);

    expect(grid(chart)).toEqual([
      ['milk', 'warm', 'temper'],
      ['sugar', 'warm', 'temper'],
      ['eggs', '', 'temper'],
      ['ref:step 1', '', 'stir'],
      ['ref:milk', '', 'stir'],
      ['flour', '', 'stir'],
    ]);
    expect(chart.rows.map((row) => (row.kind === 'none' ? null : row.portion))).toEqual([
      HALF_CUP,
      null,
      null,
      null,
      null,
      null,
    ]);
    // The first use says which later steps take some too, so it never reads as all of it.
    const milk = chart.rows[0]!;
    expect(milk.kind === 'line' && milk.alsoIn).toEqual([3]);
    // A part of an earlier step it spans shows in the step's cell; one on its own row, there only.
    expect(stepCells(chart).map((cell) => [cell.step.id, cell.parts])).toEqual([
      ['warm', []],
      ['temper', [{ stepNumber: 1, portion: HALF, alsoIn: [3] }]],
      ['stir', []],
    ]);
  });

  it('marks a first use with no portion as shared when a later step takes a portion', () => {
    // 1 cup milk: all into the batter but the ½ cup step 3 brushes on; same for the batter itself.
    const lines = [line('milk'), line('eggs')];
    const steps = [
      step('batter', ['milk', 'eggs']),
      step('bake', [], ['batter']),
      step('brush', ['milk'], ['batter'], { milk: HALF_CUP, batter: HALF }),
    ];
    const chart = layoutFlowChart(lines, steps);

    expect(grid(chart)).toEqual([
      ['milk', 'batter', 'bake'],
      ['eggs', 'batter', 'bake'],
      ['ref:step 1', '', 'brush'],
      ['ref:milk', '', 'brush'],
    ]);
    const [milk, eggs] = chart.rows;
    expect(milk?.kind === 'line' && [milk.portion, milk.alsoIn]).toEqual([null, [3]]);
    expect(eggs?.kind === 'line' && eggs.alsoIn).toEqual([]);
    expect(stepCells(chart).find((cell) => cell.step.id === 'bake')?.parts).toEqual([
      { stepNumber: 1, portion: null, alsoIn: [3] },
    ]);
  });

  it('names the sub-recipe of a step a row takes the rest of', () => {
    const sauce: SubRecipeView = {
      id: 'r-sauce',
      title: 'Caramel',
      factor: 1,
      factor_text: '1×',
      has_flags: false,
      yield_text: null,
      tin_size: null,
      extra_yields: [],
      flags: [],
      lines: [line('k-sugar')],
      steps: [step('k1', ['k-sugar']), step('k2', [], ['k1']), step('k3', [], ['k1'])],
    };
    const lines = [
      line('sauce', { sub_recipe_id: 'r-sauce', ingredient_id: null, sub_recipe: sauce }),
    ];
    const chart = layoutFlowChart(lines, [step('pour', ['sauce'])], new Set(['sauce']));
    const ref = chart.rows.find((row) => row.kind === 'step-ref');
    expect(ref?.kind === 'step-ref' && [ref.stepNumber, ref.recipe]).toEqual([1, 'Caramel']);
  });

  it('gives an opened sub-recipe with steps but no lines a row for its method', () => {
    const empty: SubRecipeView = {
      id: 'r-x',
      title: 'Syrup',
      factor: 1,
      factor_text: '1×',
      has_flags: false,
      yield_text: null,
      tin_size: null,
      extra_yields: [],
      flags: [],
      lines: [],
      steps: [step('x1')],
    };
    const lines = [line('syrup', { sub_recipe_id: 'r-x', ingredient_id: null, sub_recipe: empty })];
    const chart = layoutFlowChart(lines, [step('soak', ['syrup'])], new Set(['syrup']));
    expect(grid(chart)).toEqual([
      ['syrup', '', 'soak'],
      ['none', 'method', 'soak'],
    ]);
  });

  it('is not charted when no step records an input', () => {
    const lines = [line('flour'), line('water')];
    const chart = layoutFlowChart(lines, [step('mix'), step('knead')]);
    expect(chart.charted).toBe(false);
    expect(layoutFlowChart(lines, []).charted).toBe(false);
  });

  it('ignores an input it cannot place: an unknown line, or a step that is not earlier', () => {
    const lines = [line('a')];
    const steps = [step('s1', ['a', 'gone'], ['s2']), step('s2', [], ['s1', 's2'])];
    expect(grid(layoutFlowChart(lines, steps))).toEqual([['a', 's1', 's2']]);
  });
});
