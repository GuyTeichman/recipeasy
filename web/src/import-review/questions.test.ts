import { describe, expect, it } from 'vitest';
import type { Draft, DraftLine, QuantityHintOut } from '../api/generated/recipeasy.schemas';
import type { LineDraft, RecipeDraft } from '../recipe-form/draft';
import {
  assumedMeasures,
  fieldQuestions,
  guessedFields,
  lineGuesses,
  lineQuestions,
  neighbours,
  openThings,
  rangeEnd,
  readAs,
  readBy,
  unlikeRead,
} from './questions';
import { reviewFromImport } from './review';
import { UNITS } from '../test/units';

const NAMES = new Map([
  ['i-sugar', 'Granulated sugar'],
  ['i-flour', 'Cornflour'],
  ['i-egg', 'Egg'],
  ['i-milk', 'Milk'],
  ['i-nuts', 'Walnuts'],
]);
const KNOWN = new Map(
  [...NAMES].map(([id, name]) => [
    id,
    { name, aliases: id === 'i-flour' ? ['cornstarch'] : [], plural_name: null },
  ]),
);
const NONE: ReadonlySet<string> = new Set();

/** A line as loose text or a model leaves it: every part read is at most medium. */
const capped = (line: Partial<DraftLine> & { text: string }): DraftLine => ({
  confidence: { quantity: 'medium', unit: 'medium', name: 'medium', ingredient: 'medium' },
  ...line,
});

function setUp(lines: DraftLine[], rest: Partial<Draft> = {}) {
  const { draft, review } = reviewFromImport({ title: 'Test slump', ...rest, lines }, NAMES);
  const facts = { review, initial: draft, checked: NONE, hints: [], known: KNOWN };
  return { draft, review, facts };
}
const kinds = (facts: Parameters<typeof lineQuestions>[1], line: LineDraft) =>
  lineQuestions(line, facts).map((question) => question.kind);
const withLine = (draft: RecipeDraft, line: LineDraft): RecipeDraft => ({
  ...draft,
  lines: draft.lines.map((other) => (other.key === line.key ? line : other)),
});

const SUGAR = capped({
  text: '300 g granulated sugar',
  quantity_text: '300 g',
  quantity: 300,
  unit: 'g',
  name: 'granulated sugar',
  ingredient_id: 'i-sugar',
});
const CORNFLOUR = capped({
  text: '2–3 tbsp cornflour',
  quantity_text: '2–3 tbsp',
  quantity: 3,
  range_low: 2,
  unit: 'tbsp',
  name: 'cornflour',
  ingredient_id: 'i-flour',
});
const ZORBLE = capped({
  text: '500 g zorbleberries',
  quantity_text: '500 g',
  quantity: 500,
  unit: 'g',
  name: 'zorbleberries',
  new_ingredient_name: 'Zorbleberries',
  confidence: { quantity: 'medium', unit: 'medium', name: 'medium', ingredient: 'low' },
});
const MILK = capped({
  text: 'milk, half a glass',
  name: 'milk',
  ingredient_id: 'i-milk',
  assumed: ['quantity'],
});

describe('the questions of an imported line (#376)', () => {
  it('asks nothing of a line read as written, however low loose text caps it', () => {
    const { draft, facts } = setUp([SUGAR]);
    expect(kinds(facts, draft.lines[0]!)).toEqual([]);
    expect(lineGuesses(draft.lines[0]!, facts)).toEqual([]);
  });

  it('asks which ingredient, whether the range stands, and of a line with no amount', () => {
    const { draft, facts } = setUp([ZORBLE, CORNFLOUR, MILK]);
    expect(draft.lines.map((line) => kinds(facts, line))).toEqual([
      ['ingredient'],
      ['range'],
      ['no-amount'],
    ]);
  });

  it('asks nothing of a line that says no amount: nothing was missed', () => {
    const { draft, facts } = setUp([
      { ...MILK, text: 'milk', assumed: [], confidence: { quantity: 'medium', name: 'medium' } },
    ]);
    expect(kinds(facts, draft.lines[0]!)).toEqual([]);
  });

  it('is answered by changing the field, or by keeping it as it is', () => {
    const { draft, facts } = setUp([ZORBLE, CORNFLOUR, MILK]);
    const [zorble, cornflour, milk] = draft.lines as [LineDraft, LineDraft, LineDraft];
    const picked = {
      ...zorble,
      item: { kind: 'ingredient' as const, id: 'i-sugar', name: 'Granulated sugar' },
    };
    expect(kinds(facts, picked)).toEqual([]);
    expect(kinds(facts, { ...cornflour, quantityText: '2 tbsp' })).toEqual([]);
    const kept = { ...facts, checked: new Set([`lines.${milk.key}.quantity_text`]) };
    expect(kinds(kept, milk)).toEqual([]);
  });

  it('asks nothing again of what an earlier visit settled', () => {
    const { draft, facts } = setUp([
      { ...CORNFLOUR, checked: ['quantity'] },
      { ...MILK, checked: ['quantity'] },
    ]);
    expect(draft.lines.map((line) => kinds(facts, line))).toEqual([[], []]);
  });

  it('asks one thing of a line not read at all, then what is still missing', () => {
    const { draft, facts } = setUp([{ text: '1 cup plus 2 tbsp of oats', status: 'unparsed' }]);
    const line = draft.lines[0]!;
    expect(kinds(facts, line)).toEqual(['line']);
    const picked = { ...line, item: { kind: 'ingredient' as const, id: 'i-egg', name: 'Egg' } };
    expect(kinds(facts, picked)).toEqual(['unread']);
    expect(kinds(facts, { ...line, quantityText: '1' })).toEqual(['ingredient']);
  });

  it('asks once of a line a model was unsure of, showing what it read', () => {
    const { draft, facts } = setUp([
      {
        ...CORNFLOUR,
        confidence: { quantity: 'low', unit: 'low', name: 'low', ingredient: 'low' },
      },
    ]);
    const line = draft.lines[0]!;
    const [question, ...others] = lineQuestions(line, facts);
    // The range is part of what is shown and vouched for: not a second question.
    expect(others).toEqual([]);
    expect(question).toMatchObject({
      kind: 'unsure',
      paths: ['quantity_text', 'unit', 'item'].map((field) => `lines.${line.key}.${field}`),
    });
  });

  it('asks of each part written and not read by itself: one answer never vouches for two', () => {
    const { draft, facts } = setUp([
      {
        text: '1,000 large g sugar',
        quantity_text: '1,000 g',
        name: 'sugar',
        ingredient_id: 'i-sugar',
        confidence: { quantity: 'low', unit: 'low' },
      },
    ]);
    expect(lineQuestions(draft.lines[0]!, facts).map((question) => question.paths)).toEqual([
      [`lines.${draft.lines[0]!.key}.quantity_text`],
      [`lines.${draft.lines[0]!.key}.unit`],
    ]);
  });

  it('asks of an unusual amount', () => {
    const { draft, facts } = setUp([SUGAR]);
    const hint = { keys: [draft.lines[0]!.key] } as QuantityHintOut;
    expect(kinds({ ...facts, hints: [hint] }, draft.lines[0]!)).toEqual(['unusual']);
  });

  it('asks nothing of a line the cook adds', () => {
    const { draft, facts } = setUp([SUGAR]);
    expect(kinds(facts, { ...draft.lines[0]!, key: 'added', item: null })).toEqual([]);
  });
});

describe('the small guesses of an imported line (#376)', () => {
  const guesses = (line: DraftLine) => {
    const { draft, facts } = setUp([line]);
    return lineGuesses(draft.lines[0]!, facts).map((guess) => guess.path.split('.')[2]);
  };
  const eggs = capped({
    text: '3 eggs, beaten',
    quantity_text: '3',
    quantity: 3,
    name: 'eggs',
    prep_note: 'beaten',
    ingredient_id: 'i-egg',
    assumed: ['unit', 'name'],
  });

  it('marks a one-letter spoon, and says whose cup once for the recipe instead', () => {
    const honey = { ...SUGAR, text: '2 T sugar', quantity_text: '2 T', assumed: ['unit' as const] };
    expect(guesses({ ...honey, unit: 'us_tbsp', name: 'granulated sugar' })).toEqual(['unit']);
    const cup = { ...MILK, text: '1 cup milk', quantity_text: '1 cup', quantity: 1 };
    const cups = [{ ...cup, unit: 'us_cup', assumed: ['unit' as const] }];
    expect(guesses(cups[0]!)).toEqual([]);
    const { draft, facts } = setUp(cups);
    expect(assumedMeasures(draft, facts)).toEqual(['us_cup']);
    // Another unit, and the assumption is no longer made.
    const other = withLine(draft, { ...draft.lines[0]!, unit: 'ml' });
    expect(assumedMeasures(other, facts)).toEqual([]);
  });

  it('marks a bare count only when its words are not wholly an ingredient’s name', () => {
    expect(guesses(eggs)).toEqual([]);
    expect(guesses({ ...eggs, text: '3 eggs or egg whites' })).toEqual(['item']);
    expect(guesses({ ...eggs, text: '3 glugs milk', name: 'glugs milk' })).toEqual(['item']);
    // Another ingredient picked, what the count is of is still a guess.
    const { draft, facts } = setUp([{ ...eggs, text: '3 glugs milk', name: 'glugs milk' }]);
    const item = { kind: 'ingredient' as const, id: 'i-milk', name: 'Milk' };
    const [guess, ...others] = lineGuesses({ ...draft.lines[0]!, item }, facts);
    expect([guess?.path, others]).toEqual([`lines.${draft.lines[0]!.key}.unit`, []]);
  });

  it('marks a match by another name than the ingredient answers to', () => {
    const nuts = { ...SUGAR, text: '300 g chopped walnuts', name: 'chopped walnuts' };
    expect(guesses({ ...nuts, ingredient_id: 'i-nuts' })).toEqual(['item']);
    expect(guesses({ ...nuts, name: 'walnut', ingredient_id: 'i-nuts' })).toEqual([]);
    expect(guesses({ ...nuts, name: 'Cornstarch', ingredient_id: 'i-flour' })).toEqual([]);
  });

  it('marks nothing the cook has changed', () => {
    const { draft, facts } = setUp([
      { ...SUGAR, text: '300 g caster sugar', name: 'caster sugar' },
    ]);
    const line = draft.lines[0]!;
    expect(lineGuesses(line, facts)).toHaveLength(1);
    const changed = {
      ...line,
      item: { kind: 'ingredient' as const, id: 'i-milk', name: 'Milk' },
    };
    expect(lineGuesses(changed, facts)).toEqual([]);
  });
});

describe('what is asked and guessed beside the lines (#376)', () => {
  it('asks of each other field written and not read', () => {
    const { draft, facts } = setUp([], {
      yield_unit: null,
      confidence: { yield_unit: 'low', work_time_s: 'medium' },
      steps: [{ text: 'Bake.', confidence: { text: 'medium', duration_s: 'low' } }],
    });
    const step = draft.steps[0]!.key;
    expect(fieldQuestions(draft, facts)).toEqual(['yield_unit', `steps.${step}.duration_s`]);
    // A page's own reading: medium there is a guess. The text of a step never is one.
    expect(guessedFields(draft, facts, false)).toEqual(['work_time_s']);
    // A model's draft is medium throughout, so it singles nothing out.
    expect(guessedFields(draft, facts, true)).toEqual([]);
  });

  it('tells who read a draft: a model, rules over loose text, or the page’s own recipe data', () => {
    const line: DraftLine = { text: '200 g flour', name: 'flour', confidence: {} };
    const data: Draft = { title: 'x', confidence: { work_time_s: 'medium' }, lines: [line] };
    const typed: Draft = { title: 'x', confidence: { title: 'medium' }, lines: [SUGAR] };
    // A page's text, which gave no title and no step: its lines alone say how it was read.
    const untitled: Draft = { title: null, confidence: {}, lines: [SUGAR, CORNFLOUR] };
    const by = (
      source_kind: 'url' | 'file' | 'text',
      draft: Draft,
      model_outcome: Parameters<typeof readBy>[0]['model_outcome'] = null,
      read_by: Parameters<typeof readBy>[0]['read_by'] = null,
    ) => readBy({ source_kind, draft, model_outcome, read_by });
    expect(by('url', data)).toBe('data');
    expect(by('text', typed)).toBe('rules');
    expect(by('url', typed)).toBe('rules');
    expect(by('url', untitled)).toBe('rules');
    expect(by('url', { ...untitled, lines: [], steps: [{ text: 'Mix.', confidence: { text: 'medium' } }] })).toBe('rules'); // prettier-ignore
    expect(by('file', typed, 'ok')).toBe('model');
    // A reading that failed left what was there: a model's earlier draft or the rules', no telling which.
    expect(by('text', typed, 'refused')).toBe('before');
    expect(by('file', typed, 'truncated')).toBe('before');
    expect(by('url', data, 'refused')).toBe('data');
    // Unless the import says a model read it (#462): then it is no page's data, whatever the cook changed since.
    expect(
      by('url', data, 'refused', { provider: 'ollama', model: 'llava', translated_by: [] }),
    ).toBe('before');
  });
});

describe('what a line was read as (#376)', () => {
  const eggs: DraftLine = {
    text: '2 large eggs, beaten (optional)',
    quantity_text: '2',
    quantity: 2,
    item_size: 'l',
    name: 'eggs',
    prep_note: 'beaten',
    optional: true,
    ingredient_id: 'i-egg',
  };

  it('says every part, so that one tap vouches for nothing unseen', () => {
    const { draft } = setUp([eggs]);
    expect(readAs(draft.lines[0]!, UNITS)).toEqual(['2 Egg', 'large', 'beaten', 'optional']);
  });

  it('says the unit beside an amount whose own words may mean another', () => {
    const read = (quantity_text: string, unit: string) => {
      const { draft } = setUp([{ ...SUGAR, quantity_text, quantity: 2, unit }]);
      return readAs(draft.lines[0]!, UNITS);
    };
    expect(read('2 cups (500 ml)', 'ml')).toEqual(['2 cups (500 ml) Granulated sugar', 'unit: ml']);
    expect(read('2 T', 'g')).toEqual(['2 T Granulated sugar', 'unit: g']);
    // Said already: written so, or beside a bare number.
    expect(read('2 cups', 'us_cup')).toEqual(['2 cups Granulated sugar']);
    expect(read('2 jars', 'jars')).toEqual(['2 jars Granulated sugar']);
    expect(read('2', 'ml')).toEqual(['2 ml Granulated sugar']);
  });

  it('tells a line changed or answered from one as the import read it', () => {
    const { draft, facts } = setUp([eggs]);
    const line = draft.lines[0]!;
    expect(unlikeRead(line, facts)).toBe(false);
    // Moving it is not a change of what was read.
    expect(unlikeRead({ ...line, groupLabel: 'Topping' }, facts)).toBe(false);
    const item = { kind: 'ingredient' as const, id: 'i-milk', name: 'Milk' };
    const changes = [
      { quantityText: '3' },
      { unit: 'g' },
      { itemSize: null },
      { item },
      { optional: false },
      { prepNote: '' },
    ];
    expect(changes.filter((change) => !unlikeRead({ ...line, ...change }, facts))).toEqual([]);
    const checked = new Set([`lines.${line.key}.quantity_text`]);
    expect(unlikeRead(line, { ...facts, checked })).toBe(true);
    expect(unlikeRead(line, { ...facts, checked: new Set(['lines.other.unit']) })).toBe(false);
  });
});

describe('the summary of what needs the cook (#376)', () => {
  it('counts each question once, grouped, each by the line it is on', () => {
    const { draft, facts } = setUp([ZORBLE, SUGAR, CORNFLOUR, MILK], {
      confidence: { yield_unit: 'low' },
    });
    const [zorble, sugar, cornflour, milk] = draft.lines.map((line) => line.key);
    // One hint on two lines is one thing to look at.
    const hint = { keys: [sugar, cornflour] } as QuantityHintOut;
    const things = openThings(draft, { ...facts, hints: [hint] }, ['yield_unit']);
    expect(things).toEqual([
      {
        what: 'ingredient to pick',
        count: 1,
        items: [{ path: `lines.${zorble}`, name: 'zorbleberries' }],
      },
      {
        what: 'amount to check',
        count: 2, // the hint, and the cornflour's range
        items: [
          { path: `lines.${sugar}`, name: 'Granulated sugar' },
          { path: `lines.${cornflour}`, name: 'Cornflour' },
        ],
      },
      {
        what: 'line with an unread amount',
        count: 1,
        items: [{ path: `lines.${milk}`, name: 'Milk' }],
      },
      { what: 'field to check', count: 1, items: [{ path: 'yield_unit', name: 'yield unit' }] },
    ]);
  });

  it('names a line’s neighbours as the original writes them', () => {
    const { draft, review } = setUp([ZORBLE, SUGAR, CORNFLOUR]);
    const [first, second] = draft.lines.map((line) => line.key);
    expect(neighbours(review, second!)).toEqual([
      '500 g zorbleberries',
      '300 g granulated sugar',
      '2–3 tbsp cornflour',
    ]);
    expect(neighbours(review, first!)).toEqual([
      null,
      '500 g zorbleberries',
      '300 g granulated sugar',
    ]);
  });
});

describe('one end of a range', () => {
  it.each([
    ['2–3 tbsp', 2, '2 tbsp'],
    ['1/2 to 1 cup', 0.5, '½ cup'],
    ['1/3-2/3 cup', 1 / 3, '⅓ cup'],
    ['1-2', 1, '1'],
    ['1½–3 cups', 1.5, '1½ cups'],
    ['250g-300g', 250, '250 g'],
    // What follows the unit is about the whole range: the number alone, in the line's unit.
    ['1-2 cups (240-480 ml)', 1, '1'],
    ['0.25-1.4 kg', 1.4, '1.4 kg'],
  ])('of "%s" is %d: "%s"', (text, end, expected) => {
    expect(rangeEnd(text, end)).toBe(expected);
  });
});

it('keeps a Hebrew name apart from the English words of its guess (#546)', () => {
  // An invented line, matched to walnuts by another name than theirs.
  const { draft, facts } = setUp([
    { ...SUGAR, text: '300 גרם אגוזים קצוצים', name: 'אגוזים קצוצים', ingredient_id: 'i-nuts' },
  ]);
  expect(lineGuesses(draft.lines[0]!, facts).map((guess) => guess.text)).toEqual([
    'Matched to “\u2068אגוזים קצוצים\u2069” in the original.',
  ]);
});
