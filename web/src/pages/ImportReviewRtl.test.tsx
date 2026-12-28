import { fireEvent, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { Draft, DraftLine } from '../api/generated/recipeasy.schemas';
import { importJob } from '../test/builders';
import { fakeApi } from '../test/fakeApi';
import { renderApp } from '../test/render';
import { UNITS } from '../test/units';

// An invented Hebrew cake, pasted in: each line of the original takes its own direction (#546).
const INGREDIENTS = [
  { id: 'i-flour', name: 'קמח', aliases: [] },
  { id: 'i-egg', name: 'ביצים', aliases: [] },
  { id: 'i-butter', name: 'חמאה', aliases: [] },
  { id: 'i-sugar', name: 'סוכר', aliases: [] },
];
const TEXT = 'עוגת זורבלים מומצאת\n200 גרם קמח\n3 ביצים\n100 גרם זורבלים\n50 גרם חמאה\n80 גרם סוכר';

const read = (text: string, line: Partial<DraftLine>): DraftLine => ({
  text,
  confidence: { quantity: 'high', unit: 'high', name: 'high', ingredient: 'high' },
  ...line,
});

const cake = (): Draft => ({
  title: 'עוגת זורבלים מומצאת',
  lines: [
    read('200 גרם קמח', {
      quantity_text: '200 גרם',
      quantity: 200,
      unit: 'g',
      name: 'קמח',
      ingredient_id: 'i-flour',
    }),
    read('3 ביצים', { quantity_text: '3', quantity: 3, name: 'ביצים', ingredient_id: 'i-egg' }),
    read('100 גרם זורבלים', {
      quantity_text: '100 גרם',
      quantity: 100,
      unit: 'g',
      name: 'זורבלים',
      new_ingredient_name: 'זורבלים',
      confidence: { quantity: 'high', unit: 'high', name: 'high', ingredient: 'low' },
    }),
    read('50 גרם חמאה', {
      quantity_text: '50 גרם',
      quantity: 50,
      unit: 'g',
      name: 'חמאה',
      ingredient_id: 'i-butter',
    }),
    read('80 גרם סוכר', {
      quantity_text: '80 גרם',
      quantity: 80,
      unit: 'g',
      name: 'סוכר',
      ingredient_id: 'i-sugar',
    }),
  ],
  steps: [
    {
      text: 'מפזרים מעל את השאר.',
      suggested_inputs: [{ lines: [3, 4], mention: 'השאר', confidence: 'low' }],
    },
  ],
});

function open() {
  fakeApi({
    'GET /api/units': () => [200, UNITS],
    'GET /api/ingredients': () => [200, INGREDIENTS],
    'GET /api/recipes': () => [200, []],
    'GET /api/imports': () => [200, []],
    'GET /api/imports/j1': () => [
      200,
      importJob({
        id: 'j1',
        status: 'review',
        source_kind: 'text',
        original_url: '/api/imports/j1/original',
        media_type: 'text/plain',
        draft: cake(),
        updated_at: '2026-12-01T10:00:00Z',
      }),
    ],
    'GET /api/imports/j1/text': () => [200, TEXT],
    'GET /api/quantity-text': () => [200, { quantity: null, problem: null }],
    'POST /api/quantity-checks': () => [
      200,
      { flour_g: null, checked: [], not_checked_reason: null, hints: [], unweighed: [] },
    ],
  });
  renderApp('/imports/j1');
}

const line = (n: number) => screen.getByRole('listitem', { name: `Ingredient ${n}` });

describe('Hebrew in the review’s English blocks (#546)', () => {
  it('gives each line of the original in a line’s card its own direction', async () => {
    open();
    await screen.findByLabelText('Title');
    fireEvent.click(within(line(2)).getByRole('button', { name: /^Edit line 2/ }));
    const original = within(line(2)).getByRole('group', { name: 'The original' });
    // Each line is its own block, so a Hebrew one sits on the right; the label stays as it is.
    const lines = [...original.children].filter(
      (child) => child.getAttribute('aria-hidden') === null,
    );
    expect(lines.map((child) => [child.textContent, child.getAttribute('dir')])).toEqual([
      ['200 גרם קמח', 'auto'],
      ['3 ביצים', 'auto'],
      ['100 גרם זורבלים', 'auto'],
    ]);
    expect(lines[1]!.querySelector('mark')).toHaveTextContent('3 ביצים');
  });

  it('keeps the line named in a question apart from the English words around it', async () => {
    open();
    await screen.findByLabelText('Title');
    const note = within(line(3)).getByText(/matches nothing in your ingredients/);
    const named = within(note).getByText('100 גרם זורבלים');
    // An element with a dir of its own is isolated from its sentence, as <bdi> is.
    expect(named).toHaveAttribute('dir', 'auto');
    // The name it proposes, between its quote marks: those stay in the button's English order.
    const create = within(line(3)).getByRole('button', { name: 'Create “זורבלים”…' });
    expect(create.querySelector('bdi')).toHaveTextContent(/^זורבלים$/);
    expect(create).toHaveTextContent(/^Create “זורבלים”…$/);
  });

  it('keeps the words a step’s choice is about apart from the question', async () => {
    open();
    await screen.findByLabelText('Title');
    const choices = screen.getByRole('list', { name: 'Choices for step 1' });
    const question = within(choices).getByText(/which one\?/);
    expect(question.querySelector('bdi')).toHaveTextContent(/^השאר$/);
    // Each line it may be: its name apart from the "+" before it.
    const use = within(choices).getAllByRole('button', { name: /^Use / });
    expect(use.map((button) => button.querySelector('bdi')?.textContent)).toEqual([
      '50 גרם חמאה',
      '80 גרם סוכר',
    ]);
    // Its label too keeps the words apart from the English around them.
    expect(use[0]).toHaveAccessibleName('Use 50 גרם חמאה for “\u2068השאר\u2069” in step 1');
  });
});
