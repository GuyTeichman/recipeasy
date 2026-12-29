import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type {
  BaseChangeOut,
  RecipeOut,
  VariantOut,
  VariantView,
} from '../api/generated/recipeasy.schemas';
import { fakeApi, type Routes } from '../test/fakeApi';
import { renderApp } from '../test/render';
import { settled } from '../test/settled';
import { recipeOut, recipeView, variantSummary } from '../test/builders';

// ---- an invented vanilla sponge and its cupcakes, whose notes, tin and yields are their own ----

const cupcakeOps: VariantOut['operations'] = [
  { op: 'remove_line', line_id: 'l-jam' },
  {
    op: 'set_meta',
    work_time_s: 1200,
    notes: 'Bake 18 minutes; cool on a wire rack.',
    tin_size: 'muffin tin',
    yield_quantity: 24,
    yield_unit: 'cupcakes',
    yield_label: null,
    extra_yields: [{ quantity: 1.2, unit: 'kg', note: 'batter', tin: null }],
    base_was: {
      notes: 'Cool in the tin for 10 minutes.',
      tin_size: '20 cm round',
      main_yield: { quantity: 2, unit: 'layers', label: null },
      extra_yields: [],
    },
  },
];

function cupcakes(operations = cupcakeOps): VariantOut {
  return {
    id: 'v1',
    base_recipe_id: 'r1',
    name: 'Cupcakes',
    status: 'ok',
    operations,
    photo_url: null,
    source: null,
    created_at: '2026-12-02T00:00:00Z',
    updated_at: '2026-12-02T00:00:00Z',
  };
}

const NOTES: BaseChangeOut = {
  field: 'notes',
  base_then: 'Cool in the tin for 10 minutes.',
  base_now: 'Cool in the tin for 15 minutes, then turn out.',
  own_shown: ['Bake 18 minutes; cool on a wire rack.'],
  then_shown: ['Cool in the tin for 10 minutes.'],
  now_shown: ['Cool in the tin for 15 minutes, then turn out.'],
};
const TIN: BaseChangeOut = {
  field: 'tin_size',
  base_then: '20 cm round',
  base_now: null,
  own_shown: ['muffin tin'],
  then_shown: ['20 cm round'],
  now_shown: [],
};
const MAIN: BaseChangeOut = {
  field: 'main_yield',
  base_then: { quantity: 2, unit: 'layers', label: null },
  base_now: { quantity: 3, unit: 'layers', label: null },
  own_shown: ['24 cupcakes'],
  then_shown: ['2 layers'],
  now_shown: ['3 layers'],
};
const EXTRA: BaseChangeOut = {
  field: 'extra_yields',
  base_then: [],
  base_now: [
    { quantity: 900, unit: 'g', note: null, tin: null },
    { quantity: 1500, unit: 'ml', note: 'to fill', tin: 'loaf tin' },
  ],
  // As the server words them for the page: 1500 ml is shown as 1.5 l.
  own_shown: ['1.2 kg (batter)'],
  then_shown: [],
  now_shown: ['900 g', '1.5 l (to fill; loaf tin)'],
};

function sponge(): RecipeOut {
  return recipeOut({ id: 'r1', title: 'Vanilla sponge' });
}

function cupcakesView(changes: BaseChangeOut[]): VariantView {
  return {
    ...recipeView({
      id: 'r1',
      title: 'Vanilla sponge',
      notes: 'Bake 18 minutes; cool on a wire rack.',
      yield_quantity: 24,
      yield_unit: 'cupcakes',
      yield_text: '24 cupcakes',
    }),
    photo_is_base: false,
    variant: { id: 'v1', name: 'Cupcakes', status: 'ok', source: null },
    stale_operations: [],
    base_changes: changes,
  };
}

/** The API, its variant view listing `changes` until a route changes them. */
function api(changes: { now: BaseChangeOut[] }, extra: Routes = {}) {
  return fakeApi({
    'GET /api/recipes/r1': () => [200, sponge()],
    'GET /api/recipes/r1/view': () => [200, recipeView({ id: 'r1', title: 'Vanilla sponge' })],
    'GET /api/recipes/r1/variants': () => [200, [variantSummary({ id: 'v1', name: 'Cupcakes' })]],
    'GET /api/recipes/r1/variants/v1': () => [200, cupcakes()],
    'GET /api/recipes/r1/variants/v1/view': () => [200, cupcakesView(changes.now)],
    ...extra,
  });
}

const banner = () => screen.getByRole('region', { name: /changed .* you set for this variant/ });
const detail = (name: string) => {
  const summary = within(banner()).getByText(name, { selector: 'summary' });
  return summary.closest('details')!;
};
/** "Yours", "Original then", "Original now", each with its value's lines. */
const compared = (name: string) =>
  [...detail(name).querySelectorAll('dt')].map((term) => [
    term.textContent,
    term.nextElementSibling!.textContent,
  ]);

afterEach(() => vi.restoreAllMocks());

describe('the warning that the original changed a detail the variant set for itself', () => {
  it('is not there when nothing changed', async () => {
    api({ now: [] });
    renderApp('/recipes/r1/variants/v1');
    await screen.findByRole('heading', { level: 1, name: 'Cupcakes' });
    await settled();
    expect(screen.queryByText(/you set for this variant/)).toBeNull();
  });

  it('lists each changed detail, comparing yours with the original then and now', async () => {
    api({ now: [NOTES, TIN, MAIN, EXTRA] });
    renderApp('/recipes/r1/variants/v1');

    const heading = await screen.findByRole('heading', {
      level: 2,
      name: 'Vanilla sponge changed 4 details you set for this variant',
    });
    expect(heading.closest('section')).toHaveTextContent(
      'Your own versions are still shown. Check each one.',
    );
    const summaries = within(banner()).getAllByText(/./, { selector: 'summary' });
    expect(summaries.map((s) => s.textContent)).toEqual([
      'Notes',
      'Tin size',
      'Yield',
      'Other yields',
    ]);
    // The first is open; the others open on demand.
    expect(detail('Notes')).toHaveAttribute('open');
    expect(detail('Tin size')).not.toHaveAttribute('open');

    expect(compared('Notes')).toEqual([
      ['Yours', 'Bake 18 minutes; cool on a wire rack.'],
      ['Original then', 'Cool in the tin for 10 minutes.'],
      ['Original now', 'Cool in the tin for 15 minutes, then turn out.'],
    ]);
    // A value the original no longer has is "None".
    expect(compared('Tin size')).toEqual([
      ['Yours', 'muffin tin'],
      ['Original then', '20 cm round'],
      ['Original now', 'None'],
    ]);
    expect(compared('Yield')).toEqual([
      ['Yours', '24 cupcakes'],
      ['Original then', '2 layers'],
      ['Original now', '3 layers'],
    ]);
    // Extra yields are a list, each with its note and tin.
    expect(compared('Other yields')).toEqual([
      ['Yours', '1.2 kg (batter)'],
      ['Original then', 'None'],
      ['Original now', '900 g1.5 l (to fill; loaf tin)'],
    ]);
    const now = detail('Other yields').querySelectorAll('dd')[2]!;
    expect([...now.querySelectorAll('li')].map((li) => li.textContent)).toEqual([
      '900 g',
      '1.5 l (to fill; loaf tin)',
    ]);
    // Each text reads its own way (a Hebrew note from the right).
    for (const value of detail('Notes').querySelectorAll('dd')) {
      expect(value).toHaveAttribute('dir', 'auto');
    }
    // Giving back either yield gives back both, and it says so.
    expect(detail('Yield')).toHaveTextContent('Your other yields go back with it.');
    expect(detail('Other yields')).toHaveTextContent('Your yield goes back with them.');
    expect(detail('Notes')).not.toHaveTextContent('go back with');
  });

  it('says the variant’s own “none” goes back too, when it has no other yields of its own', async () => {
    const ops = structuredClone(cupcakeOps);
    const meta = ops[1] as { extra_yields?: unknown[] };
    meta.extra_yields = [];
    api({ now: [MAIN] }, { 'GET /api/recipes/r1/variants/v1': () => [200, cupcakes(ops)] });
    renderApp('/recipes/r1/variants/v1');
    await screen.findByText('Yield', { selector: 'summary' });
    await settled();
    expect(detail('Yield')).toHaveTextContent(
      'Your “no other yields” goes back with it: the original’s other yields apply again.',
    );
  });

  it('says one detail in the singular', async () => {
    api({ now: [NOTES] });
    renderApp('/recipes/r1/variants/v1');
    const heading = await screen.findByRole('heading', { level: 2, name: /changed/ });
    expect(heading).toHaveTextContent('Vanilla sponge changed 1 detail you set for this variant');
  });

  it('keeps mine: records the original’s now, and moves focus to the next detail', async () => {
    const changes = { now: [NOTES, TIN] };
    let answer: (value: [number, unknown]) => void = () => {};
    const calls = api(changes, {
      'POST /api/recipes/r1/variants/v1/keep-own': () =>
        new Promise((resolve) => {
          answer = resolve;
        }),
    });
    renderApp('/recipes/r1/variants/v1');
    await screen.findByText('Notes', { selector: 'summary' });

    fireEvent.click(within(detail('Notes')).getByRole('button', { name: 'Keep mine' }));
    // Busy: every action waits until this one is done.
    const keeping = await within(detail('Notes')).findByRole('button', { name: 'Keeping…' });
    expect(keeping).toBeDisabled();
    expect(
      within(detail('Notes')).getByRole('button', { name: 'Use the original’s' }),
    ).toBeDisabled();
    expect(
      within(banner())
        .getAllByRole('button')
        .every((b) => b.hasAttribute('disabled')),
    ).toBe(true);

    changes.now = [TIN];
    answer([200, cupcakes()]);
    await waitFor(() => expect(screen.queryByText('Notes', { selector: 'summary' })).toBeNull());
    const keepOwn = calls.filter((call) => call.method === 'POST');
    expect(keepOwn).toEqual([
      {
        method: 'POST',
        path: '/api/recipes/r1/variants/v1/keep-own',
        body: { details: ['notes'] },
      },
    ]);
    expect(calls.some((call) => call.method === 'PUT')).toBe(false);
    const tin = within(banner()).getByText('Tin size', { selector: 'summary' });
    await waitFor(() => expect(tin).toHaveFocus());
    expect(tin.closest('details')).toHaveAttribute('open');
    expect(
      screen.getByRole('heading', {
        level: 2,
        name: 'Vanilla sponge changed 1 detail you set for this variant',
      }),
    ).toBeInTheDocument();
  });

  it('uses the original’s: saves the patch without that detail, nothing else changed', async () => {
    const changes = { now: [NOTES, TIN] };
    const calls = api(changes, {
      'PUT /api/recipes/r1/variants/v1': () => {
        changes.now = [NOTES];
        return [200, cupcakes()];
      },
    });
    renderApp('/recipes/r1/variants/v1');
    await screen.findByText('Tin size', { selector: 'summary' });

    fireEvent.click(within(detail('Tin size')).getByRole('button', { name: 'Use the original’s' }));
    await waitFor(() => expect(screen.queryByText('Tin size', { selector: 'summary' })).toBeNull());
    // The stored patch as it was, the tin size and its record taken out; the source left out, so kept.
    expect(calls.filter((call) => call.method === 'PUT')).toEqual([
      {
        method: 'PUT',
        path: '/api/recipes/r1/variants/v1',
        body: {
          name: 'Cupcakes',
          operations: [
            { op: 'remove_line', line_id: 'l-jam' },
            {
              op: 'set_meta',
              work_time_s: 1200,
              notes: 'Bake 18 minutes; cool on a wire rack.',
              yield_quantity: 24,
              yield_unit: 'cupcakes',
              yield_label: null,
              extra_yields: [{ quantity: 1.2, unit: 'kg', note: 'batter', tin: null }],
              base_was: {
                notes: 'Cool in the tin for 10 minutes.',
                main_yield: { quantity: 2, unit: 'layers', label: null },
                extra_yields: [],
              },
            },
          ],
        },
      },
    ]);
    // It was the last in the list, so focus goes to the banner's heading.
    await waitFor(() =>
      expect(
        screen.getByRole('heading', {
          level: 2,
          name: 'Vanilla sponge changed 1 detail you set for this variant',
        }),
      ).toHaveFocus(),
    );
  });

  it('goes when the last detail is resolved, and focus goes to the title', async () => {
    const changes = { now: [NOTES] };
    api(changes, {
      'POST /api/recipes/r1/variants/v1/keep-own': () => {
        changes.now = [];
        return [200, cupcakes()];
      },
    });
    renderApp('/recipes/r1/variants/v1');
    await screen.findByText('Notes', { selector: 'summary' });
    fireEvent.click(within(detail('Notes')).getByRole('button', { name: 'Keep mine' }));
    await waitFor(() => expect(screen.queryByText(/you set for this variant/)).toBeNull());
    await waitFor(() =>
      expect(screen.getByRole('heading', { level: 1, name: 'Cupcakes' })).toHaveFocus(),
    );
  });

  it('shows a failure in place and lets the cook try again', async () => {
    let fail = true;
    const changes = { now: [NOTES, TIN] };
    api(changes, {
      'POST /api/recipes/r1/variants/v1/keep-own': () => [500, 'Internal Server Error'],
      'PUT /api/recipes/r1/variants/v1': () => {
        if (fail) {
          return [409, { detail: 'this variant was written by a newer Recipeasy' }];
        }
        changes.now = [NOTES];
        return [200, cupcakes()];
      },
    });
    renderApp('/recipes/r1/variants/v1');
    await screen.findByText('Notes', { selector: 'summary' });

    fireEvent.click(within(detail('Notes')).getByRole('button', { name: 'Keep mine' }));
    const kept = await within(detail('Notes')).findByRole('alert');
    expect(kept).toHaveTextContent(/^Could not keep yours\. Check that the server is running/);
    expect(within(detail('Notes')).getByRole('button', { name: 'Keep mine' })).toBeEnabled();
    expect(within(detail('Tin size')).queryByRole('alert')).toBeNull();

    fireEvent.click(within(detail('Tin size')).getByRole('button', { name: 'Use the original’s' }));
    const refused = await within(detail('Tin size')).findByRole('alert');
    expect(refused).toHaveTextContent(
      'Could not use the original’s: this variant was written by a newer Recipeasy.',
    );
    expect(screen.getByText('Tin size', { selector: 'summary' })).toBeInTheDocument();

    fail = false;
    fireEvent.click(within(detail('Tin size')).getByRole('button', { name: 'Use the original’s' }));
    await waitFor(() => expect(screen.queryByText('Tin size', { selector: 'summary' })).toBeNull());
  });

  it('gives the yields back together, and moves past both', async () => {
    const changes = { now: [NOTES, MAIN, EXTRA, TIN] };
    const calls = api(changes, {
      'PUT /api/recipes/r1/variants/v1': () => {
        changes.now = [NOTES, TIN];
        return [200, cupcakes()];
      },
    });
    renderApp('/recipes/r1/variants/v1');
    await screen.findByText('Yield', { selector: 'summary' });
    fireEvent.click(detail('Yield').querySelector('summary')!);
    fireEvent.click(within(detail('Yield')).getByRole('button', { name: 'Use the original’s' }));
    await waitFor(() => expect(screen.queryByText('Yield', { selector: 'summary' })).toBeNull());
    const put = calls.find((call) => call.method === 'PUT')!;
    expect((put.body as { operations: unknown[] }).operations[1]).toEqual({
      op: 'set_meta',
      work_time_s: 1200,
      notes: 'Bake 18 minutes; cool on a wire rack.',
      tin_size: 'muffin tin',
      base_was: { notes: 'Cool in the tin for 10 minutes.', tin_size: '20 cm round' },
    });
    await waitFor(() =>
      expect(within(banner()).getByText('Tin size', { selector: 'summary' })).toHaveFocus(),
    );
  });

  it('says the yields are unscaled when the page is scaled', async () => {
    api(
      { now: [NOTES, MAIN] },
      {
        'GET /api/recipes/r1/variants/v1/view': () => [
          200,
          { ...cupcakesView([NOTES, MAIN]), factor: 2, yield_text: '48 cupcakes' },
        ],
      },
    );
    renderApp('/recipes/r1/variants/v1?factor=2');
    await screen.findByText('Yield', { selector: 'summary' });
    expect(banner()).toHaveTextContent(
      'Your own versions are still shown. Check each one. Yields here are unscaled.',
    );
    expect(compared('Yield')[0]).toEqual(['Yours', '24 cupcakes']);
  });

  it('says nothing of scaling when no yield is listed', async () => {
    api(
      { now: [NOTES] },
      {
        'GET /api/recipes/r1/variants/v1/view': () => [
          200,
          { ...cupcakesView([NOTES]), factor: 2 },
        ],
      },
    );
    renderApp('/recipes/r1/variants/v1?factor=2');
    await screen.findByText('Notes', { selector: 'summary' });
    expect(banner()).not.toHaveTextContent('unscaled');
  });

  it('builds the next action from what the server saved, even when reading the variant again fails', async () => {
    const changes = { now: [NOTES, TIN] };
    let reads = 0;
    const calls = api(changes, {
      'GET /api/recipes/r1/variants/v1': () => {
        reads += 1;
        return reads === 1 ? [200, cupcakes()] : [500, 'Internal Server Error'];
      },
      'PUT /api/recipes/r1/variants/v1': (body) => {
        const sent = body as { operations: VariantOut['operations'] };
        changes.now = changes.now.filter((c) => c.field !== 'tin_size');
        return [200, cupcakes(sent.operations)];
      },
    });
    renderApp('/recipes/r1/variants/v1');
    await screen.findByText('Tin size', { selector: 'summary' });

    fireEvent.click(within(detail('Tin size')).getByRole('button', { name: 'Use the original’s' }));
    await waitFor(() => expect(screen.queryByText('Tin size', { selector: 'summary' })).toBeNull());
    expect(reads).toBeGreaterThan(1); // the variant was read again, and that failed

    fireEvent.click(within(detail('Notes')).getByRole('button', { name: 'Use the original’s' }));
    await waitFor(() => expect(calls.filter((call) => call.method === 'PUT')).toHaveLength(2));
    const second = calls.filter((call) => call.method === 'PUT')[1]!;
    // From the saved patch: the tin stays given back; only the notes go now.
    expect(second.body).toEqual({
      name: 'Cupcakes',
      operations: [
        { op: 'remove_line', line_id: 'l-jam' },
        {
          op: 'set_meta',
          work_time_s: 1200,
          yield_quantity: 24,
          yield_unit: 'cupcakes',
          yield_label: null,
          extra_yields: [{ quantity: 1.2, unit: 'kg', note: 'batter', tin: null }],
          base_was: {
            main_yield: { quantity: 2, unit: 'layers', label: null },
            extra_yields: [],
          },
        },
      ],
    });
  });
});
