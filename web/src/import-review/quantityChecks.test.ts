import { describe, expect, it } from 'vitest';
import type { QuantityCheckOut, QuantityHintOut } from '../api/generated/recipeasy.schemas';
import { emptyDraft, type LineDraft, type RecipeDraft } from '../recipe-form/draft';
import { UNITS } from '../test/units';
import {
  type CheckState,
  checkRequest,
  checkSummary,
  currentLines,
  dismissKey,
  hintText,
  openHints,
  percent,
  suggestionText,
  typicalText,
  unweighedLines,
} from './quantityChecks';

const line = (key: string, overrides: Partial<LineDraft> = {}): LineDraft => ({
  key,
  groupLabel: '',
  quantityText: '1',
  unit: 'us_tbsp',
  itemSize: null,
  item: { kind: 'ingredient', id: `i-${key}`, name: key },
  optional: false,
  prepNote: '',
  ...overrides,
});

const draftWith = (...lines: LineDraft[]): RecipeDraft => ({ ...emptyDraft(), lines });

/** 1 tbsp of soda in 250 g of flour: 13.796 g, 5.52 %; as 1 tsp 1.84 %. Worked by hand. */
const sodaHint = (overrides: Partial<QuantityHintOut> = {}): QuantityHintOut => ({
  keys: ['soda'],
  ingredient_id: 'i-soda',
  share: 0.05518,
  typical_low: 0.009,
  typical_high: 0.018,
  source: '¼–½ tsp per cup of flour',
  suggestion: { quantity: 1, unit: 'us_tsp', share: 0.01839 },
  ...overrides,
});

const result = (overrides: Partial<QuantityCheckOut> = {}): QuantityCheckOut => ({
  flour_g: 250,
  checked: ['soda'],
  not_checked_reason: null,
  hints: [sodaHint()],
  unweighed: [],
  ...overrides,
});

describe('checkRequest', () => {
  it('sends ingredient lines, with the import’s number only while its text is unchanged', () => {
    const draft = {
      ...draftWith(
        line('flour', {
          quantityText: '2 cups',
          unit: 'us_cup',
          known: { quantityText: '2 cups', quantity: 2 },
        }),
        line('soda', { quantityText: '1/3', known: { quantityText: '1', quantity: 1 } }),
        line('free', { item: null }),
        line('sub', { item: { kind: 'recipe', id: 'r1', name: 'Dough' } }),
        line('pinch', { quantityText: '  ', unit: null }),
      ),
      region: 'us' as const,
    };
    expect(checkRequest(draft)).toEqual({
      region: 'us',
      lines: [
        {
          key: 'flour',
          ingredient_id: 'i-flour',
          quantity: 2,
          quantity_text: '2 cups',
          unit: 'us_cup',
          item_size: null,
        },
        // Retyped: the server reads "1/3" as saving would.
        {
          key: 'soda',
          ingredient_id: 'i-soda',
          quantity: null,
          quantity_text: '1/3',
          unit: 'us_tbsp',
          item_size: null,
        },
        {
          key: 'pinch',
          ingredient_id: 'i-pinch',
          quantity: null,
          quantity_text: null,
          unit: null,
          item_size: null,
        },
      ],
    });
  });
});

describe('the hint’s words', () => {
  it('gives shares as percentages', () => {
    expect(percent(0.05518)).toBe('5.5 %');
    expect(percent(0.8835)).toBe('88 %');
    expect(percent(0.03)).toBe('3 %');
    expect(percent(0.009)).toBe('0.9 %');
  });

  it('says what was measured and what is typical', () => {
    expect(typicalText(sodaHint())).toBe('0.9–1.8 %');
    expect(typicalText(sodaHint({ typical_low: null, typical_high: 0.025 }))).toBe('up to 2.5 %');
    expect(hintText(sodaHint(), 'Baking soda')).toBe(
      'Baking soda here is 5.5 % of the flour weight; recipes usually use 0.9–1.8 %.',
    );
  });

  it('asks about every amount it names when the flour may be what is wrong', () => {
    // 1 tsp baking powder (4.60 g) beside 2 tsp flour (5.21 g): 88 %.
    const hint = sodaHint({ keys: ['bp', 'flour'], share: 0.8835, suggestion: null });
    expect(hintText(hint, 'Baking powder')).toBe(
      'Baking powder is 88 % of the flour weight. Check these amounts.',
    );
  });

  it('asks about the likely slip as a question, naming the unit as a sentence would', () => {
    expect(suggestionText(sodaHint(), UNITS)).toBe('Did the source mean 1 tsp?');
    const half = sodaHint({ suggestion: { quantity: 1.5, unit: 'us_tbsp', share: 0.02 } });
    expect(suggestionText(half, UNITS)).toBe('Did the source mean 1½ tbsp?');
    const israeli = sodaHint({ suggestion: { quantity: 1, unit: 'il_tsp', share: 0.0187 } });
    expect(
      suggestionText(israeli, [
        { name: 'il_tsp', label: 'tsp (5 ml)', system: 'il', dimension: 'volume', aliases: [] },
      ]),
    ).toBe('Did the source mean 1 tsp (5 ml)?');
    expect(suggestionText(sodaHint({ suggestion: null }), UNITS)).toBeNull();
  });
});

describe('openHints, unweighedLines and checkSummary', () => {
  const draft = draftWith(line('flour'), line('soda'));
  /** The answer to the check of `asked`: a check of the draft as it was then. */
  const answered = (asked: RecipeDraft, overrides: Partial<QuantityCheckOut> = {}): CheckState => ({
    sent: checkRequest(asked),
    result: result(overrides),
  });

  it('counts the amounts to check', () => {
    const open = openHints(answered(draft), draft, new Set());
    expect(open).toHaveLength(1);
    expect(checkSummary(result(), open)).toBe('1 amount to check.');
    const two = answered(draft, { hints: [sodaHint(), sodaHint({ keys: ['flour'] })] });
    expect(checkSummary(two.result, openHints(two, draft, new Set()))).toBe('2 amounts to check.');
  });

  it('drops a hint whose line is gone, or has changed since it was judged', () => {
    expect(openHints(answered(draft), draftWith(line('flour')), new Set())).toEqual([]);
    const retyped = draftWith(line('flour'), line('soda', { quantityText: '1/3' }));
    expect(openHints(answered(draft), retyped, new Set())).toEqual([]);
    expect(checkSummary(result(), [])).toBeNull();
  });

  it('keeps a dismissal to the amount the cook vouched for', () => {
    const state = answered(draft);
    const dismissed = new Set([dismissKey(sodaHint(), currentLines(draft))]);
    expect(openHints(state, draft, dismissed)).toEqual([]);
    // Retyped to 2 and judged again: still a hint, and not the one dismissed.
    const twice = draftWith(line('flour'), line('soda', { quantityText: '2' }));
    expect(openHints(answered(twice), twice, dismissed)).toHaveLength(1);
  });

  it('names the amounts it could not weigh', () => {
    const state = answered(draft, { hints: [], unweighed: ['soda'] });
    expect(unweighedLines(state, draft)).toEqual(['soda']);
    expect(checkSummary(state.result, [], 1)).toBe('1 amount not checked: its weight is unknown.');
    expect(checkSummary(result(), openHints(answered(draft), draft, new Set()), 2)).toBe(
      '1 amount to check. 2 amounts not checked: their weight is unknown.',
    );
    expect(
      unweighedLines(state, draftWith(line('flour'), line('soda', { unit: 'us_tsp' }))),
    ).toEqual([]);
  });

  it('says when nothing was checked, never that the amounts look fine', () => {
    const none = result({ flour_g: null, checked: [], hints: [], not_checked_reason: 'no_flour' });
    expect(checkSummary(none, [])).toBe('Amounts not checked: no flour weight.');
    const unknown = { ...none, not_checked_reason: 'flour_weight_unknown' as const };
    expect(checkSummary(unknown, [])).toBe(
      'Amounts not checked: the flour’s weight is unknown (its unit or density is missing).',
    );
    expect(checkSummary(null, [])).toBeNull();
  });
});
