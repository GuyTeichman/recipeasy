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
  'Invented berry slump\n500 g zorbleberries\n300 g granulated sugar\n2–3 tbsp cornflour\nlemon juice, half a cup\n80 g cold butter';

const read = (text: string, line: Partial<DraftLine>): DraftLine => ({
  text,
  confidence: { quantity: 'medium', unit: 'medium', name: 'medium', ingredient: 'medium' },
  ...line,
});

/** An invented slump typed in: an ingredient to pick, a range, a line with no amount, and a loose match. */
const slump = (): Draft => ({
  title: 'Invented berry slump',
  confidence: { title: 'medium' },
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
    read('lemon juice, half a cup', {
      name: 'lemon juice',
      prep_note: 'half a cup',
      ingredient_id: 'i-lemon',
      assumed: ['quantity'],
    }),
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
/** Create the ingredient a line proposes, by the name it proposes: open the name, then confirm it. */
const createAs = (n: number, proposed: string) => {
  fireEvent.click(button(n, `Create “${proposed}”…`));
  fireEvent.click(button(n, 'Create'));
};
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
      '1 line with an unread amount: Lemon juice',
    ]);
    expect(summary).toHaveTextContent(
      'Read from the text by rules: compare the rest with the original. A dot marks a small guess.',
    );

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
    expect(line(4)).toHaveTextContent('Left as it is, it is saved with no amount.');
    expect(within(line(4)).queryByRole('button', { name: 'Keep as written' })).toBeNull();
    fireEvent.click(button(4, 'Leave it without an amount'));
    expect(needed()).toBe('Nothing left to answer');
    const summary = screen.getByRole('region', { name: 'What needs you' });
    expect(summary).toHaveTextContent('compare it with the original before you save');
    expect(summary).not.toHaveTextContent('the rest');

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
    fireEvent.click(screen.getByRole('button', { name: 'Save draft' }));
    await screen.findByText(/^Draft saved/);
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
    expect(original).toHaveTextContent(
      '300 g granulated sugar2–3 tbsp cornflourlemon juice, half a cup',
    );
    expect(original.querySelector('mark')).toHaveTextContent('2–3 tbsp cornflour');
    expect(within(line(3)).queryByRole('button', { name: 'Use 2' })).toBeNull();

    fireEvent.change(amount, { target: { value: '4 tbsp' } });
    // Answered by the edit: the box goes, and the input typed in keeps the focus.
    expect(needed()).toBe('2 things need you');
    expect(line(3)).not.toHaveTextContent('The original says');
    expect(within(line(3)).getByLabelText('Amount')).toBe(amount);
    expect(amount).toHaveFocus();

    fireEvent.click(button(3, 'Back to what was read'));
    expect(needed()).toBe('3 things need you');
    expect(button(3, 'Use 2')).toHaveFocus();

    fireEvent.change(within(editLine(3)).getByLabelText('Amount'), { target: { value: '4 tbsp' } });
    fireEvent.click(button(3, 'Done with line 3'));
    expect(within(line(3)).queryByLabelText('Amount')).toBeNull();
    expect(within(line(3)).getByText('4 tbsp')).toBeInTheDocument();
    expect(button(3, 'Edit line 3: Cornflour')).toHaveFocus();
  });

  it('goes back to what the import read after Done, and after a one-tap answer', async () => {
    const calls = open();
    await screen.findByLabelText('Title');
    // Nothing to go back from.
    editLine(3);
    expect(within(line(3)).queryByRole('button', { name: 'Back to what was read' })).toBeNull();
    const amount = within(line(3)).getByLabelText('Amount');
    fireEvent.change(amount, { target: { value: '4 tbsp' } });
    fireEvent.change(within(line(3)).getByLabelText('Prep note'), { target: { value: 'sifted' } });
    fireEvent.click(button(3, 'Done with line 3'));
    editLine(3);
    fireEvent.click(button(3, 'Back to what was read'));
    expect(needed()).toBe('3 things need you');
    expect(line(3)).toHaveTextContent('Read as 2–3 tbsp, and counted as 3.');

    fireEvent.click(button(3, 'Keep the range'));
    editLine(3);
    fireEvent.click(button(3, 'Back to what was read'));
    expect(button(3, 'Use 2')).toHaveFocus();
    fireEvent.click(button(3, 'Use 2'));
    editLine(3);
    fireEvent.click(button(3, 'Back to what was read'));

    // The number read goes with the text again, and nothing is stored as the cook's word.
    fireEvent.click(screen.getByRole('button', { name: 'Save draft' }));
    await screen.findByText(/^Draft saved/);
    const sent = calls.find((c) => c.method === 'PUT')!.body as Draft;
    expect(sent.lines?.[2]).toMatchObject({
      quantity_text: '2–3 tbsp',
      quantity: 3,
      unit: 'tbsp',
      prep_note: null,
      checked: [],
    });
  });

  it('says it goes back only to how it was left, on a line changed in an earlier visit', async () => {
    const draft = slump();
    draft.lines![1] = { ...draft.lines![1]!, quantity_text: '250 g', quantity: 250, checked: ['quantity'] }; // prettier-ignore
    open(draft);
    await screen.findByLabelText('Title');
    fireEvent.change(within(editLine(2)).getByLabelText('Amount'), { target: { value: '9 g' } });
    expect(within(line(2)).queryByRole('button', { name: 'Back to what was read' })).toBeNull();
    fireEvent.click(button(2, 'Back to how you left it'));
    expect(within(line(2)).getByText('250 g')).toBeInTheDocument();
  });

  it('says what is saved of a line with an unread amount and no text to keep', async () => {
    const draft = slump();
    draft.lines = [
      { text: '1 cup plus 2 tbsp sugar', status: 'unparsed', ingredient_id: 'i-sugar', checked: ['ingredient'] }, // prettier-ignore
      read('1,000 g cornflour', {
        quantity_text: '1,000 g',
        name: 'cornflour',
        unit: 'g',
        ingredient_id: 'i-corn',
        confidence: { quantity: 'low' },
      }),
    ];
    open(draft);
    await screen.findByLabelText('Title');
    expect(line(1)).toHaveTextContent('Left as it is, it is saved with no amount.');
    expect(within(line(1)).queryByRole('button', { name: 'Keep as written' })).toBeNull();
    fireEvent.click(button(1, 'Leave it without an amount'));
    expect(needed()).toBe('1 thing needs you');
    // Here there is text, and it is what is kept.
    expect(line(2)).not.toHaveTextContent('no amount');
    fireEvent.click(button(2, 'Keep as written'));
    expect(within(line(2)).getByText('1,000 g')).toBeInTheDocument();
  });

  it('shows the size among what “It is right” vouches for', async () => {
    const draft = slump();
    draft.lines = [
      {
        text: '2 large lemons, juiced',
        quantity_text: '2',
        quantity: 2,
        item_size: 'l',
        name: 'lemons',
        prep_note: 'juiced',
        ingredient_id: 'i-lemon',
        confidence: { quantity: 'low', item_size: 'low', ingredient: 'low', prep_note: 'low' },
      },
    ];
    open(draft);
    await screen.findByLabelText('Title');
    expect(line(1)).toHaveTextContent('Read as 2 Lemon juice, large, juiced.');
  });

  it('creates the ingredient it proposes only once the cook has seen, and may change, its name (#384)', async () => {
    const calls = open(slump(), {
      'POST /api/ingredients': (body) => [
        201,
        { id: 'i-new', name: (body as { name: string }).name, aliases: [] },
      ],
    });
    await screen.findByLabelText('Title');
    const posted = () => calls.filter((c) => c.path === '/api/ingredients' && c.method === 'POST');

    // The tap opens the name to create, chosen and focused; Escape puts it away, nothing made.
    const opener = button(1, 'Create “Zorbleberries”…');
    fireEvent.click(opener);
    const name = within(line(1)).getByRole('textbox', { name: 'New ingredient’s name' });
    expect(name).toHaveValue('Zorbleberries');
    expect(name).toHaveFocus();
    expect(name).toHaveAttribute('maxLength', '200'); // a draft name's limit
    // An Enter that ends an input method's composition is the typing's, not a confirmation.
    fireEvent.keyDown(name, { key: 'Enter', isComposing: true });
    fireEvent.keyDown(name, { key: 'Escape' });
    expect(within(line(1)).queryByRole('textbox', { name: 'New ingredient’s name' })).toBeNull();
    expect(button(1, 'Create “Zorbleberries”…')).toHaveFocus();
    // So does Cancel.
    fireEvent.click(button(1, 'Create “Zorbleberries”…'));
    fireEvent.click(button(1, 'Cancel'));
    expect(button(1, 'Create “Zorbleberries”…')).toHaveFocus();
    expect(posted()).toHaveLength(0);

    // A blank name creates nothing; the name as changed is the one created, on Enter as on the button.
    fireEvent.click(button(1, 'Create “Zorbleberries”…'));
    const again = within(line(1)).getByRole('textbox', { name: 'New ingredient’s name' });
    fireEvent.change(again, { target: { value: '  ' } });
    expect(button(1, 'Create')).toBeDisabled();
    fireEvent.change(again, { target: { value: ' Zorble berries ' } });
    fireEvent.keyDown(again, { key: 'Enter' });
    await waitFor(() => expect(posted()).toHaveLength(1));
    expect(posted()[0]?.body).toEqual({ name: 'Zorble berries' });
    await waitFor(() => expect(needed()).toBe('2 things need you'));
    // Enter here creates the ingredient, and never saves the recipe.
    expect(calls.some((c) => c.path === '/api/imports/j1/save')).toBe(false);
  });

  it('drops an ingredient created too late: another was picked meanwhile', async () => {
    let created = () => {};
    const waiting = new Promise<void>((resolve) => {
      created = resolve;
    });
    const calls = open(slump(), {
      'POST /api/ingredients': async () => {
        await waiting;
        return [201, { id: 'i-new', name: 'Zorbleberries', aliases: [] }];
      },
    });
    await screen.findByLabelText('Title');
    createAs(1, 'Zorbleberries');
    expect(button(1, /^Blueberries/)).toBeDisabled();
    // Marked, not disabled, while it is on its way: the focus stays on it.
    expect(button(1, 'Creating…')).toHaveAttribute('aria-disabled', 'true');
    expect(button(1, 'Creating…')).toBeEnabled();
    // By hand it still can be.
    fireEvent.change(within(editLine(1)).getByRole('combobox', { name: 'Ingredient' }), {
      target: { value: 'corn' },
    });
    fireEvent.click(await within(line(1)).findByRole('option', { name: 'Cornflour' }));
    created();
    const listed = () => calls.filter((c) => c.path === '/api/ingredients' && c.method === 'GET');
    await waitFor(() => expect(listed().length).toBeGreaterThan(1));
    fireEvent.click(button(1, 'Done with line 1'));
    expect(button(1, 'Edit line 1: Cornflour')).toBeInTheDocument();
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
    createAs(1, 'Zorbleberries');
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
    // In "More actions" (#485): focus is given back to that button.
    const opener = screen.getByRole('button', { name: 'More actions' });
    opener.focus();
    fireEvent.click(opener);
    fireEvent.click(screen.getByRole('menuitem', { name: 'Show source' }));
    const sheet = screen.getByRole('dialog', { name: 'Original' });
    expect(document.documentElement.style.overflow).toBe('hidden');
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
    expect(document.documentElement.style.overflow).toBe('');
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
