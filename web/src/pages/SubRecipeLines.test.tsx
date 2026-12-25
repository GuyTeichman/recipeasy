import { pick } from '../test/menus';
import { fireEvent, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it } from 'vitest';
import type {
  LineView,
  RecipeView,
  StepView,
  SubRecipeView,
} from '../api/generated/recipeasy.schemas';
import { renderApp, stubApi, withoutVariants } from '../test/render';
import { lineView, recipeView, stepView, subRecipeView } from '../test/builders';

// Sub-recipe lines on the recipe view, with the invented layer cake as the backend would send it:
// every amount, factor and flag below is the backend's, so these tests only check what is shown.

function line(fields: Partial<LineView> & Pick<LineView, 'id' | 'name'>): LineView {
  return lineView({ ingredient_id: 'i-' + fields.id, ...fields });
}

function step(id: string, text: string, flags: StepView['flags'] = []): StepView {
  return stepView({
    id,
    text,
    flags,
  });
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

const brownButter: SubRecipeView = subRecipeView({
  id: 'r-bb',
  title: 'Brown butter',
  factor_text: '1×',
  yield_text: '100 g',
  lines: [line({ id: 'bb-butter', name: 'Cultured butter', text: '120 g' })],
  steps: [step('bb-1', 'Cook until nutty.')],
});

const sponge: SubRecipeView = subRecipeView({
  id: 'r-sponge',
  title: 'Hazelnut sponge',
  factor: 2,
  factor_text: '2×',
  has_flags: true,
  yield_text: '1.8 kg',
  tin_size: '20 cm round',
  flags: ['tin_size'],
  lines: [
    line({ id: 'sp-flour', name: 'Hazelnut flour', text: '400 g' }),
    line({ id: 'sp-powder', name: 'Rising powder', text: '2 tsp', flags: ['leavening'] }),
    subLine('sp-bb', '100 g', brownButter),
  ],
  steps: [step('sp-1', 'Whisk and bake.', ['step_needs_review'])],
});

const crumble: SubRecipeView = subRecipeView({
  id: 'r-crumble',
  title: 'Nib crumble',
  factor: null,
  factor_text: null,
  yield_text: '150 g',
  lines: [line({ id: 'cr-nibs', name: 'Cocoa nibs', text: '100 g' })],
});

function layerCake(): RecipeView {
  return recipeView({
    id: 'r-cake',
    title: 'Hazelnut layer cake',
    units: 'as_entered',
    lines: [
      subLine('cake-sponge', '2×', sponge),
      subLine('cake-crumble', null, crumble, ['unknown_sub_recipe_factor']),
      line({ id: 'cake-nibs', name: 'Cocoa nibs', text: '10 g' }),
    ],
    steps: [step('cake-1', 'Stack and fill.')],
  });
}

const ingredientList = () => screen.getByRole('region', { name: 'Ingredients' }) as HTMLElement;

beforeEach(() => {
  localStorage.clear();
  stubApi(withoutVariants(() => [200, layerCake()]));
});

describe('sub-recipe lines on the recipe view', () => {
  it('shows a sub-recipe as one line, linked, with its contents closed', async () => {
    renderApp('/recipes/r-cake');

    const [link] = await screen.findAllByRole('link', { name: 'Hazelnut sponge' });
    if (!link) throw new Error('no link');
    expect(link).toHaveAttribute('href', '/recipes/r-sponge');
    const toggle = screen.getByRole('button', { name: 'Show Hazelnut sponge' });
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByText('Hazelnut flour')).not.toBeInTheDocument();
    expect(screen.queryByText('Whisk and bake.')).not.toBeInTheDocument();
    // What is flagged inside the closed sponge is named on its line; the crumble has nothing.
    const spongeLine = link.closest('li') as HTMLElement;
    const issue = within(spongeLine).getByRole('listitem');
    expect(issue).toHaveTextContent(
      'Hazelnut sponge: check the tin size, the leavening (Rising powder) and step 1 (times, heat or amounts)',
    );
    // It leads to the sponge at the scale it is made here, where the same things are flagged.
    expect(within(issue).getByRole('link', { name: 'Hazelnut sponge at 2×' })).toHaveAttribute(
      'href',
      '/recipes/r-sponge?factor=2',
    );
    const crumbleLine = screen
      .getByRole('link', { name: 'Nib crumble' })
      .closest('li') as HTMLElement;
    expect(within(crumbleLine).queryByText(/: check /)).not.toBeInTheDocument();
    // An ingredient line has nothing to open.
    expect(screen.queryByRole('button', { name: /Cocoa nibs/ })).not.toBeInTheDocument();
  });

  it('opens a sub-recipe in place at the amount the line asks for, with its flags', async () => {
    renderApp('/recipes/r-cake');

    fireEvent.click(await screen.findByRole('button', { name: 'Show Hazelnut sponge' }));

    const toggle = screen.getByRole('button', { name: 'Hide Hazelnut sponge' });
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    // Open, the flags show themselves.
    expect(screen.queryByText(/: check the tin size/)).not.toBeInTheDocument();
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

  it('names what to check in a closed sub-recipe in the flow chart too', async () => {
    const cake = layerCake();
    const stack = { ...step('cake-1', 'Stack and fill.'), input_line_ids: ['cake-sponge'] };
    stubApi(withoutVariants(() => [200, { ...cake, steps: [stack] }]));
    renderApp('/recipes/r-cake?view=chart');

    const table = await screen.findByRole('table');
    const issue = 'Hazelnut sponge: check the tin size, the leavening (Rising powder)';
    const row = within(table).getByRole('rowheader', { name: /Hazelnut sponge/ });
    expect(row).toHaveTextContent(issue);
    fireEvent.click(within(row).getByRole('button', { name: 'Show steps of Hazelnut sponge' }));
    expect(table).not.toHaveTextContent(issue);
    expect(table).toHaveTextContent('Check the tin size for the new amount');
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

    await pick('Scale', '3×');

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Could not work out this recipe: a scaled amount is out of range. Showing the recipe as last loaded.',
    );
    expect(screen.getAllByRole('link', { name: 'Hazelnut sponge' })[0]).toBeInTheDocument();
  });
});

describe('a line that uses a variant of its sub-recipe (#343)', () => {
  const nutty = subRecipeView({
    ...brownButter,
    variant: { id: 'v-nutty', name: 'Extra nutty' },
    steps: [{ ...step('bb-1', 'Cook until nutty.'), input_line_ids: ['bb-butter'] }],
  });
  const named = { display_name: 'Brown butter (Extra nutty)' };
  const view = recipeView({
    id: 'r1',
    title: 'Test bun',
    lines: [
      { ...subLine('l-nutty', '50 g', nutty), ...named },
      { ...subLine('l-plain', '20 g', brownButter), display_name: 'Brown butter' },
    ],
    steps: [{ ...step('s1', 'Brush the bun.'), input_line_ids: ['l-nutty', 'l-plain'] }],
  });
  const links = async () => {
    const found = await screen.findAllByRole('link', { name: /^Brown butter/ });
    return found.map((link) => [link.textContent, link.getAttribute('href')]);
  };
  const expected = [
    ['Brown butter (Extra nutty)', '/recipes/r-bb/variants/v-nutty'],
    ['Brown butter', '/recipes/r-bb'],
  ];

  beforeEach(() => {
    stubApi(withoutVariants(() => [200, view]));
  });

  it('names it, and links to the variant', async () => {
    renderApp('/recipes/r1');
    expect(await links()).toEqual(expected);
    expect(screen.getByRole('button', { name: 'Show Brown butter (Extra nutty)' })).toBeVisible();
  });

  it('is named so in the flow chart too, its own steps included once opened', async () => {
    renderApp('/recipes/r1?view=chart');
    expect(await links()).toEqual(expected);
    fireEvent.click(
      screen.getByRole('button', { name: 'Show steps of Brown butter (Extra nutty)' }),
    );
    expect(screen.getByText('Cook until nutty.').closest('td')).toHaveTextContent(
      /Brown butter \(Extra nutty\)\W*, step 1/,
    );
  });
});
