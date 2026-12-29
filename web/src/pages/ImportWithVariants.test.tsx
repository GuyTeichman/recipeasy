import { QueryClient } from '@tanstack/react-query';
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { getGetImportQueryKey, getListImportsQueryKey } from '../api/generated/recipeasy';
import type { Draft, ImportJobOut } from '../api/generated/recipeasy.schemas';
import { DISCARD_QUESTION } from '../recipe-form/useUnsavedChangesWarning';
import { fakeApi, type Routes } from '../test/fakeApi';
import {
  BASE_JOB,
  COCOA_AT,
  cocoaDraft,
  cocoaProposal,
  IMPORTS,
  job,
  LEMON_AT,
  lemonDraft,
  lemonProposal,
  routes,
  spongeDraft,
  STAND_IN,
} from '../test/importVariants';
import { renderApp } from '../test/render';

/** An import that came with variants, saved from one page (#378). The server is faked. */

afterEach(() => vi.restoreAllMocks());

const SAVED = { id: 'r-sponge', warnings: [] };
const BATCH = 'POST /api/imports/j-base/save-with-variations';
const card = (name: string) => screen.findByRole('listitem', { name });
const LEMON = 'Invented lemon sponge';
const COCOA = 'Invented cocoa sponge';
const WORDS = 'The changes shown do all of this';

/** The server keeping the cocoa sponge's draft: each version is proposed anew. */
function keeping(extra: Routes = {}) {
  let stored: ImportJobOut = job('j-cocoa', cocoaDraft());
  let version = 0;
  return routes({
    'GET /api/imports/j-cocoa': () => [200, stored],
    'PUT /api/imports/j-cocoa/draft': (body) => {
      version += 1;
      stored = { ...stored, draft: body as Draft, updated_at: `2026-12-02T10:00:0${version}Z` };
      return [200, stored];
    },
    'POST /api/imports/j-cocoa/variant-proposal': () => [
      200,
      {
        ...cocoaProposal(),
        name: stored.draft?.title ?? null,
        draft_updated_at: stored.updated_at,
      },
    ],
    ...extra,
  });
}

describe('an import with its variants', () => {
  it('shows what each changes, and saves the recipe and the ticked ones in one request', async () => {
    const calls = fakeApi(routes({ [BATCH]: () => [201, { recipe: SAVED, variants: [] }] }));
    const { router } = renderApp('/imports/j-base');

    expect(await screen.findByRole('heading', { level: 1 })).toHaveTextContent('Invented sponge');
    expect(screen.getByText(/3 ingredients, 2 steps/)).not.toHaveTextContent('needs you');
    expect(screen.getByRole('heading', { name: 'Variants found with it (2)' })).toBeVisible();
    const cocoa = await card(COCOA);
    // Sure of each change: nothing is asked, and the changes are folded away until wanted.
    fireEvent.click(await within(cocoa).findByRole('button', { name: /^Show 2 changes/ }));
    expect(cocoa).toHaveTextContent('Was: 200 g Plain flour');
    expect(cocoa).toHaveTextContent('Now: 250 g Plain flour');
    expect(cocoa).toHaveTextContent('Now: 30 g Cocoa powder');
    expect(cocoa).toHaveTextContent('Everything else as the recipe.');
    expect(within(cocoa).queryByRole('group')).toBeNull();

    // The lemon sponge's original says something in words: that is checked against what is shown.
    const lemon = await card(LEMON);
    const save = screen.getByRole('button', { name: 'Save recipe and 2 variants' });
    expect(lemon).toHaveTextContent('The document says: “Add the zest of 2 lemons.”');
    expect(save).toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: `${LEMON}: check 1 point` }));
    expect(lemon).toHaveFocus();
    fireEvent.click(within(lemon).getByLabelText(WORDS));
    expect(save).toBeEnabled();
    fireEvent.click(save);

    await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/r-sponge'));
    expect(calls.find((c) => c.path.endsWith('/save-with-variations'))?.body).toEqual({
      variations: [
        {
          import_id: 'j-lemon',
          name: LEMON,
          operations: lemonProposal().operations,
          updated_at: LEMON_AT,
          create_tags: [],
        },
        {
          import_id: 'j-cocoa',
          name: COCOA,
          operations: cocoaProposal().operations,
          updated_at: COCOA_AT,
          create_tags: [],
        },
      ],
      base_updated_at: BASE_JOB.updated_at,
    });
  });

  it('counts the ticks on its button, and says which variant the server refused', async () => {
    const calls = fakeApi(
      routes({
        [BATCH]: () => [
          422,
          {
            detail: [
              { loc: ['body', 'variations', 0, 'name'], msg: 'it is taken', type: 'value_error' },
            ],
          },
        ],
      }),
    );
    renderApp('/imports/j-base');
    fireEvent.click(await screen.findByRole('checkbox', { name: LEMON }));
    const save = screen.getByRole('button', { name: 'Save recipe and 1 variant' });
    await waitFor(() => expect(save).toBeEnabled());
    fireEvent.click(save);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      `Nothing was saved. ${COCOA}: It is taken.`,
    );
    expect(calls.find((c) => c.path.endsWith('/save-with-variations'))?.body).toMatchObject({
      variations: [{ import_id: 'j-cocoa' }],
    });
    await waitFor(() => expect(save).toBeEnabled());
  });

  it('saves the recipe alone, as its review would, with none ticked', async () => {
    const calls = fakeApi(routes({ 'POST /api/imports/j-base/save': () => [201, SAVED] }));
    const { router } = renderApp('/imports/j-base');
    fireEvent.click(await screen.findByRole('checkbox', { name: LEMON }));
    fireEvent.click(screen.getByRole('checkbox', { name: COCOA }));
    fireEvent.click(await screen.findByRole('button', { name: 'Save recipe' }));
    await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/r-sponge'));
    const body = calls.find((c) => c.path === '/api/imports/j-base/save')?.body;
    expect(body).toMatchObject({
      title: 'Invented sponge',
      lines: [
        { quantity_text: '200 g', quantity: 200, unit: 'g', ingredient_id: 'i-flour' },
        { quantity_text: '100 g', quantity: 100, unit: 'g', ingredient_id: 'i-butter' },
        { quantity_text: '150 g', quantity: 150, unit: 'g', ingredient_id: 'i-sugar' },
      ],
      steps: [
        { text: 'Cream the butter and sugar.', photos: [] },
        { text: 'Fold in the flour and bake.', photos: [] },
      ],
    });
  });

  it('goes on to the New ingredients step when the server lists one needing details (#532)', async () => {
    const calls = fakeApi(
      routes({
        [BATCH]: () => [201, { recipe: SAVED, variants: [] }],
        'GET /api/recipes/r-sponge/ingredients-needing-details': () => [
          200,
          [{ id: 'i-cocoa', name: 'Cocoa powder' }],
        ],
      }),
    );
    const { router } = renderApp('/imports/j-base');
    fireEvent.click(await screen.findByRole('checkbox', { name: LEMON }));
    fireEvent.click(await screen.findByRole('button', { name: 'Save recipe and 1 variant' }));
    await waitFor(() =>
      expect(router.state.location.pathname).toBe('/imports/j-base/new-ingredients'),
    );
    // Asked of the recipe once saved with its variant, whose ingredients it lists too.
    const order = calls.map((c) => `${c.method} ${c.path}`);
    expect(order.indexOf('GET /api/recipes/r-sponge/ingredients-needing-details')).toBeGreaterThan(
      order.indexOf(BATCH),
    );
  });

  it('asks which of two readings a guess is, and shows the answer', async () => {
    const guess = (certain: boolean, basis: 'category' | 'cook') =>
      lemonProposal({
        problems: [],
        lines: [{ base_line_id: 'b-butter', draft_line: 0, change: 'swap', certain, basis }],
      });
    const calls = fakeApi(
      routes({
        'POST /api/imports/j-lemon/variant-proposal': (body) => [
          200,
          (body as { line_pairs: unknown[] }).line_pairs.length > 0
            ? guess(true, 'cook')
            : guess(false, 'category'),
        ],
      }),
    );
    renderApp('/imports/j-base');
    const lemon = await card(LEMON);
    const question = await within(lemon).findByRole('group');
    expect(question).toHaveTextContent(
      'One change is a guess: is the 2 Lemon instead of the 100 g Butter, or as well?',
    );
    const save = screen.getByRole('button', { name: 'Save recipe and 2 variants' });
    expect(screen.getByRole('button', { name: `${LEMON}: answer 1 question` })).toBeVisible();
    fireEvent.click(within(question).getByRole('button', { name: 'Instead of' }));
    await waitFor(() => expect(save).toBeEnabled());
    expect(within(lemon).getByRole('button', { name: 'Instead of' })).toHaveAttribute(
      'aria-pressed',
      'true',
    );
    expect(
      calls.filter((c) => c.path === '/api/imports/j-lemon/variant-proposal').at(-1)?.body,
    ).toEqual({
      base_import_id: 'j-base',
      line_pairs: [{ draft_line: 0, base_line_id: 'b-butter' }],
      step_pairs: [],
    });
  });

  it('says which group the line asked about is in, when the recipe has more than one (#471)', async () => {
    const grouped = lemonProposal({
      problems: [],
      lines: [
        {
          base_line_id: 'b-butter',
          draft_line: 0,
          change: 'swap',
          certain: false,
          basis: 'category',
        },
      ],
    });
    grouped.base_lines = grouped.base_lines.map((line) =>
      line.id === 'b-butter' ? { ...line, group_label: 'Icing' } : line,
    );
    fakeApi(routes({ 'POST /api/imports/j-lemon/variant-proposal': () => [200, grouped] }));
    renderApp('/imports/j-base');
    const question = await within(await card(LEMON)).findByRole('group');
    expect(question).toHaveTextContent(
      'One change is a guess: is the 2 Lemon instead of the 100 g Butter in Icing, or as well?',
    );
  });

  it('says what the recipe needs, and holds the save until it is done', async () => {
    const problem = {
      part: 'recipe' as const,
      index: null,
      reason: 'refused' as const,
      message: 'the title is another recipe’s other name',
      field: 'title',
    };
    const base = { ...STAND_IN, problems: [problem] };
    fakeApi(
      routes({
        'POST /api/imports/j-lemon/variant-proposal': () => [200, lemonProposal({ base })],
        'POST /api/imports/j-cocoa/variant-proposal': () => [200, { ...cocoaProposal(), base }],
      }),
    );
    renderApp('/imports/j-base');
    fireEvent.click(await screen.findByRole('checkbox', { name: LEMON }));
    expect(await screen.findByText('1 thing needs you')).toBeVisible();
    expect(screen.getByText('The title is another recipe’s other name.')).toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: 'The recipe: 1 thing to do' }));
    expect(screen.getByRole('link', { name: 'Review the recipe' })).toHaveFocus();
    expect(screen.getByRole('button', { name: 'Save recipe and 1 variant' })).toBeDisabled();
  });

  it('holds the save for a title over 50 characters, said in the recipe’s review', async () => {
    const draft = { ...spongeDraft(), title: 'Invented sponge '.repeat(4) }; // 63
    fakeApi(routes({ 'GET /api/imports/j-base': () => [200, { ...BASE_JOB, draft }] }));
    renderApp('/imports/j-base');
    expect(await screen.findByText('1 thing needs you')).toBeVisible();
    fireEvent.click(screen.getByRole('link', { name: 'Review the recipe' }));
    expect(await screen.findByLabelText('Title')).toHaveAccessibleDescription(
      'At most 50 characters, and this is 63: shorten it.',
    );
  });

  it('counts what could not be read, never what is only of medium confidence', async () => {
    const draft = spongeDraft();
    draft.lines![0] = { ...draft.lines![0]!, confidence: { quantity: 'medium', unit: 'medium' } };
    draft.lines![1] = { ...draft.lines![1]!, confidence: { quantity: 'low' } };
    fakeApi(routes({ 'GET /api/imports/j-base': () => [200, { ...BASE_JOB, draft }] }));
    renderApp('/imports/j-base');
    expect(await screen.findByText('1 thing needs you')).toBeVisible();
  });

  it('shows what the reading says beside each draft, on its card, before anything is saved', async () => {
    // A scan cut to the pages the local model takes (#585): each draft says so, the recipe and every variant.
    const said =
      'Only pages 1–10 of 14 were read: the recipe may go on after page 10, so check it against the original, or read it with Claude.';
    fakeApi(
      routes({
        'GET /api/imports/j-base': () => [200, { ...BASE_JOB, draft_problem: said }],
        'GET /api/imports/j-lemon': () => [
          200,
          { ...job('j-lemon', lemonDraft()), draft_problem: said },
        ],
      }),
    );
    renderApp('/imports/j-base');
    const recipe = await screen.findByRole('region', { name: 'The recipe' });
    expect(within(recipe).getByText(said)).toHaveClass('notice-warning');
    expect(await within(await card(LEMON)).findByText(said)).toHaveClass('notice-warning');
    // A draft with nothing said shows no note.
    expect(within(await card(COCOA)).queryByText(/were read/)).toBeNull();
  });

  it('holds the save when a variant’s draft cannot be loaded', async () => {
    fakeApi(routes({ 'GET /api/imports/j-lemon': () => [500, { detail: 'no' }] }));
    renderApp('/imports/j-base');
    expect(await within(await card(LEMON)).findByRole('alert')).toHaveTextContent(
      'Its draft could not be loaded: untick it, or reload.',
    );
    expect(screen.getByRole('button', { name: 'Save recipe and 2 variants' })).toBeDisabled();
  });
});

describe('editing a variant in place', () => {
  const edit = async () => {
    const cocoa = await card(COCOA);
    fireEvent.click(await within(cocoa).findByRole('button', { name: /^Edit this variant/ }));
    return cocoa;
  };

  it('keeps each change by itself, and saves under the new name', async () => {
    const calls = fakeApi(keeping({ [BATCH]: () => [201, { recipe: SAVED, variants: [] }] }));
    renderApp('/imports/j-base');
    fireEvent.click(await screen.findByRole('checkbox', { name: LEMON }));
    await edit();
    const name = await screen.findByLabelText('Variant name');
    const cocoa = name.closest('li')!;
    expect(name).toHaveFocus();
    fireEvent.change(name, { target: { value: 'Dark sponge' } });
    const save = screen.getByRole('button', { name: 'Save recipe and 1 variant' });
    expect(save).toBeDisabled();
    expect(await screen.findByText('Your changes are kept.')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Done editing' }));
    await waitFor(() =>
      expect(within(cocoa).getByRole('button', { name: /^Edit this variant/ })).toHaveFocus(),
    );
    await waitFor(() => expect(save).toBeEnabled());
    fireEvent.click(save);
    await waitFor(() =>
      expect(calls.find((c) => c.path.endsWith('/save-with-variations'))?.body).toMatchObject({
        variations: [{ name: 'Dark sponge', updated_at: '2026-12-02T10:00:01Z' }],
      }),
    );
  });

  it('refuses a name over 50 characters, beside its field, on its card and by the button', async () => {
    fakeApi(keeping());
    renderApp('/imports/j-base');
    fireEvent.click(await screen.findByRole('checkbox', { name: LEMON }));
    await edit();
    const name = await screen.findByLabelText('Variant name');
    const long = 'Dark sponge '.repeat(5); // 59 without its last space
    fireEvent.change(name, { target: { value: long } });
    const problem = 'At most 50 characters, and this is 59: shorten it.';
    expect(name).toHaveAccessibleDescription(problem);
    expect(await screen.findByText('Your changes are kept.')).toBeInTheDocument();
    expect(
      await screen.findByRole('button', { name: /: shorten its name \(at most 50 characters\)$/ }),
    ).toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: 'Done editing' }));
    expect(await screen.findByText(`Its name: ${problem}`)).toBeVisible();
    expect(screen.getByRole('button', { name: 'Save recipe and 1 variant' })).toBeDisabled();
  });

  it('shows a step over 5,000 characters beside it in a variant’s editor, never cut', async () => {
    const long = 'Fold the invented cocoa in gently. '.repeat(145).trim(); // 5,074
    const draft = { ...cocoaDraft(), steps: [{ text: long }] };
    fakeApi(
      keeping({
        'GET /api/imports/j-cocoa': () => [200, job('j-cocoa', draft)],
        'POST /api/imports/j-cocoa/variant-proposal': () => [
          200,
          {
            ...cocoaProposal(),
            steps: [
              { base_step_id: null, draft_step: 0, change: 'add', certain: true, basis: null },
            ],
          },
        ],
      }),
    );
    renderApp('/imports/j-base');
    const cocoa = await edit();
    fireEvent.click(
      await within(cocoa).findByRole('button', { name: /^Change Fold the invented/ }),
    );
    const step = await within(cocoa).findByDisplayValue(long);
    expect(step).toHaveAccessibleDescription(
      'At most 5,000 characters for a step, and this is 5,074: shorten it.',
    );
  });

  it('puts a line of the recipe in the variant to change it, before the next the variant lists', async () => {
    const draft = cocoaDraft();
    draft.lines!.reverse(); // the cocoa, then the flour
    const proposal = cocoaProposal();
    const [flour, cocoaLine, ...kept] = proposal.lines;
    const calls = fakeApi(
      keeping({
        'GET /api/imports/j-cocoa': () => [200, job('j-cocoa', draft)],
        'POST /api/imports/j-cocoa/variant-proposal': () => [
          200,
          {
            ...proposal,
            lines: [{ ...cocoaLine!, draft_line: 0 }, { ...flour!, draft_line: 1 }, ...kept],
          },
        ],
      }),
    );
    renderApp('/imports/j-base');
    const cocoa = await edit();
    fireEvent.click(await within(cocoa).findByRole('button', { name: 'Change 100 g Butter' }));
    const amount = within(cocoa).getByRole('textbox', { name: 'Amount' });
    expect(amount).toHaveFocus();
    fireEvent.change(amount, { target: { value: '90 g' } });
    await waitFor(() => expect(calls.some((c) => c.method === 'PUT')).toBe(true));
    const sent = calls.find((c) => c.method === 'PUT')?.body as Draft;
    expect(sent.lines?.map((line) => [line.quantity_text, line.ingredient_id])).toEqual([
      ['30 g', 'i-cocoa'],
      ['250 g', 'i-flour'],
      ['90 g', 'i-butter'],
    ]);
  });

  it('says when a change could not be kept, keeps what is typed, and tries again when asked', async () => {
    let refuse = true;
    const good = keeping();
    const put = 'PUT /api/imports/j-cocoa/draft';
    fakeApi({
      ...good,
      [put]: (body, query) => (refuse ? [500, 'broken'] : good[put]!(body, query)),
    });
    const { router } = renderApp('/imports/j-base');
    await edit();
    const name = await screen.findByLabelText('Variant name');
    fireEvent.change(name, { target: { value: 'Dark sponge' } });
    expect(await screen.findByRole('alert')).toHaveTextContent('Draft not saved');
    expect(name).toHaveValue('Dark sponge');
    expect(await screen.findByText('Your last change is not kept yet')).toBeInTheDocument();

    // Leaving asks, since it would be lost; staying keeps it.
    const ask = vi.spyOn(window, 'confirm').mockReturnValue(false);
    fireEvent.click(screen.getByRole('link', { name: 'Later' }));
    await waitFor(() => expect(ask).toHaveBeenCalledWith(DISCARD_QUESTION));
    expect(router.state.location.pathname).toBe('/imports/j-base');
    expect(name).toHaveValue('Dark sponge');

    refuse = false;
    fireEvent.click(await screen.findByRole('button', { name: 'Try again' }));
    expect(await screen.findByText('Your changes are kept.')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('link', { name: 'Later' }));
    await waitFor(() => expect(router.state.location.pathname).toBe('/imports'));
    expect(ask).toHaveBeenCalledTimes(1);
  });
});

describe('the recipe’s own review', () => {
  it('keeps what is typed, has no save of its own, and leads back to where it was opened', async () => {
    let stored: ImportJobOut = BASE_JOB;
    const calls = fakeApi(
      routes({
        'GET /api/imports/j-base': () => [200, stored],
        'PUT /api/imports/j-base/draft': (body) => {
          stored = { ...stored, draft: body as Draft, updated_at: '2026-12-02T10:00:00Z' };
          return [200, stored];
        },
      }),
    );
    const { router } = renderApp('/imports/j-base');
    fireEvent.click(await screen.findByRole('link', { name: 'Review the recipe' }));
    expect(await screen.findByRole('heading', { name: 'Review the recipe' })).toHaveFocus();
    expect(screen.queryByRole('button', { name: /^Save/ })).toBeNull();
    fireEvent.change(screen.getByLabelText('Title'), { target: { value: 'Plain sponge' } });
    // Straight away: what was just typed is stored on the way out.
    fireEvent.click(screen.getByRole('button', { name: 'Done' }));
    // The address changes before the page does.
    expect(await screen.findByRole('heading', { level: 1, name: 'Plain sponge' })).toBeVisible();
    expect(router.state.location.pathname).toBe('/imports/j-base');
    expect(screen.getByRole('link', { name: 'Review the recipe' })).toHaveFocus();
    expect(calls.filter((c) => c.method === 'PUT')).toHaveLength(1);
  });

  it('remembers a name ticked there as an alias once the recipe is saved', async () => {
    const draft = spongeDraft();
    draft.lines![1] = { ...draft.lines![1]!, name: 'beurre' };
    const butter = { id: 'i-butter', name: 'Butter', aliases: [] };
    const calls = fakeApi(
      routes({
        'GET /api/imports/j-base': () => [200, { ...BASE_JOB, draft }],
        'GET /api/ingredients/i-butter': () => [200, butter],
        'PUT /api/ingredients/i-butter': () => [200, butter],
        'POST /api/imports/j-base/save': () => [201, SAVED],
      }),
    );
    renderApp('/imports/j-base/recipe');
    fireEvent.click(await screen.findByLabelText(/^Remember “beurre”/));
    fireEvent.click(screen.getByRole('button', { name: 'Done' }));
    fireEvent.click(await screen.findByRole('checkbox', { name: LEMON }));
    fireEvent.click(screen.getByRole('checkbox', { name: COCOA }));
    fireEvent.click(await screen.findByRole('button', { name: 'Save recipe' }));
    await waitFor(() =>
      expect(calls.some((c) => c.path === '/api/imports/j-base/save')).toBe(true),
    );
    expect(calls.find((c) => c.method === 'PUT')?.body).toMatchObject({ aliases: ['beurre'] });
  });

  it('takes its place once what was typed is discarded, with focus on its heading (#485)', async () => {
    let imports = [IMPORTS[0]!];
    fakeApi(routes({ 'GET /api/imports': () => [200, imports] }));
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    const queryClient = new QueryClient();
    renderApp('/imports/j-base', queryClient);
    fireEvent.change(await screen.findByLabelText('Title'), { target: { value: 'Plain sponge' } });
    imports = IMPORTS;
    await queryClient.invalidateQueries({ queryKey: getListImportsQueryKey() });
    expect(await screen.findByText(/^Variants were found with this recipe/)).toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: 'More actions' }));
    fireEvent.click(screen.getByRole('menuitem', { name: /^Discard changes/ }));
    expect(
      await screen.findByRole('heading', { name: 'Variants found with it (2)' }),
    ).toBeVisible();
    await waitFor(() =>
      expect(screen.getByRole('heading', { level: 1, name: 'Invented sponge' })).toHaveFocus(),
    );
  });

  it('never takes the place of an ordinary review something was typed in', async () => {
    let imports = [IMPORTS[0]!];
    fakeApi(
      routes({
        'GET /api/imports': () => [200, imports],
        'PUT /api/imports/j-base/draft': (body) => [200, { ...BASE_JOB, draft: body as Draft }],
      }),
    );
    const queryClient = new QueryClient();
    renderApp('/imports/j-base', queryClient);
    fireEvent.change(await screen.findByLabelText('Title'), { target: { value: 'Plain sponge' } });
    imports = IMPORTS;
    await queryClient.invalidateQueries({ queryKey: getListImportsQueryKey() });
    expect(await screen.findByText(/^Variants were found with this recipe/)).toBeVisible();
    expect(screen.getByLabelText('Title')).toHaveValue('Plain sponge');
    fireEvent.click(screen.getByRole('button', { name: 'Save draft' }));
    expect(
      await screen.findByRole('heading', { name: 'Variants found with it (2)' }),
    ).toBeVisible();
    expect(
      queryClient.getQueryData<ImportJobOut>(getGetImportQueryKey('j-base'))?.draft?.title,
    ).toBe('Plain sponge');
  });
});

it('lists an import’s variants under it, each leading to its card', async () => {
  const other = { ...IMPORTS[1]!, id: 'j-plum', title: 'Plum cake', variant_of_import: 'gone' };
  fakeApi(
    routes({
      'GET /api/imports': () => [200, [IMPORTS[1]!, ...IMPORTS.slice(2), IMPORTS[0]!, other]],
    }),
  );
  renderApp('/imports');
  const base = (await screen.findByRole('link', { name: 'Invented sponge' })).closest('li')!;
  expect(base).toHaveTextContent('With 2 variants, saved together:');
  expect(within(base).getByRole('link', { name: LEMON })).toHaveAttribute(
    'href',
    '/imports/j-base#variant-j-lemon',
  );
  expect(within(base).getAllByRole('listitem')).toHaveLength(2);
  // One whose base is not in review stands by itself.
  expect(screen.getByRole('link', { name: 'Plum cake' })).toHaveAttribute(
    'href',
    '/imports/j-plum',
  );
  expect(screen.getAllByRole('link', { name: LEMON })).toHaveLength(1);
});
