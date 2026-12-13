import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { RecipeReplace } from '../api/generated/recipeasy.schemas';
import { UNITS } from '../test/units';
import { emptyDraft, type RecipeDraft } from './draft';
import type { Catalogue } from './IngredientPicker';
import { RecipeForm } from './RecipeForm';

const catalogue: Catalogue = {
  search: async () => [{ kind: 'ingredient', id: 'i-oats', name: 'oats' }],
  createIngredient: async (name) => ({ kind: 'ingredient', id: 'i-made', name }),
};

/** A stored, invented flapjack, as the edit page builds it: two lines, two steps. */
function flapjack(): RecipeDraft {
  return {
    ...emptyDraft(),
    title: 'Test flapjack',
    lines: [
      {
        key: 'l-oats',
        id: 'l-oats',
        groupLabel: '',
        quantityText: '200',
        quantity: 200,
        unit: 'g',
        itemSize: null,
        item: { kind: 'ingredient', id: 'i-oats', name: 'oats' },
        optional: false,
        prepNote: '',
      },
      {
        key: 'l-syrup',
        id: 'l-syrup',
        groupLabel: '',
        quantityText: '3',
        quantity: 3,
        unit: 'us_tbsp',
        itemSize: null,
        item: { kind: 'ingredient', id: 'i-syrup', name: 'golden syrup' },
        optional: true,
        prepNote: '',
      },
    ],
    steps: [
      {
        key: 's-melt',
        id: 's-melt',
        text: 'Melt the syrup.',
        duration: '',
        temperature: '',
        temperatureUnit: 'C',
        inputLineKeys: ['l-syrup'],
        inputStepKeys: [],
      },
      {
        key: 's-mix',
        id: 's-mix',
        text: 'Stir in the oats and bake.',
        duration: '25',
        temperature: '180',
        temperatureUnit: 'C',
        inputLineKeys: ['l-oats'],
        inputStepKeys: ['s-melt'],
      },
    ],
  };
}

type Submit = (body: RecipeReplace) => Promise<void>;

/** The body of the one save the form made. */
function saved(onSubmit: ReturnType<typeof vi.fn<Submit>>): RecipeReplace {
  expect(onSubmit).toHaveBeenCalledOnce();
  const [body] = onSubmit.mock.calls[0] ?? [];
  if (body === undefined) throw new Error('no body');
  return body;
}

function renderForm(initial: RecipeDraft, onSubmit = vi.fn<Submit>(async () => {})) {
  render(
    <RecipeForm
      initial={initial}
      units={UNITS}
      catalogue={catalogue}
      onSubmit={onSubmit}
      submitLabel="Save"
    />,
  );
  return onSubmit;
}

describe('RecipeForm', () => {
  it('moves a line with its buttons and saves every id with its own line', async () => {
    const onSubmit = renderForm(flapjack());

    fireEvent.click(screen.getByRole('button', { name: 'Move line 2 up' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(onSubmit).toHaveBeenCalledOnce());
    const body = saved(onSubmit);
    expect(body.lines.map((l) => [l.id, l.ingredient_id, l.optional])).toEqual([
      ['l-syrup', 'i-syrup', true],
      ['l-oats', 'i-oats', false],
    ]);
    // The step inputs follow the lines to their new indexes.
    expect(body.steps.map((s) => [s.id, s.input_lines, s.input_steps])).toEqual([
      ['s-melt', [0], []],
      ['s-mix', [1], [0]],
    ]);
    // The moved button keeps focus, for the next keypress.
    expect(screen.getByRole('button', { name: 'Move line 1 down' })).toHaveFocus();
  });

  it('refuses to save without a title, and says so on the input', async () => {
    const onSubmit = renderForm(emptyDraft());

    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    const title = screen.getByLabelText('Title');
    expect(title).toHaveAttribute('aria-invalid', 'true');
    expect(title).toHaveAccessibleDescription('Give the recipe a title.');
    expect(title).toHaveFocus();
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it("shows the server's 422 on a quantity on that line's amount, even after the line moved", async () => {
    const onSubmit = vi.fn<Submit>(async () => {
      throw Object.assign(new Error(), {
        status: 422,
        info: {
          detail: [
            {
              type: 'value_error',
              loc: ['body', 'lines', 1, 'quantity_text'],
              msg: "'3' reads 3, but the quantity is 4.0",
            },
          ],
        },
      });
    });
    renderForm(flapjack(), onSubmit);

    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    const syrupLine = await screen.findByRole('listitem', { name: 'Ingredient 2' });
    const amount = within(syrupLine).getByLabelText('Amount');
    await waitFor(() => expect(amount).toHaveAttribute('aria-invalid', 'true'));
    expect(amount).toHaveAccessibleDescription("'3' reads 3, but the quantity is 4.0.");

    fireEvent.click(screen.getByRole('button', { name: 'Move line 2 up' }));
    const moved = screen.getByRole('listitem', { name: 'Ingredient 1' });
    expect(within(moved).getByLabelText('Amount')).toHaveAttribute('aria-invalid', 'true');
  });

  it('adds a line, derives its quantity from the typed amount and saves it without an id', async () => {
    const onSubmit = renderForm({ ...emptyDraft(), title: 'Porridge' });

    fireEvent.click(screen.getByRole('button', { name: 'Add ingredient' }));
    fireEvent.change(screen.getByLabelText('Amount'), { target: { value: '1-1 1/2' } });
    fireEvent.change(screen.getByLabelText('Unit'), { target: { value: 'uk_cup' } });
    fireEvent.change(screen.getByLabelText('Ingredient'), { target: { value: 'oat' } });
    fireEvent.click(await screen.findByRole('button', { name: 'oats' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(onSubmit).toHaveBeenCalledOnce());
    expect(saved(onSubmit).lines).toEqual([
      {
        group_label: null,
        quantity_text: '1-1 1/2',
        quantity: 1.5,
        unit: 'uk_cup',
        item_size: null,
        ingredient_id: 'i-oats',
        sub_recipe_id: null,
        optional: false,
        prep_note: null,
      },
    ]);
  });

  it('removing a line also drops it from the steps that used it', async () => {
    const onSubmit = renderForm(flapjack());

    fireEvent.click(screen.getByRole('button', { name: 'Remove line 2' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(onSubmit).toHaveBeenCalledOnce());
    const body = saved(onSubmit);
    expect(body.lines.map((l) => l.id)).toEqual(['l-oats']);
    expect(body.steps.map((s) => s.input_lines)).toEqual([[], [0]]);
  });

  it('shows a refusal with no field, such as a cycle, at the top of the form', async () => {
    const onSubmit = vi.fn<Submit>(async () => {
      throw Object.assign(new Error(), {
        status: 409,
        info: { detail: 'recipe would contain itself' },
      });
    });
    renderForm(flapjack(), onSubmit);

    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Could not save: recipe would contain itself',
    );
  });
});
