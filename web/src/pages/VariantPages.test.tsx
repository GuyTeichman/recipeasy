import { openMenu } from '../test/menus';
import { settled } from '../test/settled';
import { QueryClient } from '@tanstack/react-query';
import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, onTestFinished, vi } from 'vitest';
import type {
  LineOut,
  LineView,
  RecipeOut,
  RecipeView,
  StepView,
  VariantOut,
  VariantSummaryOut,
  VariantView,
} from '../api/generated/recipeasy.schemas';
import { observeFetch, reportReachable } from '../offline/connection';
import { networkThenCache } from '../offline/swFetch';
import { createQueryClient, refetchOnReconnect } from '../queryClient';
import { FakeCache } from '../test/fakeCache';
import { fakeApi, type Routes } from '../test/fakeApi';
import { renderApp, stubFetch } from '../test/render';
import { UNITS } from '../test/units';
import {
  lineOut,
  lineView,
  recipeOut,
  recipeView,
  stepOut,
  stepView,
  tagOut,
  variantListEntry,
  variantSummary,
} from '../test/builders';

// ---- an invented shortbread, its vegan variant, and what the API says about them ----

function storedLine(id: string, name: string, text: string, quantity: number): LineOut {
  return lineOut({
    id,
    quantity_text: text,
    quantity,
    unit: 'g',
    ingredient_id: `i-${id}`,
    ingredient_name: name,
    normalised_quantity: quantity,
    normalised_unit: 'g',
  });
}

function shortbread(): RecipeOut {
  return recipeOut({
    id: 'r1',
    title: 'Shortbread',
    description: 'Short and sandy.',
    yield_quantity: 12,
    yield_unit: 'fingers',
    work_time_s: 900,
    total_time_s: 2700,
    complexity: 2,
    servings_low: 6,
    servings_high: 8,
    measured_weight_g: 450,
    tags: [tagOut({ id: 't-biscuit', name: 'Biscuit', kind: 'type' })],
    created_at: '2026-12-01T00:00:00Z',
    updated_at: '2026-12-01T00:00:00Z',
    revision: 1,
    lines: [
      storedLine('flour', 'Spelt flour', '200 g', 200),
      storedLine('butter', 'Butter', '100 g', 100),
      storedLine('sugar', 'Caster sugar', '50 g', 50),
    ],
    steps: [
      stepOut({
        id: 's-rub',
        text: 'Rub the butter into the flour and sugar.',
        input_line_ids: ['flour', 'butter', 'sugar'],
      }),
      stepOut({
        id: 's-bake',
        text: 'Bake until pale gold.',
        duration_s: 1500,
        temperature: 160,
        temperature_unit: 'C',
        input_step_ids: ['s-rub'],
      }),
    ],
  });
}

function shownLine(id: string, name: string, text: string): LineView {
  return lineView({
    id,
    text,
    quantity_text: text,
    name,
    ingredient_id: `i-${id}`,
  });
}

function shownStep(id: string, text: string): StepView {
  return stepView({
    id,
    text,
  });
}

function baseView(): RecipeView {
  return recipeView({
    id: 'r1',
    title: 'Shortbread',
    description: 'Short and sandy.',
    units: 'metric_weight',
    yield_quantity: 12,
    yield_unit: 'fingers',
    yield_text: '12 fingers',
    work_time_s: 900,
    total_time_s: 2700,
    complexity: 2,
    servings_low: 6,
    servings_high: 8,
    servings_text: '6\u20138',
    measured_weight_g: 450,
    measured_weight_text: '450 g',
    targets_measured_weight: true,
    tags: [tagOut({ id: 't-biscuit', name: 'Biscuit', kind: 'type' })],
    lines: [
      shownLine('flour', 'Spelt flour', '200 g'),
      shownLine('butter', 'Butter', '100 g'),
      shownLine('sugar', 'Caster sugar', '50 g'),
    ],
    steps: [
      shownStep('s-rub', 'Rub the butter into the flour and sugar.'),
      shownStep('s-bake', 'Bake until pale gold.'),
    ],
  });
}

/** The vegan variant: butter swapped for coconut oil, sugar gone, a rest step added, a tag swapped. */
const veganOps: VariantOut['operations'] = [
  {
    op: 'replace_line',
    line_id: 'butter',
    line: { quantity_text: '90 g', quantity: 90, unit: 'g', ingredient_id: 'i-oil' },
  },
  { op: 'remove_line', line_id: 'sugar' },
  { op: 'remove_step', step_id: 's-rub' },
  { op: 'add_step', after_step_id: null, step: { id: 'a-mix', text: 'Mix everything.' } },
  { op: 'remove_tag', tag_id: 't-biscuit' },
  { op: 'add_tag', tag_id: 't-vegan' },
  { op: 'set_meta', work_time_s: 600 },
];

function vegan(): VariantOut {
  return {
    id: 'v-vegan',
    base_recipe_id: 'r1',
    name: 'vegan',
    status: 'ok',
    operations: veganOps,
    photo_url: null,
    source: null,
    created_at: '2026-12-02T00:00:00Z',
    updated_at: '2026-12-02T00:00:00Z',
  };
}

function veganView(): VariantView {
  const base = baseView();
  return {
    ...base,
    work_time_s: 600,
    tags: [tagOut({ id: 't-vegan', name: 'Vegan', kind: 'other' })],
    lines: [base.lines[0]!, shownLine('butter', 'Coconut oil', '90 g')],
    steps: [shownStep('a-mix', 'Mix everything.'), base.steps[1]!],
    photo_is_base: base.photo_url !== null,
    variant: { id: 'v-vegan', name: 'vegan', status: 'ok', source: null },
    stale_operations: [],
  };
}

function summaries(): VariantSummaryOut[] {
  return [
    variantSummary({
      id: 'v-chewy',
      name: 'chewy',
      status: 'needs_review',
      stale_operation_count: 1,
      change_count: 1,
    }),
    variantSummary({
      id: 'v-future',
      name: 'future',
      status: 'unreadable',
      stale_operation_count: null,
      change_count: null,
      unreadable_reason: 'patch format version 9 is newer than this Recipeasy knows',
    }),
    variantSummary({ id: 'v-vegan', name: 'vegan', change_count: veganOps.length }),
  ];
}

const INGREDIENTS = [
  { id: 'i-oil', name: 'Coconut oil', aliases: [] },
  { id: 'i-butter', name: 'Butter', aliases: [] },
];

function api(extra: Routes = {}) {
  return fakeApi({
    'GET /api/units': () => [200, UNITS],
    'GET /api/recipes': () => [200, [shortbread()]],
    'GET /api/ingredients': () => [200, INGREDIENTS],
    'GET /api/recipes/r1': () => [200, shortbread()],
    'GET /api/recipes/r1/view': () => [200, baseView()],
    'GET /api/recipes/r1/variants': () => [200, summaries()],
    'GET /api/recipes/r1/variants/v-vegan': () => [200, vegan()],
    'GET /api/recipes/r1/variants/v-vegan/view': () => [200, veganView()],
    ...extra,
  });
}

afterEach(() => vi.restoreAllMocks());

/** A row of the variant editor open to edit ("Ingredient 2"): its "Change" pressed unless it is open. */
function openRow(name: string): HTMLElement {
  const row = () => screen.getByRole('listitem', { name });
  const change = within(row()).queryByRole('button', { name: /^Change (?!the ingredient)/ });
  if (change) fireEvent.click(change);
  return row();
}

describe('switching between the base and its variants', () => {
  it('lists the base and each variant with its status; an unreadable one is listed, not linked', async () => {
    api();
    renderApp('/recipes/r1');

    const nav = await screen.findByRole('navigation', { name: 'Original and variants' });
    const button = await within(nav).findByRole('button', { name: '3 variants' });
    // One line until it is opened.
    expect(nav).toHaveTextContent(/^Original · 3 variants ▾$/);
    expect(button).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(button);
    expect(button).toHaveAttribute('aria-expanded', 'true');

    const list = within(nav).getByRole('list');
    const rows = within(list).getAllByRole('listitem');
    expect(rows.map((row) => row.textContent)).toEqual([
      'OriginalShowing',
      'chewy (needs review)1 change',
      'future (cannot be read)patch format version 9 is newer than this Recipeasy knows',
      `vegan${veganOps.length} changes`,
    ]);
    expect(within(rows[0]!).getByText('Original')).toHaveAttribute('aria-current', 'page');
    expect(within(rows[0]!).queryByRole('link')).toBeNull();
    const chewy = within(list).getByRole('link', { name: 'chewy (needs review)' });
    expect(chewy).toHaveAttribute('href', '/recipes/r1/variants/v-chewy');
    expect(chewy).toHaveAccessibleDescription('1 change');
    expect(within(rows[2]!).queryByRole('link')).toBeNull();
    expect(within(rows[2]!).getByText('future').parentElement).toHaveAttribute(
      'aria-disabled',
      'true',
    );
    expect(within(nav).getByRole('link', { name: 'New variant' })).toHaveAttribute(
      'href',
      '/recipes/r1/variants/new',
    );
  });

  it('has no line for a recipe without variants', async () => {
    api({ 'GET /api/recipes/r1/variants': () => [200, []] });
    renderApp('/recipes/r1');
    await screen.findByRole('heading', { level: 1, name: 'Shortbread' });
    await settled();
    expect(screen.queryByRole('navigation', { name: 'Original and variants' })).toBeNull();
  });

  it('closes the list on the variant it led to, which says whose variant it is', async () => {
    api();
    renderApp('/recipes/r1');
    fireEvent.click(await screen.findByRole('button', { name: '3 variants' }));
    fireEvent.click(screen.getByRole('link', { name: 'vegan' }));
    await screen.findByRole('heading', { level: 1, name: 'vegan' });
    const nav = screen.getByRole('navigation', { name: 'Original and variants' });
    expect(within(nav).queryByRole('list')).toBeNull();
    expect(nav).toHaveTextContent(/^vegan · a variant of Shortbread · 3 variants ▾$/);
    expect(within(nav).getByRole('link', { name: 'Shortbread' })).toHaveAttribute(
      'href',
      '/recipes/r1',
    );
  });

  it('says how a variant’s diet differs from the base’s, never from an unknown', async () => {
    const tag = (key: string, value: 'yes' | 'no' | 'unknown') => ({
      key,
      value,
      optional_only: false,
      implied: false,
    });
    const guide = {
      tags: [
        { key: 'dairy_free', label: 'Dairy free', reads: ['dairy'], assumes_sourcing: false },
        { key: 'soy_free', label: 'Soy free', reads: ['soy'], assumes_sourcing: false },
        {
          key: 'tree_nut_free',
          label: 'Tree-nut free',
          reads: ['tree_nut'],
          assumes_sourcing: false,
        },
      ],
      flags: [],
      disclaimer: 'Check.',
      sourcing_note: 'Assumes.',
    };
    api({
      'GET /api/derived-tags': () => [200, guide],
      'GET /api/recipes/r1/view': () => [
        200,
        {
          ...baseView(),
          derived_tags: {
            tags: [
              tag('dairy_free', 'no'),
              tag('soy_free', 'unknown'),
              tag('tree_nut_free', 'yes'),
            ],
            kosher_label: 'dairy',
          },
        },
      ],
      'GET /api/recipes/r1/variants': () => [
        200,
        [
          variantSummary({
            id: 'v-vegan',
            name: 'vegan',
            change_count: 2,
            derived_tags: {
              tags: [tag('dairy_free', 'yes'), tag('soy_free', 'yes'), tag('tree_nut_free', 'no')],
              kosher_label: 'parve',
            },
          }),
          // As an offline copy from before these fields has it.
          {
            ...variantSummary({ id: 'v-old', name: 'old' }),
            change_count: undefined,
            derived_tags: undefined,
          },
        ],
      ],
    });
    renderApp('/recipes/r1');
    fireEvent.click(await screen.findByRole('button', { name: '2 variants' }));
    expect(await screen.findByText('Dairy free · contains tree nuts · 2 changes')).toBeVisible();
    expect(screen.getByText('Diet tags are with suitable products.')).toBeVisible();
    expect(screen.getByRole('link', { name: 'old' })).not.toHaveAccessibleDescription();
  });
});

describe('variant view', () => {
  it('charts the resolved variant: its own lines and steps, none of the removed ones', async () => {
    const view = veganView();
    const [mix, bake] = view.steps as [StepView, StepView];
    api({
      'GET /api/recipes/r1/variants/v-vegan/view': () => [
        200,
        {
          ...view,
          steps: [
            { ...mix, input_line_ids: ['flour', 'butter'] },
            {
              ...bake,
              duration_s: 1500,
              temperature: 160,
              temperature_unit: 'C',
              input_step_ids: ['a-mix'],
            },
          ],
        },
      ],
    });
    renderApp('/recipes/r1/variants/v-vegan?view=chart');

    const table = await screen.findByRole('table');
    expect(
      within(table)
        .getAllByRole('rowheader')
        .map((row) => row.textContent),
    ).toEqual(['200 g Spelt flour', '90 g Coconut oil']);
    expect(within(table).getByText('Bake until pale gold.').closest('td')).toHaveTextContent(
      'Step 2Bake until pale gold.25 min · 160 °C',
    );
    expect(within(table).queryByText(/Caster sugar|Rub the butter/)).not.toBeInTheDocument();
  });

  it('names the variant by its own name alone, with the base it varies linked below (#283)', async () => {
    api();
    renderApp('/recipes/r1/variants/v-vegan');

    expect(await screen.findByRole('heading', { level: 1, name: 'vegan' })).toBeInTheDocument();
    expect(screen.queryByText(/Shortbread · vegan/)).toBeNull();
    const nav = screen.getByRole('navigation', { name: 'Original and variants' });
    expect(within(nav).getByRole('link', { name: 'Shortbread' })).toHaveAttribute(
      'href',
      '/recipes/r1',
    );
    const menu = await openMenu('More actions');
    expect(menu.getByRole('menuitem', { name: 'Edit variant' })).toHaveAttribute(
      'href',
      '/recipes/r1/variants/v-vegan/edit',
    );
    fireEvent.click(await within(nav).findByRole('button', { name: '3 variants' }));
    const showing = within(nav).getByText('Showing').closest('li')!;
    expect(showing).toHaveTextContent(/^vegan/);
    expect(showing.querySelector('[aria-current="page"]')).toHaveTextContent('vegan');
    expect(within(nav).getByRole('link', { name: 'Original' })).toHaveAttribute(
      'href',
      '/recipes/r1',
    );
  });

  describe('its own source (#286)', () => {
    /** The variant's page, with these two sources; the line under its heading once it shows. */
    async function creditLine(own: string | null | undefined, base: string | null) {
      const view = veganView();
      api({
        'GET /api/recipes/r1/variants/v-vegan/view': () => [
          200,
          { ...view, source: base, variant: { ...view.variant, source: own } },
        ],
      });
      const { container } = renderApp('/recipes/r1/variants/v-vegan');
      await screen.findByRole('heading', { level: 1, name: 'vegan' });
      return container.querySelector<HTMLElement>('.variant-of');
    }
    const sourceFact = () => screen.queryByText('Source');

    it('credits the variant and its base in one line, web addresses as safe links', async () => {
      const line = (await creditLine('https://rye.example/vegan', 'https://bakes.example/short'))!;
      expect(line).toHaveTextContent(
        /^Variant by: https:\/\/rye\.example\/vegan · based on Shortbread \(source: https:\/\/bakes\.example\/short\)$/,
      );
      for (const address of ['https://rye.example/vegan', 'https://bakes.example/short']) {
        const link = within(line).getByRole('link', { name: address });
        expect(link).toHaveAttribute('href', address);
        expect(link).toHaveAttribute('rel', 'noopener noreferrer');
        expect(link).toHaveAttribute('target', '_blank');
      }
      expect(within(line).getByRole('link', { name: 'Shortbread' })).toHaveAttribute(
        'href',
        '/recipes/r1',
      );
      expect(sourceFact()).toBeNull(); // the base's is in the line already
    });

    it('leaves out the base’s source when it has none', async () => {
      const line = (await creditLine('Dana Sample', null))!;
      expect(line).toHaveTextContent(/^Variant by: Dana Sample · based on Shortbread$/);
    });

    it('links nothing but a web address, on either side', async () => {
      const line = (await creditLine('javascript:alert(1)', '<b>data:text/html,x</b>'))!;
      expect(line).toHaveTextContent(
        'Variant by: javascript:alert(1) · based on Shortbread (source: <b>data:text/html,x</b>)',
      );
      expect(
        within(line)
          .getAllByRole('link')
          .map((a) => a.textContent),
      ).toEqual(['Shortbread']);
    });

    it.each([
      ['none', null],
      ['none, from a copy kept before the field', undefined],
      ['the base’s own', ' A baking book '],
    ])('shows the base’s source alone, as before, when its own is %s', async (_, own) => {
      const line = await creditLine(own, 'A baking book');
      expect(line).toBeNull();
      expect(sourceFact()!.parentElement).toHaveTextContent('SourceA baking book');
    });
  });

  it('marks changed, added and removed lines and steps in words, the removed ones struck through', async () => {
    api();
    renderApp('/recipes/r1/variants/v-vegan');

    const ingredients = await screen.findByRole('region', { name: 'Ingredients' });
    // The removed sugar comes back from the base view, in its base place, after the butter.
    await within(ingredients).findByText('Caster sugar');
    const lines = within(ingredients).getAllByRole('listitem');
    expect(lines.map((li) => li.textContent)).toEqual([
      '200 g Spelt flour',
      '90 g Coconut oilChanged',
      '50 g Caster sugarRemoved',
    ]);
    expect(lines[2]!.querySelector('del')).toHaveTextContent('50 g Caster sugar');

    const method = screen.getByRole('region', { name: 'Method' });
    const steps = within(method).getAllByRole('listitem');
    expect(steps.map((li) => li.querySelector('p')?.textContent)).toEqual([
      'Rub the butter into the flour and sugar. Removed',
      'Mix everything. Added',
      'Bake until pale gold.',
    ]);
    // The removed step takes no number: "Mix everything." is step 1.
    expect(steps[1]).toHaveAttribute('value', '1');
    expect(steps[2]).toHaveAttribute('value', '2');

    const tags = screen.getByRole('list', { name: 'Tags' });
    expect(
      within(tags)
        .getAllByRole('listitem')
        .map((li) => li.textContent),
    ).toEqual(['VeganAdded', 'BiscuitRemoved']);
    expect(screen.getByText('10 min').parentElement).toHaveTextContent('10 minChanged');
    // Says how to bring a removed one back (#281).
    expect(screen.getByText(/^Marked lines and steps differ/)).toHaveTextContent(
      'To bring back a removed one, edit the variant and restore it.',
    );
  });

  it('shows the removed lines at the variant’s own factor when it is scaled to a weight (#190)', async () => {
    // The variant weighs 1200 g (its own measured weight), so 1.5 kg of it is x1.25 (1500 / 1200).
    // The base weighs 450 g: read at the same 1.5 kg it would be x3.33, its 50 g sugar 166.67 g.
    // Read at the variant's x1.25 the removed sugar is 50 x 1.25 = 62.5 g.
    const baseQueries: string[] = [];
    api({
      'GET /api/recipes/r1/view': (_body, query) => {
        baseQueries.push(query.toString());
        const factor = Number(query.get('factor') ?? '1');
        const base = baseView();
        return [
          200,
          {
            ...base,
            factor,
            lines: [
              shownLine('flour', 'Spelt flour', `${200 * factor} g`),
              shownLine('butter', 'Butter', `${100 * factor} g`),
              shownLine('sugar', 'Caster sugar', `${50 * factor} g`),
            ],
          },
        ];
      },
      'GET /api/recipes/r1/variants/v-vegan/view': () => [
        200,
        {
          ...veganView(),
          factor: 1.25,
          measured_weight_g: 1500,
          lines: [
            shownLine('flour', 'Spelt flour', '250 g'),
            shownLine('butter', 'Coconut oil', '112.5 g'),
          ],
        },
      ],
    });
    renderApp('/recipes/r1/variants/v-vegan?weight=1.5&weight_unit=kg');

    const ingredients = await screen.findByRole('region', { name: 'Ingredients' });
    await within(ingredients).findByText('Caster sugar');
    const lines = within(ingredients).getAllByRole('listitem');
    expect(lines.map((li) => li.textContent)).toEqual([
      '250 g Spelt flour',
      '112.5 g Coconut oilChanged',
      '62.5 g Caster sugarRemoved',
    ]);
    // The base was asked for at the variant's factor, never at the variant's target weight.
    expect(baseQueries.every((query) => !query.includes('yield_amount'))).toBe(true);
    expect(baseQueries).toContain('factor=1.25&units=metric_weight');
  });

  it('shows a time or complexity the variant clears as the base’s, struck through and marked removed', async () => {
    api({
      'GET /api/recipes/r1/variants/v-vegan': () => [
        200,
        { ...vegan(), operations: [{ op: 'set_meta', complexity: null }] },
      ],
      'GET /api/recipes/r1/variants/v-vegan/view': () => [
        200,
        { ...veganView(), work_time_s: 900, complexity: null },
      ],
    });
    renderApp('/recipes/r1/variants/v-vegan');

    const complexity = (await screen.findByText('Complexity')).parentElement!;
    await waitFor(() => expect(complexity).toHaveTextContent('2 / 10Removed'));
    expect(complexity.querySelector('del')).toHaveTextContent('2 / 10');
  });

  it('shows each step’s portions, naming an earlier step by the number it shows', async () => {
    const view = veganView();
    api({
      'GET /api/recipes/r1/variants/v-vegan/view': () => [
        200,
        {
          ...view,
          steps: [
            {
              ...view.steps[0]!,
              input_line_ids: ['butter'],
              portions: {
                butter: { kind: 'amount', value: 45, text: '45 g', amount_text: null },
              },
            },
            {
              ...view.steps[1]!,
              input_step_ids: ['a-mix'],
              portions: { 'a-mix': { kind: 'fraction', value: 0.5, text: '½', amount_text: null } },
            },
          ],
        },
      ],
    });
    renderApp('/recipes/r1/variants/v-vegan');

    const method = await screen.findByRole('region', { name: 'Method' });
    await within(method).findByText('Rub the butter into the flour and sugar.');
    const portions = within(method).getAllByRole('list', { name: 'How much it uses' });
    expect(portions.map((list) => list.textContent)).toEqual([
      '45 g Coconut oil',
      // The removed rubbing-in step takes no number, so the mixing is step 1.
      '½ of step 1',
    ]);
  });

  it('marks the servings the variant changes, and shows a weight it clears struck through', async () => {
    api({
      'GET /api/recipes/r1/variants/v-vegan': () => [
        200,
        {
          ...vegan(),
          operations: [
            { op: 'set_meta', servings_low: 10, servings_high: null, measured_weight_g: null },
          ],
        },
      ],
      'GET /api/recipes/r1/variants/v-vegan/view': () => [
        200,
        {
          ...veganView(),
          servings_low: 10,
          servings_high: null,
          servings_text: '10',
          measured_weight_g: null,
          measured_weight_text: null,
          targets_measured_weight: false,
        },
      ],
    });
    renderApp('/recipes/r1/variants/v-vegan');

    const serves = (await screen.findByText('Serves')).parentElement!;
    await waitFor(() => expect(serves).toHaveTextContent('10Changed'));
    const weighs = (await screen.findByText('Weighs')).parentElement!;
    expect(weighs).toHaveTextContent('450 gRemoved');
    expect(weighs.querySelector('del')).toHaveTextContent('450 g');
  });

  it('shows a needs-review banner naming each broken change in plain words, with a way to fix it', async () => {
    api({
      'GET /api/recipes/r1/variants/v-vegan/view': () => [
        200,
        {
          ...veganView(),
          variant: { id: 'v-vegan', name: 'vegan', status: 'needs_review' },
          stale_operations: [
            {
              index: 7,
              operation: {
                op: 'replace_line',
                line_id: 'gone',
                line: { quantity_text: '2 tbsp', ingredient_id: 'i-oil' },
              },
              missing_id: 'gone',
              reason: 'missing',
            },
          ],
        },
      ],
    });
    renderApp('/recipes/r1/variants/v-vegan');

    const banner = await screen.findByRole('region', { name: 'Needs review' });
    expect(
      await within(banner).findByText(
        'Changes a line the original no longer has, to “2 tbsp Coconut oil”.',
      ),
    ).toBeInTheDocument();
    expect(within(banner).getByRole('link', { name: 'Fix in the editor' })).toHaveAttribute(
      'href',
      '/recipes/r1/variants/v-vegan/edit',
    );
  });

  it('shows the variant’s own photo, named as the variant (#176)', async () => {
    const own = '/api/recipes/r1/variants/v-vegan/photo?v=abc';
    api({
      'GET /api/recipes/r1/variants/v-vegan/view': () => [
        200,
        { ...veganView(), photo_url: own, photo_is_base: false },
      ],
    });
    renderApp('/recipes/r1/variants/v-vegan');

    expect(await screen.findByRole('img', { name: 'Photo of vegan' })).toHaveAttribute('src', own);
    expect(screen.queryByText('Photo of the original recipe')).toBeNull();
  });

  it('shows the base’s photo, marked as the base’s, when the variant has none (#176)', async () => {
    const base = '/api/recipes/r1/photo?v=b';
    api({
      'GET /api/recipes/r1/variants/v-vegan/view': () => [
        200,
        { ...veganView(), photo_url: base, photo_is_base: true },
      ],
    });
    renderApp('/recipes/r1/variants/v-vegan');

    const photo = await screen.findByRole('img', { name: 'Photo of Shortbread' });
    expect(photo).toHaveAttribute('src', base);
    expect(photo.closest('button')).toHaveAccessibleName(/\(Photo of the original recipe\)$/);
  });

  it('deletes the variant after asking, and opens the base', async () => {
    const calls = api({ 'DELETE /api/recipes/r1/variants/v-vegan': () => [204, null] });
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    renderApp('/recipes/r1/variants/v-vegan');

    fireEvent.click(await screen.findByRole('button', { name: 'Delete variant' }));

    expect(
      await screen.findByRole('heading', { level: 1, name: 'Shortbread' }),
    ).toBeInTheDocument();
    expect(calls.filter((c) => c.method === 'DELETE')).toHaveLength(1);
  });

  it('says why a delete was refused, and deletes nothing when the cook says no', async () => {
    const calls = api({
      'DELETE /api/recipes/r1/variants/v-vegan': () => [
        409,
        { detail: "variant 'vegan' is used by a line of 'Jam sandwiches'" },
      ],
    });
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    renderApp('/recipes/r1/variants/v-vegan');
    const button = await screen.findByRole('button', { name: 'Delete variant' });

    fireEvent.click(button);
    expect(confirm).toHaveBeenCalledWith('Delete the variant “vegan”? This cannot be undone.');
    expect(calls.filter((c) => c.method === 'DELETE')).toHaveLength(0);

    confirm.mockReturnValue(true);
    fireEvent.click(button);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      "Could not delete it: variant 'vegan' is used by a line of 'Jam sandwiches'.",
    );
  });
});

describe('new variant page', () => {
  const amountOf = (n: number) => within(openRow(`Ingredient ${n}`)).getByLabelText('Amount');

  it('starts from the base, offers nothing a variant cannot change, and saves the edits as operations', async () => {
    const calls = api({
      'POST /api/recipes/r1/variants': () => [201, { ...vegan(), id: 'v-new', operations: [] }],
      'GET /api/recipes/r1/variants/v-new/view': () => [404, { detail: 'not in this test' }],
      'GET /api/recipes/r1/variants/v-new': () => [404, { detail: 'not in this test' }],
    });
    renderApp('/recipes/r1/variants/new');

    expect(
      await screen.findByRole('heading', { level: 1, name: 'New variant' }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        (_, element) =>
          element?.tagName === 'P' &&
          element.className === 'muted' &&
          element.textContent === 'Change only what differs. Everything else follows Shortbread.',
      ),
    ).toBeInTheDocument();
    for (const field of ['Title', 'Description', 'Tin size', 'Source', 'Notes', 'Makes']) {
      expect(screen.queryByLabelText(field)).toBeNull();
    }
    expect(screen.queryByRole('group', { name: /Region/ })).toBeNull();
    // The yield is the base's, and the page says why it is not to be changed here.
    expect(screen.getByText(/^Makes:/)).toHaveTextContent(
      'Makes: 12 fingers, as the original recipe says. A variant cannot have a yield of its own yet.',
    );
    // The base's lines keep the base's order: they have no buttons to move them.
    expect(within(openRow('Ingredient 2')).queryByRole('button', { name: /^Move/ })).toBeNull();

    fireEvent.change(screen.getByLabelText('Variant name'), { target: { value: ' less sweet ' } });
    fireEvent.change(amountOf(3), { target: { value: '30 g' } });
    fireEvent.change(screen.getByLabelText('Work time (min)'), { target: { value: '20' } });
    fireEvent.click(screen.getByRole('button', { name: /^Save variant/ }));

    expect(await screen.findByRole('heading', { name: 'Variant not found' })).toBeInTheDocument();
    const post = calls.find((c) => c.method === 'POST');
    expect(post?.body).toEqual({
      name: 'less sweet',
      operations: [
        {
          op: 'replace_line',
          line_id: 'sugar',
          line: { quantity_text: '30 g', unit: 'g', ingredient_id: 'i-sugar' },
        },
        { op: 'set_meta', work_time_s: 1200 },
      ],
    });
  });

  it('sends the variant’s own source, trimmed, and leaves it out when blank (#286)', async () => {
    const calls = api({
      'POST /api/recipes/r1/variants': () => [409, { detail: 'the name is taken' }],
    });
    renderApp('/recipes/r1/variants/new');

    const source = await screen.findByLabelText('Variant source');
    expect(source).toHaveValue('');
    fireEvent.change(screen.getByLabelText('Variant name'), { target: { value: 'rye' } });
    fireEvent.change(source, { target: { value: ' Dana Sample ' } });
    fireEvent.click(screen.getByRole('button', { name: /^Save variant/ }));
    await waitFor(() => expect(calls.filter((c) => c.method === 'POST')).toHaveLength(1));

    // Refused for its name: the source is still there to send again, or to clear.
    await screen.findAllByText(/the name is taken/i);
    expect(source).toHaveValue(' Dana Sample ');
    fireEvent.change(source, { target: { value: '  ' } });
    fireEvent.click(screen.getByRole('button', { name: /^Save variant/ }));
    await waitFor(() => expect(calls.filter((c) => c.method === 'POST')).toHaveLength(2));
    expect(calls.filter((c) => c.method === 'POST').map((c) => c.body)).toEqual([
      { name: 'rye', operations: [], source: 'Dana Sample' },
      { name: 'rye', operations: [] },
    ]);
  });

  it('saves a step inserted before the base’s first, and one between, each after the step before it', async () => {
    const calls = api({
      'POST /api/recipes/r1/variants': () => [201, { ...vegan(), id: 'v-new', operations: [] }],
      'GET /api/recipes/r1/variants/v-new/view': () => [404, { detail: 'not in this test' }],
      'GET /api/recipes/r1/variants/v-new': () => [404, { detail: 'not in this test' }],
    });
    renderApp('/recipes/r1/variants/new');

    fireEvent.change(await screen.findByLabelText('Variant name'), {
      target: { value: 'chilled' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Insert step before step 1' }));
    fireEvent.change(document.activeElement!, { target: { value: 'Heat the oven.' } });
    // Rubbing is now step 2 and baking step 3; chilling goes between them.
    fireEvent.click(screen.getByRole('button', { name: 'Insert step before step 3' }));
    expect(screen.getByRole('textbox', { name: 'Step 3' })).toHaveFocus();
    fireEvent.change(document.activeElement!, { target: { value: 'Chill the dough.' } });
    fireEvent.click(screen.getByRole('button', { name: /^Save variant/ }));

    expect(await screen.findByRole('heading', { name: 'Variant not found' })).toBeInTheDocument();
    const body = calls.find((c) => c.method === 'POST')?.body as {
      operations: { step: { id: string } }[];
    };
    const [heat, chill] = body.operations.map((op) => op.step.id);
    expect(heat).toMatch(/^[0-9a-f-]{36}$/);
    expect(body).toEqual({
      name: 'chilled',
      operations: [
        { op: 'add_step', after_step_id: null, step: { id: heat, text: 'Heat the oven.' } },
        { op: 'add_step', after_step_id: 's-rub', step: { id: chill, text: 'Chill the dough.' } },
      ],
    });
  });

  it('saves changed servings as a pair, and says why a weight change was refused', async () => {
    const calls = api({
      'POST /api/recipes/r1/variants': () => [
        409,
        {
          detail:
            "Trifle takes an amount of variant 'big' of 'Shortbread' that its new measured weight " +
            'cannot be converted to or scaled from; change it first (a multiple, unit "x", works with any yield)',
        },
      ],
    });
    renderApp('/recipes/r1/variants/new');

    fireEvent.change(await screen.findByLabelText('Variant name'), { target: { value: 'big' } });
    fireEvent.change(screen.getByLabelText('Serves up to (optional)'), { target: { value: '' } });
    fireEvent.change(screen.getByLabelText('Weighs (g)'), { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: /^Save variant/ }));

    expect(await screen.findByText(/Trifle takes an amount of variant/)).toBeInTheDocument();
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({
      name: 'big',
      operations: [
        { op: 'set_meta', servings_low: 6, servings_high: null, measured_weight_g: null },
      ],
    });
  });

  it('sends a typed portion as text, and puts the server’s refusal of it on its field', async () => {
    const calls = api({
      'POST /api/recipes/r1/variants': () => [
        422,
        {
          detail: [
            {
              type: 'value_error',
              loc: ['body', 'operations', 0, 'step', 'portions', 'butter', 'text'],
              msg: "'½ cup' is in 'cup', which can't be converted to the line's unit (g) without guessing",
            },
          ],
        },
      ],
    });
    renderApp('/recipes/r1/variants/new');

    fireEvent.change(await screen.findByLabelText('Variant name'), { target: { value: 'half' } });
    openRow('Step 1');
    const field = screen.getByRole('textbox', { name: 'How much of 100 g Butter' });
    fireEvent.change(field, { target: { value: '½ cup' } });
    fireEvent.click(screen.getByRole('button', { name: /^Save variant/ }));

    await waitFor(() => expect(field).toHaveAttribute('aria-invalid', 'true'));
    expect(field).toHaveAccessibleDescription(
      "'½ cup' is in 'cup', which can't be converted to the line's unit (g) without guessing.",
    );
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({
      name: 'half',
      operations: [
        {
          op: 'replace_step',
          step_id: 's-rub',
          step: {
            text: 'Rub the butter into the flour and sugar.',
            input_line_ids: ['flour', 'butter', 'sugar'],
            portions: { butter: { text: '½ cup' } },
          },
        },
      ],
    });
  });

  describe('its photo, picked before the variant exists (#277)', () => {
    const OWN = '/api/recipes/r1/variants/v-new/photo?v=1';
    const BASE_PHOTO = '/api/recipes/r1/photo?v=b';
    // Generated bytes, never a real photo: the fake server does not look inside.
    const jpeg = (name = 'picked.jpg') =>
      new File([new Uint8Array([0xff, 0xd8, 0xff])], name, { type: 'image/jpeg' });

    /** jsdom makes no object URLs: stand in for the two calls, and take them away after. */
    function objectUrls() {
      const had = { create: URL.createObjectURL, revoke: URL.revokeObjectURL };
      const made: Blob[] = [];
      const revoked: string[] = [];
      URL.createObjectURL = (blob: Blob) => {
        made.push(blob);
        return `blob:picked-${made.length}`;
      };
      URL.revokeObjectURL = (url: string) => void revoked.push(url);
      onTestFinished(() => {
        URL.createObjectURL = had.create;
        URL.revokeObjectURL = had.revoke;
      });
      return { made, revoked };
    }

    /** The new variant's page as the server shows it once created: its own photo, or the base's. */
    function createdView(photo: string | null): VariantView {
      return {
        ...veganView(),
        photo_url: photo ?? BASE_PHOTO,
        photo_is_base: photo === null,
        variant: { id: 'v-new', name: 'vegan', status: 'ok', source: null },
      };
    }

    /** A server that creates v-new and answers its photo uploads with `put`, one per call in turn. */
    function newApi(put: Array<() => [number, unknown]>) {
      let photo: string | null = null;
      let uploads = 0;
      return api({
        'POST /api/recipes/r1/variants': () => [201, { ...vegan(), id: 'v-new', operations: [] }],
        'GET /api/recipes/r1/variants/v-new': () => [
          200,
          { ...vegan(), id: 'v-new', operations: [], photo_url: photo },
        ],
        'GET /api/recipes/r1/variants/v-new/view': () => [200, createdView(photo)],
        'PUT /api/recipes/r1/variants/v-new/photo': () => {
          const answer = put[uploads++]!();
          if (answer[0] === 200) photo = OWN;
          return answer;
        },
      });
    }
    const saved = (): [number, unknown] => [200, { id: 'v-new', photo_url: OWN }];

    it('picks a photo, shows it as the edit page would, and removes it again before saving', async () => {
      const urls = objectUrls();
      const calls = api();
      renderApp('/recipes/r1/variants/new');

      expect(
        await screen.findByText('No photo of its own: it shows the original recipe’s.'),
      ).toBeInTheDocument();
      fireEvent.change(screen.getByLabelText('Variant name'), { target: { value: 'vegan' } });
      const file = jpeg();
      fireEvent.change(screen.getByLabelText('Add a photo'), { target: { files: [file] } });

      const preview = await screen.findByRole('img', { name: 'Photo of vegan' });
      expect(preview).toHaveAttribute('src', 'blob:picked-1');
      expect(urls.made).toEqual([file]);
      expect(screen.getByLabelText('Replace photo')).toBeInTheDocument();
      expect(
        screen.getByText(
          'JPEG, PNG or WebP, up to 10 MiB. Uploaded once the variant is created; nothing is sent before.',
        ),
      ).toBeInTheDocument();

      // Replaced: the new photo shows, and the old one's URL is freed, never shown again.
      const other = jpeg('other.jpg');
      fireEvent.change(screen.getByLabelText('Replace photo'), { target: { files: [other] } });
      await waitFor(() =>
        expect(screen.getByRole('img', { name: 'Photo of vegan' })).toHaveAttribute(
          'src',
          'blob:picked-2',
        ),
      );
      expect(urls.made).toEqual([file, other]);
      expect(urls.revoked).toEqual(['blob:picked-1']);

      fireEvent.click(screen.getByRole('button', { name: 'Remove photo' }));

      expect(
        await screen.findByText('No photo of its own: it shows the original recipe’s.'),
      ).toBeInTheDocument();
      expect(screen.queryByRole('img', { name: /Photo of/ })).toBeNull();
      expect(screen.getByLabelText('Add a photo')).toBeInTheDocument();
      expect(urls.revoked).toEqual(['blob:picked-1', 'blob:picked-2']);
      // Nothing reaches the server before the variant is created.
      expect(calls.filter((c) => c.method !== 'GET')).toEqual([]);
    });

    it('refuses a photo over 10 MiB as it is picked, keeping the one there was', async () => {
      objectUrls();
      api();
      renderApp('/recipes/r1/variants/new');
      fireEvent.change(await screen.findByLabelText('Variant name'), {
        target: { value: 'vegan' },
      });
      fireEvent.change(screen.getByLabelText('Add a photo'), { target: { files: [jpeg()] } });
      await screen.findByRole('img', { name: 'Photo of vegan' });

      const huge = jpeg('huge.jpg');
      Object.defineProperty(huge, 'size', { value: 10 * 1024 * 1024 + 1 });
      fireEvent.change(screen.getByLabelText('Replace photo'), { target: { files: [huge] } });

      expect(await screen.findByRole('alert')).toHaveTextContent(
        'That photo is over 10 MiB, more than the server takes: choose a smaller one, or a lower camera resolution.',
      );
      expect(screen.getByRole('img', { name: 'Photo of vegan' })).toHaveAttribute(
        'src',
        'blob:picked-1',
      );
    });

    it('creates the variant first, then uploads its photo, then opens it showing its own photo', async () => {
      objectUrls();
      const calls = newApi([saved]);
      renderApp('/recipes/r1/variants/new');
      fireEvent.change(await screen.findByLabelText('Variant name'), {
        target: { value: 'vegan' },
      });
      const file = jpeg();
      fireEvent.change(screen.getByLabelText('Add a photo'), { target: { files: [file] } });
      await screen.findByRole('img', { name: 'Photo of vegan' });

      fireEvent.click(screen.getByRole('button', { name: /^Save variant/ }));

      expect(await screen.findByRole('heading', { level: 1, name: 'vegan' })).toBeInTheDocument();
      expect(await screen.findByRole('img', { name: 'Photo of vegan' })).toHaveAttribute(
        'src',
        OWN,
      );
      expect(screen.queryByText('Photo of the original recipe')).toBeNull();
      expect(screen.queryByRole('alert')).toBeNull();
      const writes = calls.filter((c) => c.method !== 'GET');
      expect(writes.map((c) => `${c.method} ${c.path}`)).toEqual([
        'POST /api/recipes/r1/variants',
        'PUT /api/recipes/r1/variants/v-new/photo',
      ]);
      expect((writes[1]!.body as FormData).get('file')).toBe(file);
    });

    it('uploads the photo the form holds when the variant is created, not the one it held at Create', async () => {
      objectUrls();
      let created: (answer: [number, unknown]) => void = () => undefined;
      const calls = api({
        'POST /api/recipes/r1/variants': () =>
          new Promise<[number, unknown]>((resolve) => {
            created = resolve;
          }),
        'GET /api/recipes/r1/variants/v-new/view': () => [200, createdView(null)],
        'GET /api/recipes/r1/variants/v-new': () => [
          200,
          { ...vegan(), id: 'v-new', operations: [] },
        ],
      });
      renderApp('/recipes/r1/variants/new');
      fireEvent.change(await screen.findByLabelText('Variant name'), {
        target: { value: 'vegan' },
      });
      fireEvent.change(screen.getByLabelText('Add a photo'), { target: { files: [jpeg()] } });
      await screen.findByRole('img', { name: 'Photo of vegan' });

      fireEvent.click(screen.getByRole('button', { name: /^Save variant/ }));
      // While the variant is being created, the cook takes the photo away again.
      await waitFor(() => expect(calls.some((c) => c.method === 'POST')).toBe(true));
      fireEvent.click(screen.getByRole('button', { name: 'Remove photo' }));
      created([201, { ...vegan(), id: 'v-new', operations: [] }]);

      expect(await screen.findByRole('heading', { level: 1, name: 'vegan' })).toBeInTheDocument();
      expect(calls.filter((c) => c.method === 'PUT')).toEqual([]);
    });

    it('sends no photo when none was picked', async () => {
      const calls = newApi([]);
      renderApp('/recipes/r1/variants/new');
      fireEvent.change(await screen.findByLabelText('Variant name'), {
        target: { value: 'vegan' },
      });

      fireEvent.click(screen.getByRole('button', { name: /^Save variant/ }));

      expect(await screen.findByRole('heading', { level: 1, name: 'vegan' })).toBeInTheDocument();
      expect(calls.filter((c) => c.method !== 'GET').map((c) => c.method)).toEqual(['POST']);
    });

    it('keeps the variant when its photo is refused, says why on its page, and tries again', async () => {
      objectUrls();
      const calls = newApi([
        () => [415, { detail: 'the file is not a JPEG, PNG or WebP image' }],
        saved,
      ]);
      renderApp('/recipes/r1/variants/new');
      fireEvent.change(await screen.findByLabelText('Variant name'), {
        target: { value: 'vegan' },
      });
      const file = jpeg();
      fireEvent.change(screen.getByLabelText('Add a photo'), { target: { files: [file] } });
      await screen.findByRole('img', { name: 'Photo of vegan' });

      fireEvent.click(screen.getByRole('button', { name: /^Save variant/ }));

      // The variant's own page, not the form: the variant is created whatever became of its photo.
      expect(await screen.findByRole('heading', { level: 1, name: 'vegan' })).toBeInTheDocument();
      const alert = await screen.findByRole('alert');
      expect(alert).toHaveTextContent(
        'The variant was created, but its photo was not saved. Could not upload the photo: the file is not a JPEG, PNG or WebP image. Until it has one, it shows the original recipe’s.',
      );
      // Its photo is still the base's, and says so.
      const shown = await screen.findByRole('img', { name: 'Photo of Shortbread' });
      expect(shown).toHaveAttribute('src', BASE_PHOTO);
      expect(shown.closest('button')).toHaveAccessibleName(/\(Photo of the original recipe\)$/);

      fireEvent.click(within(alert).getByRole('button', { name: 'Try again' }));

      expect(await screen.findByRole('img', { name: 'Photo of vegan' })).toHaveAttribute(
        'src',
        OWN,
      );
      expect(screen.queryByRole('alert')).toBeNull();
      expect(screen.queryByText('Photo of the original recipe')).toBeNull();
      const puts = calls.filter((c) => c.method === 'PUT');
      expect(puts.map((c) => c.path)).toEqual([
        '/api/recipes/r1/variants/v-new/photo',
        '/api/recipes/r1/variants/v-new/photo',
      ]);
      expect((puts[1]!.body as FormData).get('file')).toBe(file);
      expect(calls.filter((c) => c.method === 'POST')).toHaveLength(1);
    });

    it('says so again when the retry fails too, and lets the cook dismiss it', async () => {
      objectUrls();
      const calls = newApi([
        () => [413, 'Request Entity Too Large'],
        () => [413, 'Request Entity Too Large'],
      ]);
      renderApp('/recipes/r1/variants/new');
      fireEvent.change(await screen.findByLabelText('Variant name'), {
        target: { value: 'vegan' },
      });
      fireEvent.change(screen.getByLabelText('Add a photo'), { target: { files: [jpeg()] } });
      fireEvent.click(await screen.findByRole('button', { name: /^Save variant/ }));

      const alert = await screen.findByRole('alert');
      expect(alert).toHaveTextContent('Could not upload the photo: the file is too large.');
      fireEvent.click(within(alert).getByRole('button', { name: 'Try again' }));
      await waitFor(() => expect(calls.filter((c) => c.method === 'PUT')).toHaveLength(2));
      await waitFor(() =>
        expect(within(alert).getByRole('button', { name: 'Try again' })).toBeEnabled(),
      );
      expect(alert).toHaveTextContent(
        'The variant was created, but its photo was not saved. Could not upload the photo: the file is too large.',
      );

      fireEvent.click(within(alert).getByRole('button', { name: 'Dismiss' }));
      expect(screen.queryByRole('alert')).toBeNull();
      expect(
        screen.getByRole('button', { name: /\(Photo of the original recipe\)$/ }),
      ).toBeInTheDocument();
    });
  });

  it('asks for a name before saving', async () => {
    const calls = api();
    renderApp('/recipes/r1/variants/new');

    fireEvent.click(await screen.findByRole('button', { name: /^Save variant/ }));

    expect(await screen.findByText(/Give the variant a name/)).toBeInTheDocument();
    expect(screen.getByLabelText('Variant name')).toHaveAttribute('aria-invalid', 'true');
    expect(calls.filter((c) => c.method === 'POST')).toHaveLength(0);
  });

  it('takes 50 characters of name, emoji counted as one, and refuses a longer one beside it', async () => {
    const calls = api({
      'POST /api/recipes/r1/variants': () => [409, { detail: 'the name is taken' }],
    });
    const posts = () => calls.filter((c) => c.method === 'POST');
    renderApp('/recipes/r1/variants/new');

    const name = await screen.findByLabelText('Variant name');
    fireEvent.change(name, { target: { value: 'x'.repeat(62) } });
    fireEvent.click(screen.getByRole('button', { name: /^Save variant/ }));

    await waitFor(() => expect(name).toHaveAttribute('aria-invalid', 'true'));
    expect(name).toHaveAccessibleDescription('At most 50 characters, and this is 62: shorten it.');
    expect(posts()).toHaveLength(0);

    fireEvent.change(name, { target: { value: '🍰'.repeat(50) } });
    fireEvent.click(screen.getByRole('button', { name: /^Save variant/ }));
    await waitFor(() => expect(posts()).toHaveLength(1));
  });

  it('puts a refused operation’s error on the line it came from', async () => {
    api({
      'POST /api/recipes/r1/variants': () => [
        422,
        {
          detail: [
            {
              type: 'value_error',
              loc: ['body', 'operations', 0, 'line', 'quantity_text'],
              msg: "'30 cups' names a unit the line does not use",
            },
          ],
        },
      ],
    });
    renderApp('/recipes/r1/variants/new');

    fireEvent.change(await screen.findByLabelText('Variant name'), { target: { value: 'odd' } });
    fireEvent.change(amountOf(3), { target: { value: '30 cups' } });
    fireEvent.click(screen.getByRole('button', { name: /^Save variant/ }));

    await waitFor(() => expect(amountOf(3)).toHaveAttribute('aria-invalid', 'true'));
    expect(screen.getByText("'30 cups' names a unit the line does not use.")).toBeInTheDocument();
  });

  it('finds a new tag by name first, then adds it by id', async () => {
    const calls = api({
      'POST /api/tags': () => [200, tagOut({ id: 't-vegan', name: 'Vegan', kind: 'other' })],
      'POST /api/recipes/r1/variants': () => [201, { ...vegan(), id: 'v-new' }],
    });
    renderApp('/recipes/r1/variants/new');

    fireEvent.change(await screen.findByLabelText('Variant name'), { target: { value: 'vegan' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add a tag' }));
    fireEvent.change(screen.getByRole('textbox', { name: 'Tag 2' }), {
      target: { value: 'Vegan' },
    });
    // Text in the box is no tag: nothing is stored for it (#383).
    fireEvent.click(screen.getByRole('button', { name: /^Save variant/ }));
    expect(await screen.findByText(/Pick a tag from the list or create it/)).toBeInTheDocument();
    expect(calls.filter((c) => c.method === 'POST')).toEqual([]);
    fireEvent.click(screen.getByRole('button', { name: /(Create|Use) tag “Vegan”/ }));
    fireEvent.change(screen.getByLabelText('Kind of tag 2'), { target: { value: 'other' } });
    fireEvent.click(screen.getByRole('button', { name: /^Save variant/ }));

    await waitFor(() =>
      expect(calls.some((c) => c.path === '/api/recipes/r1/variants')).toBe(true),
    );
    expect(calls.find((c) => c.method === 'POST' && c.path === '/api/tags')?.body).toEqual({
      name: 'Vegan',
      kind: 'other',
    });
    expect(calls.find((c) => c.method === 'POST' && c.path.endsWith('/variants'))?.body).toEqual({
      name: 'vegan',
      operations: [{ op: 'add_tag', tag_id: 't-vegan' }],
    });
  });

  it('suggests an existing tag, and adds it with its own kind (#316)', async () => {
    const calls = api({
      'GET /api/tags': () => [200, [{ id: 't-vegan', name: 'Vegan', kind: 'other', parents: [] }]],
      'POST /api/tags': () => [200, tagOut({ id: 't-vegan', name: 'Vegan', kind: 'other' })],
      'POST /api/recipes/r1/variants': () => [201, { ...vegan(), id: 'v-new' }],
    });
    renderApp('/recipes/r1/variants/new');

    fireEvent.change(await screen.findByLabelText('Variant name'), { target: { value: 'vegan' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add a tag' }));
    fireEvent.change(screen.getByRole('textbox', { name: 'Tag 2' }), { target: { value: 'veg' } });
    fireEvent.click(await screen.findByRole('button', { name: 'Vegan Other' }));
    fireEvent.click(screen.getByRole('button', { name: /^Save variant/ }));

    await waitFor(() =>
      expect(calls.find((c) => c.method === 'POST' && c.path.endsWith('/variants'))?.body).toEqual({
        name: 'vegan',
        operations: [{ op: 'add_tag', tag_id: 't-vegan' }],
      }),
    );
    expect(calls.find((c) => c.method === 'POST' && c.path === '/api/tags')?.body).toEqual({
      name: 'Vegan',
      kind: 'other',
    });
  });

  it('no longer calls a tag new once a save that then failed has stored it (#316)', async () => {
    const tags: { id: string; name: string; kind: string; parents: string[] }[] = [];
    api({
      'GET /api/tags': () => [200, [...tags]],
      'POST /api/tags': () => {
        tags.push({ id: 't-crisp', name: 'Crisp', kind: 'type', parents: [] });
        return [200, tagOut({ id: 't-crisp', name: 'Crisp', kind: 'type' })];
      },
      'POST /api/recipes/r1/variants': () => [409, { detail: "name 'vegan' is taken" }],
    });
    renderApp('/recipes/r1/variants/new');

    fireEvent.change(await screen.findByLabelText('Variant name'), { target: { value: 'vegan' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add a tag' }));
    fireEvent.change(screen.getByRole('textbox', { name: 'Tag 2' }), {
      target: { value: 'Crisp' },
    });
    fireEvent.click(screen.getByRole('button', { name: /(Create|Use) tag “Crisp”/ }));
    const tagRow = screen.getByRole('textbox', { name: 'Tag 2' }).closest('li')!;
    expect(await within(tagRow).findByText(/New tag/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /^Save variant/ }));

    expect(await screen.findByText(/Could not save: name 'vegan' is taken/)).toBeInTheDocument();
    expect(await within(tagRow).findByText('Type', { selector: '.tag-kind' })).toBeInTheDocument();
    expect(within(tagRow).queryByText(/New tag/)).toBeNull();
  });
});

describe('edit variant page', () => {
  /** The vegan variant with a change the base no longer lets apply: it replaced a line now gone. */
  const brokenOp = {
    op: 'replace_line' as const,
    line_id: 'gone',
    line: { quantity_text: '2 tbsp', ingredient_id: 'i-oil' },
  };

  function resolved(): RecipeOut {
    const base = shortbread();
    return {
      ...base,
      work_time_s: 600,
      tags: [tagOut({ id: 't-vegan', name: 'Vegan', kind: 'other' })],
      lines: [
        base.lines[0]!,
        { ...storedLine('butter', 'Coconut oil', '90 g', 90), ingredient_id: 'i-oil' },
      ],
      steps: [
        stepOut({
          id: 'a-mix',
          text: 'Mix everything.',
        }),
        // Removing the rubbing step dropped it from the baking step's inputs.
        { ...base.steps[1]!, input_step_ids: [] },
      ],
    };
  }

  function editApi(extra: Routes = {}) {
    return api({
      'GET /api/recipes/r1/variants/v-vegan': () => [
        200,
        { ...vegan(), status: 'needs_review', operations: [...veganOps, brokenOp] },
      ],
      'GET /api/recipes/r1/variants/v-vegan/resolved': () => [200, resolved()],
      'GET /api/recipes/r1/variants/v-vegan/view': () => [
        200,
        {
          ...veganView(),
          stale_operations: [
            { index: 7, operation: brokenOp, missing_id: 'gone', reason: 'missing' },
          ],
        },
      ],
      'PUT /api/recipes/r1/variants/v-vegan': () => [200, vegan()],
      ...extra,
    });
  }

  it('lists the broken change; removing it saves the rest exactly as stored', async () => {
    const calls = editApi();
    renderApp('/recipes/r1/variants/v-vegan/edit');

    const panel = await screen.findByRole('region', { name: 'Needs review' });
    expect(
      await within(panel).findByText(
        'Changes a line the original no longer has, to “2 tbsp Coconut oil”.',
      ),
    ).toBeInTheDocument();
    expect(screen.getByLabelText('Variant name')).toHaveValue('vegan');
    // Named as its page names it: by its own name alone (#283).
    expect(screen.getByRole('heading', { level: 1, name: 'vegan' })).toBeInTheDocument();

    fireEvent.click(within(panel).getByRole('button', { name: /^Remove the change/ }));
    fireEvent.click(screen.getByRole('button', { name: /^Save variant/ }));

    await waitFor(() => expect(calls.some((c) => c.method === 'PUT')).toBe(true));
    expect(calls.find((c) => c.method === 'PUT')?.body).toEqual({
      name: 'vegan',
      operations: veganOps,
    });
  });

  it('points a broken change at another line of the base', async () => {
    const calls = editApi();
    renderApp('/recipes/r1/variants/v-vegan/edit');

    const panel = await screen.findByRole('region', { name: 'Needs review' });
    fireEvent.change(within(panel).getByLabelText('Apply to the line'), {
      target: { value: 'flour' },
    });
    fireEvent.click(screen.getByRole('button', { name: /^Save variant/ }));

    await waitFor(() => expect(calls.some((c) => c.method === 'PUT')).toBe(true));
    expect(calls.find((c) => c.method === 'PUT')?.body).toEqual({
      name: 'vegan',
      // A line operation goes before the steps', which read their portions against the lines.
      operations: [
        ...veganOps.slice(0, 2),
        { ...brokenOp, line_id: 'flour' },
        ...veganOps.slice(2),
      ],
    });
  });

  it('names the sub-recipe variant a line it can be pointed at uses', async () => {
    const curd = {
      ...storedLine('curd', 'curd', '1', 1),
      ingredient_id: null,
      ingredient_name: null,
      unit: null,
      sub_recipe_id: 'r-curd',
      sub_recipe_variant_id: 'v-lime',
    };
    const lime = variantListEntry({ id: 'v-lime', recipe_id: 'r-curd', name: 'Lime' });
    const base = shortbread();
    editApi({
      'GET /api/recipes/r1': () => [200, { ...base, lines: [...base.lines, curd] }],
      'GET /api/recipes/r1/variants/v-vegan/resolved': () => [
        200,
        { ...resolved(), lines: [...resolved().lines, curd] },
      ],
      'GET /api/recipes': () => [200, [{ id: 'r-curd', title: 'Test curd', aliases: [] }]],
      'GET /api/variants': () => [200, [lime]],
    });
    renderApp('/recipes/r1/variants/v-vegan/edit');

    const panel = await screen.findByRole('region', { name: 'Needs review' });
    const target = within(panel).getByLabelText('Apply to the line');
    expect(
      await within(target).findByRole('option', { name: '1 Test curd (Lime)' }),
    ).toBeInTheDocument();
  });

  it('keeps a broken change unless told otherwise, so a save never loses it', async () => {
    const calls = editApi();
    renderApp('/recipes/r1/variants/v-vegan/edit');

    fireEvent.change(await screen.findByLabelText('Variant name'), { target: { value: 'plant' } });
    fireEvent.click(screen.getByRole('button', { name: /^Save variant/ }));

    await waitFor(() => expect(calls.some((c) => c.method === 'PUT')).toBe(true));
    expect(calls.find((c) => c.method === 'PUT')?.body).toEqual({
      name: 'plant',
      operations: [...veganOps, brokenOp],
    });
  });

  it('offers no line the cook has edited as a new target for a broken change', async () => {
    editApi();
    renderApp('/recipes/r1/variants/v-vegan/edit');

    const panel = await screen.findByRole('region', { name: 'Needs review' });
    const target = within(panel).getByLabelText('Apply to the line');
    expect(within(target).getByRole('option', { name: '200 g Spelt flour' })).toBeInTheDocument();
    // Butter is already replaced by the variant itself, so it is not offered either.
    expect(within(target).queryByRole('option', { name: /Coconut oil|Butter/ })).toBeNull();

    fireEvent.change(within(openRow('Ingredient 1')).getByLabelText('Amount'), {
      target: { value: '220 g' },
    });
    expect(within(target).queryByRole('option', { name: '200 g Spelt flour' })).toBeNull();
  });

  it('refuses to save a broken change aimed at a line the cook then edited, before storing any tag', async () => {
    const calls = editApi({
      'POST /api/tags': () => [200, tagOut({ id: 't-x', name: 'Crisp', kind: 'other' })],
    });
    renderApp('/recipes/r1/variants/v-vegan/edit');

    const panel = await screen.findByRole('region', { name: 'Needs review' });
    fireEvent.change(within(panel).getByLabelText('Apply to the line'), {
      target: { value: 'flour' },
    });
    fireEvent.change(within(openRow('Ingredient 1')).getByLabelText('Amount'), {
      target: { value: '220 g' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Add a tag' }));
    fireEvent.change(screen.getByRole('textbox', { name: 'Tag 2' }), {
      target: { value: 'Crisp' },
    });
    fireEvent.click(screen.getByRole('button', { name: /(Create|Use) tag “Crisp”/ }));
    fireEvent.click(screen.getByRole('button', { name: /^Save variant/ }));

    expect(await screen.findByText(/you also edited that line/)).toBeInTheDocument();
    expect(calls.filter((c) => c.method !== 'GET')).toEqual([]);
  });

  it('says why a variant from a newer Recipeasy cannot be edited', async () => {
    api({
      'GET /api/recipes/r1/variants/v-vegan': () => [
        409,
        { detail: "variant 'vegan' cannot be read: patch format version 9 is newer" },
      ],
      'GET /api/recipes/r1/variants/v-vegan/resolved': () => [409, { detail: 'x' }],
    });
    renderApp('/recipes/r1/variants/v-vegan/edit');

    expect(await screen.findByRole('alert')).toHaveTextContent(
      "This variant cannot be edited: variant 'vegan' cannot be read: patch format version 9 is newer.",
    );
  });

  describe('its own photo (#176)', () => {
    const PHOTO = '/api/recipes/r1/variants/v-vegan/photo?v=new';
    // Generated bytes, never a real photo: the fake server does not look inside.
    const jpeg = () =>
      new File([new Uint8Array([0xff, 0xd8, 0xff])], 'vegan.jpg', { type: 'image/jpeg' });

    /** The edit page over a server that remembers the variant's photo across requests. */
    function photoServer(start: string | null) {
      let photo = start;
      const variant = () => ({
        ...vegan(),
        status: 'needs_review' as const,
        operations: [...veganOps, brokenOp],
        photo_url: photo,
      });
      return editApi({
        'GET /api/recipes/r1/variants/v-vegan': () => [200, variant()],
        'PUT /api/recipes/r1/variants/v-vegan/photo': () => {
          photo = PHOTO;
          return [200, { id: 'v-vegan', photo_url: PHOTO }];
        },
        'DELETE /api/recipes/r1/variants/v-vegan/photo': () => {
          photo = null;
          return [204, null];
        },
      });
    }

    it('says the variant shows the base’s photo until it has its own, then uploads one', async () => {
      const calls = photoServer(null);
      renderApp('/recipes/r1/variants/v-vegan/edit');

      expect(
        await screen.findByText('No photo of its own: it shows the original recipe’s.'),
      ).toBeInTheDocument();
      fireEvent.change(screen.getByLabelText('Add a photo'), { target: { files: [jpeg()] } });

      expect(await screen.findByRole('img', { name: 'Photo of vegan' })).toHaveAttribute(
        'src',
        PHOTO,
      );
      const put = calls.filter((c) => c.method === 'PUT');
      expect(put.map((c) => c.path)).toEqual(['/api/recipes/r1/variants/v-vegan/photo']);
      expect((put[0]!.body as FormData).get('file')).toBeInstanceOf(File);
      expect(screen.getByLabelText('Replace photo')).toBeInTheDocument();
    });

    it('removes its own photo after asking, and says the base’s shows again', async () => {
      const calls = photoServer(PHOTO);
      const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true);
      renderApp('/recipes/r1/variants/v-vegan/edit');

      fireEvent.click(await screen.findByRole('button', { name: 'Remove photo' }));

      expect(
        await screen.findByText('No photo of its own: it shows the original recipe’s.'),
      ).toBeInTheDocument();
      expect(confirm).toHaveBeenCalledWith(
        'Remove this variant’s photo? It is deleted, not kept anywhere; the original recipe’s shows instead.',
      );
      expect(calls.filter((c) => c.method === 'DELETE').map((c) => c.path)).toEqual([
        '/api/recipes/r1/variants/v-vegan/photo',
      ]);
      expect(screen.queryByRole('img', { name: 'Photo of vegan' })).toBeNull();
    });

    it('refetches the variant’s view after an upload, never the data the form starts from', async () => {
      const calls = photoServer(null);
      renderApp('/recipes/r1/variants/v-vegan/edit');
      const gets = (path: string) =>
        calls.filter((c) => c.method === 'GET' && c.path === path).length;
      fireEvent.change(await screen.findByLabelText('Add a photo'), {
        target: { files: [jpeg()] },
      });
      await screen.findByRole('img', { name: 'Photo of vegan' });

      // The view (where the editor reads its stale changes) is refetched; the variant and its
      // resolved form, which the form starts from, are updated in place or left alone.
      await waitFor(() => expect(gets('/api/recipes/r1/variants/v-vegan/view')).toBe(2));
      expect(gets('/api/recipes/r1/variants/v-vegan')).toBe(1);
      expect(gets('/api/recipes/r1/variants/v-vegan/resolved')).toBe(1);
    });

    it('shows a refused upload in the server’s words', async () => {
      photoServer(null);
      editApi({
        'PUT /api/recipes/r1/variants/v-vegan/photo': () => [
          415,
          { detail: 'the file is not a JPEG, PNG or WebP image' },
        ],
      });
      renderApp('/recipes/r1/variants/v-vegan/edit');

      fireEvent.change(await screen.findByLabelText('Add a photo'), {
        target: { files: [jpeg()] },
      });

      expect(await screen.findByRole('alert')).toHaveTextContent(
        'Could not upload the photo: the file is not a JPEG, PNG or WebP image.',
      );
    });

    it('turns the photo buttons off while offline', async () => {
      const calls = photoServer(PHOTO);
      renderApp('/recipes/r1/variants/v-vegan/edit');
      expect(await screen.findByLabelText('Replace photo')).toBeEnabled();
      act(() => reportReachable(false));

      expect(screen.getByLabelText('Replace photo')).toBeDisabled();
      expect(screen.getByRole('button', { name: 'Remove photo' })).toBeDisabled();
      expect(
        screen.getByText(
          'Editing is off while offline: nothing can be saved until the connection is back.',
        ),
      ).toBeInTheDocument();
      expect(calls.filter((c) => c.method !== 'GET')).toEqual([]);
    });
  });
});

describe('a variant edited after its base was (#281)', () => {
  // The base gains notes, a salt line and a dusting step after the variant was made; the variant only
  // swaps the butter for coconut oil, so it holds no operation for any of them.
  const swap: VariantOut['operations'] = [
    {
      op: 'replace_line',
      line_id: 'butter',
      line: { quantity_text: '90 g', quantity: 90, unit: 'g', ingredient_id: 'i-oil' },
    },
  ];
  const dust = stepOut({
    id: 's-dust',
    text: 'Dust with sugar.',
    input_line_ids: ['salt'],
    input_step_ids: ['s-bake'],
  });

  function baseAfter(): RecipeOut {
    const base = shortbread();
    return {
      ...base,
      revision: 2,
      notes: 'Rest the dough overnight.',
      lines: [...base.lines, storedLine('salt', 'Sea salt', '1 g', 1)],
      steps: [...base.steps, dust],
    };
  }

  /** The variant resolved against a base: the butter line is coconut oil; the rest is the base's. */
  function resolvedOn(base: RecipeOut, removed: ReadonlySet<string> = new Set()): RecipeOut {
    return {
      ...base,
      lines: base.lines
        .filter((line) => !removed.has(line.id))
        .map((line) =>
          line.id === 'butter'
            ? { ...storedLine('butter', 'Coconut oil', '90 g', 90), ingredient_id: 'i-oil' }
            : line,
        ),
      steps: base.steps
        .filter((step) => !removed.has(step.id))
        .map((step) => ({
          ...step,
          input_line_ids: step.input_line_ids.filter((id) => !removed.has(id)),
          input_step_ids: step.input_step_ids.filter((id) => !removed.has(id)),
        })),
    };
  }

  /** A server whose base can be edited between requests, as the cook's other tab would. */
  function server(operations: VariantOut['operations'], start: RecipeOut, source?: string) {
    const state = { base: start, operations, source: source ?? null };
    const variant = (): VariantOut => ({
      ...vegan(),
      name: 'coconut',
      operations: state.operations,
      source: state.source,
    });
    const removed = new Set(
      operations.flatMap((op) =>
        op.op === 'remove_line' ? [op.line_id] : op.op === 'remove_step' ? [op.step_id] : [],
      ),
    );
    const calls = api({
      'GET /api/recipes': () => [200, [state.base]],
      'GET /api/recipes/r1': () => [200, state.base],
      'GET /api/recipes/r1/variants/v-vegan': () => [200, variant()],
      'GET /api/recipes/r1/variants/v-vegan/resolved': () => [200, resolvedOn(state.base, removed)],
      'GET /api/recipes/r1/variants/v-vegan/view': () => [
        200,
        { ...veganView(), variant: { ...veganView().variant, name: 'coconut' } },
      ],
      'PUT /api/recipes/r1/variants/v-vegan': (body) => [
        200,
        { ...variant(), ...(body as object) },
      ],
    });
    return { state, calls };
  }

  const putBody = (calls: { method: string; body: unknown }[]) =>
    calls.find((c) => c.method === 'PUT')?.body;

  it('opened again after the base gained notes, a line and a step, inherits them and saves the patch as stored', async () => {
    const { state, calls } = server(swap, shortbread());
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { router } = renderApp('/recipes/r1/variants/v-vegan/edit', queryClient);
    expect(await screen.findByLabelText('Variant name')).toHaveValue('coconut');

    // The cook leaves, edits the base (its save refreshes every query), and opens the editor again:
    // the cache still holds the variant as it resolved before.
    await act(() => router.navigate('/recipes/r1'));
    state.base = baseAfter();
    await act(() => queryClient.invalidateQueries());
    await act(() => router.navigate('/recipes/r1/variants/v-vegan/edit'));

    // The form shows the variant as it resolves now: the base's new line and step, inherited.
    expect(await screen.findByText('Dust with sugar.')).toBeInTheDocument();
    const ingredients = screen.getAllByRole('listitem', { name: /^Ingredient \d$/ });
    expect(ingredients).toHaveLength(4);
    expect(ingredients[3]).toHaveTextContent('1 g Sea salt');
    expect(screen.queryByText('Left out')).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: /^Save variant/ }));
    await waitFor(() => expect(putBody(calls)).toBeDefined());
    // Nothing the cook did not touch is refused, and nothing the form never showed is removed.
    expect(putBody(calls)).toEqual({ name: 'coconut', operations: swap });
    expect(screen.queryByText(/a variant cannot change/)).toBeNull();
  });

  it('keeps the form it opened with when the base changes under it, and saves no removal of the new line', async () => {
    const { state, calls } = server(swap, shortbread());
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    renderApp('/recipes/r1/variants/v-vegan/edit', queryClient);
    expect(await screen.findByLabelText('Variant name')).toHaveValue('coconut');

    // The base is edited elsewhere while the form is open, and the page's queries refetch.
    state.base = baseAfter();
    await act(() => queryClient.invalidateQueries());
    await waitFor(() =>
      expect(
        calls.filter((c) => c.path === '/api/recipes/r1/variants/v-vegan/resolved'),
      ).toHaveLength(2),
    );

    fireEvent.click(screen.getByRole('button', { name: /^Save variant/ }));
    await waitFor(() => expect(putBody(calls)).toBeDefined());
    // Compared with the base it was opened on, the patch is unchanged; the server applies it to the
    // base as it is now, so the new line and step are inherited.
    expect(putBody(calls)).toEqual({ name: 'coconut', operations: swap });
  });

  it.each([
    ['/recipes/r1/variants/v-vegan/edit', 'coconut'],
    ['/recipes/r1/variants/new', ''],
  ])('keeps what was typed at %s when every background reload fails', async (path, name) => {
    server(swap, shortbread());
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    renderApp(path, queryClient);
    const field = await screen.findByLabelText('Variant name');
    expect(field).toHaveValue(name);
    fireEvent.change(field, { target: { value: 'half-typed' } });

    stubFetch(500, { detail: 'down' });
    await act(() => queryClient.refetchQueries());

    expect(queryClient.getQueryState(['/api/recipes/r1'])?.status).toBe('error');
    expect(screen.getByLabelText('Variant name')).toHaveValue('half-typed');
    expect(screen.queryByText(/Could not load the (recipe|variant)/)).toBeNull();
  });

  it('opens no form from a cached base the server did not confirm', async () => {
    server(swap, shortbread());
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { router } = renderApp('/recipes/r1/variants/new', queryClient);
    await screen.findByLabelText('Variant name');
    await act(() => router.navigate('/recipes/r1'));
    stubFetch(500, { detail: 'down' });
    await act(() => router.navigate('/recipes/r1/variants/new'));
    expect(await screen.findByText(/Could not load the recipe/)).toBeInTheDocument();
    expect(screen.queryByLabelText('Variant name')).toBeNull();
  });

  describe.each([
    [
      'a proxy answers 502 for a server that is down',
      async () => new Response('', { status: 502 }),
    ],
    [
      'the connection is lost',
      async () => {
        throw new TypeError('Failed to fetch');
      },
    ],
  ])('while %s', (_, noAnswer: () => Promise<Response>) => {
    it.each(['/recipes/r1/variants/new', '/recipes/r1/variants/v-vegan/edit'])(
      'opens %s only on the base as the server has it once back',
      async (path) => {
        // The service worker's own answering, over a copy of everything from before the base was edited.
        const { state } = server(swap, shortbread());
        const answer = globalThis.fetch;
        const cache = new FakeCache();
        const root = '/api/recipes/r1';
        for (const url of [root, `${root}/variants/v-vegan`, `${root}/variants/v-vegan/view`])
          await cache.put(url, await answer(url));
        let down = true;
        vi.stubGlobal('fetch', (url: string, init?: RequestInit) =>
          networkThenCache(new Request(new URL(url, location.href), init), {
            fetch: () => (down ? noAnswer() : answer(url, init)),
            cache: async () => cache.asCache(),
          }).then((response) => {
            // As in a browser, where a worker's network error reaches the page as a failed fetch.
            if (response.type === 'error') throw new TypeError('Failed to fetch');
            return response;
          }),
        );
        observeFetch(globalThis, { onChange: () => undefined });
        const queryClient = createQueryClient();
        onTestFinished(refetchOnReconnect(queryClient));
        renderApp(path, queryClient);
        expect(await screen.findByText(/Editing is off while offline/)).toBeInTheDocument();
        expect(await screen.findByText(/Could not load the (recipe|variant)/)).toBeInTheDocument();
        expect(screen.queryByLabelText('Variant name')).toBeNull();

        state.base = baseAfter();
        down = false;
        await act(() => globalThis.fetch('/api/health'));
        expect(await screen.findByText('Dust with sugar.')).toBeInTheDocument();
        expect(screen.queryByText(/Editing is off while offline/)).toBeNull();
      },
    );
  });

  it('refuses to save over a patch saved elsewhere after the editor opened', async () => {
    const { state, calls } = server(swap, shortbread());
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    renderApp('/recipes/r1/variants/v-vegan/edit', queryClient);
    expect(await screen.findByLabelText('Variant name')).toHaveValue('coconut');

    // Another tab halves the flour and saves; this page's queries refetch.
    state.operations = [...swap, { op: 'rescale_line', line_id: 'flour', factor: 0.5 }];
    await act(() => queryClient.invalidateQueries());
    await waitFor(() =>
      expect(calls.filter((c) => c.path === '/api/recipes/r1/variants/v-vegan')).toHaveLength(2),
    );

    fireEvent.click(screen.getByRole('button', { name: /^Save variant/ }));
    expect(
      await screen.findByText(/changed somewhere else after you opened it/),
    ).toBeInTheDocument();
    expect(calls.some((c) => c.method === 'PUT')).toBe(false);
  });

  it.each([
    ['another', 'Noor Sample', 'Its source there is now “Noor Sample”.'],
    ['none', null, 'Its source was removed there.'],
  ])(
    'refuses to save over %s source saved elsewhere, and names it (#286)',
    async (_, now, said) => {
      const { state, calls } = server(swap, shortbread(), 'Dana Sample');
      const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      renderApp('/recipes/r1/variants/v-vegan/edit', queryClient);
      expect(await screen.findByLabelText('Variant source')).toHaveValue('Dana Sample');

      state.source = now;
      await act(() => queryClient.invalidateQueries());
      await waitFor(() =>
        expect(calls.filter((c) => c.path === '/api/recipes/r1/variants/v-vegan')).toHaveLength(2),
      );

      fireEvent.click(screen.getByRole('button', { name: /^Save variant/ }));
      expect(
        await screen.findByText(
          new RegExp(`changed somewhere else after you opened it. ${said} Reload the page`),
        ),
      ).toBeInTheDocument();
      expect(calls.some((c) => c.method === 'PUT')).toBe(false);
    },
  );

  it('asks before leaving when only the variant’s source was changed (#286)', async () => {
    server(swap, shortbread(), 'Dana Sample');
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    renderApp('/recipes/r1/variants/v-vegan/edit');
    fireEvent.change(await screen.findByLabelText('Variant source'), {
      target: { value: 'Noor Sample' },
    });
    fireEvent.click(screen.getByRole('link', { name: 'Cancel' }));
    await waitFor(() => expect(confirm).toHaveBeenCalledOnce());
    expect(screen.getByLabelText('Variant source')).toHaveValue('Noor Sample');
  });

  it.each([
    ['left alone, so the server keeps it', null, {}],
    ['changed', ' Noor Sample ', { source: 'Noor Sample' }],
    ['cleared', '', { source: null }],
  ])('saves the variant’s source %s (#286)', async (_, typed, sent) => {
    const { calls } = server(swap, shortbread(), 'Dana Sample');
    renderApp('/recipes/r1/variants/v-vegan/edit');
    const source = await screen.findByLabelText('Variant source');
    expect(source).toHaveValue('Dana Sample');
    if (typed !== null) fireEvent.change(source, { target: { value: typed } });
    fireEvent.click(screen.getByRole('button', { name: /^Save variant/ }));
    await waitFor(() => expect(putBody(calls)).toBeDefined());
    expect(putBody(calls)).toEqual({ name: 'coconut', operations: swap, ...sent });
  });

  it('shows the base lines and steps the variant leaves out in their places, and restores them', async () => {
    const wrong: VariantOut['operations'] = [
      ...swap,
      { op: 'remove_line', line_id: 'salt' },
      { op: 'remove_step', step_id: 's-dust' },
    ];
    const { calls } = server(wrong, baseAfter());
    renderApp('/recipes/r1/variants/v-vegan/edit');

    const salt = await screen.findByRole('listitem', { name: 'Left out: 1 g Sea salt' });
    const dust = screen.getByRole('listitem', { name: 'Left out: Dust with sugar.' });
    expect(within(salt).getByText('Left out')).toBeInTheDocument();
    expect(within(dust).getByText('Left out')).toBeInTheDocument();
    fireEvent.click(within(salt).getByRole('button', { name: 'Restore 1 g Sea salt' }));
    fireEvent.click(within(dust).getByRole('button', { name: /^Restore the step/ }));
    expect(screen.queryByText('Left out')).toBeNull();
    // Theirs as the base has them: the dusting step uses the salt again.
    const step = openRow('Step 3');
    expect(within(step).getByRole('checkbox', { name: '1 g Sea salt' })).toBeChecked();
    expect(within(step).getByText('No change yet')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /^Save variant/ }));
    await waitFor(() => expect(putBody(calls)).toBeDefined());
    expect(putBody(calls)).toEqual({ name: 'coconut', operations: swap });
  });

  it('keeps a removal the cook restores and then leaves out again', async () => {
    const removal: VariantOut['operations'] = [...swap, { op: 'remove_line', line_id: 'salt' }];
    const { calls } = server(removal, baseAfter());
    renderApp('/recipes/r1/variants/v-vegan/edit');

    fireEvent.click(await screen.findByRole('button', { name: 'Restore 1 g Sea salt' }));
    fireEvent.click(screen.getByRole('button', { name: 'Leave out 1 g Sea salt' }));
    fireEvent.click(screen.getByRole('button', { name: /^Save variant/ }));
    await waitFor(() => expect(putBody(calls)).toBeDefined());
    expect(putBody(calls)).toEqual({ name: 'coconut', operations: removal });
  });
});
