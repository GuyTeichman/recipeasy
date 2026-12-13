import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { RecipeReplace } from '../api/generated/recipeasy.schemas';
import { UNITS } from '../test/units';
import type { ReadQuantity } from './AmountNote';
import { emptyDraft, type LineDraft, type RecipeDraft } from './draft';
import type { Catalogue } from './IngredientPicker';
import { RecipeForm, type RecipeFormProps } from './RecipeForm';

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
        known: { quantityText: '200', quantity: 200 },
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
        known: { quantityText: '3', quantity: 3 },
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

function renderForm(
  initial: RecipeDraft,
  onSubmit = vi.fn<Submit>(async () => {}),
  props: Partial<RecipeFormProps> = {},
) {
  render(
    <RecipeForm
      initial={initial}
      units={UNITS}
      catalogue={catalogue}
      onSubmit={onSubmit}
      submitLabel="Save"
      {...props}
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

  it('adds a line and saves it as typed, without an id or a quantity for the server to read', async () => {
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

  it('keeps unrelated step errors when a line is removed, and clears errors by whole key', async () => {
    const draft = flapjack();
    // Keys where one is a prefix of the other: editing line "a" must not clear line "ab".
    const [oats, syrup] = draft.lines as [LineDraft, LineDraft];
    const lines = [
      { ...oats, key: 'a', id: 'a' },
      { ...syrup, key: 'ab', id: 'ab' },
      { ...oats, key: 'extra', id: 'extra' },
    ];
    const steps = draft.steps.map((s) => ({ ...s, inputLineKeys: [] }));
    const onSubmit = vi.fn<Submit>(async () => {
      throw Object.assign(new Error(), {
        status: 422,
        info: {
          detail: [
            { type: 'value_error', loc: ['body', 'lines', 0, 'quantity_text'], msg: 'bad a' },
            { type: 'value_error', loc: ['body', 'lines', 1, 'quantity_text'], msg: 'bad ab' },
            { type: 'value_error', loc: ['body', 'steps', 0, 'text'], msg: 'bad step' },
          ],
        },
      });
    });
    renderForm({ ...draft, lines, steps }, onSubmit);
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await screen.findByText('Bad step.');

    const first = screen.getByRole('listitem', { name: 'Ingredient 1' });
    fireEvent.change(within(first).getByLabelText('Amount'), { target: { value: '210' } });
    expect(screen.queryByText('Bad a.')).not.toBeInTheDocument();
    expect(screen.getByText('Bad ab.')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Remove line 3' }));
    expect(screen.getByText('Bad step.')).toBeInTheDocument();
    expect(screen.getByText('Bad ab.')).toBeInTheDocument();
  });

  it('after Remove, focuses the next item, else the previous one, else the Add button', () => {
    renderForm(flapjack());
    const amount = (n: number) =>
      within(screen.getByRole('listitem', { name: `Ingredient ${n}` })).getByLabelText('Amount');

    fireEvent.click(screen.getByRole('button', { name: 'Remove line 1' }));
    expect(amount(1)).toHaveDisplayValue('3'); // the syrup line, now first
    expect(amount(1)).toHaveFocus();

    fireEvent.click(screen.getByRole('button', { name: 'Remove line 1' }));
    expect(screen.getByRole('button', { name: 'Add ingredient' })).toHaveFocus();

    fireEvent.click(screen.getByRole('button', { name: 'Remove step 2' }));
    expect(screen.getByRole('textbox', { name: 'Step 1' })).toHaveFocus();
  });

  it('focuses a lone server error on an item that has no input of its own', async () => {
    const onSubmit = vi.fn<Submit>(async () => {
      throw Object.assign(new Error(), {
        status: 422,
        info: {
          detail: [
            {
              type: 'value_error',
              loc: ['body', 'lines', 1, 'id'],
              msg: 'line l-syrup is listed twice',
            },
          ],
        },
      });
    });
    renderForm(flapjack(), onSubmit);

    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    const message = await screen.findByText('Line l-syrup is listed twice.');
    await waitFor(() => expect(message).toHaveFocus());
    expect(
      within(screen.getByRole('listitem', { name: 'Ingredient 2' })).getByText(/listed twice/),
    ).toBe(message);
  });

  it("describes a step's inputs with their error", async () => {
    const draft = flapjack();
    renderForm({ ...draft, steps: [...draft.steps].reverse() });

    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    const earlier = screen.getByRole('group', { name: 'Earlier steps step 1 uses' });
    expect(earlier).toHaveAccessibleDescription(
      'Step 1 can only use earlier steps; untick step 2 or move it up.',
    );
  });

  it('keeps "Uses" open after the last input is unticked', () => {
    renderForm(flapjack());
    const step1 = screen.getByRole('listitem', { name: 'Step 1' });
    const uses = step1.querySelector('details');

    fireEvent.click(within(step1).getByRole('checkbox', { name: /golden syrup/ }));

    expect(uses).toHaveAttribute('open');
  });

  it('clears the multiple unit when a recipe line switches to an ingredient', async () => {
    const draft = flapjack();
    const [oats] = draft.lines as [LineDraft];
    const curd: LineDraft = {
      ...oats,
      key: 'l-curd',
      id: 'l-curd',
      unit: 'x',
      quantityText: '1/2',
      known: { quantityText: '1/2', quantity: 0.5 },
      item: { kind: 'recipe', id: 'r-curd', name: 'Lemon curd' },
    };
    const onSubmit = renderForm({ ...draft, lines: [curd], steps: [] });
    expect(
      screen.getByRole('option', { name: '× the recipe', selected: true }),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Change the ingredient of line 1' }));
    fireEvent.change(screen.getByLabelText('Ingredient'), { target: { value: 'oat' } });
    fireEvent.click(await screen.findByRole('button', { name: 'oats' }));

    expect(screen.queryByRole('option', { name: '× the recipe' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(onSubmit).toHaveBeenCalledOnce());
    expect(saved(onSubmit).lines[0]).toMatchObject({
      unit: null,
      ingredient_id: 'i-oats',
      sub_recipe_id: null,
    });
  });

  it('notes when edited amount text has no number the server can read, so the line will not scale', async () => {
    const readQuantity = vi.fn<ReadQuantity>(async (text) =>
      text === '2 to about 3' ? { quantity: null, problem: null } : { quantity: 3, problem: null },
    );
    renderForm(flapjack(), undefined, { readQuantity });
    const syrup = screen.getByRole('listitem', { name: 'Ingredient 2' });
    // The unchanged stored text is not read at all.
    expect(readQuantity).not.toHaveBeenCalled();

    fireEvent.change(within(syrup).getByLabelText('Amount'), { target: { value: '2 to about 3' } });

    expect(
      await within(syrup).findByText(
        'No number here: the line will be saved without a quantity and will not scale.',
      ),
    ).toHaveAttribute('role', 'status');
    expect(readQuantity).toHaveBeenCalledWith('2 to about 3', false);

    fireEvent.change(within(syrup).getByLabelText('Amount'), { target: { value: '3' } });
    expect(within(syrup).queryByText(/No number here/)).not.toBeInTheDocument();
  });

  it("labels a step's line choices without repeating a unit the text or the name already gives", () => {
    const draft = flapjack();
    const [oats, syrup] = draft.lines as [LineDraft, LineDraft];
    const eggs: LineDraft = {
      ...oats,
      key: 'l-eggs',
      quantityText: '2-3',
      unit: 'egg',
      item: { kind: 'ingredient', id: 'i-egg', name: 'Egg' },
    };
    const cups = { ...syrup, quantityText: '1 1/2 cups', unit: 'cup' };
    renderForm({ ...draft, lines: [eggs, cups] });

    const step1 = screen.getByRole('listitem', { name: 'Step 1' });
    expect(within(step1).getByRole('checkbox', { name: '2-3 Egg' })).toBeInTheDocument();
    expect(
      within(step1).getByRole('checkbox', { name: '1 1/2 cups golden syrup' }),
    ).toBeInTheDocument();
  });

  it('clears "uses a later step" errors when the step they name is removed', () => {
    const draft = flapjack();
    renderForm({ ...draft, steps: [...draft.steps].reverse() });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(screen.getByText(/can only use earlier steps/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Remove step 2' }));

    expect(screen.queryByText(/can only use earlier steps/)).not.toBeInTheDocument();
  });

  it("clears a server's step-input error when a line is removed", async () => {
    const onSubmit = vi.fn<Submit>(async () => {
      throw Object.assign(new Error(), {
        status: 422,
        info: {
          detail: [
            {
              type: 'value_error',
              loc: ['body', 'steps', 1, 'input_lines', 0],
              msg: 'no line at index 0',
            },
          ],
        },
      });
    });
    renderForm(flapjack(), onSubmit);
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await screen.findByText('No line at index 0.');

    fireEvent.click(screen.getByRole('button', { name: 'Remove line 1' }));

    expect(screen.queryByText('No line at index 0.')).not.toBeInTheDocument();
  });

  it("changing a line's item clears its amount error and lets the server read the text afresh", async () => {
    const draft = flapjack();
    const [oats] = draft.lines as [LineDraft];
    const curd: LineDraft = {
      ...oats,
      unit: 'x',
      quantityText: '1-2',
      known: { quantityText: '1-2', quantity: 2 },
      item: { kind: 'recipe', id: 'r-curd', name: 'Lemon curd' },
    };
    let calls = 0;
    const onSubmit = vi.fn<Submit>(async () => {
      calls += 1;
      if (calls > 1) return;
      throw Object.assign(new Error(), {
        status: 422,
        info: {
          detail: [
            {
              type: 'value_error',
              loc: ['body', 'lines', 0, 'quantity_text'],
              msg: "'1-2' is a range; a multiple of a recipe must be one number",
            },
          ],
        },
      });
    });
    renderForm({ ...draft, lines: [curd], steps: [] }, onSubmit);
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await screen.findByText(/is a range/);

    fireEvent.click(screen.getByRole('button', { name: 'Change the ingredient of line 1' }));
    fireEvent.change(screen.getByLabelText('Ingredient'), { target: { value: 'oat' } });
    fireEvent.click(await screen.findByRole('button', { name: 'oats' }));

    expect(screen.queryByText(/is a range/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(2));
    const [, second] = onSubmit.mock.calls;
    const sent = second?.[0].lines[0];
    expect(sent?.quantity_text).toBe('1-2');
    expect(Object.keys(sent ?? {})).not.toContain('quantity');
  });

  it('reads the amount again when the line switches between ingredient and recipe', async () => {
    const readQuantity = vi.fn<ReadQuantity>(async (_text, subRecipe) =>
      subRecipe
        ? { quantity: null, problem: "'1-2' is a range; a multiple of a recipe must be one number" }
        : { quantity: 2, problem: null },
    );
    const draft = flapjack();
    const [oats] = draft.lines as [LineDraft];
    renderForm(
      { ...draft, lines: [{ ...oats, known: undefined, quantityText: '1-2' }], steps: [] },
      undefined,
      {
        readQuantity,
        catalogue: {
          search: async () => [{ kind: 'recipe', id: 'r-curd', name: 'Lemon curd' }],
          createIngredient: async (name) => ({ kind: 'ingredient', id: 'i', name }),
        },
      },
    );
    await waitFor(() => expect(readQuantity).toHaveBeenCalledWith('1-2', false));
    expect(screen.queryByText(/is a range/)).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Change the ingredient of line 1' }));
    fireEvent.change(screen.getByLabelText('Ingredient'), { target: { value: 'curd' } });
    fireEvent.click(await screen.findByRole('button', { name: /Lemon curd/ }));

    expect(
      await screen.findByText("'1-2' is a range; a multiple of a recipe must be one number."),
    ).toBeInTheDocument();
    expect(readQuantity).toHaveBeenLastCalledWith('1-2', true);
  });
});
