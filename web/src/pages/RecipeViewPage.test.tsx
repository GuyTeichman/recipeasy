import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it } from 'vitest';
import type { LineView, RecipeView } from '../api/generated/recipeasy.schemas';
import { UNIT_PREFERENCE_KEY } from '../recipe/useUnitPreference';
import { renderApp, requestedUrls, stubApi } from '../test/render';

function line(fields: Partial<LineView> & Pick<LineView, 'id' | 'name'>): LineView {
  return {
    group_label: null,
    text: null,
    quantity_text: null,
    ingredient_id: 'i-' + fields.id,
    sub_recipe_id: null,
    item_size: null,
    optional: false,
    prep_note: null,
    note: null,
    flags: [],
    ...fields,
  };
}

/** The invented biscuits as the backend would show them, unscaled. */
function biscuits(): RecipeView {
  return {
    id: 'r1',
    title: 'Lemon-thyme biscuits',
    description: 'Crisp and short.',
    factor: 1,
    units: 'as_entered',
    yield_quantity: 24,
    yield_unit: 'biscuits',
    yield_label: null,
    yield_text: '24 biscuits',
    work_time_s: 1200,
    total_time_s: 2700,
    complexity: 3,
    tin_size: '2 flat trays',
    photo: null,
    source: 'https://example.com/biscuits',
    notes: 'Keeps a week.',
    tags: [{ id: 't1', name: 'Biscuit', kind: 'type' }],
    flags: [],
    lines: [
      line({ id: 'flour', name: 'Spelt flour', group_label: 'Dough', text: '250 g' }),
      line({ id: 'egg', name: 'Duck egg', group_label: 'Dough', text: '2 eggs', item_size: 'l' }),
      line({ id: 'salt', name: 'Flaky salt', group_label: 'Dough', quantity_text: 'a pinch' }),
      line({ id: 'juice', name: 'Lemon juice', group_label: 'Glaze', text: '2–3 tbsp' }),
      line({
        id: 'thyme',
        name: 'Lemon thyme',
        group_label: 'Glaze',
        text: '2 sprigs',
        optional: true,
      }),
    ],
    steps: [
      {
        id: 's1',
        text: 'Rub the butter into the flour.',
        duration_s: 300,
        temperature: null,
        temperature_unit: null,
        input_line_ids: ['flour'],
        input_step_ids: [],
        flags: [],
      },
      {
        id: 's2',
        text: 'Bake until golden.',
        duration_s: null,
        temperature: 180,
        temperature_unit: 'C',
        input_line_ids: [],
        input_step_ids: ['s1'],
        flags: [],
      },
    ],
  };
}

/** The same recipe scaled 1.25x: the backend's strings and flags. */
function scaledBiscuits(): RecipeView {
  const base = biscuits();
  return {
    ...base,
    factor: 1.25,
    yield_quantity: 30,
    yield_text: '30 biscuits',
    flags: ['tin_size'],
    lines: base.lines.map((l) =>
      l.id === 'egg'
        ? { ...l, text: '2½ eggs', flags: ['fractional_count'] }
        : l.id === 'thyme'
          ? { ...l, flags: ['unknown_unit'] }
          : l,
    ),
    steps: base.steps.map((s) => ({ ...s, flags: ['step_needs_review'] })),
  };
}

function stubView(view: (url: URL) => RecipeView | null = () => biscuits()) {
  return stubApi((url) => {
    const found = view(url);
    return found === null ? [404, { detail: 'no recipe' }] : [200, found];
  });
}

function viewRequests(fetchMock: ReturnType<typeof stubApi>): URLSearchParams[] {
  return requestedUrls(fetchMock)
    .filter((url) => url.pathname === '/api/recipes/r1/view')
    .map((url) => url.searchParams);
}

beforeEach(() => {
  localStorage.clear();
});

describe('recipe view', () => {
  it('shows ingredients by group, the amounts as the backend wrote them, and optional lines marked', async () => {
    stubView();
    renderApp('/recipes/r1');

    expect(
      await screen.findByRole('heading', { level: 1, name: 'Lemon-thyme biscuits' }),
    ).toBeInTheDocument();
    const ingredients = screen.getByRole('region', { name: 'Ingredients' });
    const groups = within(ingredients).getAllByRole('heading', { level: 3 });
    expect(groups.map((h) => h.textContent)).toEqual(['Dough', 'Glaze']);
    const lines = within(ingredients).getAllByRole('listitem');
    expect(lines.map((li) => li.textContent)).toEqual([
      '250 g Spelt flour',
      '2 eggs large Duck egg',
      'a pinch Flaky salt', // unmeasured: the typed text
      '2–3 tbsp Lemon juice',
      '2 sprigs Lemon thyme (optional)',
    ]);
  });

  it('shows the steps in order with their time and heat, and the metadata', async () => {
    stubView();
    renderApp('/recipes/r1');

    const method = await screen.findByRole('region', { name: 'Method' });
    const steps = within(method).getAllByRole('listitem');
    expect(steps[0]).toHaveTextContent('Rub the butter into the flour.5 min');
    expect(steps[1]).toHaveTextContent('Bake until golden.180 °C');
    expect(screen.getByText('Makes').nextSibling).toHaveTextContent('24 biscuits');
    expect(screen.getByText('Work time').nextSibling).toHaveTextContent('20 min');
    expect(screen.getByText('Total time').nextSibling).toHaveTextContent('45 min');
    expect(screen.getByText('Complexity').nextSibling).toHaveTextContent('3 / 10');
    expect(screen.getByText('Tin').nextSibling).toHaveTextContent('2 flat trays');
    expect(screen.getByRole('link', { name: 'https://example.com/biscuits' })).toHaveAttribute(
      'href',
      'https://example.com/biscuits',
    );
    expect(
      within(screen.getByRole('list', { name: 'Tags' })).getByText('Biscuit'),
    ).toBeInTheDocument();
    expect(screen.getByText('Keeps a week.')).toBeInTheDocument();
    // Unscaled: nothing to check.
    expect(screen.queryByText(/^⚠/)).not.toBeInTheDocument();
  });

  it('asks for a typed factor and shows each flag beside the line, step or tin it is about', async () => {
    const fetchMock = stubView((url) =>
      url.searchParams.get('factor') === '1.25' ? scaledBiscuits() : biscuits(),
    );
    renderApp('/recipes/r1');

    const factor = await screen.findByRole('textbox', { name: 'Factor' });
    fireEvent.change(factor, { target: { value: '1.25' } });

    expect(
      await screen.findByText('Scaled 1.25×. Check the flagged lines and steps.'),
    ).toBeInTheDocument();
    expect(viewRequests(fetchMock).at(-1)?.get('factor')).toBe('1.25');
    const egg = screen.getByText('2½ eggs').closest('li')!;
    expect(egg).toHaveTextContent('Not a whole number');
    const flour = screen.getByText('250 g').closest('li')!;
    expect(within(flour).queryByRole('list')).not.toBeInTheDocument();
    expect(screen.getByText('2 sprigs').closest('li')).toHaveTextContent(
      'Not scaled: the unit is free text',
    );
    const steps = [
      screen.getByText('Rub the butter into the flour.'),
      screen.getByText('Bake until golden.'),
    ];
    for (const text of steps) {
      const step = text.closest('li')!;
      expect(step).toHaveTextContent('Check times, heat and any amounts in this step');
    }
    expect(screen.getByText('Tin').nextSibling).toHaveTextContent(
      'Check the tin size for the new amount',
    );
    expect(screen.getByText('Makes').nextSibling).toHaveTextContent('30 biscuits');
  });

  it('never sends an invalid factor, and says what it needs', async () => {
    const fetchMock = stubView();
    renderApp('/recipes/r1');

    const factor = await screen.findByRole('textbox', { name: 'Factor' });
    fireEvent.change(factor, { target: { value: '0' } });

    expect(screen.getByText('Enter a number above 0, up to 1000.')).toBeInTheDocument();
    expect(factor).toHaveAttribute('aria-invalid', 'true');
    expect(viewRequests(fetchMock).every((params) => !params.has('factor'))).toBe(true);
  });

  it('scales to a target yield in the recipe yield unit', async () => {
    const fetchMock = stubView((url) =>
      url.searchParams.get('yield_amount') === '30' ? scaledBiscuits() : biscuits(),
    );
    renderApp('/recipes/r1');

    fireEvent.click(await screen.findByRole('radio', { name: 'To yield' }));
    const makes = screen.getByRole('textbox', { name: /Makes/ });
    expect(makes).toHaveValue('24'); // starts from the current yield: switching changes nothing
    fireEvent.change(makes, { target: { value: '30' } });

    expect(await screen.findByText('2½ eggs')).toBeInTheDocument();
    const last = viewRequests(fetchMock).at(-1)!;
    expect(last.get('yield_amount')).toBe('30');
    expect(last.has('factor')).toBe(false);
  });

  it('scales from a factor in the page URL, and the preset buttons set one', async () => {
    const fetchMock = stubView((url) => ({
      ...biscuits(),
      factor: Number(url.searchParams.get('factor') ?? 1),
    }));
    renderApp('/recipes/r1?factor=3');

    expect(await screen.findByRole('button', { name: '3×' })).toHaveAttribute(
      'aria-pressed',
      'true',
    );
    expect(viewRequests(fetchMock)[0]?.get('factor')).toBe('3');

    fireEvent.click(screen.getByRole('button', { name: '2×' }));
    await waitFor(() => expect(viewRequests(fetchMock).at(-1)?.get('factor')).toBe('2'));
    fireEvent.click(screen.getByRole('button', { name: '1×' }));
    // 1x is unscaled: no factor sent at all.
    await waitFor(() => expect(viewRequests(fetchMock).at(-1)?.has('factor')).toBe(false));
  });

  it('asks for the chosen units and remembers the choice', async () => {
    const fetchMock = stubView();
    renderApp('/recipes/r1');

    expect(await screen.findByRole('radio', { name: 'As entered' })).toBeChecked();
    expect(viewRequests(fetchMock)[0]?.get('units')).toBe('as_entered');
    fireEvent.click(screen.getByRole('radio', { name: 'Metric weight' }));

    await waitFor(() => expect(viewRequests(fetchMock).at(-1)?.get('units')).toBe('metric_weight'));
    expect(localStorage.getItem(UNIT_PREFERENCE_KEY)).toBe('metric_weight');
  });

  it('starts from the remembered units', async () => {
    localStorage.setItem(UNIT_PREFERENCE_KEY, 'metric_volume');
    const fetchMock = stubView();
    renderApp('/recipes/r1');

    expect(await screen.findByRole('radio', { name: 'Metric volume' })).toBeChecked();
    expect(viewRequests(fetchMock)[0]?.get('units')).toBe('metric_volume');
  });

  it('shows why a line is not in the chosen units', async () => {
    stubView(() => ({
      ...biscuits(),
      lines: [line({ id: 'bp', name: 'Rising powder', text: '1 tsp', note: 'missing_density' })],
    }));
    renderApp('/recipes/r1');

    expect(await screen.findByText('No density recorded: shown as entered')).toBeInTheDocument();
  });

  it('links a sub-recipe line to that recipe', async () => {
    stubView(() => ({
      ...biscuits(),
      lines: [
        line({
          id: 'c',
          name: 'Thyme cream',
          text: '150 g',
          ingredient_id: null,
          sub_recipe_id: 'r2',
        }),
      ],
    }));
    renderApp('/recipes/r1');

    expect(await screen.findByRole('link', { name: 'Thyme cream' })).toHaveAttribute(
      'href',
      '/recipes/r2',
    );
  });

  it('does not link a source that is not a web address', async () => {
    stubView(() => ({ ...biscuits(), source: 'javascript:alert(1)' }));
    renderApp('/recipes/r1');

    expect(await screen.findByText('javascript:alert(1)')).not.toHaveAttribute('href');
    expect(screen.queryByRole('link', { name: 'javascript:alert(1)' })).not.toBeInTheDocument();
  });

  it('says when the recipe does not exist', async () => {
    stubView(() => null);
    renderApp('/recipes/r1');

    expect(await screen.findByRole('heading', { name: 'Recipe not found' })).toBeInTheDocument();
  });
});
