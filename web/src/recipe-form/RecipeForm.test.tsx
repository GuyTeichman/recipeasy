import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { RecipeReplace } from '../api/generated/recipeasy.schemas';
import { openMore } from '../test/lines';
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
        portions: {},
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
        portions: {},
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

const lineOf = (n: number) => within(screen.getByRole('listitem', { name: `Ingredient ${n}` }));

describe('RecipeForm', () => {
  it('moves a line with its buttons and saves every id with its own line', async () => {
    const onSubmit = renderForm(flapjack());

    openMore(2);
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

    openMore(2);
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
    fireEvent.click(await screen.findByRole('option', { name: 'oats' }));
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
        sub_recipe_variant_id: null,
        optional: false,
        prep_note: null,
      },
    ]);
  });

  it('removing a line also drops it from the steps that used it', async () => {
    const onSubmit = renderForm(flapjack());

    openMore(2);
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

    openMore(3);
    fireEvent.click(screen.getByRole('button', { name: 'Remove line 3' }));
    expect(screen.getByText('Bad step.')).toBeInTheDocument();
    expect(screen.getByText('Bad ab.')).toBeInTheDocument();
  });

  it('after Remove, focuses the next item, else the previous one, else the Add button', () => {
    renderForm(flapjack());
    const amount = (n: number) =>
      within(screen.getByRole('listitem', { name: `Ingredient ${n}` })).getByLabelText('Amount');

    openMore(1);
    fireEvent.click(screen.getByRole('button', { name: 'Remove line 1' }));
    expect(amount(1)).toHaveDisplayValue('3'); // the syrup line, now first
    expect(amount(1)).toHaveFocus();

    openMore(1);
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

    const uses = screen.getByRole('group', { name: 'What step 1 uses' });
    expect(uses).toHaveAccessibleDescription(
      'Step 1 can only use earlier steps; untick step 2 or move it up.',
    );
  });

  it('keeps "Uses" open after the last input is unticked', () => {
    renderForm(flapjack());
    const step1 = screen.getByRole('listitem', { name: 'Step 1' });
    const uses = step1.querySelector('details');
    // Closed at first (#576): the cook opens it.
    expect(uses).not.toHaveAttribute('open');
    fireEvent.click(within(step1).getByText('Uses (1)'));
    expect(uses).toHaveAttribute('open');

    fireEvent.click(within(step1).getByRole('checkbox', { name: /golden syrup/ }));

    expect(uses).toHaveAttribute('open');
  });

  it("groups a step's Uses list: its own inputs, what no step uses yet, then all the rest (#484)", async () => {
    // A third step, "Cut into squares.": the oats (step 2) and syrup (step 1) are used already, and
    // so is step 1's result (by step 2); step 2's result is used by nothing yet.
    const draft = flapjack();
    const cut = { ...draft.steps[0]!, key: 's-cut', id: 's-cut', text: 'Cut into squares.' };
    const onSubmit = renderForm({
      ...draft,
      steps: [...draft.steps, { ...cut, inputLineKeys: [], inputStepKeys: [] }],
    });
    const step3 = within(screen.getByRole('listitem', { name: 'Step 3' }));
    fireEvent.click(step3.getByText('Uses'));

    // It lists a step, so it is not only ingredients.
    const notYet = step3.getByRole('group', { name: 'Not used yet' });
    expect(within(notYet).getAllByRole('checkbox')).toEqual([
      within(notYet).getByRole('checkbox', { name: 'Step 2: Stir in the oats and bake.' }),
    ]);
    // The rest wait behind a disclosure, out of the way until asked for.
    expect(step3.queryByRole('checkbox', { name: /^200 g oats/ })).toBeNull();
    // Counted as what it reveals: the oats, the syrup and step 1.
    const all = step3.getByRole('button', { name: 'Show the other 2 ingredients and 1 step' });
    expect(all).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(all);
    expect(all).toHaveAttribute('aria-expanded', 'true');
    expect(step3.getByRole('checkbox', { name: '200 g oats, used in step 2' })).not.toBeChecked();
    expect(
      step3.getByRole('checkbox', { name: /^3 \S+ golden syrup, used in step 1$/ }),
    ).not.toBeChecked();
    expect(
      step3.getByRole('checkbox', { name: 'Step 1: Melt the syrup., used in step 2' }),
    ).not.toBeChecked();

    // Ticked, step 2 stays where it is, with the focus: a tick never moves a box.
    const box = within(notYet).getByRole('checkbox');
    box.focus();
    fireEvent.click(box);
    expect(box).toBeChecked();
    expect(box.isConnected).toBe(true);
    expect(box).toHaveFocus();
    expect(within(notYet).getByRole('checkbox')).toBe(box);
    // So does one ticked under "Show all", which stays open.
    const oats = step3.getByRole('checkbox', { name: '200 g oats, used in step 2' });
    oats.focus();
    fireEvent.click(oats);
    expect(oats).toBeChecked();
    expect(oats).toHaveFocus();
    expect(all).toHaveAttribute('aria-expanded', 'true');
    fireEvent.click(oats);

    // Closed and opened again, "Uses" lists the step's own first.
    const details = step3.getByText(/^Uses/).closest('details')!;
    fireEvent.click(step3.getByText(/^Uses/));
    await waitFor(() => expect(details).not.toHaveAttribute('open'));
    await act(async () => {});
    fireEvent.click(step3.getByText(/^Uses/));
    const own = await step3.findByRole('group', { name: 'In this step' });
    expect(within(own).getByRole('checkbox', { name: /^Step 2/ })).toBeChecked();
    expect(step3.queryByRole('group', { name: /not used yet/i })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(onSubmit).toHaveBeenCalledOnce());
    expect(saved(onSubmit).steps.map((s) => [s.input_lines, s.input_steps])).toEqual([
      [[1], []],
      [[0], [0]],
      [[], [1]],
    ]);
  });

  it("keeps an input unticked from the step's own where it was, with the focus (#484)", () => {
    renderForm(flapjack());
    const step1 = within(screen.getByRole('listitem', { name: 'Step 1' }));
    fireEvent.click(step1.getByText(/^Uses/));
    const own = step1.getByRole('group', { name: 'In this step' });
    const syrup = within(own).getByRole('checkbox', { name: /golden syrup/ });
    syrup.focus();
    fireEvent.click(syrup);
    expect(syrup).not.toBeChecked();
    expect(syrup.isConnected).toBe(true);
    expect(syrup).toHaveFocus();
    expect(within(own).getByRole('checkbox', { name: /golden syrup/ })).toBe(syrup);
  });

  it('names a line with no amount or ingredient by what it says, never "Line N" (#484)', () => {
    const draft = flapjack();
    const blank: LineDraft = {
      ...draft.lines[0]!,
      key: 'l-new',
      id: undefined,
      quantityText: '',
      known: undefined,
      unit: null,
      item: null,
    };
    renderForm({ ...draft, lines: [...draft.lines, blank] }, undefined, {
      writtenName: (key) => (key === 'l-new' ? 'zest of 2 lemons' : null),
    });
    const step1 = within(screen.getByRole('listitem', { name: 'Step 1' }));
    fireEvent.click(step1.getByText(/^Uses/));
    expect(step1.getByRole('checkbox', { name: 'zest of 2 lemons' })).toBeInTheDocument();
  });

  it('offers a line no step uses under every step, and has no "Show all" with nothing more', () => {
    const draft = flapjack();
    renderForm({
      ...draft,
      steps: draft.steps.map((s) => ({ ...s, inputLineKeys: [], inputStepKeys: [] })),
    });
    const step1 = within(screen.getByRole('listitem', { name: 'Step 1' }));
    fireEvent.click(step1.getByText('Uses'));
    const notYet = step1.getByRole('group', { name: 'Ingredients not used yet' });
    expect(within(notYet).getByRole('checkbox', { name: '200 g oats' })).toBeInTheDocument();
    expect(
      within(notYet).getByRole('checkbox', { name: /^3 \S+ golden syrup$/ }),
    ).toBeInTheDocument();
    expect(step1.queryByRole('button', { name: /^Show the other/ })).toBeNull();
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
    expect(screen.getByText('batch')).toHaveClass('unit-fixed'); // ½: one batch's word

    fireEvent.click(screen.getByRole('button', { name: /^Change the ingredient of line 1: / }));
    fireEvent.change(screen.getByLabelText('Ingredient'), { target: { value: 'oat' } });
    fireEvent.click(await screen.findByRole('option', { name: 'oats' }));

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
    expect(readQuantity).toHaveBeenCalledWith('2 to about 3', false, 'us_tbsp');

    fireEvent.change(within(syrup).getByLabelText('Amount'), { target: { value: '3' } });
    expect(within(syrup).queryByText(/No number here/)).not.toBeInTheDocument();
  });

  it("offers an article's introduction beside the description, and the description back (#311)", async () => {
    const intro = 'We baked these on a wet Sunday.\n\nThey keep for a week in a tin.';
    const onSubmit = renderForm({ ...flapjack(), description: 'Chewy oat bars.' }, undefined, {
      descriptionOffer: { introduction: intro, description: 'Chewy oat bars.' },
    });
    const description = screen.getByLabelText('Description');
    expect(description).toHaveValue('Chewy oat bars.');
    expect(screen.getAllByRole('button', { name: /^Use the/ })).toHaveLength(1);

    fireEvent.click(screen.getByRole('button', { name: 'Use the article’s introduction' }));
    expect(description).toHaveValue(intro);
    // The description it replaced was the recipe data's: offered once, under that name.
    expect(screen.getAllByRole('button', { name: /^Use the/ })).toHaveLength(1);
    fireEvent.click(screen.getByRole('button', { name: 'Use the recipe data’s description' }));
    expect(description).toHaveValue('Chewy oat bars.');
    fireEvent.click(screen.getByRole('button', { name: 'Use the article’s introduction' }));

    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(onSubmit).toHaveBeenCalledOnce());
    expect(saved(onSubmit).description).toBe(intro);
  });

  it("keeps the cook's own description reachable after using the introduction (#311)", () => {
    const intro = 'We baked these on a wet Sunday, and they keep for a week.';
    renderForm({ ...flapjack(), description: 'Chewy oat bars.' }, undefined, {
      descriptionOffer: { introduction: intro, description: 'Chewy oat bars.' },
    });
    const description = screen.getByLabelText('Description');
    fireEvent.change(description, { target: { value: 'Our Friday bars.' } });
    fireEvent.click(screen.getByRole('button', { name: 'Use the article’s introduction' }));
    expect(description).toHaveValue(intro);
    // Both ways back: the recipe data's description, and what was there before.
    fireEvent.click(screen.getByRole('button', { name: 'Use the description you had' }));
    expect(description).toHaveValue('Our Friday bars.');
    fireEvent.click(screen.getByRole('button', { name: 'Use the article’s introduction' }));
    fireEvent.click(screen.getByRole('button', { name: 'Use the recipe data’s description' }));
    expect(description).toHaveValue('Chewy oat bars.');
  });

  it("offers the recipe data's description back when the form starts from the introduction (#311)", () => {
    // A draft saved with the introduction in it, opened again: the data's own words come from the server.
    const intro = 'We baked these on a wet Sunday, and they keep for a week.';
    renderForm({ ...flapjack(), description: intro }, undefined, {
      descriptionOffer: { introduction: intro, description: 'Chewy oat bars.' },
    });
    expect(screen.getAllByRole('button', { name: /^Use the/ })).toHaveLength(1);
    fireEvent.click(screen.getByRole('button', { name: 'Use the recipe data’s description' }));
    expect(screen.getByLabelText('Description')).toHaveValue('Chewy oat bars.');
  });

  it('offers no introduction the description already is, nor a way back to nothing', () => {
    const intro = 'We baked these on a wet Sunday, and they keep for a week.';
    renderForm({ ...flapjack(), description: intro }, undefined, {
      descriptionOffer: { introduction: intro, description: null },
    });
    expect(screen.queryByRole('button', { name: /^Use the/ })).not.toBeInTheDocument();
    // Cleared by the cook, the introduction is offered; the empty description is never offered back.
    fireEvent.change(screen.getByLabelText('Description'), { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: 'Use the article’s introduction' }));
    expect(screen.queryByRole('button', { name: /^Use the/ })).not.toBeInTheDocument();
  });

  it('offers the unit an amount names when the line has none, and saves it in that unit (#228)', async () => {
    // Two readings of one weight, for the server to tell apart. As it reads them, "200 g / 7 oz" with no unit would be 200 pieces, so it is refused, naming g.
    const readQuantity = vi.fn<ReadQuantity>(async (text, _subRecipe, unit) =>
      unit === null
        ? {
            quantity: null,
            problem: `'${text}' is in g, but the line has no unit: set the unit to g`,
            text_unit: 'g',
          }
        : { quantity: 200, problem: null, text_unit: null },
    );
    const draft = flapjack();
    const [oats] = draft.lines as [LineDraft];
    const onSubmit = renderForm(
      { ...draft, lines: [{ ...oats, known: undefined, quantityText: '', unit: null }], steps: [] },
      undefined,
      { readQuantity },
    );
    const line = screen.getByRole('listitem', { name: 'Ingredient 1' });

    fireEvent.change(within(line).getByLabelText('Amount'), { target: { value: '200 g / 7 oz' } });
    expect(
      await within(line).findByText(
        "'200 g / 7 oz' is in g, but the line has no unit: set the unit to g.",
      ),
    ).toHaveAttribute('role', 'status');
    fireEvent.click(within(line).getByRole('button', { name: 'Use g as the unit' }));

    expect(within(line).getByLabelText('Unit')).toHaveValue('g');
    await waitFor(() => expect(within(line).getByRole('status')).toHaveTextContent(/^= 200 g$/));
    expect(within(line).queryByRole('button', { name: /as the unit$/ })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(onSubmit).toHaveBeenCalledOnce());
    expect(saved(onSubmit).lines[0]).toMatchObject({ quantity_text: '200 g / 7 oz', unit: 'g' });
  });

  it('reads an unchanged amount again once its unit changes, never sending the old number', async () => {
    // "2 cups" stored as 2 us_cup; in ml, 2 would be 2 ml: the server reads (and here refuses) it.
    const readQuantity = vi.fn<ReadQuantity>(async () => ({
      quantity: null,
      problem:
        "'2 cups' is in cups, but the line's unit is ml: set the unit to cups, or type the amount in ml",
      text_unit: 'us_cup',
    }));
    const draft = flapjack();
    const [oats] = draft.lines as [LineDraft];
    const milk: LineDraft = {
      ...oats,
      quantityText: '2 cups',
      known: { quantityText: '2 cups', quantity: 2, unit: 'us_cup' },
      unit: 'us_cup',
    };
    const onSubmit = renderForm({ ...draft, lines: [milk], steps: [] }, undefined, {
      readQuantity,
    });
    const line = screen.getByRole('listitem', { name: 'Ingredient 1' });
    // "2 cups" says it all: nothing to add under it.
    expect(within(line).getByRole('status')).toBeEmptyDOMElement();

    fireEvent.change(within(line).getByLabelText('Unit'), { target: { value: 'ml' } });
    await waitFor(() => expect(readQuantity).toHaveBeenCalledWith('2 cups', false, 'ml'));
    expect(await within(line).findByText(/is in cups, but the line's unit is ml/)).toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(onSubmit).toHaveBeenCalledOnce());
    expect(Object.keys(saved(onSubmit).lines[0] ?? {})).not.toContain('quantity');
  });

  describe('an amount saved before its two units were summed', () => {
    const reading = async () => ({ quantity: 1.125, problem: null });
    const old = () => {
      const draft = flapjack();
      const line: LineDraft = {
        ...draft.lines[0]!,
        quantityText: '1 lb 2 oz',
        known: { quantityText: '1 lb 2 oz', quantity: 1, unit: 'lb' },
        unit: 'lb',
      };
      const onSubmit = renderForm({ ...draft, lines: [line], steps: [] }, undefined, {
        readQuantity: reading,
      });
      return { onSubmit, line: within(screen.getByRole('listitem', { name: 'Ingredient 1' })) };
    };
    const save = async (onSubmit: ReturnType<typeof old>['onSubmit']) => {
      fireEvent.click(screen.getByRole('button', { name: 'Save' }));
      await waitFor(() => expect(onSubmit).toHaveBeenCalledOnce());
      return saved(onSubmit).lines[0];
    };

    it('says what it was read as, and changes nothing by itself', async () => {
      const { onSubmit, line } = old();
      expect(await line.findByText('Read as 1 lb when it was saved.')).toBeVisible();
      expect(await save(onSubmit)).toMatchObject({ quantity_text: '1 lb 2 oz', quantity: 1 });
    });

    it('is read again at a tap', async () => {
      const { onSubmit, line } = old();
      fireEvent.click(await line.findByRole('button', { name: 'Read as 1 lb 2 oz (1.125 lb)' }));
      expect(await line.findByText('= 1.125 lb')).toBeVisible();
      expect(line.queryByRole('button', { name: /^Read as/ })).toBeNull();
      expect(await save(onSubmit)).not.toHaveProperty('quantity');
    });

    it('is read again once typed again, though the text is the same', async () => {
      const { onSubmit, line } = old();
      const amount = line.getByLabelText('Amount');
      fireEvent.change(amount, { target: { value: '1 lb 2 o' } });
      fireEvent.change(amount, { target: { value: '1 lb 2 oz' } });
      const sent = await save(onSubmit);
      expect(sent).toMatchObject({ quantity_text: '1 lb 2 oz' });
      expect(sent).not.toHaveProperty('quantity');
    });
  });

  it('refuses a changed title over 50 characters, and lets a stored one be', async () => {
    const stored = 'Invented flapjack '.repeat(4).trim(); // 71
    const onSubmit = renderForm({ ...flapjack(), title: stored });
    const title = screen.getByLabelText('Title');
    fireEvent.change(title, { target: { value: `${stored}s` } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(title).toHaveAccessibleDescription('At most 50 characters, and this is 72: shorten it.');
    expect(onSubmit).not.toHaveBeenCalled();

    fireEvent.change(title, { target: { value: stored } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(onSubmit).toHaveBeenCalledOnce());
  });

  it('refuses a changed step over 5,000 characters beside it, and lets a stored one be', async () => {
    const stored = 'Fold the invented batter gently. '.repeat(160); // 5,280, its last space aside 5,279
    const draft = flapjack();
    const onSubmit = renderForm({ ...draft, steps: [{ ...draft.steps[0]!, text: stored }] });
    const step = screen.getByRole('textbox', { name: 'Step 1' });
    expect(step).not.toHaveAttribute('maxLength');
    fireEvent.change(step, { target: { value: `${stored}Then rest it.` } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(step).toHaveAccessibleDescription(
      'At most 5,000 characters for a step, and this is 5,293: shorten it.',
    );
    expect(onSubmit).not.toHaveBeenCalled();

    fireEvent.change(step, { target: { value: stored } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(onSubmit).toHaveBeenCalledOnce());
  });

  it('says under each amount what the line will store, in its unit', async () => {
    // The server's readings, worked out by hand: the lone bracketed 120 g stands in on a line in g; in
    // cups the leading 1/2 is the amount; "1/2 cup" alone names another unit than g.
    const readQuantity = vi.fn<ReadQuantity>(async (text, _subRecipe, unit) =>
      text === '1/2 cup'
        ? {
            quantity: null,
            problem:
              "'1/2 cup' is in cup, but the line's unit is g: set the unit to cup, or type the amount in g",
          }
        : { quantity: unit === 'g' ? 120 : 0.5, problem: null },
    );
    const draft = flapjack();
    const [oats] = draft.lines as [LineDraft];
    const sugar: LineDraft = {
      ...oats,
      quantityText: '1/2 cup (120g)',
      known: { quantityText: '1/2 cup (120g)', quantity: 120 },
      unit: 'g',
    };
    renderForm({ ...draft, lines: [sugar], steps: [] }, undefined, { readQuantity });
    const line = screen.getByRole('listitem', { name: 'Ingredient 1' });
    const note = within(line).getByRole('status');

    // Unchanged, the number the text goes with is known: nothing to ask the server.
    expect(note).toHaveTextContent(/^= 120 g$/);
    expect(readQuantity).not.toHaveBeenCalled();

    fireEvent.change(within(line).getByLabelText('Amount'), {
      target: { value: '1/2 cup (120 g)' },
    });
    await waitFor(() => expect(readQuantity).toHaveBeenCalledWith('1/2 cup (120 g)', false, 'g'));
    await waitFor(() => expect(note).toHaveTextContent(/^= 120 g$/));

    fireEvent.change(within(line).getByLabelText('Unit'), { target: { value: 'us_cup' } });
    await waitFor(() => expect(note).toHaveTextContent(/^= 0\.5 cup \(US\)$/));
    expect(readQuantity).toHaveBeenLastCalledWith('1/2 cup (120 g)', false, 'us_cup');

    fireEvent.change(within(line).getByLabelText('Unit'), { target: { value: 'g' } });
    fireEvent.change(within(line).getByLabelText('Amount'), { target: { value: '1/2 cup' } });
    expect(
      await within(line).findByText(
        "'1/2 cup' is in cup, but the line's unit is g: set the unit to cup, or type the amount in g.",
      ),
    ).toHaveAttribute('role', 'status');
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

  it('clears "uses a later step" errors when a step is inserted, as its step numbers shift', () => {
    const draft = flapjack();
    renderForm({ ...draft, steps: [...draft.steps].reverse() });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(screen.getByText(/can only use earlier steps/)).toBeInTheDocument();

    // "untick step 2" would now name the wrong step: it is step 3.
    fireEvent.click(screen.getByRole('button', { name: 'Insert step before step 1' }));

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

    openMore(1);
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

    fireEvent.click(screen.getByRole('button', { name: /^Change the ingredient of line 1: / }));
    fireEvent.change(screen.getByLabelText('Ingredient'), { target: { value: 'oat' } });
    fireEvent.click(await screen.findByRole('option', { name: 'oats' }));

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
    await waitFor(() => expect(readQuantity).toHaveBeenCalledWith('1-2', false, 'g'));
    expect(screen.queryByText(/is a range/)).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /^Change the ingredient of line 1: / }));
    fireEvent.change(screen.getByLabelText('Ingredient'), { target: { value: 'curd' } });
    fireEvent.click(await screen.findByRole('option', { name: /Lemon curd/ }));

    expect(
      await screen.findByText("'1-2' is a range; a multiple of a recipe must be one number."),
    ).toBeInTheDocument();
    expect(readQuantity).toHaveBeenLastCalledWith('1-2', true, 'g');
  });
});

describe('RecipeForm: region', () => {
  const regionPicker = () => screen.getByRole('group', { name: /Region/ });

  it('leaves a new recipe’s region to the app, and says how it is worked out', async () => {
    const onSubmit = renderForm(flapjack());

    expect(within(regionPicker()).getByRole('radio', { name: 'Unknown' })).toBeChecked();
    expect(regionPicker()).toHaveAccessibleDescription(
      'Saving works it out from the units and oven temperatures (cups or °F: US; grams or °C: EU/UK), and leaves it unknown when they disagree.',
    );
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(onSubmit).toHaveBeenCalledOnce());
    expect([saved(onSubmit).region, saved(onSubmit).region_inferred]).toEqual([null, true]);
  });

  it('saves a region picked by hand as the cook’s', async () => {
    const onSubmit = renderForm(flapjack());

    fireEvent.click(within(regionPicker()).getByRole('radio', { name: 'EU/UK' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(onSubmit).toHaveBeenCalledOnce());
    expect([saved(onSubmit).region, saved(onSubmit).region_inferred]).toEqual(['eu', false]);
  });

  it('keeps an inferred region through an edit, saying it was inferred', async () => {
    const onSubmit = renderForm({ ...flapjack(), region: 'us', regionInferred: true });

    expect(within(regionPicker()).getByRole('radio', { name: 'US' })).toBeChecked();
    expect(regionPicker()).toHaveAccessibleDescription(
      'Inferred from the recipe; saving keeps it. Pick a region to set it yourself, or Unknown to have it worked out again.',
    );
    fireEvent.change(screen.getByLabelText('Title'), { target: { value: 'Renamed flapjack' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(onSubmit).toHaveBeenCalledOnce());
    expect([saved(onSubmit).region, saved(onSubmit).region_inferred]).toEqual(['us', true]);
  });

  it('sets an inferred region by hand when another is picked', async () => {
    const picked = renderForm({ ...flapjack(), region: 'us', regionInferred: true });
    fireEvent.click(within(regionPicker()).getByRole('radio', { name: 'EU/UK' }));
    expect(regionPicker()).toHaveAccessibleDescription(
      'Egg sizes weigh differently in US and EU/UK recipes.',
    );
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(picked).toHaveBeenCalledOnce());
    expect([saved(picked).region, saved(picked).region_inferred]).toEqual(['eu', false]);
  });

  it('asks for the region to be worked out again when Unknown is picked', async () => {
    const onSubmit = renderForm({ ...flapjack(), region: 'us', regionInferred: true });
    fireEvent.click(within(regionPicker()).getByRole('radio', { name: 'Unknown' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(onSubmit).toHaveBeenCalledOnce());
    expect([saved(onSubmit).region, saved(onSubmit).region_inferred]).toEqual([null, true]);
  });
});

describe('RecipeForm: sub-recipe lines', () => {
  const recipes: Catalogue = {
    search: async () => [{ kind: 'recipe', id: 'r-sponge', name: 'Hazelnut sponge' }],
    createIngredient: async (name) => ({ kind: 'ingredient', id: 'i', name }),
  };

  /** Add a line, type its amount and pick the sponge for it. */
  async function addSpongeLine(amount: string, beforePicking?: () => void) {
    fireEvent.click(screen.getByRole('button', { name: 'Add ingredient' }));
    fireEvent.change(screen.getByLabelText('Amount'), { target: { value: amount } });
    beforePicking?.();
    fireEvent.change(screen.getByLabelText('Ingredient'), { target: { value: 'spon' } });
    fireEvent.click(await screen.findByRole('option', { name: /Hazelnut sponge/ }));
  }

  /** A stored layer cake with one sub-recipe line, as the edit page builds it. */
  function layerCake(unit: string | null, quantityText: string, quantity: number): RecipeDraft {
    return {
      ...emptyDraft(),
      title: 'Layer cake',
      lines: [
        {
          key: 'l-sponge',
          id: 'l-sponge',
          groupLabel: '',
          quantityText,
          known: { quantityText, quantity },
          unit,
          itemSize: null,
          item: { kind: 'recipe', id: 'r-sponge', name: 'Hazelnut sponge' },
          optional: false,
          prepNote: '',
        },
      ],
    };
  }

  const refusal = (status: number, info: unknown) =>
    vi.fn<Submit>(async () => {
      throw Object.assign(new Error(), { status, info });
    });

  const switchButton = (name: 'Batches' | 'Layers' | 'Weight') =>
    within(screen.getByRole('group', { name: 'Count Hazelnut sponge on line 1 in' })).getByRole(
      'button',
      { name },
    );

  /** What the edit pages give a sub-recipe line: the view of an invented sponge of 2 layers. */
  const sized =
    (weighed: boolean): RecipeFormProps['subRecipeSize'] =>
    (_line, show) =>
      show({
        yield_quantity: 2,
        yield_unit: 'layers',
        yield_text: '2 layers',
        measured_weight_g: weighed ? 900 : null,
        measured_weight_text: weighed ? '900 g' : null,
        targets_measured_weight: weighed,
        extra_yields: [],
      });
  const WEIGHED = true;
  const UNWEIGHED = false;

  it('switches a line from batches to weight, converting the amount through what a batch weighs', async () => {
    const onSubmit = renderForm(layerCake('x', '1/2', 0.5), undefined, {
      subRecipeSize: sized(WEIGHED),
    });
    // ½ of a 900 g sponge is 450 g, said beside the switch, with what the sponge makes.
    expect(switchButton('Batches')).toHaveAttribute('aria-pressed', 'true');
    // ½ of 2 layers is 1 of them.
    expect(screen.getByText('= 1 layers · 450 g')).toBeInTheDocument();
    expect(screen.getByText('batch')).toHaveClass('unit-fixed');
    expect(screen.getByText(/makes 2 layers · weighs 900 g/)).toHaveTextContent(
      'Hazelnut sponge makes 2 layers · weighs 900 g',
    );

    fireEvent.click(switchButton('Weight'));

    expect(switchButton('Weight')).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByLabelText('Amount')).toHaveValue('450');
    expect(screen.getByLabelText('Unit')).toHaveValue('g');
    expect(screen.getByText('= ½ batch · 1 layers')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(onSubmit).toHaveBeenCalledOnce());
    expect(saved(onSubmit).lines[0]).toMatchObject({
      id: 'l-sponge',
      quantity_text: '450',
      unit: 'g',
      sub_recipe_id: 'r-sponge',
      ingredient_id: null,
    });
  });

  it('switches a weight back to batches, as a multiple of the recipe', async () => {
    const onSubmit = renderForm(layerCake('g', '300', 300), undefined, {
      subRecipeSize: sized(WEIGHED),
    });
    // 300 g of a 900 g sponge is ⅓ of it, ⅔ of its 2 layers.
    expect(screen.getByText('= ⅓ batch · ⅔ layers')).toBeInTheDocument();

    fireEvent.click(switchButton('Batches'));

    expect(screen.getByLabelText('Amount')).toHaveValue('1/3');
    expect(screen.queryByLabelText('Unit')).not.toBeInTheDocument();
    expect(screen.getByText('= ⅔ layers · 300 g')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(onSubmit).toHaveBeenCalledOnce());
    expect(saved(onSubmit).lines[0]).toMatchObject({ quantity_text: '1/3', unit: 'x' });
  });

  it('counts an unweighed sub-recipe in its own yield, and offers Weight only to say what is missing', async () => {
    const onSubmit = renderForm(layerCake('x', '1/2', 0.5), undefined, {
      subRecipeSize: sized(UNWEIGHED),
    });
    // ½ of 2 layers is 1; with no weight there is no Weight to switch to while an amount is typed.
    expect(screen.getByText('= 1 layers')).toBeInTheDocument();
    expect(
      within(screen.getByRole('group', { name: 'Count Hazelnut sponge on line 1 in' }))
        .getAllByRole('button')
        .map((button) => button.textContent),
    ).toEqual(['Batches', 'Layers']);

    fireEvent.click(switchButton('Layers'));

    expect(switchButton('Layers')).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByLabelText('Amount')).toHaveValue('1');
    expect(screen.getByText('layers')).toHaveClass('unit-fixed');
    expect(screen.queryByLabelText('Unit')).not.toBeInTheDocument();
    expect(screen.getByText('= ½ batch')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(onSubmit).toHaveBeenCalledOnce());
    expect(saved(onSubmit).lines[0]).toMatchObject({ quantity_text: '1', unit: 'layers' });
  });

  it('says what is missing to count an unweighed sub-recipe by weight, and changes nothing', () => {
    renderForm(layerCake('x', '', null as unknown as number), undefined, {
      subRecipeSize: sized(UNWEIGHED),
    });

    fireEvent.click(switchButton('Weight'));

    const said = screen.getByText(
      'Hazelnut sponge has no weight yet: give it one in its own recipe (More details, Weighs) to count it by weight.',
    );
    expect(said.closest('[aria-live="polite"]')).not.toBeNull();
    expect(switchButton('Batches')).toHaveAttribute('aria-pressed', 'true');
    // A new amount is a new start: the refusal goes with the one it was about.
    fireEvent.change(screen.getByLabelText('Amount'), { target: { value: '3' } });
    expect(screen.queryByText(/has no weight yet/)).not.toBeInTheDocument();
    expect(screen.getByText('batches')).toHaveClass('unit-fixed');
  });

  it('says the read-back once typing settles, in the line’s one live region', () => {
    vi.useFakeTimers();
    try {
      renderForm(layerCake('x', '1', 1), undefined, { subRecipeSize: sized(WEIGHED) });
      const live = document.querySelectorAll('.sub-amount [aria-live]');
      expect(live).toHaveLength(1);
      expect(live[0]).toHaveTextContent('Hazelnut sponge, line 1: 2 layers · 900 g');

      fireEvent.change(screen.getByLabelText('Amount'), { target: { value: '2' } });
      // Shown at once, said only once it settles.
      expect(screen.getByText('= 4 layers · 1800 g')).toBeInTheDocument();
      expect(live[0]).toHaveTextContent('Hazelnut sponge, line 1: 2 layers · 900 g');
      act(() => vi.advanceTimersByTime(400));
      expect(live[0]).toHaveTextContent('Hazelnut sponge, line 1: 4 layers · 1800 g');
    } finally {
      vi.useRealTimers();
    }
  });

  it('shows the unit of a line in batches when the unit has an error', async () => {
    const message =
      "'3 pieces' names 'pieces', but the line has no unit; set the unit, or use \"x\" for a multiple of the recipe";
    const onSubmit = refusal(422, {
      detail: [{ type: 'value_error', loc: ['body', 'lines', 0, 'unit'], msg: message }],
    });
    renderForm(layerCake(null, '3 pieces', 3), onSubmit);
    expect(screen.queryByLabelText('Unit')).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    const unit = await screen.findByLabelText('Unit');
    expect(unit).toHaveAccessibleDescription(`${message}.`);
  });

  it.each([
    ['switches the line to the recipe itself where its variants are offered too', true, null],
    ['keeps the line’s variant where they are not', false, 'v-vegan'],
  ])('picking the recipe a line has %s', async (_what, offersVariants, sent) => {
    const cake = layerCake('x', '1', 1);
    cake.lines[0]!.item!.variantId = 'v-vegan';
    const onSubmit = renderForm(cake, undefined, { catalogue: { ...recipes, offersVariants } });

    fireEvent.click(screen.getByRole('button', { name: /^Change the ingredient of line 1: / }));
    fireEvent.change(screen.getByLabelText('Ingredient'), { target: { value: 'spon' } });
    fireEvent.click(await screen.findByRole('option', { name: /^Hazelnut sponge/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(onSubmit).toHaveBeenCalledOnce());
    expect(saved(onSubmit).lines[0]).toMatchObject({
      sub_recipe_id: 'r-sponge',
      sub_recipe_variant_id: sent,
    });
  });

  it('sends a picked recipe with the unit as chosen, counted in batches', async () => {
    const onSubmit = renderForm({ ...emptyDraft(), title: 'Layer cake' }, undefined, {
      catalogue: recipes,
    });

    await addSpongeLine('2');

    // The unit is left alone: the server stores a bare number as a multiple ("x") itself.
    // Nothing known of the sponge here: only batches, said by the word after the amount.
    expect(screen.getByText('batches')).toHaveClass('unit-fixed');
    expect(screen.queryByLabelText('Unit')).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Size')).not.toBeInTheDocument(); // only an ingredient has one
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(onSubmit).toHaveBeenCalledOnce());
    expect(saved(onSubmit).lines).toEqual([
      expect.objectContaining({
        quantity_text: '2',
        unit: null,
        sub_recipe_id: 'r-sponge',
        ingredient_id: null,
        item_size: null,
      }),
    ]);
  });

  it('never turns an amount typed before the recipe was picked into a multiple', async () => {
    // What the server answers for "400 g" with no unit on a sub-recipe line.
    const message =
      "'400 g' names 'g', but the line has no unit; set the unit, or use \"x\" for a multiple of the recipe";
    const onSubmit = refusal(422, {
      detail: [{ type: 'value_error', loc: ['body', 'lines', 0, 'unit'], msg: message }],
    });
    renderForm({ ...emptyDraft(), title: 'Layer cake' }, onSubmit, { catalogue: recipes });

    // The amount sets the unit; the cook takes it back, then picks the recipe.
    await addSpongeLine('400 g', () =>
      fireEvent.change(screen.getByLabelText('Unit'), { target: { value: '' } }),
    );
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(onSubmit).toHaveBeenCalledOnce());
    expect(onSubmit.mock.calls[0]?.[0].lines[0]).toMatchObject({
      quantity_text: '400 g',
      unit: null,
      sub_recipe_id: 'r-sponge',
    });
    expect(screen.getByLabelText('Unit')).toHaveAccessibleDescription(`${message}.`);
  });

  it('takes the unit typed with an amount before the recipe was picked', async () => {
    const onSubmit = renderForm({ ...emptyDraft(), title: 'Layer cake' }, undefined, {
      catalogue: recipes,
    });
    await addSpongeLine('400 g');
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(onSubmit).toHaveBeenCalledOnce());
    expect(saved(onSubmit).lines[0]).toMatchObject({
      quantity_text: '400', // tidied as the amount was left
      unit: 'g',
      sub_recipe_id: 'r-sponge',
    });
  });

  it('takes an amount of a recipe in a unit', async () => {
    const onSubmit = renderForm({ ...emptyDraft(), title: 'Layer cake' }, undefined, {
      catalogue: recipes,
    });

    await addSpongeLine('400');
    // In batches until the unit is typed: then the unit picker is back, and the switch on Weight.
    expect(screen.queryByLabelText('Unit')).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Amount'), { target: { value: '400 g' } });
    expect(screen.getByLabelText('Unit')).toHaveValue('g');
    expect(switchButton('Weight')).toHaveAttribute('aria-pressed', 'true');

    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(onSubmit).toHaveBeenCalledOnce());
    expect(saved(onSubmit).lines[0]).toMatchObject({
      quantity_text: '400 g',
      unit: 'g',
      sub_recipe_id: 'r-sponge',
    });
  });

  it("keeps a stored line's unit when the line is opened", () => {
    renderForm(layerCake('g', '400', 400));

    expect(screen.getByRole('option', { name: 'g', selected: true })).toBeInTheDocument();
  });

  it('shows an amount the sub-recipe yield cannot be converted to beside the unit', async () => {
    const message =
      "'Hazelnut sponge' yields 900 g, which 2 us_cup cannot be converted to without guessing; " +
      'ask for a multiple (unit "x") or an amount in g';
    const onSubmit = refusal(422, {
      detail: [{ type: 'value_error', loc: ['body', 'lines', 0, 'unit'], msg: message }],
    });
    renderForm(layerCake('us_cup', '2', 2), onSubmit);

    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    const unit = screen.getByLabelText('Unit');
    await waitFor(() => expect(unit).toHaveAttribute('aria-invalid', 'true'));
    expect(unit).toHaveAccessibleDescription(`${message}.`);
    // Choosing another unit clears it.
    fireEvent.change(unit, { target: { value: 'x' } });
    expect(screen.queryByText(`${message}.`)).not.toBeInTheDocument();
  });

  it('shows a number typed with a unit word but no unit beside the unit', async () => {
    const message =
      "'3 pieces' names 'pieces', but the line has no unit; set the unit, or use \"x\" for a multiple of the recipe";
    const onSubmit = refusal(422, {
      detail: [{ type: 'value_error', loc: ['body', 'lines', 0, 'unit'], msg: message }],
    });
    renderForm(layerCake(null, '3 pieces', 3), onSubmit);

    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    expect(await screen.findByText(`${message}.`)).toBeInTheDocument();
  });

  it('shows a range refused on a sub-recipe line beside the amount', async () => {
    const message = 'a sub-recipe line takes a single amount or multiple, not a range';
    const onSubmit = refusal(422, {
      detail: [{ type: 'value_error', loc: ['body', 'lines', 0, 'quantity_text'], msg: message }],
    });
    renderForm(layerCake('x', '1-2', 2), onSubmit);

    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    const amount = screen.getByLabelText('Amount');
    await waitFor(() => expect(amount).toHaveAttribute('aria-invalid', 'true'));
    expect(amount).toHaveAccessibleDescription(
      'A sub-recipe line takes a single amount or multiple, not a range.',
    );
  });

  it('shows a refused cycle above the form', async () => {
    const onSubmit = refusal(409, {
      detail:
        "'Hazelnut sponge' already contains 'Layer cake', so it cannot be a sub-recipe of 'Layer cake'",
    });
    renderForm(layerCake('x', '2', 2), onSubmit);

    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    expect(await screen.findByRole('alert')).toHaveTextContent(
      "Could not save: 'Hazelnut sponge' already contains 'Layer cake', so it cannot be a " +
        "sub-recipe of 'Layer cake'",
    );
  });
});

describe('inserting a step', () => {
  /** Type into the step the form just focused, save, and return the steps as sent. */
  async function typeAndSave(onSubmit: ReturnType<typeof vi.fn<Submit>>, text: string) {
    fireEvent.change(document.activeElement!, { target: { value: text } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(onSubmit).toHaveBeenCalledOnce());
    return saved(onSubmit).steps.map((s) => [s.id ?? null, s.text, s.input_lines, s.input_steps]);
  }

  it('inserts a step before the first one and moves focus to its text', async () => {
    const onSubmit = renderForm(flapjack());

    fireEvent.click(screen.getByRole('button', { name: 'Insert step before step 1' }));

    const first = screen.getByRole('listitem', { name: 'Step 1' });
    expect(within(first).getByRole('textbox', { name: 'Step 1' })).toHaveFocus();
    expect(within(first).getByRole('textbox', { name: 'Step 1' })).toHaveValue('');
    expect(
      within(screen.getByRole('listitem', { name: 'Step 2' })).getByRole('textbox', {
        name: 'Step 2',
      }),
    ).toHaveValue('Melt the syrup.');
    // Lines: oats (0), syrup (1). Mixing uses the melted syrup, which is now step 1.
    expect(await typeAndSave(onSubmit, 'Line the tin.')).toEqual([
      [null, 'Line the tin.', [], []],
      ['s-melt', 'Melt the syrup.', [1], []],
      ['s-mix', 'Stir in the oats and bake.', [0], [1]],
    ]);
  });

  it('inserts a step between two and moves focus to its text', async () => {
    const onSubmit = renderForm(flapjack());

    fireEvent.click(screen.getByRole('button', { name: 'Insert step before step 2' }));

    expect(screen.getByRole('textbox', { name: 'Step 2' })).toHaveFocus();
    expect(screen.getByRole('textbox', { name: 'Step 3' })).toHaveValue(
      'Stir in the oats and bake.',
    );
    // Mixing still uses melting, step 0; the "Uses" list of step 3 offers both earlier steps.
    expect(await typeAndSave(onSubmit, 'Warm the oats.')).toEqual([
      ['s-melt', 'Melt the syrup.', [1], []],
      [null, 'Warm the oats.', [], []],
      ['s-mix', 'Stir in the oats and bake.', [0], [0]],
    ]);
  });

  it('adds a step at the end with "Add step" and moves focus to its text', async () => {
    const onSubmit = renderForm(flapjack());

    fireEvent.click(screen.getByRole('button', { name: 'Add step' }));

    expect(screen.getByRole('textbox', { name: 'Step 3' })).toHaveFocus();
    expect(await typeAndSave(onSubmit, 'Cut into squares.')).toEqual([
      ['s-melt', 'Melt the syrup.', [1], []],
      ['s-mix', 'Stir in the oats and bake.', [0], [0]],
      [null, 'Cut into squares.', [], []],
    ]);
  });

  it('offers a place before every step, and none after the last (that is "Add step")', () => {
    renderForm(flapjack());
    expect(
      screen
        .getAllByRole('button', { name: /^Insert step before/ })
        .map((b) => b.getAttribute('aria-label')),
    ).toEqual(['Insert step before step 1', 'Insert step before step 2']);
  });

  it('offers no insert place when there are no steps', () => {
    renderForm({ ...flapjack(), steps: [] });
    expect(screen.queryByRole('button', { name: /^Insert step/ })).toBeNull();
    expect(screen.getByRole('button', { name: 'Add step' })).toBeInTheDocument();
  });
});

describe('step input portions', () => {
  it('gives each used input a "how much" field and sends what is typed', async () => {
    const onSubmit = renderForm(flapjack());
    const mix = screen.getByRole('listitem', { name: 'Step 2' });
    // Only used inputs have one: the syrup is not used by step 2.
    expect(within(mix).queryByRole('textbox', { name: /How much of .*golden syrup/ })).toBeNull();

    fireEvent.change(within(mix).getByRole('textbox', { name: 'How much of 200 g oats' }), {
      target: { value: '½' },
    });
    fireEvent.change(within(mix).getByRole('textbox', { name: 'How much of step 1' }), {
      target: { value: '1/3' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(onSubmit).toHaveBeenCalledOnce());
    expect(saved(onSubmit).steps.map((s) => s.portions)).toEqual([
      [],
      [
        { line: 0, text: '½' },
        { step: 0, text: '1/3' },
      ],
    ]);
  });

  it('a newly ticked input gets a field, and an unticked one loses it', () => {
    renderForm(flapjack());
    const mix = screen.getByRole('listitem', { name: 'Step 2' });

    // Step 1 uses the syrup already: it waits under "Show all".
    fireEvent.click(within(mix).getByRole('button', { name: /^Show the other/ }));
    fireEvent.click(within(mix).getByRole('checkbox', { name: /golden syrup/ }));
    expect(within(mix).getByRole('textbox', { name: /How much of .*golden syrup/ })).toHaveValue(
      '',
    );
    fireEvent.click(within(mix).getByRole('checkbox', { name: '200 g oats' }));
    expect(within(mix).queryByRole('textbox', { name: 'How much of 200 g oats' })).toBeNull();
  });

  it("shows the server's refusal of a portion on its field, and clears it on typing", async () => {
    const onSubmit = vi.fn<Submit>(async () => {
      throw Object.assign(new Error(), {
        status: 422,
        info: {
          detail: [
            {
              type: 'value_error',
              loc: ['body', 'steps', 1, 'portions', 0, 'text'],
              msg: "'½ cup' is in 'cup', which can't be converted to the line's unit (g) without guessing",
            },
          ],
        },
      });
    });
    const draft = flapjack();
    draft.steps[1] = { ...draft.steps[1]!, portions: { 'l-oats': '½ cup' } };
    renderForm(draft, onSubmit);
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    const field = await screen.findByRole('textbox', { name: 'How much of 200 g oats' });
    await waitFor(() => expect(field).toHaveAttribute('aria-invalid', 'true'));
    expect(field).toHaveAccessibleDescription(
      "'½ cup' is in 'cup', which can't be converted to the line's unit (g) without guessing.",
    );
    // On the field only, not repeated at the foot of the step.
    expect(screen.getAllByText(/can't be converted/)).toHaveLength(1);

    fireEvent.change(field, { target: { value: '50 g' } });
    expect(field).not.toHaveAttribute('aria-invalid');
  });
});

describe('RecipeForm: servings and measured weight', () => {
  const NUDGE = 'Weigh what it makes, so it can be used by amount in other recipes.';

  it('saves one number of servings, a range, and a measured weight', async () => {
    const onSubmit = renderForm({ ...flapjack(), yieldQuantity: '12', yieldUnit: 'bars' });

    fireEvent.change(screen.getByLabelText('Serves'), { target: { value: '12' } });
    fireEvent.change(screen.getByLabelText('Serves up to (optional)'), { target: { value: '16' } });
    fireEvent.change(screen.getByLabelText('Weighs (g)'), { target: { value: '640' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(onSubmit).toHaveBeenCalledOnce());
    const body = saved(onSubmit);
    expect([body.servings_low, body.servings_high, body.measured_weight_g]).toEqual([12, 16, 640]);
  });

  it('nudges to weigh a recipe whose yield is not a weight or volume, until it is weighed', () => {
    renderForm({ ...flapjack(), yieldQuantity: '12', yieldUnit: 'bars' });
    const weight = screen.getByLabelText('Weighs (g)');
    expect(weight).toHaveAccessibleDescription(NUDGE);

    fireEvent.change(weight, { target: { value: '640' } });
    expect(screen.queryByText(NUDGE)).not.toBeInTheDocument();
  });

  it('does not nudge when the yield is already a weight', () => {
    renderForm({ ...flapjack(), yieldQuantity: '640', yieldUnit: 'g' });
    expect(screen.queryByText(NUDGE)).not.toBeInTheDocument();
  });

  it('says a high end of servings needs a low one, on the low input', () => {
    const onSubmit = renderForm(flapjack());

    fireEvent.change(screen.getByLabelText('Serves up to (optional)'), { target: { value: '16' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    const low = screen.getByLabelText('Serves');
    expect(low).toHaveAttribute('aria-invalid', 'true');
    expect(low).toHaveAccessibleDescription('Enter the low end too, or move this number there.');
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it("shows the server's refusal of a measured weight on its input", async () => {
    const refuse = vi.fn<Submit>(async () => {
      throw Object.assign(new Error(), {
        status: 422,
        info: {
          detail: [
            {
              type: 'value_error',
              loc: ['body', 'measured_weight_g'],
              msg: 'measured_weight_g must be a positive number of grams',
            },
          ],
        },
      });
    });
    renderForm(flapjack(), refuse);

    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    const weight = screen.getByLabelText('Weighs (g)');
    await waitFor(() => expect(weight).toHaveAttribute('aria-invalid', 'true'));
    // The error, then the nudge: the flapjack's yield is no weight, and nothing is weighed yet.
    expect(weight).toHaveAccessibleDescription(
      'Measured_weight_g must be a positive number of grams. Weigh what it makes, so it can be used by amount in other recipes.',
    );
  });
});

describe('RecipeForm: the ingredient line card', () => {
  const amount = (n: number) => lineOf(n).getByLabelText('Amount');
  const type = (field: HTMLElement, value: string) =>
    fireEvent.change(field, { target: { value } });
  const press = (key: string) => fireEvent.keyDown(document.activeElement!, { key });
  const save = async (onSubmit: ReturnType<typeof vi.fn<Submit>>) => {
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(onSubmit).toHaveBeenCalledOnce());
    return saved(onSubmit).lines;
  };
  const headings = () =>
    screen
      .queryAllByRole('textbox', { name: /^Group heading/ })
      .map((input) => (input as HTMLInputElement).value);

  /** Flapjack lines a, b in Base and c in Topping. */
  function grouped(): RecipeDraft {
    const draft = flapjack();
    const line = (key: string, groupLabel: string): LineDraft => ({
      ...draft.lines[0]!,
      key,
      id: key,
      groupLabel,
    });
    return {
      ...draft,
      lines: [line('a', 'Base'), line('b', 'Base'), line('c', 'Topping')],
      steps: [],
    };
  }

  it('shows amount, unit, ingredient, prep note and Optional, and the rest behind ⋯', () => {
    renderForm(flapjack());
    const oats = lineOf(1);
    for (const label of ['Amount', 'Unit', 'Prep note', 'Optional'])
      expect(oats.getByLabelText(label)).toBeVisible();
    expect(oats.getByRole('group', { name: 'Ingredient' })).toHaveTextContent('oats');
    const more = oats.getByRole('button', { name: 'More for line 1' });
    expect(more).toHaveAttribute('aria-expanded', 'false');
    expect(oats.queryByLabelText('Size')).toBeNull();
    expect(oats.queryByRole('button', { name: /^(Move|Remove) line/ })).toBeNull();

    fireEvent.click(more);
    expect(more).toHaveAttribute('aria-expanded', 'true');
    const panel = within(oats.getByRole('group', { name: 'More for line 1' }));
    expect(panel.getByLabelText('Size')).toBeVisible();
    expect(panel.queryByLabelText('Group')).toBeNull(); // its heading names it
    expect(panel.getAllByRole('button').map((b) => b.getAttribute('aria-label'))).toEqual([
      'Add a line above line 1',
      'Add a line below line 1',
      'Move line 1 up',
      'Move line 1 down',
      'Remove line 1',
    ]);
    fireEvent.click(more);
    expect(oats.queryByLabelText('Size')).toBeNull();
  });

  it('says a size chosen behind ⋯ on the card', async () => {
    const onSubmit = renderForm(flapjack());
    expect(lineOf(1).queryByText(/^Size:/)).toBeNull();
    openMore(1);
    type(lineOf(1).getByLabelText('Size'), 'l');
    fireEvent.click(lineOf(1).getByRole('button', { name: 'More for line 1' }));
    expect(lineOf(1).getByText('Size: large')).toBeVisible();
    expect((await save(onSubmit)).map((l) => l.item_size)).toEqual(['l', null]);
  });

  it('opens ⋯ where something behind it was refused', async () => {
    const onSubmit = vi.fn<Submit>(async () => {
      throw Object.assign(new Error(), {
        status: 422,
        info: {
          detail: [
            { type: 'value_error', loc: ['body', 'lines', 1, 'item_size'], msg: 'not a size' },
          ],
        },
      });
    });
    renderForm(flapjack(), onSubmit);
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    const size = await lineOf(2).findByLabelText('Size');
    await waitFor(() => expect(size).toHaveFocus());
    expect(size).toHaveAccessibleDescription('Not a size.');
    // It cannot be closed on an error, and its button says so.
    const more = lineOf(2).getByRole('button', { name: 'More for line 2' });
    expect(more).toHaveAttribute('aria-expanded', 'true');
    expect(more).toBeDisabled();
    // Answered, it stays open under the cook's hands, and closes again.
    type(size, 'l');
    expect(size).toBeVisible();
    expect(more).toBeEnabled();
    fireEvent.click(more);
    expect(lineOf(2).queryByLabelText('Size')).toBeNull();
  });

  it('shows what was refused of a group’s name at its heading', async () => {
    const onSubmit = vi.fn<Submit>(async () => {
      throw Object.assign(new Error(), {
        status: 422,
        info: {
          detail: [
            { type: 'value_error', loc: ['body', 'lines', 1, 'group_label'], msg: 'too long' },
          ],
        },
      });
    });
    renderForm(grouped(), onSubmit);
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    const heading = screen.getByRole('textbox', { name: 'Group heading above line 1' });
    await waitFor(() => expect(heading).toHaveFocus());
    expect(heading).toHaveAccessibleDescription('Too long.');
  });

  it('puts the cook in a new line’s amount', () => {
    renderForm(flapjack());
    fireEvent.click(screen.getByRole('button', { name: 'Add ingredient' }));
    expect(amount(3)).toHaveFocus();
  });

  it('sets the unit from the amount typed, and says nothing more under it', async () => {
    const readQuantity = vi.fn<ReadQuantity>(async () => ({ quantity: 250, problem: null }));
    const onSubmit = renderForm({ ...emptyDraft(), title: 'Porridge' }, undefined, {
      readQuantity,
    });
    fireEvent.click(screen.getByRole('button', { name: 'Add ingredient' }));
    type(amount(1), '250 g');
    expect(lineOf(1).getByLabelText('Unit')).toHaveValue('g');
    await waitFor(() => expect(readQuantity).toHaveBeenCalledWith('250 g', false, 'g'));
    await readQuantity.mock.results[0]!.value;
    expect(lineOf(1).getAllByRole('status')[0]).toBeEmptyDOMElement();

    type(screen.getByRole('combobox', { name: 'Ingredient' }), 'oat');
    await screen.findByRole('listbox');
    screen.getByRole('combobox', { name: 'Ingredient' }).focus();
    press('Enter');
    // Tidied as focus left it, which picking the ingredient right after does not undo.
    expect(await save(onSubmit)).toEqual([
      expect.objectContaining({ quantity_text: '250', unit: 'g', ingredient_id: 'i-oats' }),
    ]);
  });

  it('leaves the number alone in the amount once the cook leaves it, its unit being beside it', async () => {
    const onSubmit = renderForm({ ...emptyDraft(), title: 'Porridge' });
    fireEvent.click(screen.getByRole('button', { name: 'Add ingredient' }));
    type(amount(1), '175 g');
    expect(amount(1)).toHaveValue('175 g'); // not while typing
    fireEvent.blur(amount(1));
    expect(amount(1)).toHaveValue('175');
    expect(lineOf(1).getByLabelText('Unit')).toHaveValue('g');
    // Gone back to, the unit still follows what is typed.
    type(amount(1), '2 cups');
    expect(lineOf(1).getByLabelText('Unit')).toHaveValue('us_cup');
    type(amount(1), '2 cups, packed');
    fireEvent.blur(amount(1));
    expect(amount(1)).toHaveValue('2 cups, packed');
    type(amount(1), '175 g');
    fireEvent.blur(amount(1));

    type(lineOf(1).getByRole('combobox', { name: 'Ingredient' }), 'oat');
    fireEvent.click(await lineOf(1).findByRole('option', { name: 'oats' }));
    expect(await save(onSubmit)).toEqual([
      expect.objectContaining({ quantity_text: '175', unit: 'g' }),
    ]);
    expect(saved(onSubmit).lines[0]).not.toHaveProperty('quantity'); // the server reads it
  });

  it('never tidies a loaded amount the cook did not change, or typed back', async () => {
    const draft = flapjack();
    draft.lines[0] = {
      ...draft.lines[0]!,
      quantityText: '200 g',
      known: { quantityText: '200 g', quantity: 200, unit: 'g' },
    };
    const onSubmit = renderForm(draft);
    fireEvent.focus(amount(1));
    fireEvent.blur(amount(1));
    expect(amount(1)).toHaveValue('200 g');
    type(amount(1), '200');
    type(amount(1), '200 g');
    fireEvent.blur(amount(1));
    expect(amount(1)).toHaveValue('200 g');
    expect((await save(onSubmit))[0]).toMatchObject({ quantity_text: '200 g', quantity: 200 });
  });

  it('never takes a unit chosen by hand for one the amount set', () => {
    renderForm({ ...emptyDraft(), title: 'Porridge' });
    fireEvent.click(screen.getByRole('button', { name: 'Add ingredient' }));
    const unit = lineOf(1).getByLabelText('Unit');
    type(amount(1), '250 g');
    type(unit, 'lb');
    type(unit, 'g');
    type(amount(1), '2 cups');
    expect(unit).toHaveValue('g');
  });

  it('shows the unit an amount sets where "Other" was chosen and left empty', () => {
    renderForm({ ...emptyDraft(), title: 'Porridge' });
    fireEvent.click(screen.getByRole('button', { name: 'Add ingredient' }));
    type(lineOf(1).getByLabelText('Unit'), '__other__');
    type(amount(1), '250 g');
    expect(lineOf(1).getByLabelText('Unit')).toHaveValue('g');
    expect(lineOf(1).queryByLabelText('Unit of line 1, typed')).toBeNull();
  });

  it('says what a stored amount naming a unit is without one', () => {
    const draft = flapjack();
    draft.lines[0] = {
      ...draft.lines[0]!,
      quantityText: '250 g',
      known: { quantityText: '250 g', quantity: 250, unit: null },
      unit: null,
    };
    renderForm(draft, undefined, { readQuantity: vi.fn<ReadQuantity>() });
    expect(lineOf(1).getByText('= 250')).toHaveAttribute('role', 'status');
  });

  it('leaves a unit the cook chose alone', () => {
    renderForm(flapjack());
    type(amount(2), '45 g');
    expect(lineOf(2).getByLabelText('Unit')).toHaveValue('__other__'); // us_tbsp, not in UNITS
    expect(lineOf(2).getByLabelText('Unit of line 2, typed')).toHaveValue('us_tbsp');
  });

  it('adds a group heading with a line under it, and names every line added there', async () => {
    const onSubmit = renderForm(flapjack());
    fireEvent.click(screen.getByRole('button', { name: 'Add group heading' }));
    const heading = screen.getByRole('textbox', { name: 'Group heading above line 3' });
    expect(heading).toHaveFocus();
    type(heading, 'T');
    type(heading, 'Topping');
    // Enter goes on to the line under it, and does not save the form.
    expect(fireEvent.keyDown(heading, { key: 'Enter' })).toBe(false);
    expect(amount(3)).toHaveFocus();
    fireEvent.click(screen.getByRole('button', { name: 'Add ingredient' }));
    expect(headings()).toEqual(['Topping']);
    for (const n of [3, 4]) {
      type(lineOf(n).getByRole('combobox', { name: 'Ingredient' }), 'oat');
      fireEvent.click(await lineOf(n).findByRole('option', { name: 'oats' }));
    }
    expect((await save(onSubmit)).map((l) => l.group_label)).toEqual([
      null,
      null,
      'Topping',
      'Topping',
    ]);
  });

  it('shows a stored recipe’s groups as headings, to rename and remove', async () => {
    const onSubmit = renderForm(grouped());
    expect(headings()).toEqual(['Base', 'Topping']);
    const base = screen.getByRole('textbox', { name: 'Group heading above line 1' });
    // Typed to the very name of the group below, and past it: still a heading of its own.
    type(base, 'Topping');
    type(base, '');
    type(base, 'Biscuit');
    expect(headings()).toEqual(['Biscuit', 'Topping']);
    fireEvent.click(screen.getByRole('button', { name: 'Remove the group heading above line 3' }));
    expect(headings()).toEqual(['Biscuit']);
    expect(amount(3)).toHaveFocus();
    expect((await save(onSubmit)).map((l) => l.group_label)).toEqual([
      'Biscuit',
      'Biscuit',
      'Biscuit',
    ]);
  });

  it('keeps what is typed in a line when a line is added above it, or it moves up, to the top', () => {
    renderForm({ ...emptyDraft(), title: 'Porridge' });
    for (let n = 0; n < 2; n++)
      fireEvent.click(screen.getByRole('button', { name: 'Add ingredient' }));
    const box = (n: number) => lineOf(n).getByRole('combobox', { name: 'Ingredient' });
    // Typed, not picked: only the box holds it.
    type(box(1), 'rolled');
    openMore(1);
    fireEvent.click(screen.getByRole('button', { name: 'Add a line above line 1' }));
    expect(box(2)).toHaveDisplayValue('rolled');
    type(box(3), 'maple');
    openMore(3);
    fireEvent.click(screen.getByRole('button', { name: 'Move line 3 up' }));
    fireEvent.click(screen.getByRole('button', { name: 'Move line 2 up' }));
    expect(box(1)).toHaveDisplayValue('maple');
    expect(box(3)).toHaveDisplayValue('rolled');
  });

  it('adds a line below another, there, with the cursor in it; each step keeps its lines', async () => {
    const onSubmit = renderForm(flapjack());
    openMore(1);
    fireEvent.click(screen.getByRole('button', { name: 'Add a line below line 1' }));
    // The new line is line 2, empty, and its amount has the cursor; the syrup is line 3.
    expect(amount(2)).toHaveFocus();
    expect(amount(2)).toHaveDisplayValue('');
    expect(amount(3)).toHaveDisplayValue('3');
    type(amount(2), '1 tsp');
    type(lineOf(2).getByRole('combobox', { name: 'Ingredient' }), 'oat');
    fireEvent.click(await lineOf(2).findByRole('option', { name: 'oats' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(onSubmit).toHaveBeenCalledOnce());
    const body = saved(onSubmit);
    expect(body.lines.map((l) => [l.id ?? null, l.quantity_text])).toEqual([
      ['l-oats', '200'],
      [null, '1 tsp'],
      ['l-syrup', '3'],
    ]);
    // Melting still uses the syrup, now line 3 (index 2); mixing the oats, line 1.
    expect(body.steps.map((s) => [s.id, s.input_lines, s.input_steps])).toEqual([
      ['s-melt', [2], []],
      ['s-mix', [0], [0]],
    ]);
  });

  it('adds a line above the first of a group, in that group under its heading', async () => {
    const onSubmit = renderForm(grouped());
    openMore(3);
    fireEvent.click(screen.getByRole('button', { name: 'Add a line above line 3' }));
    expect(amount(3)).toHaveFocus();
    expect(headings()).toEqual(['Base', 'Topping']);
    expect(
      within(screen.getByRole('list', { name: 'Topping' }))
        .getAllByRole('listitem')
        .map((item) => item.getAttribute('aria-label')),
    ).toEqual(['Ingredient 3', 'Ingredient 4']);
    type(lineOf(3).getByRole('combobox', { name: 'Ingredient' }), 'oat');
    fireEvent.click(await lineOf(3).findByRole('option', { name: 'oats' }));
    expect((await save(onSubmit)).map((l) => [l.id ?? null, l.group_label])).toEqual([
      ['a', 'Base'],
      ['b', 'Base'],
      [null, 'Topping'],
      ['c', 'Topping'],
    ]);
  });

  it('moves a line past a heading into the group on its other side, and says so', async () => {
    const onSubmit = renderForm(grouped());
    openMore(2);
    fireEvent.click(screen.getByRole('button', { name: 'Move line 2 down' }));
    expect(screen.getByRole('button', { name: 'Move line 2 down' })).toHaveFocus();
    expect(screen.getByText('Line 2 is now in Topping.')).toHaveAttribute('role', 'status');
    expect((await save(onSubmit)).map((l) => [l.id, l.group_label])).toEqual([
      ['a', 'Base'],
      ['b', 'Topping'],
      ['c', 'Topping'],
    ]);
  });

  it('keeps ⋯ open on a line moved into another group', () => {
    renderForm(grouped());
    openMore(3);
    fireEvent.click(screen.getByRole('button', { name: 'Move line 3 up' }));
    expect(screen.getByRole('button', { name: 'Move line 3 up' })).toHaveFocus();
    expect(headings()).toEqual(['Base']);
  });

  it('puts each group’s lines in a list of their own, named after it, its heading outside', () => {
    const draft = grouped();
    draft.lines.unshift({ ...draft.lines[0]!, key: 'z', id: 'z', groupLabel: '' });
    renderForm(draft);
    const lists = ['Ingredients', 'Base', 'Topping'].map((name) =>
      screen.getByRole('list', { name }),
    );
    expect(lists.map((list) => within(list).getAllByRole('listitem').length)).toEqual([1, 2, 1]);
    expect(lists.map((list) => within(list).queryAllByRole('textbox', { name: /^Group/ }))).toEqual(
      [[], [], []],
    );
    expect(lists.map((list) => list.getAttribute('start'))).toEqual(['1', '2', '4']);
  });

  it('removes a heading left without a name, and says where its lines are', async () => {
    const onSubmit = renderForm(grouped());
    fireEvent.click(screen.getByRole('button', { name: 'Add group heading' }));
    const heading = screen.getByRole('textbox', { name: 'Group heading above line 4' });
    expect(heading).toHaveFocus();
    // Not while its own ✕ is gone to, only once it is left.
    act(() =>
      screen.getByRole('button', { name: 'Remove the group heading above line 4' }).focus(),
    );
    expect(headings()).toEqual(['Base', 'Topping', '']);
    act(() => amount(4).focus());
    expect(headings()).toEqual(['Base', 'Topping']);
    expect(amount(4)).toHaveFocus();
    expect(
      screen.getAllByText('A heading needs a name. The lines under it are in Topping now.'),
    ).toHaveLength(2); // where it stood, and said to who cannot see that
    type(lineOf(4).getByRole('combobox', { name: 'Ingredient' }), 'oat');
    fireEvent.click(await lineOf(4).findByRole('option', { name: 'oats' }));
    expect((await save(onSubmit)).map((l) => l.group_label)).toEqual([
      'Base',
      'Base',
      'Topping',
      'Topping',
    ]);
  });

  it('makes one group of two headings in a row with one name, and says so', async () => {
    const onSubmit = renderForm(grouped());
    const topping = screen.getByRole('textbox', { name: 'Group heading above line 3' });
    act(() => topping.focus());
    type(topping, 'Base');
    expect(headings()).toEqual(['Base', 'Base']); // it may become another name yet
    expect(fireEvent.keyDown(topping, { key: 'Enter' })).toBe(false);
    expect(headings()).toEqual(['Base']);
    expect(amount(3)).toHaveFocus();
    expect(screen.getAllByText('Two headings in a row were Base: they are one now.')).toHaveLength(
      2,
    );
    expect((await save(onSubmit)).map((l) => l.group_label)).toEqual(['Base', 'Base', 'Base']);
  });

  it('changes nothing of a stored recipe whose last lines are in no group, looked at', async () => {
    const draft = grouped();
    draft.lines[2]!.groupLabel = '';
    const onDirtyChange = vi.fn<(dirty: boolean) => void>();
    renderForm(draft, undefined, { onDirtyChange });
    expect(headings()).toEqual(['Base', '']);
    act(() => screen.getByRole('textbox', { name: 'Group heading above line 3' }).focus());
    act(() => amount(3).focus());
    expect(headings()).toEqual(['Base', '']);
    expect(onDirtyChange).not.toHaveBeenCalledWith(true);
  });
});

describe('RecipeForm: the "More details" fold (#388)', () => {
  const fold = () => screen.getByText(/^More details/, { selector: 'summary' }).closest('details')!;

  it('folds away the yield label, tin size and weight of a recipe that has none of them', () => {
    renderForm(flapjack());

    expect(fold()).not.toHaveAttribute('open');
    for (const label of ['Or a yield label', 'Tin size', 'Weighs (g)']) {
      expect(fold()).toContainElement(screen.getByLabelText(label));
    }
    // Complexity is an important detail: it stays out of the fold, with the times and servings.
    for (const label of ['Complexity (1–10)', 'Work time (min)', 'Total time (min)', 'Serves']) {
      expect(fold()).not.toContainElement(screen.getByLabelText(label));
    }
  });

  it.each([
    ['a yield label', { yieldLabel: 'one 20 cm traybake' }],
    ['a tin size', { tinSize: '20 cm square' }],
    ['a weight', { measuredWeight: '640' }],
  ])('opens by itself for a recipe that has %s', (_, filled) => {
    renderForm({ ...flapjack(), ...filled });
    expect(fold()).toHaveAttribute('open');
  });

  it('opens itself to show an error on a field inside it', async () => {
    const refuse = vi.fn<Submit>(async () => {
      throw Object.assign(new Error(), {
        status: 422,
        info: {
          detail: [{ type: 'value_error', loc: ['body', 'tin_size'], msg: 'Tin size is too long' }],
        },
      });
    });
    renderForm(flapjack(), refuse);
    expect(fold()).not.toHaveAttribute('open');

    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() =>
      expect(screen.getByLabelText('Tin size')).toHaveAttribute('aria-invalid', 'true'),
    );
    expect(fold()).toHaveAttribute('open');
  });

  it('keeps the weigh nudge in sight while the fold is shut', () => {
    renderForm({ ...flapjack(), yieldQuantity: '12', yieldUnit: 'bars' });
    const nudge = screen.getByText(
      'Weigh what it makes, so it can be used by amount in other recipes.',
    );
    expect(fold()).not.toHaveAttribute('open');
    expect(fold()).not.toContainElement(nudge);
    expect(screen.getByLabelText('Weighs (g)')).toHaveAccessibleDescription(nudge.textContent!);
  });

  it('opens again, with the field focused, on an error after the cook shut it', async () => {
    const refuse = vi.fn<Submit>(async () => {
      throw Object.assign(new Error(), {
        status: 422,
        info: {
          detail: [{ type: 'value_error', loc: ['body', 'tin_size'], msg: 'Tin size is too long' }],
        },
      });
    });
    renderForm({ ...flapjack(), tinSize: 'a very long tin' }, refuse);
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(screen.getByLabelText('Tin size')).toHaveFocus());

    // Shut by the cook, with the error still there; the same refusal again opens it.
    fireEvent.click(screen.getByText(/^More details/, { selector: 'summary' }));
    act(() => {
      fold().open = false;
      fold().dispatchEvent(new Event('toggle'));
    });
    expect(fold()).not.toHaveAttribute('open');
    const save = screen.getByRole('button', { name: 'Save' });
    save.focus();
    fireEvent.click(save);

    await waitFor(() => expect(screen.getByLabelText('Tin size')).toHaveFocus());
    expect(refuse).toHaveBeenCalledTimes(2);
    expect(fold()).toHaveAttribute('open');
  });

  it('opens on a new error the form finds in it, even after the cook shut it', async () => {
    const onSubmit = renderForm(flapjack());
    fireEvent.click(screen.getByText(/^More details/, { selector: 'summary' }));
    fireEvent.change(screen.getByLabelText('Weighs (g)'), { target: { value: '-5' } });
    act(() => {
      fold().open = false;
      fold().dispatchEvent(new Event('toggle'));
    });
    expect(fold()).not.toHaveAttribute('open');

    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() =>
      expect(screen.getByLabelText('Weighs (g)')).toHaveAttribute('aria-invalid', 'true'),
    );
    expect(fold()).toHaveAttribute('open');
    expect(screen.getByLabelText('Weighs (g)')).toHaveFocus();
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it('saves what is typed in the fold once it is opened', async () => {
    const onSubmit = renderForm(flapjack());

    fireEvent.click(screen.getByText(/^More details/, { selector: 'summary' }));
    fireEvent.change(screen.getByLabelText('Tin size'), { target: { value: '20 cm square' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(onSubmit).toHaveBeenCalledOnce());
    expect(saved(onSubmit).tin_size).toBe('20 cm square');
    expect(fold()).toHaveAttribute('open');
  });
});
