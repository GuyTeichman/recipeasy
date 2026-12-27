import { describe, expect, it } from 'vitest';
import type { DraftLine, PastedLineOut } from '../api/generated/recipeasy.schemas';
import { emptyDraft, type LineDraft } from './draft';
import { addPasted, previewLines } from './pastedLines';

/** A line as the server reads it, the parts not given left as an import leaves them. */
function read(
  line: Partial<DraftLine> & { text: string },
  name: string | null = null,
  heading: string | null = null,
): PastedLineOut {
  return {
    line: {
      status: 'parsed',
      group_label: null,
      quantity_text: null,
      quantity: null,
      unit: null,
      item_size: null,
      name: null,
      ingredient_id: null,
      candidates: [],
      new_ingredient_name: null,
      optional: false,
      prep_note: null,
      confidence: {},
      amount_in_brackets: false,
      ...line,
    },
    ingredient_name: name,
    heading,
  };
}

const EGGS = read(
  {
    text: '3 eggs, beaten',
    quantity_text: '3',
    quantity: 3,
    name: 'eggs',
    ingredient_id: 'i-egg',
    prep_note: 'beaten',
  },
  'Egg',
);
const GLIMMER = read({
  text: '1 tsp glimmer extract',
  quantity_text: '1 tsp',
  quantity: 1,
  unit: 'us_tsp',
  name: 'glimmer extract',
  new_ingredient_name: 'Glimmer extract',
});
const HEADING = read({ text: 'For the icing:', status: 'unparsed' });

describe('previewLines', () => {
  it('makes each read line a form line, matched ones with their ingredient', () => {
    const [eggs, glimmer] = previewLines([EGGS, GLIMMER]);

    expect(eggs?.line).toEqual({
      key: eggs?.key,
      groupLabel: '',
      quantityText: '3',
      known: { quantityText: '3', quantity: 3, unit: null },
      unit: null,
      itemSize: null,
      item: { kind: 'ingredient', id: 'i-egg', name: 'Egg' },
      optional: false,
      prepNote: 'beaten',
    });
    expect(eggs?.unmatched).toBeNull();
    // Not in the catalogue: no ingredient, and its name as written, for the cook to choose or create.
    expect(glimmer?.line?.item).toBeNull();
    expect(glimmer?.line?.quantityText).toBe('1 tsp');
    expect(glimmer?.line?.unit).toBe('us_tsp');
    expect(glimmer?.unmatched).toBe('glimmer extract');
    expect(eggs?.key).not.toBe(glimmer?.key);
  });

  it('shows a kept bracketed amount in place of the text, as the import review does', () => {
    const [salt] = previewLines([
      read({
        text: '1/2 tsp (3g) salt',
        quantity_text: '1/2 tsp (3g)',
        quantity: 3,
        unit: 'g',
        name: 'salt',
        amount_in_brackets: true,
      }),
    ]);

    expect(salt?.line?.quantityText).toBe('3');
    expect(salt?.line?.known).toEqual({ quantityText: '3', quantity: 3, unit: 'g' });
  });

  it('has no form line for a line that could not be read', () => {
    const [heading] = previewLines([HEADING]);

    expect(heading?.line).toBeNull();
    expect(heading?.text).toBe('For the icing:');
  });
});

describe('headings', () => {
  it('shows a heading as one, with no form line', () => {
    const [icing] = previewLines([
      read({ text: 'For the icing:', status: 'unparsed' }, null, 'For the icing'),
    ]);

    expect(icing?.heading).toBe('For the icing');
    expect(icing?.line).toBeNull();
  });
});

describe('addPasted', () => {
  const flour: LineDraft = {
    key: 'l-flour',
    groupLabel: 'Sponge',
    quantityText: '200',
    unit: 'g',
    itemSize: null,
    item: { kind: 'ingredient', id: 'i-flour', name: 'Flour' },
    optional: false,
    prepNote: '',
  };

  it('adds the ticked lines after the last one, in its group', () => {
    const items = previewLines([EGGS, HEADING, GLIMMER]);
    const draft = { ...emptyDraft(), lines: [flour] };

    const next = addPasted(draft, items, new Set(items.map((item) => item.key)));

    expect(
      next.lines.map((line) => [line.quantityText, line.item?.name ?? null, line.groupLabel]),
    ).toEqual([
      ['200', 'Flour', 'Sponge'],
      ['3', 'Egg', 'Sponge'],
      ['1 tsp', null, 'Sponge'],
    ]);
    expect(next.lines[1]?.key).toBe(items[0]?.key);
  });

  it("puts the lines under a pasted heading in its group, those above it in the last line's", () => {
    const items = previewLines([
      EGGS,
      read({ text: 'For the icing:', status: 'unparsed' }, null, 'For the icing'),
      read({ ...GLIMMER.line, group_label: 'For the icing' }),
    ]);

    const next = addPasted(
      { ...emptyDraft(), lines: [flour] },
      items,
      new Set(items.map((item) => item.key)),
    );

    expect(next.lines.map((line) => [line.quantityText, line.groupLabel])).toEqual([
      ['200', 'Sponge'],
      ['3', 'Sponge'],
      ['1 tsp', 'For the icing'],
    ]);
  });

  it('leaves out a line that was unticked', () => {
    const items = previewLines([EGGS, GLIMMER]);

    const next = addPasted(emptyDraft(), items, new Set([items[1]!.key]));

    expect(next.lines.map((line) => [line.quantityText, line.groupLabel])).toEqual([['1 tsp', '']]);
  });
});
