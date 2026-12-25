import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { Draft, VariantProposalOut } from '../api/generated/recipeasy.schemas';
import { CHOICES_KEY, updateChoices } from '../import-review/choices';
import { storedPairs } from '../import-review/variantProposal';
import { fakeApi, type Routes } from '../test/fakeApi';
import {
  BASE_JOB,
  IMPORTS,
  job,
  LEMON_AT,
  lemonDraft,
  lemonProposal,
  routes,
  STAND_IN,
} from '../test/importVariants';
import { renderApp } from '../test/render';

/**
 * Saving one import as a variant from its own review page (#290): of the recipe it was read beside, saved
 * since, or of any saved recipe. Those whose base is still in review are saved with it (#378).
 */

afterEach(() => vi.restoreAllMocks());

const ON_RECIPE = {
  ...STAND_IN,
  kind: 'recipe' as const,
  import_id: null,
  import_updated_at: null,
};
const onSaved = (overrides: Partial<VariantProposalOut> = {}) =>
  lemonProposal({ base: ON_RECIPE, ...overrides });

/** As `routes`, with the sponge saved as a recipe already. */
const savedBase = (extra: Routes = {}): Routes =>
  routes({
    'GET /api/imports': () => [200, [IMPORTS[1]]],
    'GET /api/imports/j-base': () => [200, { ...BASE_JOB, status: 'saved', recipe_id: 'r-sponge' }],
    'POST /api/imports/j-lemon/variant-proposal': () => [200, onSaved()],
    'POST /api/imports/j-lemon/save-as-variant': () => [201, { id: 'v-lemon' }],
    ...extra,
  });

/** The lemon paired with the butter, by the cook. */
const swapped = (overrides: Partial<VariantProposalOut> = {}) =>
  onSaved({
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
    ...overrides,
  });

const CHECKED = 'I have checked these: save the variant as proposed';
const section = () =>
  screen.getByText(/^Save as a variant/, { selector: 'summary' }).closest('details')!;
const saveButton = () => within(section()).getByRole('button', { name: 'Save as a variant' });

describe('a variant whose base is saved already', () => {
  it('shows its changes against that recipe, and what it leaves out', async () => {
    const calls = fakeApi(savedBase());
    renderApp('/imports/j-lemon');

    expect(await screen.findByText('Added')).toBeInTheDocument();
    expect(section()).toHaveAttribute('open');
    expect(within(section()).getByLabelText('The recipe it was read beside')).toBeChecked();
    expect(screen.getByText(/^A variant of/)).toHaveTextContent(
      'A variant of Invented sponge, already saved. Fix it here and press “Keep for later”, then save it as a variant.',
    );
    // Asked with no base: the draft's own.
    expect(calls.find((c) => c.path === '/api/imports/j-lemon/variant-proposal')?.body).toEqual({
      line_pairs: [],
      step_pairs: [],
    });
    const rows = within(section())
      .getAllByRole('listitem')
      .filter((li) => li.classList.contains('proposal-row'));
    expect(rows).toHaveLength(6);
    expect(rows[0]).toHaveTextContent('Added · where it goes is a guess2 Lemon');
    expect(rows[1]).toHaveTextContent('Kept from the original recipe200 g Plain flour');
    expect(section()).toHaveTextContent(
      'The source says "Add the zest of 2 lemons.": check the proposal does this.',
    );
    expect(section()).toHaveTextContent('Not saved on the variant: the notes.');
  });

  it('creates a tag read from the source only once the cook asks for it (#448)', async () => {
    const draft = { ...lemonDraft(), tags: [{ name: 'Citrus thing', kind: 'other' as const }] };
    const missing = {
      part: 'tag' as const,
      index: null,
      reason: 'new_tag' as const,
      message: 'no tag "Citrus thing" yet: to add it, press "Create tag"',
      field: 'Citrus thing',
    };
    const calls = fakeApi(
      savedBase({
        'GET /api/tags': () => [200, []],
        'GET /api/imports/j-lemon': () => [200, job('j-lemon', draft)],
        'POST /api/imports/j-lemon/variant-proposal': (body) => {
          const asked = (body as { create_tags?: string[] }).create_tags ?? [];
          return [200, onSaved({ problems: asked.length > 0 ? [] : [missing], new_tags: asked })];
        },
      }),
    );
    const { router } = renderApp('/imports/j-lemon');
    expect(await screen.findByText(/No tag "Citrus thing" yet/)).toBeInTheDocument();
    expect(saveButton()).toBeDisabled();

    fireEvent.click(screen.getByRole('button', { name: 'Create tag “Citrus thing”' }));
    await waitFor(() => expect(saveButton()).toBeEnabled());
    expect(within(section()).queryByText(/No tag/)).toBeNull();
    fireEvent.click(saveButton());
    await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/r-sponge'));
    expect(
      calls.find((c) => c.path === '/api/imports/j-lemon/save-as-variant')?.body,
    ).toMatchObject({ create_tags: ['Citrus thing'] });
  });

  it('cannot be saved until the cook has checked what it leaves out', async () => {
    const calls = fakeApi(savedBase());
    const { router } = renderApp('/imports/j-lemon');
    await screen.findByText('Added');
    expect(saveButton()).toBeDisabled();
    fireEvent.change(screen.getByLabelText('Variant name'), {
      target: { value: ' Lemon sponge ' },
    });
    fireEvent.click(screen.getByLabelText(CHECKED));
    expect(saveButton()).toBeEnabled();
    // A name as long as an imported title may be is said to be too long, not cut.
    const name = screen.getByLabelText('Variant name');
    fireEvent.change(name, { target: { value: 'Lemon sponge '.repeat(5) } }); // 64 without its last space
    expect(name).toHaveAccessibleDescription('At most 50 characters, and this is 64: shorten it.');
    expect(saveButton()).toBeDisabled();
    fireEvent.change(name, { target: { value: ' Lemon sponge ' } });
    fireEvent.click(saveButton());

    await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/r-sponge'));
    expect(calls.find((c) => c.path === '/api/imports/j-lemon/save-as-variant')?.body).toEqual({
      base_recipe_id: 'r-sponge',
      name: 'Lemon sponge',
      operations: lemonProposal().operations,
      updated_at: LEMON_AT,
      create_tags: [],
    });
  });

  it('asks again with the cook’s pairing, and keeps it, the name and the tick once progress is saved (#323)', async () => {
    let at = LEMON_AT;
    let draft = lemonDraft();
    const calls = fakeApi(
      savedBase({
        'GET /api/imports/j-lemon': () => [200, { ...job('j-lemon', draft), updated_at: at }],
        'PUT /api/imports/j-lemon/draft': (body) => {
          at = '2026-12-01T11:00:00Z';
          draft = body as Draft;
          return [200, { ...job('j-lemon', draft), updated_at: at }];
        },
        'POST /api/imports/j-lemon/variant-proposal': (body) => [
          200,
          {
            ...((body as { line_pairs: unknown[] }).line_pairs.length > 0 ? swapped() : onSaved()),
            draft_updated_at: at,
          },
        ],
      }),
    );
    renderApp('/imports/j-lemon');
    await screen.findByText('Added');
    fireEvent.change(screen.getByLabelText('In the original recipe, this ingredient is'), {
      target: { value: 'b-butter' },
    });
    const row = (await screen.findByText('Replaced')).closest('li')!;
    expect(row).toHaveTextContent('Replaced · paired by youWas: 100 g ButterNow: 2 Lemon');
    expect(calls.filter((c) => c.path.endsWith('/variant-proposal')).at(-1)?.body).toEqual({
      line_pairs: [{ draft_line: 0, base_line_id: 'b-butter' }],
      step_pairs: [],
    });
    fireEvent.change(screen.getByLabelText('Variant name'), { target: { value: 'My lemon one' } });
    fireEvent.click(screen.getByLabelText(CHECKED));

    fireEvent.click(screen.getByRole('button', { name: 'Keep for later' }));
    expect(await screen.findByRole('link', { name: 'Next: save it as a variant' })).toBeVisible();
    expect(await screen.findByText('Replaced')).toBeInTheDocument();
    expect(screen.getByLabelText('Variant name')).toHaveValue('My lemon one');
    expect(screen.getByLabelText(CHECKED)).toBeChecked();
  });

  it('asks for the tick again when the proposal is not the one it was given for (#323)', async () => {
    let kept = 3;
    fakeApi(
      savedBase({
        'PUT /api/imports/j-lemon/draft': (body) => {
          kept = 2;
          return [200, { ...job('j-lemon', body as Draft), updated_at: '2026-12-01T11:00:00Z' }];
        },
        'POST /api/imports/j-lemon/variant-proposal': () => [
          200,
          onSaved({ lines: lemonProposal().lines.slice(0, kept) }),
        ],
      }),
    );
    renderApp('/imports/j-lemon');
    const tick = await screen.findByLabelText(CHECKED);
    fireEvent.click(tick);
    expect(tick).toBeChecked();
    fireEvent.click(screen.getByRole('button', { name: 'Keep for later' }));
    await waitFor(() => expect(screen.getByLabelText(CHECKED)).not.toBeChecked());
  });

  it('says once that a pairing no longer applies', async () => {
    updateChoices('j-lemon', {
      pairs: storedPairs(
        { lines: new Map([[0, 'b-butter']]), steps: new Map() },
        lemonDraft(),
        lemonProposal(),
      ),
    });
    // The butter is gone from the base.
    const { base_lines } = lemonProposal();
    const without = onSaved({ base_lines: base_lines.filter(({ id }) => id !== 'b-butter') });
    fakeApi(savedBase({ 'POST /api/imports/j-lemon/variant-proposal': () => [200, without] }));
    renderApp('/imports/j-lemon');
    const gone = /A pairing you chose no longer applies/;
    await screen.findByText(gone);
    expect(saveButton()).toBeDisabled();
    fireEvent.click(screen.getByLabelText(CHECKED));
    expect(screen.queryByText(gone)).toBeNull();
    await waitFor(() => expect(saveButton()).toBeEnabled());
    expect(JSON.parse(localStorage.getItem(CHOICES_KEY)!)['j-lemon'].pairs).toEqual([]);
  });

  it('says that its step photos are not kept, and holds them while it is saved, until it fails (#310)', async () => {
    let refuse: (answer: [number, unknown]) => void = () => undefined;
    const photo = { id: 'p1', url: '/p1', best_guess: false, accepted: true };
    const draft = { ...lemonDraft(), steps: [{ text: 'Zest it.', photos: ['p1', 'p2'] }] };
    const step_photos = [photo, { ...photo, id: 'p2', url: '/p2', accepted: false }];
    fakeApi(
      savedBase({
        'GET /api/imports/j-lemon': () => [200, { ...job('j-lemon', draft), step_photos }],
        'POST /api/imports/j-lemon/save-as-variant': () =>
          new Promise((resolve) => {
            refuse = resolve;
          }),
      }),
    );
    renderApp('/imports/j-lemon');
    await screen.findByText('Added');
    expect(section()).toHaveTextContent(
      'A variant can’t hold step photos: the one you chose to use is not kept.',
    );
    const use = screen.getByRole('button', { name: 'Use photo 2 of step 1' });
    expect(use).toBeEnabled();
    fireEvent.click(screen.getByLabelText(CHECKED));
    fireEvent.click(saveButton());
    await waitFor(() => expect(use).toBeDisabled());
    refuse([422, { detail: 'not now' }]);
    await waitFor(() => expect(use).toBeEnabled());
  });

  it('forgets the choices once the import is discarded (#323)', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    fakeApi(savedBase({ 'DELETE /api/imports/j-lemon': () => [204, null] }));
    const { router } = renderApp('/imports/j-lemon');
    await screen.findByText('Added');
    fireEvent.change(screen.getByLabelText('Variant name'), { target: { value: 'My lemon one' } });
    expect(localStorage.getItem(CHOICES_KEY)).toContain('My lemon one');
    fireEvent.click(screen.getByRole('button', { name: 'Discard import' }));
    await waitFor(() => expect(router.state.location.pathname).toBe('/imports'));
    expect(localStorage.getItem(CHOICES_KEY)).not.toContain('My lemon one');
  });
});

describe('a variant whose base is still in review (#378)', () => {
  it('leads to the page they are saved on together, and offers only another recipe here', async () => {
    const calls = fakeApi(
      routes({
        'POST /api/imports/j-lemon/variant-proposal': () => [
          200,
          onSaved({
            base: { ...ON_RECIPE, recipe_id: 'r-old', title: 'Invented old sponge' },
            problems: [],
          }),
        ],
        'POST /api/imports/j-lemon/save-as-variant': () => [201, { id: 'v-lemon' }],
      }),
    );
    const { router } = renderApp('/imports/j-lemon');
    expect(await screen.findByRole('link', { name: 'Done' })).toHaveAttribute(
      'href',
      '/imports/j-base#variant-j-lemon',
    );
    expect(section()).not.toHaveAttribute('open');
    expect(within(section()).queryByLabelText('The recipe it was read beside')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Keep for later' })).toBeNull();

    // None picked yet: nothing is asked for.
    expect(calls.some((c) => c.path.endsWith('/variant-proposal'))).toBe(false);
    fireEvent.change(screen.getByLabelText('Saved recipe to be the original recipe'), {
      target: { value: 'r-old' },
    });
    fireEvent.click(await within(section()).findByRole('button', { name: 'Save as a variant' }));
    await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/r-old'));
    expect(
      calls.find((c) => c.path === '/api/imports/j-lemon/save-as-variant')?.body,
    ).toMatchObject({ base_recipe_id: 'r-old', updated_at: LEMON_AT });
  });

  it('“Done” stops at text left in a tag box, and no blank tag is stored (#383)', async () => {
    const calls = fakeApi(
      routes({
        'GET /api/tags': () => [200, []],
        'PUT /api/imports/j-lemon/draft': (body) => [
          200,
          { ...job('j-lemon', body as Draft), updated_at: '2026-12-01T11:00:00Z' },
        ],
      }),
    );
    const { router } = renderApp('/imports/j-lemon');
    fireEvent.click(await screen.findByRole('button', { name: 'Add tag' }));
    const tag = screen.getAllByRole('textbox', { name: /^Tag \d+$/ }).at(-1)!;
    fireEvent.change(tag, { target: { value: 'Citrus thing' } });
    fireEvent.click(screen.getByRole('link', { name: 'Done' }));
    await waitFor(() => expect(tag).toHaveAttribute('aria-invalid', 'true'));
    expect(tag).toHaveFocus();
    expect(tag).toHaveValue('Citrus thing');
    expect(router.state.location.pathname).toBe('/imports/j-lemon');

    // Kept by itself meanwhile, without a tag of no name.
    await screen.findByText('Progress kept.');
    const kept = calls.filter((c) => c.method === 'PUT').map((c) => (c.body as Draft).tags ?? []);
    expect(kept.flat().map((t) => t.name)).not.toContain('');

    fireEvent.click(await screen.findByRole('button', { name: 'Create tag “Citrus thing”' }));
    fireEvent.click(screen.getByRole('link', { name: 'Done' }));
    await waitFor(() => expect(router.state.location.pathname).toBe('/imports/j-base'));
    const last = calls.filter((c) => c.method === 'PUT').at(-1)?.body as Draft;
    expect(last.tags?.map((t) => t.name)).toContain('Citrus thing');
    // And the base's page has it created with the variant (#448).
    await waitFor(() =>
      expect(
        calls.findLast((c) => c.path === '/api/imports/j-lemon/variant-proposal')?.body,
      ).toMatchObject({ base_import_id: 'j-base', create_tags: ['Citrus thing'] }),
    );
  });

  it('keeps what is typed by itself', async () => {
    const calls = fakeApi(
      routes({
        'PUT /api/imports/j-lemon/draft': (body) => [
          200,
          { ...job('j-lemon', body as Draft), updated_at: '2026-12-01T11:00:00Z' },
        ],
      }),
    );
    renderApp('/imports/j-lemon');
    fireEvent.change(await screen.findByLabelText('Title'), { target: { value: 'Zesty' } });
    expect(await screen.findByText('Progress kept.')).toBeInTheDocument();
    expect(calls.filter((c) => c.method === 'PUT')).toHaveLength(1);
    expect(calls.find((c) => c.method === 'PUT')?.body).toMatchObject({ title: 'Zesty' });
  });
});

it('changes nothing for an import without variants', async () => {
  const calls = fakeApi(
    routes({
      'GET /api/imports': () => [200, []],
      'PUT /api/imports/j-base/draft': (body) => [200, job('j-base', body as Draft)],
    }),
  );
  renderApp('/imports/j-base');
  await screen.findByRole('heading', { name: 'Review the import' });
  expect(section()).not.toHaveAttribute('open');
  const actions = screen.getByRole('button', { name: 'Save recipe' }).parentElement!;
  expect(actions).toHaveTextContent(/^OriginalSave recipeKeep for later$/);
  expect(within(actions).queryByRole('button', { name: 'Discard import' })).toBeNull();
  expect(screen.getByRole('button', { name: 'Discard import' })).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Save recipe' })).toHaveClass('primary');
  fireEvent.click(screen.getByRole('button', { name: 'Keep for later' }));
  await screen.findByText('Progress saved. The import stays in review.');
  expect(calls.filter((c) => c.method === 'PUT')).toHaveLength(1);
});
