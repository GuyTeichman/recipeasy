import { fireEvent, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it } from 'vitest';
import type {
  LineView,
  RecipeView,
  StepView,
  SubRecipeView,
} from '../api/generated/recipeasy.schemas';
import { renderApp, stubApi, withoutVariants } from '../test/render';

// Sub-recipe lines on the recipe view, with the invented layer cake as the backend would send it:
// every amount, factor and flag below is the backend's, so these tests only check what is shown.

function line(fields: Partial<LineView> & Pick<LineView, 'id' | 'name'>): LineView {
  return {
    display_name: null, // the page then shows `name`
    group_label: null,
    text: null,
    weight_text: null,
    quantity_text: null,
    ingredient_id: 'i-' + fields.id,
    sub_recipe_id: null,
    item_size: null,
    optional: false,
    prep_note: null,
    note: null,
    region_tag: null,
    translation: null,
    flags: [],
    sub_recipe: null,
    ...fields,
  };
}

function step(id: string, text: string, flags: StepView['flags'] = []): StepView {
  return {
    id,
    text,
    duration_s: null,
    temperature: null,
    temperature_unit: null,
    input_line_ids: [],
    input_step_ids: [],
    portions: {},
    photos: [],
    flags,
  };
}

function subLine(
  id: string,
  text: string | null,
  sub: SubRecipeView,
  flags: LineView['flags'] = [],
) {
  return line({
    id,
    name: sub.title,
    text,
    ingredient_id: null,
    sub_recipe_id: sub.id,
    sub_recipe: sub,
    flags,
  });
}

const brownButter: SubRecipeView = {
  id: 'r-bb',
  title: 'Brown butter',
  factor: 1,
  factor_text: '1×',
  has_flags: false,
  yield_text: '100 g',
  tin_size: null,
  extra_yields: [],
  flags: [],
  lines: [line({ id: 'bb-butter', name: 'Cultured butter', text: '120 g' })],
  steps: [step('bb-1', 'Cook until nutty.')],
};

const sponge: SubRecipeView = {
  id: 'r-sponge',
  title: 'Hazelnut sponge',
  factor: 2,
  factor_text: '2×',
  has_flags: true,
  yield_text: '1.8 kg',
  tin_size: '20 cm round',
  extra_yields: [],
  flags: ['tin_size'],
  lines: [
    line({ id: 'sp-flour', name: 'Hazelnut flour', text: '400 g' }),
    line({ id: 'sp-powder', name: 'Rising powder', text: '2 tsp', flags: ['leavening'] }),
    subLine('sp-bb', '100 g', brownButter),
  ],
  steps: [step('sp-1', 'Whisk and bake.', ['step_needs_review'])],
};

const crumble: SubRecipeView = {
  id: 'r-crumble',
  title: 'Nib crumble',
  factor: null,
  factor_text: null,
  has_flags: false,
  yield_text: '150 g',
  tin_size: null,
  extra_yields: [],
  flags: [],
  lines: [line({ id: 'cr-nibs', name: 'Cocoa nibs', text: '100 g' })],
  steps: [],
};

function layerCake(): RecipeView {
  return {
    id: 'r-cake',
    title: 'Hazelnut layer cake',
    description: null,
    factor: 1,
    units: 'as_entered',
    yield_quantity: null,
    yield_unit: null,
    yield_label: null,
    extra_yields: [],
    aliases: [],
    yield_text: null,
    work_time_s: null,
    total_time_s: null,
    complexity: null,
    tin_size: null,
    servings_low: null,
    servings_high: null,
    servings_text: null,
    measured_weight_g: null,
    measured_weight_text: null,
    targets_measured_weight: false,
    photo_url: null,
    source: null,
    notes: null,
    region: null,
    region_inferred: false,
    region_suggestion: { region: null, clues: [] },
    tags: [],
    derived_tags: null,
    flags: [],
    lines: [
      subLine('cake-sponge', '2×', sponge),
      subLine('cake-crumble', null, crumble, ['unknown_sub_recipe_factor']),
      line({ id: 'cake-nibs', name: 'Cocoa nibs', text: '10 g' }),
    ],
    steps: [step('cake-1', 'Stack and fill.')],
  };
}

const ingredientList = () => screen.getByRole('region', { name: 'Ingredients' }) as HTMLElement;

beforeEach(() => {
  localStorage.clear();
  stubApi(withoutVariants(() => [200, layerCake()]));
});

describe('sub-recipe lines on the recipe view', () => {
  it('shows a sub-recipe as one line, linked, with its contents closed', async () => {
    renderApp('/recipes/r-cake');

    const link = await screen.findByRole('link', { name: 'Hazelnut sponge' });
    expect(link).toHaveAttribute('href', '/recipes/r-sponge');
    const toggle = screen.getByRole('button', { name: 'Show Hazelnut sponge' });
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByText('Hazelnut flour')).not.toBeInTheDocument();
    expect(screen.queryByText('Whisk and bake.')).not.toBeInTheDocument();
    // Something inside the closed sponge is flagged, so its line says so; the crumble has nothing.
    const spongeLine = link.closest('li') as HTMLElement;
    expect(within(spongeLine).getByText('Something inside needs checking')).toBeInTheDocument();
    const crumbleLine = screen
      .getByRole('link', { name: 'Nib crumble' })
      .closest('li') as HTMLElement;
    expect(
      within(crumbleLine).queryByText('Something inside needs checking'),
    ).not.toBeInTheDocument();
    // An ingredient line has nothing to open.
    expect(screen.queryByRole('button', { name: /Cocoa nibs/ })).not.toBeInTheDocument();
  });

  it('opens a sub-recipe in place at the amount the line asks for, with its flags', async () => {
    renderApp('/recipes/r-cake');

    fireEvent.click(await screen.findByRole('button', { name: 'Show Hazelnut sponge' }));

    const toggle = screen.getByRole('button', { name: 'Hide Hazelnut sponge' });
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    // Open, the flags show themselves.
    expect(screen.queryByText('Something inside needs checking')).not.toBeInTheDocument();
    const panel = document.getElementById(toggle.getAttribute('aria-controls') ?? '');
    expect(panel).not.toBeNull();
    const inside = within(panel as HTMLElement);
    expect(inside.getByText('Makes 1.8 kg · 2× the recipe')).toBeInTheDocument();
    expect(inside.getByText('Tin: 20 cm round')).toBeInTheDocument();
    expect(inside.getByText('Check the tin size for the new amount')).toBeInTheDocument();
    expect(inside.getByText('400 g')).toBeInTheDocument();
    expect(inside.getByText('Hazelnut flour')).toBeInTheDocument();
    expect(
      inside.getByText('Leavening does not scale evenly: check the amount'),
    ).toBeInTheDocument();
    expect(inside.getByText('Whisk and bake.')).toBeInTheDocument();
    expect(inside.getByText('Check times, heat and any amounts in this step')).toBeInTheDocument();
    // The panel sits inside the ingredient list, under its line.
    expect(ingredientList()).toContainElement(panel);

    fireEvent.click(toggle);
    expect(screen.queryByText('Hazelnut flour')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Show Hazelnut sponge' })).toHaveAttribute(
      'aria-expanded',
      'false',
    );
  });

  it('opens a sub-recipe inside a sub-recipe', async () => {
    renderApp('/recipes/r-cake');

    fireEvent.click(await screen.findByRole('button', { name: 'Show Hazelnut sponge' }));
    expect(screen.getByRole('link', { name: 'Brown butter' })).toHaveAttribute(
      'href',
      '/recipes/r-bb',
    );
    fireEvent.click(screen.getByRole('button', { name: 'Show Brown butter' }));

    expect(screen.getByText('Makes 100 g · 1× the recipe')).toBeInTheDocument();
    expect(screen.getByText('Cultured butter')).toBeInTheDocument();
    expect(screen.getByText('Cook until nutty.')).toBeInTheDocument();
  });

  it('says a sub-recipe with no worked-out amount is shown as written', async () => {
    renderApp('/recipes/r-cake');

    fireEvent.click(await screen.findByRole('button', { name: 'Show Nib crumble' }));

    expect(screen.getByText('Shown as written: makes 150 g')).toBeInTheDocument();
    expect(
      screen.getByText('Not scaled: how much of the sub-recipe this is could not be worked out'),
    ).toBeInTheDocument();
    expect(screen.getByText('100 g')).toBeInTheDocument();
  });

  it('shows the factor as the backend words it', async () => {
    const tiny = { ...sponge, factor: 0.002, factor_text: '<0.01×' };
    stubApi(
      withoutVariants(() => [
        200,
        { ...layerCake(), lines: [subLine('cake-sponge', '<0.01×', tiny)] },
      ]),
    );
    renderApp('/recipes/r-cake');

    fireEvent.click(await screen.findByRole('button', { name: 'Show Hazelnut sponge' }));

    expect(screen.getByText('Makes 1.8 kg · <0.01× the recipe')).toBeInTheDocument();
  });

  it('says why sub-recipes cannot be followed (409), with a way to fix the recipe', async () => {
    stubApi(
      withoutVariants(() => [
        409,
        { detail: 'sub-recipes are nested too deep (more than 16 levels)' },
      ]),
    );
    renderApp('/recipes/r-cake');

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent(
      'Could not work out this recipe: sub-recipes are nested too deep (more than 16 levels).',
    );
    expect(within(alert).getByRole('link', { name: 'Edit the recipe' })).toHaveAttribute(
      'href',
      '/recipes/r-cake/edit',
    );
  });

  it('keeps the last recipe on screen when a new scale gets a 409', async () => {
    stubApi(
      withoutVariants((url) =>
        url.searchParams.get('factor') === '3'
          ? [409, { detail: 'a scaled amount is out of range' }]
          : [200, layerCake()],
      ),
    );
    renderApp('/recipes/r-cake');

    fireEvent.click(await screen.findByRole('button', { name: '3×' }));

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Could not work out this recipe: a scaled amount is out of range. Showing the recipe as last loaded.',
    );
    expect(screen.getByRole('link', { name: 'Hazelnut sponge' })).toBeInTheDocument();
  });
});
