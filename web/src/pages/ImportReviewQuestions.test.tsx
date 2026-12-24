import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { Draft, DraftLine } from '../api/generated/recipeasy.schemas';
import { importJob } from '../test/builders';
import { fakeApi } from '../test/fakeApi';
import { editLine } from '../test/lines';
import { renderApp } from '../test/render';
import { UNITS } from '../test/units';

const INGREDIENTS = [
  { id: 'i-berry', name: 'Blueberries', aliases: [] },
  { id: 'i-sugar', name: 'Granulated sugar', aliases: [] },
  { id: 'i-corn', name: 'Cornflour', aliases: [] },
  { id: 'i-lemon', name: 'Lemon juice', aliases: [] },
  { id: 'i-butter', name: 'Butter', aliases: [] },
];
const TEXT =
  'Invented berry slump\n500 g zorbleberries\n300 g granulated sugar\n2–3 tbsp cornflour\nlemon juice\n80 g cold butter';

const read = (text: string, line: Partial<DraftLine>): DraftLine => ({
  text,
  confidence: { quantity: 'medium', unit: 'medium', name: 'medium', ingredient: 'medium' },
  ...line,
});

/** An invented slump typed in: an ingredient to pick, a range, a line with no amount, and a loose match. */
const slump = (): Draft => ({
  title: 'Invented berry slump',
  lines: [
    read('500 g zorbleberries', {
      quantity_text: '500 g',
      quantity: 500,
      unit: 'g',
      name: 'zorbleberries',
      new_ingredient_name: 'Zorbleberries',
      candidates: [{ ingredient_id: 'i-berry', score: 0.52 }],
      confidence: { quantity: 'medium', unit: 'medium', name: 'medium', ingredient: 'low' },
    }),
    read('300 g granulated sugar', {
      quantity_text: '300 g',
      quantity: 300,
      unit: 'g',
      name: 'granulated sugar',
      ingredient_id: 'i-sugar',
    }),
    read('2–3 tbsp cornflour', {
      quantity_text: '2–3 tbsp',
      quantity: 3,
      range_low: 2,
      unit: 'tbsp',
      name: 'cornflour',
      ingredient_id: 'i-corn',
    }),
    read('lemon juice', { name: 'lemon juice', ingredient_id: 'i-lemon', assumed: ['quantity'] }),
    read('80 g cold butter', {
      quantity_text: '80 g',
      quantity: 80,
      unit: 'g',
      name: 'cold butter',
      ingredient_id: 'i-butter',
    }),
  ],
  steps: [{ text: 'Bake it.', confidence: { text: 'medium' } }],
});

const job = (draft: Draft) =>
  importJob({
    id: 'j1',
    status: 'review',
    source_kind: 'text',
    original_url: '/api/imports/j1/original',
    media_type: 'text/plain',
    draft,
    updated_at: '2026-12-01T10:00:00Z',
  });

function open(draft = slump(), more: Parameters<typeof fakeApi>[0] = {}) {
  const calls = fakeApi({
    'GET /api/units': () => [200, UNITS],
    'GET /api/ingredients': () => [200, INGREDIENTS],
    'GET /api/recipes': () => [200, []],
    'GET /api/imports': () => [200, []],
    'GET /api/imports/j1': () => [200, job(draft)],
    'GET /api/imports/j1/text': () => [200, TEXT],
    'GET /api/quantity-text': () => [200, { quantity: null, problem: null }],
    'POST /api/quantity-checks': () => [
      200,
      { flour_g: null, checked: [], not_checked_reason: null, hints: [], unweighed: [] },
    ],
    'POST /api/imports/j1/save': () => [201, { id: 'r-new', warnings: [] }],
    'PUT /api/imports/j1/draft': (body) => [200, job(body as Draft)],
    'GET /api/recipes/r-new/view': () => [404, { detail: 'not in this test' }],
    ...more,
  });
  renderApp('/imports/j1');
  return calls;
}

const line = (n: number) => screen.getByRole('listitem', { name: `Ingredient ${n}` });
const button = (n: number, name: string | RegExp) => within(line(n)).getByRole('button', { name });
const needed = () =>
  within(screen.getByRole('region', { name: 'What needs you' })).getByRole('status').textContent;

describe('a review that asks only what it must (#376)', () => {
  it('sums up what needs the cook, each a link to its line, and marks a small guess with a dot', async () => {
    open();
    await screen.findByLabelText('Title');
    const summary = screen.getByRole('region', { name: 'What needs you' });
    expect(needed()).toBe('3 things need you');
    expect(
      within(summary)
        .getAllByRole('link')
        .map((link) => link.textContent),
    ).toEqual([
      '1 ingredient to pick: zorbleberries',
      '1 amount to check: Cornflour',
      '1 line with no amount: Lemon juice',
    ]);
    expect(summary).toHaveTextContent('Everything else was read as written; a dot marks');

    fireEvent.click(within(summary).getByRole('link', { name: /Cornflour/ }));
    expect(line(3)).toHaveFocus();
    expect(line(3)).toHaveTextContent(
      'The original says 2–3 tbsp cornflour. Read as 2–3 tbsp, and counted as 3.',
    );

    expect(within(line(2)).queryByRole('img')).toBeNull();
    expect(within(line(5)).getByRole('img')).toHaveAccessibleName(
      'Worth a look: Matched to “cold butter” in the original.',
    );
  });

  it('reaches zero as each is answered with one tap, keeping focus on the line', async () => {
    const calls = open();
    await screen.findByLabelText('Title');
    fireEvent.click(button(1, /^Blueberries/));
    expect(needed()).toBe('2 things need you');
    expect(button(1, 'Edit line 1: Blueberries')).toHaveFocus();
    fireEvent.click(button(3, 'Use 2'));
    expect(within(line(3)).getByText('2 tbsp')).toBeInTheDocument();
    expect(needed()).toBe('1 thing needs you');
    fireEvent.click(button(4, 'Keep as written'));
    expect(needed()).toBe('Nothing needs you');

    fireEvent.click(screen.getByRole('button', { name: 'Save recipe' }));
    await waitFor(() => expect(calls.some((c) => c.path === '/api/imports/j1/save')).toBe(true));
    const { lines } = calls.find((c) => c.path === '/api/imports/j1/save')!.body as {
      lines: object[];
    };
    expect(lines).toMatchObject([
      { quantity_text: '500 g', unit: 'g', ingredient_id: 'i-berry' },
      { quantity_text: '300 g', quantity: 300 },
      { quantity_text: '2 tbsp', unit: 'tbsp' },
      { quantity_text: null, unit: null, ingredient_id: 'i-lemon' },
      { quantity_text: '80 g', quantity: 80 },
    ]);
    // The 3 the range was counted as does not go with the 2 chosen.
    expect(lines[2]).not.toHaveProperty('quantity');
  });

  it('stores what was kept as it is, and asks nothing of it when it is opened again', async () => {
    const calls = open();
    await screen.findByLabelText('Title');
    fireEvent.click(button(3, 'Keep the range'));
    fireEvent.click(screen.getByRole('button', { name: 'Keep for later' }));
    await screen.findByText(/^Progress saved/);
    const sent = calls.find((c) => c.method === 'PUT')!.body as Draft;
    expect(sent.lines?.[2]).toMatchObject({
      quantity_text: '2–3 tbsp',
      quantity: 3,
      checked: ['quantity'],
    });
  });

  it('opens the line’s own inputs in the box, under the original, and puts them back when asked', async () => {
    open();
    await screen.findByLabelText('Title');
    fireEvent.click(button(3, 'Edit line 3: Cornflour'));
    const amount = within(line(3)).getByLabelText('Amount');
    expect(amount).toHaveFocus();
    const original = within(line(3)).getByRole('group', { name: 'The original' });
    expect(original).toHaveTextContent('300 g granulated sugar2–3 tbsp cornflourlemon juice');
    expect(original.querySelector('mark')).toHaveTextContent('2–3 tbsp cornflour');
    expect(within(line(3)).queryByRole('button', { name: 'Use 2' })).toBeNull();

    fireEvent.change(amount, { target: { value: '4 tbsp' } });
    // Answered by the edit: the box goes, and the input typed in keeps the focus.
    expect(needed()).toBe('2 things need you');
    expect(line(3)).not.toHaveTextContent('The original says');
    expect(within(line(3)).getByLabelText('Amount')).toBe(amount);
    expect(amount).toHaveFocus();

    fireEvent.click(button(3, 'Undo my changes'));
    expect(needed()).toBe('3 things need you');
    expect(button(3, 'Use 2')).toHaveFocus();

    fireEvent.change(within(editLine(3)).getByLabelText('Amount'), { target: { value: '4 tbsp' } });
    fireEvent.click(button(3, 'Done with line 3'));
    expect(within(line(3)).queryByLabelText('Amount')).toBeNull();
    expect(within(line(3)).getByText('4 tbsp')).toBeInTheDocument();
    expect(button(3, 'Edit line 3: Cornflour')).toHaveFocus();
  });

  it('keeps an amount typed while the ingredient named is still being created', async () => {
    let created = () => {};
    const waiting = new Promise<void>((resolve) => {
      created = resolve;
    });
    open(slump(), {
      'POST /api/ingredients': async () => {
        await waiting;
        return [201, { id: 'i-new', name: 'Zorbleberries', aliases: [] }];
      },
    });
    await screen.findByLabelText('Title');
    fireEvent.click(button(1, 'Create “Zorbleberries”'));
    fireEvent.change(within(editLine(1)).getByLabelText('Amount'), { target: { value: '450 g' } });
    created();
    await waitFor(() => expect(needed()).toBe('2 things need you'));
    expect(within(line(1)).getByLabelText('Amount')).toHaveValue('450 g');
  });

  it('drops the dot once the field it marks is edited', async () => {
    open();
    await screen.findByLabelText('Title');
    fireEvent.click(within(editLine(5)).getByRole('button', { name: /^Change the ingredient/ }));
    expect(within(line(5)).getByText('Matched to “cold butter” in the original.')).toBeVisible();
    fireEvent.change(within(line(5)).getByRole('combobox', { name: 'Ingredient' }), {
      target: { value: 'corn' },
    });
    fireEvent.click(await within(line(5)).findByRole('option', { name: 'Cornflour' }));
    fireEvent.click(button(5, 'Done with line 5'));
    expect(within(line(5)).queryByRole('img')).toBeNull();
  });

  it('opens an added line’s inputs at once, and closes them with Done', async () => {
    open();
    await screen.findByLabelText('Title');
    fireEvent.click(screen.getByRole('button', { name: 'Add ingredient' }));
    expect(within(line(6)).getByLabelText('Amount')).toHaveFocus();
    expect(needed()).toBe('3 things need you');
    fireEvent.click(button(6, 'Done with line 6'));
    expect(button(6, /^Edit line 6/)).toHaveFocus();
  });

  it('shows the original as a sheet, at the line worked on, and gives the focus back', async () => {
    open();
    await screen.findByLabelText('Title');
    fireEvent.focus(button(3, 'Use 2'));
    const opener = screen.getByRole('button', { name: 'Original' });
    opener.focus();
    fireEvent.click(opener);
    const sheet = screen.getByRole('dialog', { name: 'Original' });
    expect(within(sheet).getByRole('button', { name: 'Close' })).toHaveFocus();
    await waitFor(() =>
      expect(sheet.querySelector('mark')).toHaveTextContent('2–3 tbsp cornflour'),
    );
    // Round the dialog, never out of it: from its first control back to its last.
    fireEvent.keyDown(document.activeElement!, { key: 'Tab', shiftKey: true });
    expect(within(sheet).getByLabelText('The original’s text')).toHaveFocus();
    fireEvent.keyDown(document.activeElement!, { key: 'Tab' });
    expect(within(sheet).getByRole('button', { name: 'Close' })).toHaveFocus();
    fireEvent.keyDown(document.activeElement!, { key: 'Escape' });
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(opener).toHaveFocus();
  });

  it('shows imported text as text wherever it is named', async () => {
    const markup = '<img src=x onerror=alert(1)> flour';
    const { lines, ...rest } = slump();
    open({ ...rest, lines: [{ ...lines![0]!, text: markup, name: markup }] });
    await screen.findByLabelText('Title');
    expect(line(1)).toHaveTextContent(`${markup} matches nothing in your ingredients.`);
    editLine(1);
    expect(document.querySelector('.review-page img[src="x"]')).toBeNull();
  });
});
