import { describe, expect, it } from 'vitest';
import type { VariantOut } from '../api/generated/recipeasy.schemas';
import { alsoGivenBack, detailTexts, givenBack, ownValue } from './baseChanges';

type Ops = VariantOut['operations'];

// An invented sponge's cupcake variant: a removed line, its own notes and tin, its own yields, a time.
const cupcakeOps: Ops = [
  { op: 'remove_line', line_id: 'l-jam' },
  {
    op: 'set_meta',
    work_time_s: 1200,
    notes: 'Bake 18 minutes.',
    tin_size: 'muffin tin',
    yield_quantity: 24,
    yield_unit: 'cupcakes',
    yield_label: null,
    extra_yields: [{ quantity: 1.5, unit: 'kg', note: 'batter', tin: null }],
    base_was: {
      notes: 'Cool in the tin.',
      tin_size: '20 cm round',
      main_yield: { quantity: 2, unit: 'layers', label: null },
      extra_yields: [],
    },
  },
  { op: 'add_tag', tag_id: 't-party' },
];

describe('ownValue', () => {
  it('reads what the variant sets for itself, the last set_meta winning', () => {
    const ops: Ops = [
      { op: 'set_meta', notes: 'First.' },
      { op: 'set_meta', notes: 'Second.', description: null },
    ];
    expect(ownValue(ops, 'notes')).toBe('Second.');
    // Cleared: the variant's own value is "none".
    expect(ownValue(ops, 'description')).toBeNull();
    expect(ownValue(ops, 'tin_size')).toBeUndefined();
  });

  it('reads the yield group and the extra yields', () => {
    expect(ownValue(cupcakeOps, 'main_yield')).toEqual({
      quantity: 24,
      unit: 'cupcakes',
      label: null,
    });
    expect(ownValue(cupcakeOps, 'extra_yields')).toEqual([
      { quantity: 1.5, unit: 'kg', note: 'batter', tin: null },
    ]);
  });
});

describe('detailTexts', () => {
  it('shows a text as it is, and none as an empty list', () => {
    expect(detailTexts('Cool on a rack.')).toEqual(['Cool on a rack.']);
    expect(detailTexts(null)).toEqual([]);
  });

  it('shows a main yield as its amount and unit, else its label', () => {
    expect(detailTexts({ quantity: 24, unit: 'cupcakes', label: null })).toEqual(['24 cupcakes']);
    expect(detailTexts({ quantity: 2.5, unit: 'loaves', label: null })).toEqual(['2.5 loaves']);
    expect(detailTexts({ quantity: null, unit: null, label: 'one big tray' })).toEqual([
      'one big tray',
    ]);
    expect(detailTexts({ quantity: null, unit: null, label: null })).toEqual([]);
  });

  it('shows each extra yield on its own, with its note and tin beside it', () => {
    expect(
      detailTexts([
        { quantity: 1.25, unit: 'l', note: 'to fill', tin: 'loaf tin' },
        { quantity: 30, unit: 'cupcakes' },
      ]),
    ).toEqual(['1.25 l (to fill; loaf tin)', '30 cupcakes']);
    expect(detailTexts([])).toEqual([]);
  });
});

describe('givenBack', () => {
  it('drops only that detail, keeping every other operation and field as stored', () => {
    expect(givenBack(cupcakeOps, 'notes')).toEqual([
      { op: 'remove_line', line_id: 'l-jam' },
      {
        op: 'set_meta',
        work_time_s: 1200,
        tin_size: 'muffin tin',
        yield_quantity: 24,
        yield_unit: 'cupcakes',
        yield_label: null,
        extra_yields: [{ quantity: 1.5, unit: 'kg', note: 'batter', tin: null }],
        base_was: {
          tin_size: '20 cm round',
          main_yield: { quantity: 2, unit: 'layers', label: null },
          extra_yields: [],
        },
      },
      { op: 'add_tag', tag_id: 't-party' },
    ]);
  });

  it('gives the yields back together: a variant’s own main yield needs its own extra yields', () => {
    const expected: Ops = [
      { op: 'remove_line', line_id: 'l-jam' },
      {
        op: 'set_meta',
        work_time_s: 1200,
        notes: 'Bake 18 minutes.',
        tin_size: 'muffin tin',
        base_was: { notes: 'Cool in the tin.', tin_size: '20 cm round' },
      },
      { op: 'add_tag', tag_id: 't-party' },
    ];
    expect(givenBack(cupcakeOps, 'main_yield')).toEqual(expected);
    expect(givenBack(cupcakeOps, 'extra_yields')).toEqual(expected);
    expect(alsoGivenBack(cupcakeOps, 'main_yield')).toBe('extra_yields');
    expect(alsoGivenBack(cupcakeOps, 'extra_yields')).toBe('main_yield');
  });

  it('gives back extra yields set alone without touching the base’s main yield', () => {
    const ops: Ops = [
      { op: 'set_meta', extra_yields: [{ quantity: 900, unit: 'g' }], complexity: 3 },
    ];
    expect(givenBack(ops, 'extra_yields')).toEqual([{ op: 'set_meta', complexity: 3 }]);
    expect(alsoGivenBack(ops, 'extra_yields')).toBeNull();
    expect(alsoGivenBack(cupcakeOps, 'notes')).toBeNull();
  });

  it('drops a set_meta left with nothing to set, and the detail from every set_meta setting it', () => {
    const ops: Ops = [
      { op: 'set_meta', notes: 'First.', base_was: { notes: null } },
      { op: 'remove_step', step_id: 's-1' },
      { op: 'set_meta', notes: 'Second.', total_time_s: 600, base_was: { notes: 'Base.' } },
    ];
    expect(givenBack(ops, 'notes')).toEqual([
      { op: 'remove_step', step_id: 's-1' },
      { op: 'set_meta', total_time_s: 600 },
    ]);
  });
});
