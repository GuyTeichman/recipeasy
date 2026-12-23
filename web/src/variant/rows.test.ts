import { describe, expect, it } from 'vitest';
import table from '../../../backend/tests/fixtures/variant/change-counts.json';
import type { RecipeOut } from '../api/generated/recipeasy.schemas';
import { draftFromRecipe, emptyLine, type RecipeDraft, removeLine } from '../recipe-form/draft';
import { lineOut, recipeOut, stepOut, tagOut } from '../test/builders';
import { UNITS } from '../test/units';
import { type DiffInput, diffToOperations, followOf, type Operation } from './patch';
import {
  amountText,
  bringBack,
  countChanges,
  lineWords,
  metaChanges,
  rowOrder,
  stepWords,
  undoChange,
} from './rows';

/** Invented biscuits: three lines, and three steps of which the second uses every line. */
function base(): RecipeOut {
  return recipeOut({
    title: 'Plain oat biscuits',
    work_time_s: 900,
    servings_low: 6,
    servings_high: 8,
    tags: [tagOut({ id: 't-biscuit', name: 'Biscuit' })],
    lines: ['oats', 'butter', 'sugar'].map((id) =>
      lineOut({
        id,
        ingredient_id: `i-${id}`,
        ingredient_name: id,
        quantity_text: '100',
        quantity: 100,
        unit: 'g',
      }),
    ),
    steps: [
      stepOut({ id: 'heat', text: 'Heat the oven.' }),
      stepOut({
        id: 'stir',
        text: 'Stir.',
        input_line_ids: ['oats', 'butter', 'sugar'],
        portions: { sugar: { kind: 'fraction', value: 0.5, text: 'half' } },
      }),
      stepOut({ id: 'bake', text: 'Bake.', input_step_ids: ['stir'] }),
    ],
  });
}

const draftOf = (recipe = base()) => draftFromRecipe(recipe);
const step = (draft: RecipeDraft, key: string) => draft.steps.find((s) => s.key === key)!;
const keys = (items: { key: string }[]) => items.map((item) => item.key);
const editStep = (draft: RecipeDraft, key: string, text: string): RecipeDraft => ({
  ...draft,
  steps: draft.steps.map((s) => (s.key === key ? { ...s, text } : s)),
});
const diff = (input: Partial<DiffInput> & Pick<DiffInput, 'draft'>) =>
  diffToOperations({
    base: base(),
    initial: draftOf(),
    previous: [],
    stale: new Set(),
    keep: [],
    tagIds: new Map([['t-biscuit', 't-biscuit']]),
    mintId: () => 'minted',
    ...input,
  });

describe('rowOrder', () => {
  it('shows a left-out item where the patch would put it back: below what was added before it', () => {
    expect(rowOrder(['a', 'new', 'c'], ['a', 'b', 'c'])).toEqual(['a', 'new', 'b', 'c']);
    expect(rowOrder(['b', 'c'], ['a', 'b', 'c'])).toEqual(['a', 'b', 'c']);
    expect(rowOrder(['new'], ['a', 'b'])).toEqual(['new', 'a', 'b']);
    expect(rowOrder(['a', 'b', 'new'], ['a', 'b', 'c'])).toEqual(['a', 'b', 'new', 'c']);
  });

  it('keeps an item just left out where it stood, after the added one above it', () => {
    const before = ['a', 'new', 'b', 'c'];
    expect(rowOrder(['a', 'new', 'c'], ['a', 'b', 'c'], before)).toEqual(before);
    expect(rowOrder(['a', 'new'], ['a', 'b', 'c'], before)).toEqual(before);
  });

  it('never puts one before an earlier base item, whatever was moved since', () => {
    // "new" was moved above "a" after "b" was left out below it.
    expect(rowOrder(['new', 'a', 'c'], ['a', 'b', 'c'], ['a', 'new', 'b', 'c'])).toEqual([
      'new',
      'a',
      'b',
      'c',
    ]);
  });
});

describe('bringBack', () => {
  it('puts a line left out just now back in its place, and into the steps that used it', () => {
    const start = draftOf();
    const without = removeLine(start, 'butter');
    const back = bringBack('lines', 'butter', {
      draft: without,
      follow: followOf({
        base: base(),
        baseDraft: draftOf(),
        initial: start,
        undone: new Set<string>(),
        live: [],
      }),
      order: ['oats', 'butter', 'sugar'],
    });
    expect(keys(back.lines)).toEqual(['oats', 'butter', 'sugar']);
    expect([...step(back, 'stir').inputLineKeys].sort()).toEqual(['butter', 'oats', 'sugar']);
    expect(diff({ draft: back }).operations).toEqual([]);
  });

  it('brings it back as the base has it, not as the variant had changed it', () => {
    const start = draftOf();
    start.lines[1] = { ...start.lines[1]!, quantityText: '70', prepNote: 'soft' };
    const back = bringBack('lines', 'butter', {
      draft: removeLine(start, 'butter'),
      follow: followOf({
        base: base(),
        baseDraft: draftOf(),
        initial: start,
        undone: new Set<string>(),
        live: [],
      }),
      order: ['oats', 'butter', 'sugar'],
    });
    expect(back.lines[1]).toMatchObject({ key: 'butter', quantityText: '100', prepNote: '' });
  });

  it('gives a step the variant changed what it used when the line was left out, portion too', () => {
    const left = editStep(draftOf(), 'stir', 'Stir well.');
    left.steps[1] = {
      ...left.steps[1]!,
      inputLineKeys: ['butter', 'sugar'],
      portions: { sugar: '1/3' },
    };
    const options = {
      follow: followOf({
        base: base(),
        baseDraft: draftOf(),
        initial: draftOf(),
        undone: new Set<string>(),
        live: [],
      }),
      order: ['oats', 'butter', 'sugar'],
      leftFrom: left,
    };
    const sugar = bringBack('lines', 'sugar', { ...options, draft: removeLine(left, 'sugar') });
    expect(step(sugar, 'stir').inputLineKeys).toEqual(['butter', 'sugar']);
    expect(step(sugar, 'stir').portions).toEqual({ sugar: '1/3' });
    // It had been unticked for the oats: they come back without it.
    const oats = bringBack('lines', 'oats', { ...options, draft: removeLine(left, 'oats') });
    expect(step(oats, 'stir').inputLineKeys).toEqual(['butter', 'sugar']);
  });

  it('brings a step back with those of its inputs that are still there', () => {
    const start = draftOf();
    const draft: RecipeDraft = removeLine(
      { ...start, steps: start.steps.filter((s) => s.key !== 'stir') },
      'butter',
    );
    const back = bringBack('steps', 'stir', {
      draft: { ...draft, steps: draft.steps.map((s) => ({ ...s, inputStepKeys: [] })) },
      follow: followOf({
        base: base(),
        baseDraft: draftOf(),
        initial: start,
        undone: new Set<string>(),
        live: [],
      }),
      order: ['heat', 'stir', 'bake'],
    });
    expect(keys(back.steps)).toEqual(['heat', 'stir', 'bake']);
    expect(step(back, 'stir').inputLineKeys).toEqual(['oats', 'sugar']);
    expect(step(back, 'bake').inputStepKeys).toEqual(['stir']);
    expect(diff({ draft: back }).operations).toEqual([{ op: 'remove_line', line_id: 'butter' }]);
  });
});

describe('undoing a change', () => {
  it('leaves no operation, where the stored one replaced the line', () => {
    const start = draftOf();
    start.lines[1] = { ...start.lines[1]!, quantityText: '70', known: undefined };
    const previous: Operation[] = [
      {
        op: 'replace_line',
        line_id: 'butter',
        line: { quantity_text: '70', unit: 'g', ingredient_id: 'i-butter' },
      },
    ];
    expect(diff({ draft: start, initial: start, previous }).operations).toEqual(previous);
    const undone = undoChange(
      'lines',
      'butter',
      start,
      followOf({
        base: base(),
        baseDraft: draftOf(),
        initial: start,
        undone: new Set<string>(),
        live: previous,
      }),
    );
    expect(undone.lines[1]).toEqual(draftOf().lines[1]);
    expect(
      diff({ draft: undone, initial: start, previous, undone: new Set(['butter']) }).operations,
    ).toEqual([]);
  });

  it('leaves none either where the stored one says what the base says now, or only rescales', () => {
    // The form then reads as the base does: only `undone` tells an undo from an untouched line.
    const same: Operation = {
      op: 'replace_line',
      line_id: 'butter',
      line: { quantity_text: '100', quantity: 100, unit: 'g', ingredient_id: 'i-butter' },
    };
    const half: Operation = { op: 'rescale_line', line_id: 'oats', factor: 0.5 };
    const previous = [same, half];
    expect(diff({ draft: draftOf(), previous }).operations).toEqual(previous);
    expect(diff({ draft: draftOf(), previous, undone: new Set(['butter']) }).operations).toEqual([
      half,
    ]);
    expect(
      diff({ draft: draftOf(), previous, undone: new Set(['butter', 'oats']) }).operations,
    ).toEqual([]);
  });

  it('gives a step the base’s text and inputs, without a line that is left out', () => {
    const draft = removeLine(editStep(draftOf(), 'stir', 'Stir well.'), 'sugar');
    const back = undoChange(
      'steps',
      'stir',
      draft,
      followOf({
        base: base(),
        baseDraft: draftOf(),
        initial: draftOf(),
        undone: new Set<string>(),
        live: [],
      }),
    );
    expect(step(back, 'stir')).toMatchObject({
      text: 'Stir.',
      inputLineKeys: ['oats', 'butter'],
      portions: {},
    });
    expect(diff({ draft: back }).operations).toEqual([{ op: 'remove_line', line_id: 'sugar' }]);
  });

  it('drops a stored time, and keeps the other one', () => {
    const previous: Operation[] = [{ op: 'set_meta', work_time_s: 600, total_time_s: 1800 }];
    const start = { ...draftOf(), workTime: '10', totalTime: '30' };
    const input = { initial: start, previous, undone: new Set(['work_time_s']) };
    expect(diff({ ...input, draft: { ...start, workTime: '15' } }).operations).toEqual([
      { op: 'set_meta', total_time_s: 1800 },
    ]);
  });

  it('drops a stored time that is the base’s now', () => {
    const previous: Operation[] = [{ op: 'set_meta', work_time_s: 900 }];
    expect(diff({ draft: draftOf(), previous }).operations).toEqual(previous);
    expect(
      diff({ draft: draftOf(), previous, undone: new Set(['work_time_s']) }).operations,
    ).toEqual([]);
  });
});

describe('countChanges', () => {
  it('counts changed, left-out and added rows, each once, and changed details', () => {
    const draft = removeLine(draftOf(), 'sugar'); // 1
    draft.lines[0] = { ...draft.lines[0]!, quantityText: '120' }; // 2
    draft.lines.push({ ...emptyLine(), item: { kind: 'ingredient', id: 'i-x', name: 'x' } }); // 3
    const edited = {
      ...editStep(draft, 'heat', 'Heat it.'), // 4
      workTime: '20', // 5
      servingsLow: '4', // 6: the servings are one detail, whichever end changed
      servingsHigh: '',
      tags: [
        // 7: the base's tag off, 8 and 9: two added
        { key: 'new-1', name: 'Vegan', kind: 'other' as const },
        { key: 'new-2', name: '', kind: 'other' as const },
      ],
    };
    const result = diff({ draft: edited, tagIds: new Map() });
    expect(countChanges(result, base(), edited, new Map())).toBe(9);
    // A row a change was pointed at counts once, whether edited too or not.
    expect(countChanges(result, base(), edited, new Map(), ['oats', 'bake'])).toBe(10);
    expect(metaChanges(result.operations)).toEqual(new Set(['work_time_s', 'servings_low']));
  });

  // The backend counts a variant's changes for its row on the recipe page: the same table there
  // (backend/tests/domain/test_patch.py) keeps the two numbers the same.
  it.each(table.cases)('agrees with the variant list: $name', (row) => {
    const recipe = recipeOut({
      tags: table.base.tags.map((id) => tagOut({ id, name: id })),
      lines: table.base.lines.map((id) => lineOut({ id, quantity_text: '100', quantity: 100 })),
      steps: table.base.steps.map((id) => stepOut({ id, text: 'Stir.' })),
    });
    // The variant as its editor opens it: its tags are the ones the patch leaves it with.
    const opened = draftFromRecipe({
      ...recipe,
      tags: row.tags.map((id) => tagOut({ id, name: id })),
    });
    const tagIds = new Map(row.tags.map((id) => [id, id]));
    const result = diffToOperations({
      base: recipe,
      initial: opened,
      draft: opened,
      previous: row.operations as Operation[],
      stale: new Set(row.stale),
      keep: [],
      tagIds,
      mintId: () => 'minted',
    });
    expect(countChanges(result, recipe, opened, tagIds)).toBe(row.count);
  });

  it('counts nothing for the base as it is', () => {
    expect(countChanges(diff({ draft: draftOf() }), base(), draftOf(), new Map())).toBe(0);
  });
});

describe('a row’s words', () => {
  const line = (fields: Parameters<typeof lineOut>[0]) =>
    draftFromRecipe(
      recipeOut({ lines: [lineOut({ quantity_text: '2', quantity: 2, ...fields })] }),
      new Map([['r2', 'Sponge']]),
    ).lines[0]!;

  it.each([
    [{ unit: 'g', ingredient_name: 'Butter', prep_note: 'melted' }, '2 g', 'Butter', 'melted'],
    [
      { unit: 'egg', item_size: 'l' as const, ingredient_name: 'Egg', optional: true },
      '2',
      'Egg',
      'large, optional',
    ],
    [{ quantity_text: null, quantity: null, ingredient_name: 'Salt' }, '', 'Salt', ''],
    [
      { unit: 'x', ingredient_id: null, sub_recipe_id: 'r2', sub_recipe_variant_id: 'v1' },
      '2 ×',
      'Sponge',
      'Chocolate',
    ],
  ])('a line %#', (fields, amount, name, note) => {
    const words = lineWords(line(fields), UNITS, new Map([['v1', 'Chocolate']]));
    expect(words).toEqual({ amount, name, note });
  });

  it('a step: its text, and its time and temperature', () => {
    const [plain, full] = draftFromRecipe(
      recipeOut({
        steps: [
          stepOut({ id: 'a', text: 'Stir.' }),
          stepOut({ id: 'b', duration_s: 1500, temperature: 160, temperature_unit: 'C' }),
        ],
      }),
    ).steps;
    expect(stepWords(plain!)).toEqual({ text: 'Stir.', facts: '' });
    expect(stepWords(full!)).toEqual({ text: 'Test step.', facts: '25 min · 160 °C' });
  });
});

describe('amountText', () => {
  it.each([
    [50, '50'],
    [0.5, '½'],
    [1.25, '1¼'],
    [1 / 3, '⅓'],
    [1.125, '1⅛'],
    [2.375, '2.3750'],
    [0.375, '0.375'],
    [33.300000000000004, '33.300000000000004'],
    [0.0000005, '0.0000005'],
  ])('writes %d as the server does', (value, text) => {
    expect(amountText(value)).toBe(text);
  });
});
