import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { DraftLine, PastedLineOut, RecipeReplace } from '../api/generated/recipeasy.schemas';
import { UNITS } from '../test/units';
import { emptyDraft, type RecipeDraft } from './draft';
import type { Catalogue } from './IngredientPicker';
import type { ReadLines } from './PasteLines';
import { RecipeForm } from './RecipeForm';

const catalogue: Catalogue = {
  search: async () => [],
  createIngredient: async (name) => ({ kind: 'ingredient', id: 'i-made', name }),
};

function read(
  line: Partial<DraftLine> & { text: string },
  name: string | null = null,
  heading: string | null = null,
): PastedLineOut {
  return {
    line: {
      status: 'parsed',
      quantity_text: null,
      quantity: null,
      unit: null,
      name: null,
      ingredient_id: null,
      prep_note: null,
      ...line,
    },
    ingredient_name: name,
    heading,
  };
}

/** What an invented paste reads as: eggs and sugar matched, a made-up extract not, a heading not read. */
const READ: PastedLineOut[] = [
  read(
    {
      text: '3 eggs, beaten',
      quantity_text: '3',
      quantity: 3,
      name: 'eggs',
      ingredient_id: 'i-egg',
      prep_note: 'beaten',
    },
    'Egg',
  ),
  read(
    {
      text: '120 g caster sugar',
      quantity_text: '120 g',
      quantity: 120,
      unit: 'g',
      name: 'caster sugar',
      ingredient_id: 'i-sugar',
    },
    'Caster sugar',
  ),
  read({
    text: '5 g glimmer extract',
    quantity_text: '5 g',
    quantity: 5,
    unit: 'g',
    name: 'glimmer extract',
    new_ingredient_name: 'Glimmer extract',
  }),
  read({ text: '1 cup plus 2 tbsp flour', status: 'unparsed' }),
];
const PASTED = '3 eggs, beaten\n120 g caster sugar\n5 g glimmer extract\n1 cup plus 2 tbsp flour';

function withFlour(): RecipeDraft {
  return {
    ...emptyDraft(),
    title: 'Test sponge',
    lines: [
      {
        key: 'l-flour',
        id: 'l-flour',
        groupLabel: '',
        quantityText: '200',
        known: { quantityText: '200', quantity: 200 },
        unit: 'g',
        itemSize: null,
        item: { kind: 'ingredient', id: 'i-flour', name: 'Plain flour' },
        optional: false,
        prepNote: '',
      },
    ],
  };
}

function renderForm(readLines = vi.fn<ReadLines>(async () => READ)) {
  const onSubmit = vi.fn<(body: RecipeReplace) => Promise<void>>(async () => {});
  render(
    <RecipeForm
      initial={withFlour()}
      units={UNITS}
      catalogue={catalogue}
      onSubmit={onSubmit}
      submitLabel="Save"
      readLines={readLines}
    />,
  );
  return { onSubmit, readLines };
}

const cards = () => screen.getAllByRole('listitem', { name: /^Ingredient \d+$/ });

async function readPasted(text = PASTED) {
  fireEvent.click(screen.getByRole('button', { name: 'Paste lines' }));
  fireEvent.change(screen.getByRole('textbox', { name: 'Paste lines' }), {
    target: { value: text },
  });
  fireEvent.click(screen.getByRole('button', { name: 'Read lines' }));
  return within(await screen.findByRole('list', { name: 'Read from what you pasted' }));
}

describe('Paste lines', () => {
  it('shows what it read, every line ticked, before any of it joins the recipe', async () => {
    const { readLines } = renderForm();

    const preview = await readPasted();

    expect(readLines).toHaveBeenCalledWith(PASTED);
    const ticks = preview.getAllByRole('checkbox');
    expect(ticks.map((tick) => tick.getAttribute('aria-label'))).toEqual([
      '3 Egg',
      '120 g Caster sugar',
      '5 g glimmer extract',
    ]);
    expect(ticks.every((tick) => (tick as HTMLInputElement).checked)).toBe(true);
    expect(preview.getByText('note: beaten')).toBeTruthy();
    expect(
      preview.getByText('Not in the catalogue: you’ll choose or create it after adding'),
    ).toBeTruthy();
    // A line it could not read is shown, but cannot be added.
    expect(preview.getByText('1 cup plus 2 tbsp flour')).toBeTruthy();
    expect(
      preview.getByText('Could not read this line: fix it in the text and read again.'),
    ).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Add these 3 lines' })).toBeTruthy();
    expect(cards()).toHaveLength(1);
  });

  it('adds the ticked lines as ordinary lines, and saves them', async () => {
    const { onSubmit } = renderForm();
    const preview = await readPasted();

    fireEvent.click(preview.getByRole('checkbox', { name: '120 g Caster sugar' }));
    fireEvent.click(screen.getByRole('button', { name: 'Add these 2 lines' }));

    expect(cards()).toHaveLength(3);
    expect(screen.queryByRole('list', { name: 'Read from what you pasted' })).toBeNull();
    expect(screen.getByText(/^Added 2 lines\./).textContent).toBe(
      'Added 2 lines. Line 3 is not in the catalogue yet: choose or create “glimmer extract”.',
    );
    // Its ingredient box holds the name a new ingredient would get, as the import review offers it.
    const box = within(cards()[2]!).getByLabelText('Ingredient', {
      exact: true,
    }) as HTMLInputElement;
    expect(box.value).toBe('Glimmer extract');
    expect(document.activeElement).toBe(box);
    // The unmatched line has no ingredient: saving stops there, nothing guessed.
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(within(cards()[2]!).getByText('Choose an ingredient or recipe.')).toBeTruthy(),
    );
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it('shows a heading, and adds the lines under it in its group', async () => {
    const readLines = vi.fn<ReadLines>(async () => [
      READ[0]!,
      read({ text: 'For the icing:', status: 'unparsed' }, null, 'For the icing'),
      read({ ...READ[1]!.line, group_label: 'For the icing' }, 'Caster sugar'),
    ]);
    renderForm(readLines);
    const preview = await readPasted('2 eggs\nFor the icing:\n• 120 g caster sugar');

    expect(preview.getByRole('heading', { name: 'For the icing' })).toBeTruthy();
    expect(preview.getAllByRole('checkbox')).toHaveLength(2);
    fireEvent.click(screen.getByRole('button', { name: 'Add these 2 lines' }));

    expect(cards()).toHaveLength(3);
    expect(
      (screen.getByRole('textbox', { name: 'Group heading above line 3' }) as HTMLInputElement)
        .value,
    ).toBe('For the icing');
  });

  it('goes back to the text as it was, to fix and read again', async () => {
    const { readLines } = renderForm();
    await readPasted();

    fireEvent.click(screen.getByRole('button', { name: 'Back to the text' }));

    const box = screen.getByRole('textbox', { name: 'Paste lines' }) as HTMLTextAreaElement;
    expect(box.value).toBe(PASTED);
    fireEvent.change(box, { target: { value: '120 g caster sugar' } });
    readLines.mockResolvedValueOnce([READ[1]!]);
    fireEvent.click(screen.getByRole('button', { name: 'Read lines' }));
    expect(await screen.findByRole('button', { name: 'Add this line' })).toBeTruthy();
    expect(readLines).toHaveBeenLastCalledWith('120 g caster sugar');
    expect(cards()).toHaveLength(1);
  });

  it('says so when the text has no lines, or the server refuses it', async () => {
    const readLines = vi.fn<ReadLines>(async () => []);
    renderForm(readLines);
    fireEvent.click(screen.getByRole('button', { name: 'Paste lines' }));
    const box = screen.getByRole('textbox', { name: 'Paste lines' });
    fireEvent.change(box, { target: { value: '   ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Read lines' }));
    expect((await screen.findByRole('alert')).textContent).toBe(
      'There are no lines to read: paste one ingredient to a line.',
    );

    readLines.mockRejectedValueOnce(new Error('offline'));
    fireEvent.change(box, { target: { value: '2 eggs' } });
    fireEvent.click(screen.getByRole('button', { name: 'Read lines' }));
    await waitFor(() =>
      expect(screen.getByRole('alert').textContent).toBe(
        'Could not read the lines. Check that the server is running, then try again.',
      ),
    );
    expect(screen.queryByRole('list', { name: 'Read from what you pasted' })).toBeNull();
  });

  it('cancel closes the box and adds nothing', async () => {
    renderForm();
    fireEvent.click(screen.getByRole('button', { name: 'Paste lines' }));
    expect(document.activeElement).toBe(screen.getByRole('textbox', { name: 'Paste lines' }));
    fireEvent.click(screen.getByRole('button', { name: 'Cancel pasting' }));

    expect(screen.queryByRole('textbox', { name: 'Paste lines' })).toBeNull();
    expect(cards()).toHaveLength(1);
  });

  it('is not offered on a form that cannot read lines', () => {
    render(
      <RecipeForm
        initial={withFlour()}
        units={UNITS}
        catalogue={catalogue}
        onSubmit={async () => {}}
        submitLabel="Save"
      />,
    );
    expect(screen.queryByRole('button', { name: 'Paste lines' })).toBeNull();
  });
});
