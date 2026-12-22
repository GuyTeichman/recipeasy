import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type {
  Draft,
  ImportJobOut,
  ImportSummaryOut,
  VariantProposalOut,
} from '../api/generated/recipeasy.schemas';
import { fakeApi, type Routes } from '../test/fakeApi';
import { renderApp } from '../test/render';
import { UNITS } from '../test/units';
import { importJob } from '../test/builders';

/**
 * Saving an import as a variant from its review page (#290): an invented sponge, read with its lemon
 * and cocoa variations beside it. The server is faked; every proposal is what it would answer.
 */

afterEach(() => vi.restoreAllMocks());

const INGREDIENTS = [
  { id: 'i-flour', name: 'Plain flour', aliases: [] },
  { id: 'i-butter', name: 'Butter', aliases: [] },
  { id: 'i-sugar', name: 'Caster sugar', aliases: [] },
  { id: 'i-cocoa', name: 'Cocoa powder', aliases: [] },
  { id: 'i-lemon', name: 'Lemon', aliases: [] },
];
const SPONGE_RECIPE = { id: 'r-old', title: 'Invented old sponge' };

const line = (text: string, quantity: string, ingredient: string) => ({
  text,
  quantity_text: quantity,
  quantity: Number.parseFloat(quantity),
  unit: 'g',
  name: text.split(' ').at(-1),
  ingredient_id: ingredient,
  checked: ['ingredient' as const],
});

function spongeDraft(): Draft {
  return {
    title: 'Invented sponge',
    lines: [
      line('200 g flour', '200 g', 'i-flour'),
      line('100 g butter', '100 g', 'i-butter'),
      line('150 g sugar', '150 g', 'i-sugar'),
    ],
    steps: [{ text: 'Cream the butter and sugar.' }, { text: 'Fold in the flour and bake.' }],
  };
}

function lemonDraft(): Draft {
  return {
    title: 'Invented lemon sponge',
    variant_of_import: 'j-base',
    lines: [line('2 lemon', '2', 'i-lemon')],
    steps: [],
    variant_changes: ['Add the zest of 2 lemons.'],
  };
}

function cocoaDraft(): Draft {
  return {
    title: 'Invented cocoa sponge',
    variant_of_import: 'j-base',
    lines: [line('250 g flour', '250 g', 'i-flour'), line('30 g cocoa', '30 g', 'i-cocoa')],
    steps: [],
  };
}

function job(id: string, draft: Draft): ImportJobOut {
  return importJob({
    id,
    status: 'review',
    source_kind: 'file',
    original_name: 'card.pdf',
    original_url: `/api/imports/${id}/original`,
    media_type: 'application/pdf',
    draft_version: 1,
    draft,
    recipe_id: null,
    created_at: '2026-12-01T10:00:00Z',
    updated_at: `2026-12-01T10:00:0${id.length % 10}Z`,
    extracted_from: id === 'j-base' ? null : 'j-base',
  });
}

const BASE_JOB = job('j-base', spongeDraft());
const LEMON_AT = job('j-lemon', lemonDraft()).updated_at;
const COCOA_AT = job('j-cocoa', cocoaDraft()).updated_at;
const STAND_IN = {
  kind: 'import' as const,
  recipe_id: 'r-sponge',
  title: 'Invented sponge',
  import_id: 'j-base',
  import_updated_at: BASE_JOB.updated_at,
};
const BASE_LINES = [
  { id: 'b-flour', text: '200 g Plain flour', group_label: null },
  { id: 'b-butter', text: '100 g Butter', group_label: null },
  { id: 'b-sugar', text: '150 g Caster sugar', group_label: null },
];
const BASE_STEPS = [
  { id: 'b-cream', text: 'Cream the butter and sugar.' },
  { id: 'b-bake', text: 'Fold in the flour and bake.' },
];

/** The lemon sponge's proposal: the lemon added at a guessed place, and the card's words to check. */
function lemonProposal(overrides: Partial<VariantProposalOut> = {}): VariantProposalOut {
  return {
    base: STAND_IN,
    base_lines: BASE_LINES,
    base_steps: BASE_STEPS,
    draft_updated_at: LEMON_AT,
    draft_holds: 'changes_only',
    name: 'Invented lemon sponge',
    operations: [
      {
        op: 'add_line',
        after_line_id: 'b-sugar',
        line: { id: 'n-lemon', quantity_text: '2', quantity: 2, ingredient_id: 'i-lemon' },
      },
    ],
    lines: [
      { base_line_id: null, draft_line: 0, change: 'add', certain: false, basis: null },
      ...BASE_LINES.map((b) => ({
        base_line_id: b.id,
        draft_line: null,
        change: 'kept' as const,
        certain: true,
        basis: null,
      })),
    ],
    steps: BASE_STEPS.map((b) => ({
      base_step_id: b.id,
      draft_step: null,
      change: 'kept' as const,
      certain: true,
      basis: null,
    })),
    problems: [
      {
        part: 'recipe',
        index: null,
        reason: 'changes_text',
        message: 'the source says "Add the zest of 2 lemons.": check the proposal does this',
        field: 'variant_changes',
      },
    ],
    not_expressed: ['notes'],
    complete: false,
    ...overrides,
  };
}

/** The cocoa sponge's: ×1.25 flour, the cocoa added. Complete. */
function cocoaProposal(): VariantProposalOut {
  return {
    base: STAND_IN,
    base_lines: BASE_LINES,
    base_steps: BASE_STEPS,
    draft_updated_at: COCOA_AT,
    draft_holds: 'changes_only',
    name: 'Invented cocoa sponge',
    operations: [
      { op: 'rescale_line', line_id: 'b-flour', factor: 1.25 },
      {
        op: 'add_line',
        after_line_id: 'b-flour',
        line: {
          id: 'n-cocoa',
          quantity_text: '30 g',
          quantity: 30,
          unit: 'g',
          ingredient_id: 'i-cocoa',
        },
      },
    ],
    lines: [
      {
        base_line_id: 'b-flour',
        draft_line: 0,
        change: 'rescale',
        certain: true,
        basis: 'ingredient',
      },
      { base_line_id: null, draft_line: 1, change: 'add', certain: true, basis: null },
      { base_line_id: 'b-butter', draft_line: null, change: 'kept', certain: true, basis: null },
      { base_line_id: 'b-sugar', draft_line: null, change: 'kept', certain: true, basis: null },
    ],
    steps: [],
    problems: [],
    not_expressed: [],
    complete: true,
  };
}

const summary = (id: string, title: string, of: string | null): ImportSummaryOut => ({
  id,
  source_kind: 'file',
  title,
  created_at: '2026-12-01T10:00:00Z',
  duplicates: 0,
  variant_of_import: of,
});

const IMPORTS = [
  summary('j-base', 'Invented sponge', null),
  summary('j-lemon', 'Invented lemon sponge', 'j-base'),
  summary('j-cocoa', 'Invented cocoa sponge', 'j-base'),
];

function routes(extra: Routes = {}): Routes {
  return {
    'GET /api/units': () => [200, UNITS],
    'GET /api/ingredients': () => [200, INGREDIENTS],
    'GET /api/recipes': () => [200, [SPONGE_RECIPE]],
    'GET /api/imports': () => [200, IMPORTS],
    'GET /api/imports/j-base': () => [200, BASE_JOB],
    'GET /api/imports/j-lemon': () => [200, job('j-lemon', lemonDraft())],
    'GET /api/imports/j-cocoa': () => [200, job('j-cocoa', cocoaDraft())],
    'POST /api/quantity-checks': () => [
      200,
      { flour_g: null, checked: [], not_checked_reason: null, hints: [], unweighed: [] },
    ],
    'POST /api/imports/j-lemon/variant-proposal': () => [200, lemonProposal()],
    'POST /api/imports/j-cocoa/variant-proposal': () => [200, cocoaProposal()],
    ...extra,
  };
}

const proposalSection = () => screen.getByText('Save as a variant').closest('details')!;

describe('a variation’s review page', () => {
  it('shows its changes against the base it was read beside, and what it leaves out', async () => {
    const calls = fakeApi(routes({ 'GET /api/imports': () => [200, []] }));
    renderApp('/imports/j-lemon');

    expect(await screen.findByText('Added')).toBeInTheDocument();
    const section = proposalSection();
    expect(section).toHaveAttribute('open');
    expect(within(section).getByLabelText('The recipe it was read beside')).toBeChecked();
    // Asked with no base: the draft's own, its base import still in review.
    expect(calls.find((c) => c.path === '/api/imports/j-lemon/variant-proposal')?.body).toEqual({
      line_pairs: [],
      step_pairs: [],
    });
    const rows = within(section)
      .getAllByRole('listitem')
      .filter((li) => li.classList.contains('proposal-row'));
    expect(rows.map((row) => row.querySelector('.change-label')?.textContent)).toEqual([
      'Added',
      'Kept from the base',
      'Kept from the base',
      'Kept from the base',
      'Kept from the base',
      'Kept from the base',
    ]);
    expect(rows[0]).toHaveTextContent('Added · where it goes is a guess2 Lemon');
    expect(rows[1]).toHaveTextContent('Kept from the base200 g Plain flour');
    // What it leaves out, plainly.
    expect(section).toHaveTextContent(
      'The source says "Add the zest of 2 lemons.": check the proposal does this.',
    );
    expect(section).toHaveTextContent(
      'Not saved on the variant: the notes. A variant cannot change these yet; it keeps the base’s.',
    );
    expect(within(section).getByLabelText('Variant name')).toHaveValue('Invented lemon sponge');
    expect(section).toHaveTextContent('Saves Invented sponge as a recipe too');
  });

  it('says before saving that the step photos chosen are not kept (#310)', async () => {
    const chosen = { id: 'p1', url: '/p1', best_guess: false, accepted: true };
    const lemon = { ...job('j-lemon', lemonDraft()), step_photos: [chosen] };
    fakeApi(
      routes({
        'GET /api/imports': () => [200, []],
        'GET /api/imports/j-lemon': () => [200, lemon],
      }),
    );
    renderApp('/imports/j-lemon');
    await screen.findByText('Added');
    expect(proposalSection()).toHaveTextContent(
      'A variant can’t hold step photos: the one you chose to use is not kept.',
    );
  });

  it.each(['a variation', 'a base with its variations'])(
    'holds the step photos while %s is saved, until it fails (#310)',
    async (what) => {
      let refuse: (answer: [number, unknown]) => void = () => undefined;
      const save = () =>
        new Promise<[number, unknown]>((resolve) => {
          refuse = resolve;
        });
      const offered = { id: 'p1', url: '/p1', best_guess: false, accepted: false };
      const pictured = (draft: Draft): Draft => ({
        ...draft,
        steps: [{ text: 'Cream the butter and sugar.', photos: ['p1'] }],
      });
      const alone = what === 'a variation';
      const id = alone ? 'j-lemon' : 'j-base';
      const answer = {
        ...job(id, pictured(alone ? lemonDraft() : spongeDraft())),
        step_photos: [offered],
      };
      fakeApi(
        routes({
          ...(alone && { 'GET /api/imports': () => [200, []] }),
          [`GET /api/imports/${id}`]: () => [200, answer],
          'POST /api/imports/j-lemon/save-with-base': save,
          'POST /api/imports/j-base/save-with-variations': save,
        }),
      );
      renderApp(`/imports/${id}`);
      const use = await screen.findByRole('button', { name: 'Use photo 1 of step 1' });
      expect(use).toBeEnabled();
      if (alone) {
        await screen.findByText('Added');
        fireEvent.click(screen.getByLabelText(/^I have checked these/));
      } else {
        fireEvent.click(await screen.findByRole('checkbox', { name: 'Invented lemon sponge' }));
      }
      const name = alone ? 'Save base and this variant' : 'Save base + 1 variation';
      const button = await screen.findByRole('button', { name });
      await waitFor(() => expect(button).toBeEnabled());
      fireEvent.click(button);
      await waitFor(() => expect(use).toBeDisabled());
      refuse([422, { detail: 'not now' }]);
      await waitFor(() => expect(use).toBeEnabled());
    },
  );

  it('cannot be saved until the cook has checked what it leaves out', async () => {
    const calls = fakeApi(
      routes({
        'GET /api/imports': () => [200, []],
        'POST /api/imports/j-lemon/save-with-base': () => [
          201,
          { recipe: { id: 'r-sponge' }, variant: { id: 'v-lemon' } },
        ],
      }),
    );
    const { router } = renderApp('/imports/j-lemon');
    await screen.findByText('Added');
    const save = within(proposalSection()).getByRole('button', {
      name: 'Save base and this variant',
    });
    expect(save).toBeDisabled();

    fireEvent.change(within(proposalSection()).getByLabelText('Variant name'), {
      target: { value: ' Lemon sponge ' },
    });
    fireEvent.click(screen.getByLabelText('I have checked these: save the variant as proposed'));
    expect(save).toBeEnabled();
    fireEvent.click(save);

    await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/r-sponge'));
    expect(calls.find((c) => c.path === '/api/imports/j-lemon/save-with-base')?.body).toEqual({
      base_import_id: 'j-base',
      name: 'Lemon sponge',
      operations: lemonProposal().operations,
      base_updated_at: BASE_JOB.updated_at,
      updated_at: LEMON_AT,
    });
  });

  it('asks again with the cook’s pairing, and saves what it then shows', async () => {
    const swapped = lemonProposal({
      operations: [
        {
          op: 'replace_line',
          line_id: 'b-butter',
          line: { quantity_text: '2', quantity: 2, ingredient_id: 'i-lemon' },
        },
      ],
      lines: [
        { base_line_id: 'b-butter', draft_line: 0, change: 'swap', certain: true, basis: 'cook' },
      ],
      problems: [],
      not_expressed: [],
      complete: true,
    });
    const calls = fakeApi(
      routes({
        'GET /api/imports': () => [200, []],
        'POST /api/imports/j-lemon/variant-proposal': (body) =>
          (body as { line_pairs: unknown[] }).line_pairs.length > 0
            ? [200, swapped]
            : [200, lemonProposal()],
        'POST /api/imports/j-lemon/save-with-base': () => [
          201,
          { recipe: { id: 'r-sponge' }, variant: { id: 'v-lemon' } },
        ],
      }),
    );
    renderApp('/imports/j-lemon');
    await screen.findByText('Added');

    // A guess opens its own pairing: the cook says the lemon takes the butter's place.
    fireEvent.change(screen.getByLabelText('In the base, this ingredient is'), {
      target: { value: 'b-butter' },
    });

    expect(await screen.findByText('Replaced')).toBeInTheDocument();
    const row = screen.getByText('Replaced').closest('li')!;
    expect(row).toHaveTextContent('Replaced · paired by youWas: 100 g ButterNow: 2 Lemon');
    expect(calls.filter((c) => c.path.endsWith('/variant-proposal')).at(-1)?.body).toEqual({
      line_pairs: [{ draft_line: 0, base_line_id: 'b-butter' }],
      step_pairs: [],
    });
    fireEvent.click(screen.getByRole('button', { name: 'Save base and this variant' }));
    await waitFor(() =>
      expect(
        calls.find((c) => c.path === '/api/imports/j-lemon/save-with-base')?.body,
      ).toMatchObject({ operations: swapped.operations }),
    );
  });

  it('forgets the cook’s pairings once the draft is saved again: its lines may have moved', async () => {
    const calls = fakeApi(
      routes({
        'GET /api/imports': () => [200, []],
        'PUT /api/imports/j-lemon/draft': (body) => [
          200,
          { ...job('j-lemon', body as Draft), updated_at: '2026-12-01T11:00:00Z' },
        ],
      }),
    );
    renderApp('/imports/j-lemon');
    await screen.findByText('Added');
    fireEvent.change(screen.getByLabelText('In the base, this ingredient is'), {
      target: { value: 'b-butter' },
    });
    fireEvent.click(screen.getByLabelText('I have checked these: save the variant as proposed'));

    fireEvent.click(screen.getByRole('button', { name: 'Save progress' }));

    await waitFor(() =>
      expect(screen.getByLabelText('In the base, this ingredient is')).toHaveValue(''),
    );
    expect(
      screen.getByLabelText('I have checked these: save the variant as proposed'),
    ).not.toBeChecked();
    expect(calls.filter((c) => c.path.endsWith('/variant-proposal')).at(-1)?.body).toEqual({
      line_pairs: [],
      step_pairs: [],
    });
  });

  it('can take a saved recipe as its base instead', async () => {
    const onRecipe = lemonProposal({
      base: {
        kind: 'recipe',
        recipe_id: 'r-old',
        title: 'Invented old sponge',
        import_id: null,
        import_updated_at: null,
      },
      problems: [],
    });
    const calls = fakeApi(
      routes({
        'GET /api/imports': () => [200, []],
        'POST /api/imports/j-lemon/variant-proposal': (body) =>
          (body as { base_recipe_id?: string }).base_recipe_id
            ? [200, onRecipe]
            : [200, lemonProposal()],
        'POST /api/imports/j-lemon/save-as-variant': () => [201, { id: 'v-lemon' }],
      }),
    );
    const { router } = renderApp('/imports/j-lemon');
    await screen.findByText('Added');

    fireEvent.click(screen.getByLabelText('A saved recipe'));
    fireEvent.change(screen.getByLabelText('Saved recipe to be its base'), {
      target: { value: 'r-old' },
    });
    fireEvent.click(await screen.findByRole('button', { name: 'Save as a variant' }));

    await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/r-old'));
    expect(calls.find((c) => c.path === '/api/imports/j-lemon/save-as-variant')?.body).toEqual({
      base_recipe_id: 'r-old',
      name: 'Invented lemon sponge',
      operations: onRecipe.operations,
      updated_at: LEMON_AT,
    });
  });

  it('is folded away on a draft that was not read as a variation', async () => {
    fakeApi(routes({ 'GET /api/imports': () => [200, []] }));
    renderApp('/imports/j-base');

    await screen.findByRole('heading', { name: 'Review the import' });
    expect(proposalSection()).not.toHaveAttribute('open');
  });
});

describe('a base’s review page, with its variations', () => {
  const checklist = () => screen.getByRole('region', { name: 'Its variations' });

  it('lists them all ticked, flags one that needs the cook, and saves them all in one go', async () => {
    const calls = fakeApi(
      routes({
        'POST /api/imports/j-base/save-with-variations': () => [
          201,
          { recipe: { id: 'r-sponge' }, variants: [{ id: 'v-lemon' }, { id: 'v-cocoa' }] },
        ],
      }),
    );
    const { router } = renderApp('/imports/j-base');

    const lemon = await screen.findByRole('checkbox', { name: 'Invented lemon sponge' });
    expect(lemon).toBeChecked();
    expect(screen.getByRole('checkbox', { name: 'Invented cocoa sponge' })).toBeChecked();
    // Each proposed against this draft, still in review.
    await waitFor(() =>
      expect(calls.find((c) => c.path === '/api/imports/j-cocoa/variant-proposal')?.body).toEqual({
        base_import_id: 'j-base',
        line_pairs: [],
        step_pairs: [],
      }),
    );
    const cocoaItem = screen
      .getByRole('checkbox', { name: 'Invented cocoa sponge' })
      .closest('li')!;
    expect(await within(cocoaItem).findByText('Ready. Changes 2 ingredients.')).toBeInTheDocument();
    const lemonItem = lemon.closest('li')!;
    expect(
      await within(lemonItem).findByText('Still to do: 1 point to check in “Its changes”.'),
    ).toBeInTheDocument();
    const save = within(checklist()).getByRole('button', { name: 'Save base + all variations' });
    expect(save).toBeDisabled();

    fireEvent.click(
      within(lemonItem).getByLabelText('I have checked these: save the variant as proposed'),
    );
    expect(save).toBeEnabled();
    fireEvent.click(save);

    await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/r-sponge'));
    expect(calls.find((c) => c.path === '/api/imports/j-base/save-with-variations')?.body).toEqual({
      variations: [
        {
          import_id: 'j-lemon',
          name: 'Invented lemon sponge',
          operations: lemonProposal().operations,
          updated_at: LEMON_AT,
        },
        {
          import_id: 'j-cocoa',
          name: 'Invented cocoa sponge',
          operations: cocoaProposal().operations,
          updated_at: COCOA_AT,
        },
      ],
      base_updated_at: BASE_JOB.updated_at,
    });
  });

  it('saves only the ticked ones, and says which variation the server refused', async () => {
    const calls = fakeApi(
      routes({
        'POST /api/imports/j-base/save-with-variations': () => [
          422,
          {
            detail: [
              {
                loc: ['body', 'variations', 0, 'name'],
                msg: 'name the variant: the draft has no title',
                type: 'value_error',
              },
            ],
          },
        ],
      }),
    );
    renderApp('/imports/j-base');
    const lemon = await screen.findByRole('checkbox', { name: 'Invented lemon sponge' });
    const cocoaItem = screen
      .getByRole('checkbox', { name: 'Invented cocoa sponge' })
      .closest('li')!;
    await within(cocoaItem).findByText('Ready. Changes 2 ingredients.');

    fireEvent.click(lemon);
    const save = within(checklist()).getByRole('button', { name: 'Save base + 1 variation' });
    expect(save).toBeEnabled();
    fireEvent.click(save);

    expect(await within(checklist()).findByRole('alert')).toHaveTextContent(
      'Nothing was saved. Invented cocoa sponge: Name the variant: the draft has no title.',
    );
    expect(
      calls.find((c) => c.path === '/api/imports/j-base/save-with-variations')?.body,
    ).toMatchObject({ variations: [{ import_id: 'j-cocoa' }] });
  });

  it('flags two ticked variations given one name', async () => {
    fakeApi(routes());
    renderApp('/imports/j-base');
    const cocoaItem = (
      await screen.findByRole('checkbox', { name: 'Invented cocoa sponge' })
    ).closest('li')!;
    await within(cocoaItem).findByText('Ready. Changes 2 ingredients.');

    fireEvent.click(within(cocoaItem).getByText('Its changes'));
    fireEvent.change(within(cocoaItem).getByLabelText('Variant name'), {
      target: { value: 'invented LEMON sponge' },
    });

    expect(within(cocoaItem).getByText('Another variation has this name.')).toBeInTheDocument();
  });
});

describe('the order to review a base and its variations in (#323)', () => {
  const saveRecipe = () => screen.getByRole('button', { name: 'Save recipe' });
  const actions = () => saveRecipe().closest('.form-actions') as HTMLElement;
  const saveProgress = (id: string): Routes => ({
    [`PUT /api/imports/${id}/draft`]: (body) => [
      200,
      { ...job(id, body as Draft), updated_at: '2026-12-01T11:00:00Z' },
    ],
  });

  it('says it on the base’s page, with each variation’s state and its link in sight', async () => {
    const unpicked = (index: number) => ({
      part: 'line' as const,
      index,
      reason: 'no_ingredient',
      message: 'names no ingredient yet: pick or create one',
      field: null,
    });
    const lemon = lemonProposal();
    fakeApi(
      routes({
        ...saveProgress('j-base'),
        'POST /api/imports/j-lemon/variant-proposal': () => [
          200,
          { ...lemon, problems: [unpicked(0), unpicked(1), ...lemon.problems] },
        ],
      }),
    );
    const { router } = renderApp('/imports/j-base');
    const section = await screen.findByRole('region', { name: 'Its variations' });
    expect(section).toHaveTextContent(
      'Check this recipe and save progress, then open each variation, fix it and save progress there. Back here, check what each one changes and save them all together.',
    );
    expect(
      await within(section).findByText(
        'Still to do: 2 ingredients to pick or create; 1 point to check in “Its changes”.',
      ),
    ).toBeInTheDocument();
    expect(await within(section).findByText('Ready. Changes 2 ingredients.')).toBeInTheDocument();

    // One main button: saving them together. "Save recipe" is the lesser one, and says what it does.
    expect(saveRecipe()).not.toHaveClass('primary');
    expect(actions()).toHaveTextContent(
      '“Save recipe” saves this one alone. Its variations stay in review, to save on it later.',
    );
    fireEvent.click(screen.getByRole('button', { name: 'Save progress' }));
    expect(await within(actions()).findByRole('status')).toHaveTextContent(
      'Progress saved. The import stays in review. Next: its variations',
    );

    // The section is made afresh from the draft just saved.
    const fresh = within(screen.getByRole('region', { name: 'Its variations' }));
    const links = fresh.getAllByRole('link', { name: /^Open its review/ });
    expect(links.map((link) => link.closest('details'))).toEqual([null, null]);
    fireEvent.click(fresh.getByRole('link', { name: 'Open its review (Invented lemon sponge)' }));
    await waitFor(() => expect(router.state.location.pathname).toBe('/imports/j-lemon'));
  });

  it('says a variation left unticked stays in review', async () => {
    fakeApi(routes());
    renderApp('/imports/j-base');
    const cocoa = await screen.findByRole('checkbox', { name: 'Invented cocoa sponge' });
    const item = cocoa.closest('li')!;
    await within(item).findByText('Ready. Changes 2 ingredients.');
    fireEvent.click(cocoa);
    expect(within(item).getByText('Not saved now: it stays in review.')).toBeInTheDocument();
  });

  it('leads from a variation back to its base, before and after its progress is saved', async () => {
    fakeApi(routes(saveProgress('j-lemon')));
    const { router } = renderApp('/imports/j-lemon');
    const link = await screen.findByRole('link', { name: 'Invented sponge' });
    expect(link).toHaveAttribute('href', '/imports/j-base');
    expect(link.closest('p')).toHaveTextContent(
      'A variation of Invented sponge. Fix it here and save progress, then go back there to save them all together.',
    );
    expect(saveRecipe()).not.toHaveClass('primary');
    expect(actions()).toHaveTextContent(
      '“Save recipe” makes this a separate recipe, not a variant.',
    );
    expect(screen.queryByRole('link', { name: 'Back to Invented sponge' })).toBeNull();

    // Leaving with an unsaved edit still asks.
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    const title = screen.getByLabelText('Title');
    fireEvent.change(title, { target: { value: 'Invented lemony sponge' } });
    fireEvent.click(link);
    await waitFor(() => expect(confirm).toHaveBeenCalledOnce());
    expect(router.state.location.pathname).toBe('/imports/j-lemon');

    fireEvent.click(screen.getByRole('button', { name: 'Save progress' }));
    fireEvent.click(await screen.findByRole('link', { name: 'Back to Invented sponge' }));
    await waitFor(() => expect(router.state.location.pathname).toBe('/imports/j-base'));
    expect(confirm).toHaveBeenCalledOnce();
  });

  it('leads to the base’s recipe once that is saved, and then to saving the variant', async () => {
    fakeApi(
      routes({
        ...saveProgress('j-lemon'),
        'GET /api/imports/j-base': () => [
          200,
          { ...BASE_JOB, status: 'saved', recipe_id: SPONGE_RECIPE.id },
        ],
      }),
    );
    renderApp('/imports/j-lemon');
    // By the recipe's title as it is now, not the draft's.
    const link = await screen.findByRole('link', { name: 'Invented old sponge' });
    expect(link).toHaveAttribute('href', '/recipes/r-old');
    expect(link.closest('p')).toHaveTextContent(
      'A variation of Invented old sponge, already saved. Fix it here and save progress, then save it as a variant.',
    );
    fireEvent.click(screen.getByRole('button', { name: 'Save progress' }));
    expect(await screen.findByRole('link', { name: 'Next: save it as a variant' })).toHaveAttribute(
      'href',
      '#variant-save',
    );
  });

  it('changes nothing for an import without variations', async () => {
    fakeApi(routes({ ...saveProgress('j-base'), 'GET /api/imports': () => [200, []] }));
    renderApp('/imports/j-base');
    await screen.findByRole('heading', { name: 'Review the import' });
    expect(saveRecipe()).toHaveClass('primary');
    expect(actions()).toHaveTextContent(/^Save recipeSave progressDiscard import$/);
    fireEvent.click(screen.getByRole('button', { name: 'Save progress' }));
    const note = await screen.findByText('Progress saved. The import stays in review.');
    expect(actions()).not.toContainElement(note);
  });
});
