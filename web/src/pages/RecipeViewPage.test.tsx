import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type {
  LineView,
  RecipeView,
  StepView,
  SubRecipeView,
} from '../api/generated/recipeasy.schemas';
import { reportReachable } from '../offline/connection';
import { startOffline, stopOffline } from '../offline/controller';
import { getOfflineState, reloadOfflineState } from '../offline/store';
import { UNIT_PREFERENCE_KEY } from '../recipe/useUnitPreference';
import { fakeApi } from '../test/fakeApi';
import { FakeCache } from '../test/fakeCache';
import { renderApp, requestedUrls, stubApi, withoutVariants } from '../test/render';
import { readOpened } from '../search/recent';
import { openMenu, pick } from '../test/menus';
import { settled } from '../test/settled';
import { lineView, recipeView, stepView, subRecipeView, tagOut } from '../test/builders';

function line(fields: Partial<LineView> & Pick<LineView, 'id' | 'name'>): LineView {
  return lineView({ ingredient_id: 'i-' + fields.id, ...fields });
}

/** The invented biscuits as the backend would show them, unscaled. */
function biscuits(): RecipeView {
  return recipeView({
    id: 'r1',
    title: 'Lemon-thyme biscuits',
    description: 'Crisp and short.',
    units: 'as_entered',
    yield_quantity: 24,
    yield_unit: 'biscuits',
    yield_text: '24 biscuits',
    work_time_s: 1200,
    total_time_s: 2700,
    complexity: 3,
    tin_size: '2 flat trays',
    servings_low: 12,
    servings_high: 16,
    servings_text: '12–16',
    measured_weight_g: 600,
    measured_weight_text: '600 g',
    targets_measured_weight: true,
    source: 'https://example.com/biscuits',
    notes: 'Keeps a week.',
    region: 'eu',
    region_suggestion: { region: 'eu', clues: [{ region: 'eu', text: 'grams', weak: false }] },
    tags: [tagOut({ id: 't1', name: 'Biscuit', kind: 'type' })],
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
      stepView({
        id: 's1',
        text: 'Rub the butter into the flour.',
        duration_s: 300,
        input_line_ids: ['flour'],
      }),
      stepView({
        id: 's2',
        text: 'Bake until golden.',
        temperature: 180,
        temperature_unit: 'C',
        input_step_ids: ['s1'],
      }),
    ],
  });
}

/** The same recipe scaled 1.25x: the backend's strings and flags. */
function scaledBiscuits(): RecipeView {
  const base = biscuits();
  return {
    ...base,
    factor: 1.25,
    yield_quantity: 30,
    yield_text: '30 biscuits',
    servings_low: 15,
    servings_high: 20,
    servings_text: '15–20',
    measured_weight_g: 750,
    measured_weight_text: '750 g',
    targets_measured_weight: true,
    flags: ['tin_size'],
    lines: base.lines.map((l) =>
      l.id === 'egg'
        ? { ...l, text: '2½ eggs', flags: ['fractional_count'] }
        : l.id === 'thyme'
          ? { ...l, text: '2½ sprigs', flags: ['fractional_count'] }
          : l,
    ),
    steps: base.steps.map((s) => ({ ...s, flags: ['step_needs_review'] })),
  };
}

function stubView(view: (url: URL) => RecipeView | null = () => biscuits()) {
  return stubApi(
    withoutVariants((url) => {
      const found = view(url);
      return found === null ? [404, { detail: 'no recipe' }] : [200, found];
    }),
  );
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
  it('is remembered on this device as recently opened, for search to offer (#392)', async () => {
    stubView();
    renderApp('/recipes/r1');
    await screen.findByRole('heading', { level: 1 });
    await waitFor(() => expect(readOpened()).toEqual(['r1']));
  });

  it('shows the other names a recipe is known by in what there is about it (#268)', async () => {
    stubView(() => ({ ...biscuits(), aliases: ['Shortbread rounds', 'Petticoat tails'] }));
    renderApp('/recipes/r1');
    expect(
      await screen.findByText('Also known as: Shortbread rounds, Petticoat tails'),
    ).toBeVisible();
  });

  it('shows no line for a recipe with no other names', async () => {
    stubView();
    renderApp('/recipes/r1');
    await screen.findByRole('heading', { level: 1, name: 'Lemon-thyme biscuits' });
    expect(screen.queryByText(/Also known as/)).not.toBeInTheDocument();
  });

  describe('what its tags sit under (#317)', () => {
    const TAG_LIST = [
      { id: 'french', name: 'French', kind: 'cuisine', parents: [] },
      { id: 'frost', name: 'Frostings', kind: 'type', parents: [] },
      { id: 'mbc', name: 'Meringue buttercreams', kind: 'type', parents: ['frost', 'mer'] },
      { id: 'mer', name: 'Meringues', kind: 'type', parents: [] },
      { id: 'smbc', name: 'Swiss meringue', kind: 'type', parents: ['mbc'] },
    ];
    const tagsShown = async (answer: [number, unknown] | Promise<[number, unknown]>) => {
      fakeApi({
        'GET /api/recipes/r1/view': () => [
          200,
          {
            ...biscuits(),
            tags: ['smbc', 'frost', 'french'].map((id) => {
              const { name, kind } = TAG_LIST.find((tag) => tag.id === id)!;
              return { id, name, kind };
            }),
          },
        ],
        'GET /api/recipes/r1/variants': () => [200, []],
        'GET /api/tags': () => answer,
      });
      renderApp('/recipes/r1');
      const list = await screen.findByRole('list', { name: 'Tags' });
      return () =>
        within(list)
          .getAllByRole('listitem')
          .map((item) => item.textContent);
    };

    it('names the shelves a type tag is under, and nothing for a top or cuisine tag', async () => {
      const shown = await tagsShown([200, TAG_LIST]);
      await waitFor(() =>
        expect(shown()).toEqual([
          'Swiss meringue under Frostings, Meringues',
          'Frostings',
          'French',
        ]),
      );
    });

    it('links each tag to its shelf, the recipes with that tag (#388)', async () => {
      await tagsShown([200, TAG_LIST]);
      const list = screen.getByRole('list', { name: 'Tags' });
      expect(
        within(list)
          .getAllByRole('link')
          .map((link) => [link.textContent, link.getAttribute('href')]),
      ).toEqual([
        ['Swiss meringue', '/shelves/smbc'],
        ['Frostings', '/shelves/frost'],
        ['French', '/shelves/french'],
      ]);
    });

    it('shows the names alone while the list loads, or from an old copy without parents', async () => {
      let send: (answer: [number, unknown]) => void = () => {};
      const shown = await tagsShown(new Promise((resolve) => (send = resolve)));
      expect(shown()).toEqual(['Swiss meringue', 'Frostings', 'French']);
      send([200, TAG_LIST.map(({ id, name, kind }) => ({ id, name, kind }))]);
      await settled();
      expect(shown()).toEqual(['Swiss meringue', 'Frostings', 'French']);
    });
  });

  it('links to the editor and to a new variant in the menu, not to pages the top bar has', async () => {
    stubView();
    renderApp('/recipes/r1');
    const menu = await openMenu('More actions');
    expect(
      menu.getAllByRole('menuitem').map((item) => [item.textContent, item.getAttribute('href')]),
    ).toEqual([
      ['Edit', '/recipes/r1/edit'],
      ['New variant', '/recipes/r1/variants/new'],
      ['Shopping list for this recipe', '/recipes/r1/shopping-list'],
      ['Show as a flow chart', null],
    ]);
    const page = within(screen.getByRole('article'));
    for (const name of ['All recipes', 'Shopping list', 'Pin offline']) {
      expect(page.queryByRole('link', { name })).toBeNull();
      expect(page.queryByRole('button', { name })).toBeNull();
    }
  });

  it('links to its shopping list at the scale shown', async () => {
    stubView((url) => (url.searchParams.get('factor') === '1.25' ? scaledBiscuits() : biscuits()));
    renderApp('/recipes/r1?factor=1.25');
    const menu = await openMenu('More actions');
    expect(menu.getByRole('menuitem', { name: 'Shopping list for this recipe' })).toHaveAttribute(
      'href',
      '/recipes/r1/shopping-list?factor=1.25',
    );
  });

  it('shows step photos under their step and enlarges one when tapped', async () => {
    const photo = { id: 'p1', url: '/api/recipes/r1/steps/s1/photos/p1?v=a', caption: 'Like sand' };
    stubView(() => ({
      ...biscuits(),
      steps: biscuits().steps.map((s) => (s.id === 's1' ? { ...s, photos: [photo] } : s)),
    }));
    renderApp('/recipes/r1');

    const method = await screen.findByRole('region', { name: 'Method' });
    const [rub, bake] = method.querySelectorAll<HTMLElement>('li.step');
    const thumbnail = within(rub!).getByRole('button', {
      name: 'Enlarge photo 1 of step 1: Like sand',
    });
    expect(within(bake!).queryByRole('list', { name: /Photos/ })).toBeNull();

    fireEvent.click(thumbnail);

    const dialog = screen.getByRole('dialog', { name: 'Step 1, photo 1: Like sand' });
    expect(within(dialog).getByRole('img', { name: 'Like sand' })).toHaveAttribute(
      'src',
      photo.url,
    );
    fireEvent.keyDown(dialog, { key: 'Escape' });
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(thumbnail).toHaveFocus();
  });

  it('lists the portions a step uses under it, with what a fraction comes to', async () => {
    const recipe = biscuits();
    const rubStep: StepView = {
      ...recipe.steps[0]!,
      input_line_ids: ['flour', 'juice', 'egg'],
      portions: {
        flour: {
          kind: 'fraction',
          value: 0.5,
          text: '½',
          display_name: null,
          amount_text: '125 g',
          weight_text: null,
        },
        juice: {
          kind: 'amount',
          value: 1,
          text: '1 tbsp',
          display_name: null,
          amount_text: null,
          weight_text: null,
        },
      },
    };
    const bakeStep: StepView = {
      ...recipe.steps[1]!,
      portions: {
        s1: {
          kind: 'fraction',
          value: 1 / 3,
          text: '⅓',
          display_name: null,
          amount_text: null,
          weight_text: null,
        },
      },
    };
    stubView(() => ({ ...recipe, steps: [rubStep, bakeStep] }));
    renderApp('/recipes/r1');

    const method = await screen.findByRole('region', { name: 'Method' });
    const [rub, bake] = within(method).getAllByRole('list', { name: 'How much it uses' });
    expect(
      within(rub!)
        .getAllByRole('listitem')
        .map((item) => item.textContent),
    ).toEqual(['½ of Spelt flour (≈ 125 g)', '1 tbsp Lemon juice']);
    // An input with no portion (the egg) uses all of it, so it is not listed.
    expect(within(method).queryByText(/Duck egg/)).toBeNull();
    expect(
      within(bake!)
        .getAllByRole('listitem')
        .map((item) => item.textContent),
    ).toEqual(['⅓ of step 1']);
  });

  it('flags a line whose portions in the method add up to more than all of it', async () => {
    const recipe = biscuits();
    stubView(() => ({
      ...recipe,
      lines: recipe.lines.map((l) =>
        l.id === 'flour' ? { ...l, flags: ['portion_overused'] } : l,
      ),
    }));
    renderApp('/recipes/r1');

    const ingredients = await screen.findByRole('region', { name: 'Ingredients' });
    expect(
      within(ingredients).getByText('The method uses more than all of this'),
    ).toBeInTheDocument();
  });

  it('shows the photo, described by the recipe title', async () => {
    stubView(() => ({ ...biscuits(), photo_url: '/api/recipes/r1/photo?v=abc' }));
    renderApp('/recipes/r1');

    const photo = await screen.findByRole('img', { name: 'Photo of Lemon-thyme biscuits' });
    expect(photo).toHaveAttribute('src', '/api/recipes/r1/photo?v=abc');
    // Fixed dimensions reserve its box before it loads.
    expect(photo).toHaveAttribute('width');
    expect(photo).toHaveAttribute('height');
  });

  it('shows no photo, and no empty frame, for a recipe without one', async () => {
    stubView();
    renderApp('/recipes/r1');

    await screen.findByRole('heading', { level: 1, name: 'Lemon-thyme biscuits' });
    expect(screen.queryByRole('img')).toBeNull();
    expect(screen.queryByRole('button', { name: /^Enlarge/ })).toBeNull();
  });

  it('drops the frame when the photo fails to load', async () => {
    stubView(() => ({ ...biscuits(), photo_url: '/api/recipes/r1/photo?v=gone' }));
    renderApp('/recipes/r1');

    fireEvent.error(await screen.findByRole('img', { name: 'Photo of Lemon-thyme biscuits' }));

    expect(screen.queryByRole('img')).toBeNull();
    expect(screen.queryByRole('button', { name: /^Enlarge/ })).toBeNull();
  });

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

  it('shows a line counted first with its grams in brackets after the name as the line says it', async () => {
    stubView(() => ({
      ...biscuits(),
      lines: [
        line({
          id: 'egg',
          name: 'Egg',
          display_name: 'eggs',
          text: '3',
          weight_text: '150 g',
          item_size: 'l',
        }),
        line({
          id: 'yolk',
          name: 'Egg yolk',
          display_name: 'egg yolks',
          text: '2',
          weight_text: '34 g',
          prep_note: 'beaten',
        }),
        line({ id: 'white', name: 'Egg white', display_name: 'egg white', text: '150 g' }),
        line({ id: 'half', name: 'Egg', display_name: 'egg', text: '½', weight_text: '25 g' }),
      ],
    }));
    renderApp('/recipes/r1');

    const ingredients = await screen.findByRole('region', { name: 'Ingredients' });
    const lines = within(ingredients).getAllByRole('listitem');
    expect(lines.map((li) => li.textContent)).toEqual([
      '3 large eggs (150 g)',
      '2 egg yolks (34 g), beaten',
      '150 g egg white', // typed in grams: no brackets
      '½ egg (25 g)',
    ]);
  });

  it("shows a translated line as the kitchen's own eggs, the original on tap", async () => {
    stubView(() => ({
      ...biscuits(),
      lines: [
        line({
          id: 'egg',
          name: 'Egg',
          text: '3',
          weight_text: '150 g',
          item_size: 'l',
          region_tag: 'us',
          display_name: 'eggs',
          translation: {
            count: 3,
            count_text: '3',
            item_size: 'm',
            display_name: 'eggs',
            weight_text: '150 g',
          },
        }),
        line({
          id: 'grams',
          name: 'Egg',
          text: '300 g',
          display_name: 'egg',
          translation: {
            count: 5,
            count_text: '5',
            item_size: 'l',
            display_name: 'eggs',
            weight_text: '300 g',
          },
        }),
        line({
          id: 'xl',
          name: 'Egg',
          text: '2',
          weight_text: '112 g',
          item_size: 'xl',
          region_tag: 'us',
        }),
      ],
    }));
    renderApp('/recipes/r1');

    const ingredients = await screen.findByRole('region', { name: 'Ingredients' });
    const lines = within(ingredients).getAllByRole('listitem');
    const [first, second] = [lines[0]!, lines[1]!];
    expect(lines.map((li) => li.textContent)).toEqual([
      '≈ 3 medium eggs (150 g)',
      '≈ 5 large eggs (300 g)',
      // No whole count fits: as entered, saying whose eggs these are.
      '2 extra large (US) Egg (112 g)',
    ]);

    // Hover shows the original; a tap (or Enter) shows it in the line, for touch and keyboard.
    const translated = within(first).getByRole('button', { name: /3 medium/ });
    expect(translated).toHaveAttribute('title', 'Recipe says: 3 large (US) eggs');
    expect(translated).toHaveAccessibleDescription('Recipe says: 3 large (US) eggs');
    expect(translated).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(translated);
    expect(translated).toHaveAttribute('aria-expanded', 'true');
    expect(first).toHaveTextContent('Recipe says: 3 large (US) eggs');
    fireEvent.click(translated);
    expect(first).not.toHaveTextContent('Recipe says');

    fireEvent.click(within(second).getByRole('button', { name: /5 large/ }));
    expect(lines[1]).toHaveTextContent('Recipe says: 300 g egg');
  });

  it('names a portion as the backend says it, singular for one', async () => {
    const recipe = biscuits();
    const eggs = line({ id: 'eggs', name: 'Egg', display_name: 'eggs', text: '4' });
    const step: StepView = {
      ...recipe.steps[0]!,
      input_line_ids: ['eggs', 'flour'],
      portions: {
        eggs: {
          kind: 'amount',
          value: 1,
          text: '1',
          display_name: 'egg',
          amount_text: null,
          weight_text: null,
        },
        flour: {
          kind: 'fraction',
          value: 0.5,
          text: '½',
          display_name: 'spelt flour',
          amount_text: '125 g',
          weight_text: null,
        },
      },
    };
    stubView(() => ({ ...recipe, lines: [eggs, ...recipe.lines], steps: [step] }));
    renderApp('/recipes/r1');

    const method = await screen.findByRole('region', { name: 'Method' });
    const portions = within(method).getByRole('list', { name: 'How much it uses' });
    expect(
      within(portions)
        .getAllByRole('listitem')
        .map((item) => item.textContent),
    ).toEqual(['1 egg', '½ of spelt flour (≈ 125 g)']);
  });

  it('shows the steps in order with their time and heat, and the metadata', async () => {
    stubView();
    renderApp('/recipes/r1');

    const method = await screen.findByRole('region', { name: 'Method' });
    const steps = within(method).getAllByRole('listitem');
    expect(steps[0]).toHaveTextContent('Rub the butter into the flour.5 min');
    expect(steps[1]).toHaveTextContent('Bake until golden.180 °C');
    // The yield, the total time and the servings are the line under the title, and only there.
    expect(screen.getByRole('heading', { level: 1 }).nextSibling).toHaveTextContent(
      '24 biscuits · 45 min · serves 12–16',
    );
    for (const term of ['Makes', 'Total time', 'Serves'])
      expect(screen.queryByText(term)).toBeNull();
    expect(screen.getByText('Work time').nextSibling).toHaveTextContent('20 min');
    expect(screen.getByText('Complexity').nextSibling).toHaveTextContent('3 / 10');
    expect(screen.getByText('Tin').nextSibling).toHaveTextContent('2 flat trays');
    expect(screen.getByText('Weighs').nextSibling).toHaveTextContent('600 g');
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

  it('shows servings and the measured weight as the backend scaled them', async () => {
    stubView((url) => (url.searchParams.get('factor') === '1.25' ? scaledBiscuits() : biscuits()));
    renderApp('/recipes/r1?factor=1.25');

    expect(await screen.findByText(/serves 15–20/)).toBeVisible();
    expect(screen.getByText('Weighs').nextSibling).toHaveTextContent('750 g');
  });

  it('leaves out servings and weight a recipe does not have', async () => {
    stubView(() => ({
      ...biscuits(),
      servings_low: null,
      servings_high: null,
      servings_text: null,
      measured_weight_g: null,
      measured_weight_text: null,
      targets_measured_weight: false,
    }));
    renderApp('/recipes/r1');

    const heading = await screen.findByRole('heading', { level: 1 });
    expect(heading.nextSibling).toHaveTextContent(/^24 biscuits · 45 min$/);
    expect(screen.queryByText('Weighs')).not.toBeInTheDocument();
  });

  it('asks for a typed factor and shows each flag beside the line, step or tin it is about', async () => {
    const fetchMock = stubView((url) =>
      url.searchParams.get('factor') === '1.25' ? scaledBiscuits() : biscuits(),
    );
    renderApp('/recipes/r1');

    await pick('Scale', 'Other…');
    const factor = screen.getByRole('textbox', { name: 'Factor' });
    fireEvent.change(factor, { target: { value: '1.25' } });

    expect(
      await screen.findByText(
        'Scaled to 1.25×: times, amounts and tin sizes written in the steps are not scaled.',
      ),
    ).toBeInTheDocument();
    expect(viewRequests(fetchMock).at(-1)?.get('factor')).toBe('1.25');
    const egg = screen.getByText('2½ eggs').closest('li')!;
    expect(egg).toHaveTextContent('Not a whole number');
    const flour = screen.getByText('250 g').closest('li')!;
    expect(within(flour).queryByRole('list')).not.toBeInTheDocument();
    // A free-text unit scales as a count: 2 sprigs x 1.25 = 2½, flagged like the eggs.
    expect(screen.getByText('2½ sprigs').closest('li')).toHaveTextContent('Not a whole number');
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
    // Beside the ingredients too: the tin's own line is under the method.
    expect(
      within(screen.getByRole('region', { name: 'Ingredients' })).getByText(
        'Check the tin size for the new amount',
      ),
    ).toBeVisible();
    expect(screen.getByText(/^30 biscuits/)).toHaveTextContent(/^30 biscuits · /);
    expect(screen.getByRole('button', { name: 'Scale: 1.25×' })).toBeInTheDocument();
    // The number typed in keeps focus while the page changes under it.
    expect(screen.getByRole('textbox', { name: 'Factor' })).toHaveValue('1.25');
  });

  it('never sends an invalid factor, and says what it needs', async () => {
    const fetchMock = stubView();
    renderApp('/recipes/r1');

    await pick('Scale', 'Other…');
    const factor = screen.getByRole('textbox', { name: 'Factor' });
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

    await pick('Scale', 'To a yield…');
    const makes = screen.getByRole('textbox', { name: /Makes/ });
    expect(makes).toHaveValue('24'); // starts from the current yield: switching changes nothing
    fireEvent.change(makes, { target: { value: '30' } });

    expect(await screen.findByText('2½ eggs')).toBeInTheDocument();
    const last = viewRequests(fetchMock).at(-1)!;
    expect(last.get('yield_amount')).toBe('30');
    expect(last.has('factor')).toBe(false);
  });

  // The biscuits weigh 600 g; 0.75 kg of them is 750 / 600 = 1.25 times the recipe (#175).
  it('scales to a target weight in a unit the cook picks, kept in the URL', async () => {
    const fetchMock = stubView((url) =>
      url.searchParams.get('yield_amount') === '0.75' ? scaledBiscuits() : biscuits(),
    );
    const { router } = renderApp('/recipes/r1');

    await pick('Scale', 'To a weight…');
    const weighs = screen.getByRole('textbox', { name: /Weighs/ });
    expect(weighs).toHaveValue('600'); // starts from the measured weight: switching changes nothing
    const unit = screen.getByRole('combobox', { name: 'Weight unit' });
    expect([...(unit as HTMLSelectElement).options].map((o) => o.value)).toEqual([
      'g',
      'kg',
      'oz',
      'lb',
    ]);
    fireEvent.change(unit, { target: { value: 'kg' } });
    expect(weighs).toHaveValue('0.6'); // the same weight in kilograms
    fireEvent.change(weighs, { target: { value: '0.75' } });

    expect(await screen.findByText('2½ eggs')).toBeInTheDocument();
    const last = viewRequests(fetchMock).at(-1)!;
    expect(last.get('yield_amount')).toBe('0.75');
    expect(last.get('yield_unit')).toBe('kg');
    expect(last.has('factor')).toBe(false);
    expect(router.state.location.search).toBe('?weight=0.75&weight_unit=kg');
  });

  it('opens at a target weight bookmarked in the URL', async () => {
    const fetchMock = stubView((url) =>
      url.searchParams.get('yield_unit') === 'g' ? scaledBiscuits() : biscuits(),
    );
    renderApp('/recipes/r1?weight=750&weight_unit=g');

    expect(await screen.findByText('2½ eggs')).toBeInTheDocument();
    const first = viewRequests(fetchMock)[0]!;
    expect([first.get('yield_amount'), first.get('yield_unit')]).toEqual(['750', 'g']);
    await pick('Scale', 'To a weight…');
    expect(screen.getByRole('button', { name: 'Scale: to 750 g' })).toBeInTheDocument();
    expect(screen.getByRole('combobox', { name: 'Weight unit' })).toHaveValue('g');
    expect(screen.getByRole('textbox', { name: /Weighs/ })).toHaveValue('750');
  });

  it('explains why a recipe never weighed cannot be scaled to a weight', async () => {
    stubView(() => ({
      ...biscuits(),
      measured_weight_g: null,
      measured_weight_text: null,
      targets_measured_weight: false,
    }));
    renderApp('/recipes/r1');

    await pick('Scale', 'To a weight…');
    expect(screen.getByRole('group', { name: 'Scale to a weight' })).toHaveTextContent(
      'To scale to a weight, weigh the whole recipe and save it as its measured weight.',
    );
  });

  it('leaves a recipe whose yield is a weight to To yield, as the backend says', async () => {
    // Weighed, but its yield is '500 grams': the backend scales a weight target by the yield.
    stubView(() => ({
      ...biscuits(),
      yield_quantity: 500,
      yield_unit: 'grams',
      targets_measured_weight: false,
    }));
    renderApp('/recipes/r1');

    await pick('Scale', 'To a weight…');
    expect(screen.getByRole('group', { name: 'Scale to a weight' })).toHaveTextContent(
      'Its yield is a weight already: scale it to yield.',
    );
    await pick('Scale', 'To a yield…');
    expect(screen.getByRole('textbox', { name: /Makes/ })).toHaveValue('500');
  });

  it('scales from a factor in the page URL, and the preset buttons set one', async () => {
    const fetchMock = stubView((url) => ({
      ...biscuits(),
      factor: Number(url.searchParams.get('factor') ?? 1),
    }));
    renderApp('/recipes/r1?factor=3');

    expect(await screen.findByRole('button', { name: 'Scale: 3×' })).toBeInTheDocument();
    expect(viewRequests(fetchMock)[0]?.get('factor')).toBe('3');

    await pick('Scale', '2×');
    await waitFor(() => expect(viewRequests(fetchMock).at(-1)?.get('factor')).toBe('2'));
    await pick('Scale', '1×');
    // 1x is unscaled: no factor sent at all.
    await waitFor(() => expect(viewRequests(fetchMock).at(-1)?.has('factor')).toBe(false));
  });

  it('starts in metric weight when no units are remembered', async () => {
    const fetchMock = stubView();
    renderApp('/recipes/r1');

    expect(await screen.findByRole('button', { name: 'Units: Metric' })).toBeInTheDocument();
    expect(viewRequests(fetchMock)[0]?.get('units')).toBe('metric_weight');
    // The default is not written back: only a real choice is remembered.
    expect(localStorage.getItem(UNIT_PREFERENCE_KEY)).toBeNull();
  });

  it('starts in metric weight when the remembered units are unknown', async () => {
    localStorage.setItem(UNIT_PREFERENCE_KEY, 'us_customary');
    const fetchMock = stubView();
    renderApp('/recipes/r1');

    expect(await screen.findByRole('button', { name: 'Units: Metric' })).toBeInTheDocument();
    expect(viewRequests(fetchMock)[0]?.get('units')).toBe('metric_weight');
  });

  it('asks for the chosen units and remembers the choice', async () => {
    const fetchMock = stubView();
    renderApp('/recipes/r1');

    await pick('Units', 'As entered');

    await waitFor(() => expect(viewRequests(fetchMock).at(-1)?.get('units')).toBe('as_entered'));
    expect(localStorage.getItem(UNIT_PREFERENCE_KEY)).toBe('as_entered');
  });

  it('offers Imperial and remembers it', async () => {
    const fetchMock = stubView();
    renderApp('/recipes/r1');

    await pick('Units', 'Imperial');

    await waitFor(() => expect(viewRequests(fetchMock).at(-1)?.get('units')).toBe('imperial'));
    expect(screen.getByRole('button', { name: 'Units: Imperial' })).toBeInTheDocument();
    expect(localStorage.getItem(UNIT_PREFERENCE_KEY)).toBe('imperial');
  });

  it('starts from the remembered units', async () => {
    localStorage.setItem(UNIT_PREFERENCE_KEY, 'metric_volume');
    const fetchMock = stubView();
    renderApp('/recipes/r1');

    expect(await screen.findByRole('button', { name: 'Units: Metric volume' })).toBeInTheDocument();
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

  it('waits for typing to pause, so a target typed digit by digit is asked for once', async () => {
    const fetchMock = stubView((url) =>
      url.searchParams.get('yield_amount') === '30' ? scaledBiscuits() : biscuits(),
    );
    renderApp('/recipes/r1');

    await pick('Scale', 'To a yield…');
    const makes = screen.getByRole('textbox', { name: /Makes/ });
    fireEvent.change(makes, { target: { value: '3' } });
    fireEvent.change(makes, { target: { value: '30' } });

    expect(await screen.findByText('2½ eggs')).toBeInTheDocument();
    const targets = viewRequests(fetchMock).map((params) => params.get('yield_amount'));
    expect(targets.filter((t) => t !== null)).toEqual(['30']);
  });

  it('never sends a target yield more than 1000 times off, and says what it accepts', async () => {
    const fetchMock = stubView();
    renderApp('/recipes/r1');

    await pick('Scale', 'To a yield…');
    const makes = screen.getByRole('textbox', { name: /Makes/ });
    fireEvent.change(makes, { target: { value: '24001' } }); // 24 biscuits x 1000 = 24 000

    expect(screen.getByText('Enter an amount from 0.024 to 24000 biscuits.')).toBeInTheDocument();
    await new Promise((resolve) => setTimeout(resolve, 400)); // past the typing delay
    expect(viewRequests(fetchMock).every((params) => !params.has('yield_amount'))).toBe(true);
  });

  it('keeps the recipe and the scale control on screen when the backend refuses a scale', async () => {
    stubApi(
      withoutVariants((url) =>
        url.searchParams.has('yield_amount')
          ? [
              422,
              {
                detail: [
                  { type: 'value_error', loc: ['query', 'yield_amount'], msg: 'too far off' },
                ],
              },
            ]
          : [200, biscuits()],
      ),
    );
    renderApp('/recipes/r1');

    await pick('Scale', 'To a yield…');
    fireEvent.change(screen.getByRole('textbox', { name: /Makes/ }), { target: { value: '30' } });

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'This recipe cannot be scaled that way: too far off. Showing the recipe as last loaded.',
    );
    expect(
      screen.getByRole('heading', { level: 1, name: 'Lemon-thyme biscuits' }),
    ).toBeInTheDocument();
    expect(screen.getByRole('textbox', { name: /Makes/ })).toHaveValue('30');
    expect(screen.getByText('250 g')).toBeInTheDocument();
  });

  it('shows a failed refetch as a notice above the recipe it keeps showing', async () => {
    stubApi(
      withoutVariants((url) =>
        url.searchParams.get('units') === 'metric_volume'
          ? [500, { detail: 'boom' }]
          : [200, biscuits()],
      ),
    );
    renderApp('/recipes/r1');

    await pick('Units', 'Metric volume');

    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load the recipe');
    expect(
      screen.getByRole('heading', { level: 1, name: 'Lemon-thyme biscuits' }),
    ).toBeInTheDocument();
  });

  it('shows loading, not the previous recipe, while another recipe loads', async () => {
    const other = { ...biscuits(), id: 'r2', title: 'Thyme cream' };
    let answerOther: (() => void) | undefined;
    const fetchMock = vi.fn<typeof fetch>(async (input) => {
      const url = new URL(String(input), 'http://app.test');
      if (url.pathname.startsWith('/api/recipes/r2')) {
        await new Promise<void>((resolve) => (answerOther = resolve));
        return Response.json(other);
      }
      const view = {
        ...biscuits(),
        lines: [line({ id: 'c', name: 'Thyme cream', text: '150 g', sub_recipe_id: 'r2' })],
      };
      return Response.json(view);
    });
    vi.stubGlobal('fetch', fetchMock);
    renderApp('/recipes/r1');

    fireEvent.click(await screen.findByRole('link', { name: 'Thyme cream' }));

    expect(await screen.findByText('Loading recipe…')).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Lemon-thyme biscuits' })).not.toBeInTheDocument();
    answerOther?.();
    expect(
      await screen.findByRole('heading', { level: 1, name: 'Thyme cream' }),
    ).toBeInTheDocument();
  });
});

describe('recipe view: region', () => {
  const cups = { region: 'us', text: 'cups', weak: false } as const;
  const fahrenheit = { region: 'us', text: '°F', weak: false } as const;
  const grams = { region: 'eu', text: 'grams', weak: false } as const;

  /** The biscuits with their region unknown, their eggs weighed by region, and what the text suggests. */
  function unknownRegion(suggestion: RecipeView['region_suggestion']): RecipeView {
    const base = biscuits();
    return {
      ...base,
      region: null,
      region_inferred: false,
      region_suggestion: suggestion,
      lines: base.lines.map((l) =>
        l.id === 'egg' ? { ...l, text: '2', note: 'region_unknown' } : l,
      ),
    };
  }

  /** A fake API showing `view` until the region is set, then the view the PUT made. */
  function serve(view: RecipeView, after: RecipeView = view) {
    let current = view;
    return fakeApi({
      // The duck egg weighs differently by region.
      'GET /api/ingredients': () => [
        200,
        [
          {
            id: 'i-egg',
            name: 'Duck egg',
            regional_item_weights: { eu: { l: { weight_g: 80, source: null } } },
          },
        ],
      ],
      'GET /api/recipes/r1/view': () => [200, current],
      'GET /api/recipes/r1/variants': () => [200, []],
      'PUT /api/recipes/r1/region': () => {
        current = after;
        return [200, { id: 'r1' }];
      },
    });
  }

  it('flags an unknown region when a line’s weight depends on it, and sets the suggested one in one tap', async () => {
    const set = {
      ...biscuits(),
      region: 'us' as const,
      region_suggestion: { region: 'us' as const, clues: [cups] },
    };
    const calls = serve(unknownRegion({ region: 'us', clues: [cups, fahrenheit] }), set);
    renderApp('/recipes/r1');

    const flag = await screen.findByRole('region', { name: 'Region unknown' });
    expect(flag).toHaveTextContent(
      'Egg sizes weigh differently in US and EU/UK recipes, so 1 line is shown as typed.',
    );
    expect(flag).toHaveTextContent('Looks US: cups, °F.');
    const egg = within(screen.getByRole('region', { name: 'Ingredients' }))
      .getByText('Duck egg')
      .closest('li')!;
    expect(egg).toHaveTextContent("Weight depends on the recipe's region: shown as entered");
    // By the ingredients one line says so, leading to where the region is set, under the method.
    const notice = screen.getByText(/^Some egg weights are left out/);
    expect(screen.getByRole('region', { name: 'Ingredients' })).toContainElement(notice);
    fireEvent.click(within(notice).getByRole('button', { name: 'See why' }));
    expect(within(flag).getByRole('heading', { name: 'Region unknown' })).toHaveFocus();

    fireEvent.click(within(flag).getByRole('button', { name: 'Set US' }));

    await waitFor(() =>
      expect(calls).toContainEqual({
        method: 'PUT',
        path: '/api/recipes/r1/region',
        body: { region: 'us' },
      }),
    );
    await waitFor(() =>
      expect(screen.queryByRole('region', { name: 'Region unknown' })).not.toBeInTheDocument(),
    );
  });

  it('offers both regions, the suggested one first', async () => {
    serve(unknownRegion({ region: 'us', clues: [cups] }));
    renderApp('/recipes/r1');
    const flag = await screen.findByRole('region', { name: 'Region unknown' });
    expect(
      within(flag)
        .getAllByRole('button')
        .map((b) => b.textContent),
    ).toEqual(['Set US', 'Set EU/UK']);
  });

  it('says why there is no suggestion when the clues disagree', async () => {
    serve(unknownRegion({ region: null, clues: [cups, grams] }));
    renderApp('/recipes/r1');
    const flag = await screen.findByRole('region', { name: 'Region unknown' });
    expect(flag).toHaveTextContent('Its clues disagree: cups (US), grams (EU/UK).');
    expect(
      within(flag)
        .getAllByRole('button')
        .map((b) => b.textContent),
    ).toEqual(['Set US', 'Set EU/UK']);
  });

  it('says when the recipe gives no clue', async () => {
    serve(unknownRegion({ region: null, clues: [] }));
    renderApp('/recipes/r1');
    const flag = await screen.findByRole('region', { name: 'Region unknown' });
    expect(flag).toHaveTextContent('Nothing in it says where it is from.');
  });

  it('does not nag about a region no line depends on', async () => {
    serve({ ...biscuits(), region: null, region_suggestion: { region: null, clues: [] } });
    renderApp('/recipes/r1');
    await screen.findByRole('heading', { name: 'Lemon-thyme biscuits' });
    expect(screen.queryByRole('region', { name: 'Region unknown' })).not.toBeInTheDocument();
    expect(screen.queryByText(/^Egg sizes read as|^Some egg weights/)).not.toBeInTheDocument();
  });

  it('says nothing of a known region when no line depends on it', async () => {
    const recipe = biscuits();
    serve({ ...recipe, lines: recipe.lines.filter((l) => l.id !== 'egg') });
    renderApp('/recipes/r1');
    await screen.findByRole('heading', { name: 'About this recipe' });
    await settled();
    expect(screen.queryByText(/^Egg sizes read as/)).toBeNull();
  });

  it('shows an inferred region as inferred, to confirm or change in one tap', async () => {
    const inferred = {
      ...biscuits(),
      region: 'us' as const,
      region_inferred: true,
      region_suggestion: { region: 'us' as const, clues: [cups, fahrenheit] },
    };
    const calls = serve(inferred, { ...inferred, region_inferred: false });
    renderApp('/recipes/r1');

    const region = (await screen.findByText(/^Egg sizes read as/)).closest('div')!;
    expect(region).toHaveTextContent('Egg sizes read as US, inferred from cups, °F.');
    fireEvent.click(within(region).getByRole('button', { name: /^Change/ }));
    expect(
      within(region)
        .getAllByRole('button')
        .map((b) => b.textContent),
    ).toEqual(['Change the region of the egg sizes', 'Confirm US', 'Change to EU/UK']);
    fireEvent.click(within(region).getByRole('button', { name: 'Change to EU/UK' }));

    await waitFor(() =>
      expect(calls).toContainEqual({
        method: 'PUT',
        path: '/api/recipes/r1/region',
        body: { region: 'eu' },
      }),
    );
  });

  it('shows a region the cook set plainly', async () => {
    serve(biscuits());
    renderApp('/recipes/r1');
    const region = (await screen.findByText(/^Egg sizes read as/)).closest('div')!;
    expect(region).toHaveTextContent(/^Egg sizes read as EU\/UK\.Change/);
    fireEvent.click(within(region).getByRole('button', { name: /^Change/ }));
    // Nothing to confirm: only the other region to change to.
    expect(within(region).queryByRole('button', { name: /^Confirm/ })).toBeNull();
    expect(within(region).getByRole('button', { name: 'Change to US' })).toBeEnabled();
  });

  it('says so when setting the region fails, and keeps the flag', async () => {
    fakeApi({
      'GET /api/recipes/r1/view': () => [200, unknownRegion({ region: 'us', clues: [cups] })],
      'GET /api/recipes/r1/variants': () => [200, []],
      'PUT /api/recipes/r1/region': () => [500, { detail: 'boom' }],
    });
    renderApp('/recipes/r1');
    const flag = await screen.findByRole('region', { name: 'Region unknown' });

    fireEvent.click(within(flag).getByRole('button', { name: 'Set EU/UK' }));

    expect(await within(flag).findByRole('alert')).toHaveTextContent(
      'Could not set the region. Check that the server is running, then try again.',
    );
  });
});

describe('recipe view offline', () => {
  /** Open the biscuits as if from the offline copy: the server is out of reach. */
  async function openOffline() {
    // The copy holds the unscaled view; anything else gets the network error a miss gives offline.
    const fetchMock = vi.fn<typeof fetch>(async (input) => {
      const url = new URL(String(input), 'http://app.test');
      if (url.searchParams.has('factor')) throw new TypeError('Failed to fetch');
      const body = url.pathname.endsWith('/variants') ? [] : biscuits();
      return Response.json(body);
    });
    vi.stubGlobal('fetch', fetchMock);
    reportReachable(false);
    renderApp('/recipes/r1');
    await screen.findByRole('heading', { level: 1, name: 'Lemon-thyme biscuits' });
    return fetchMock;
  }

  it('says it is offline and that an edit is kept as a draft', async () => {
    await openOffline();
    expect(screen.getByText(/Offline\./).closest('p')).toHaveTextContent(
      'A recipe written or edited now is kept as a draft on this device, to upload later.',
    );
  });

  it('keeps the editor link, which edits a draft on the device (#106)', async () => {
    await openOffline();
    const menu = await openMenu('More actions');
    expect(menu.getByRole('menuitem', { name: 'Edit' })).toHaveAttribute(
      'href',
      '/recipes/r1/edit',
    );
    // A variant cannot be drafted: said, and going nowhere.
    const variant = menu.getByRole('menuitem', { name: /^New variant/ });
    expect(variant).toHaveAttribute('aria-disabled', 'true');
    expect(variant).toHaveTextContent('Needs a connection');
  });

  it('disables the units, which the copy holds one of, and says which scales open', async () => {
    await openOffline();
    expect(screen.getByRole('button', { name: /^Units: / })).toBeDisabled();
    expect(
      screen.getByText(
        'Offline: saved on this device unscaled. Other scales and units need a connection.',
      ),
    ).toBeInTheDocument();
  });

  it("names a kept page's saved scale too", async () => {
    localStorage.setItem(
      'recipeasy.offline',
      JSON.stringify({ recent: ['r1'], scales: { r1: { kind: 'factor', value: 2 } } }),
    );
    reloadOfflineState();
    await openOffline();
    expect(screen.getByText(/saved on this device unscaled and at 2×\./)).toBeInTheDocument();
  });

  it('notes the page as viewed, at its scale, once the app is back (#467)', async () => {
    startOffline({
      fetch: async () => new Response('{}', { status: 404 }),
      openCache: async () => new FakeCache().asCache(),
      units: () => 'metric_weight',
      now: Date.now,
    });
    try {
      stubView(() => scaledBiscuits());
      reportReachable(false);
      renderApp('/recipes/r1?factor=1.25');
      await screen.findByRole('heading', { level: 1, name: 'Lemon-thyme biscuits' });
      expect(getOfflineState().recent).toEqual([]);
      act(() => reportReachable(true));
      expect(getOfflineState().recent).toEqual(['r1']);
      expect(getOfflineState().scales).toEqual({ r1: { kind: 'factor', value: 1.25 } });
    } finally {
      stopOffline();
    }
  });

  it('disables setting the region', async () => {
    const base = biscuits();
    // An egg line waiting on the region, so the "Region unknown" buttons show.
    const waiting: RecipeView = {
      ...base,
      region: null,
      region_suggestion: { region: 'us', clues: [] },
      lines: base.lines.map((l) => (l.id === 'egg' ? { ...l, note: 'region_unknown' } : l)),
    };
    fakeApi({
      'GET /api/recipes/r1/view': () => [200, waiting],
      'GET /api/recipes/r1/variants': () => [200, []],
    });
    reportReachable(false);
    renderApp('/recipes/r1');
    const flag = await screen.findByRole('region', { name: 'Region unknown' });
    const buttons = within(flag).getAllByRole('button');
    expect(buttons).toHaveLength(2);
    for (const button of buttons) expect(button).toBeDisabled();
  });

  it('explains a scale the copy does not hold, keeping the recipe on screen', async () => {
    await openOffline();
    await pick('Scale', '2×');
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'This is not saved on this device, and the server cannot be reached. Showing the recipe as last loaded.',
    );
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Lemon-thyme biscuits');
  });
});

describe('recipe view: flow chart', () => {
  /** The biscuits with a sub-recipe: a curd made from the juice, spooned onto the baked biscuits. */
  function withCurd(): RecipeView {
    const recipe = biscuits();
    const curd: SubRecipeView = subRecipeView({
      id: 'r-curd',
      title: 'Lemon curd',
      factor: 0.5,
      factor_text: '½×',
      yield_text: '200 g',
      lines: [
        line({ id: 'c-yolk', name: 'Egg yolk', text: '2' }),
        line({ id: 'c-juice', name: 'Lemon juice', text: '50 ml' }),
      ],
      steps: [
        {
          ...recipe.steps[0]!,
          id: 'c1',
          text: 'Whisk over simmering water until thick.',
          duration_s: 600,
          input_line_ids: ['c-yolk', 'c-juice'],
        },
      ],
    });
    return {
      ...recipe,
      lines: [
        ...recipe.lines,
        line({
          id: 'curd',
          name: 'Lemon curd',
          text: '½×',
          ingredient_id: null,
          sub_recipe_id: 'r-curd',
          sub_recipe: curd,
        }),
      ],
      steps: [
        ...recipe.steps,
        {
          ...recipe.steps[0]!,
          id: 's3',
          text: 'Spoon on the curd.',
          duration_s: null,
          input_line_ids: ['curd'],
          input_step_ids: ['s2'],
        },
      ],
    };
  }

  it('switches to a table of ingredients and steps, kept in the URL', async () => {
    stubView();
    const { router } = renderApp('/recipes/r1');

    let menu = await openMenu('More actions');
    fireEvent.click(menu.getByRole('menuitem', { name: 'Show as a flow chart' }));

    const table = await screen.findByRole('table');
    expect(router.state.location.search).toBe('?view=chart');
    const rows = within(table).getAllByRole('rowheader');
    // The flour is used first; the lines no step records come after it, in list order.
    expect(rows.map((row) => row.textContent)).toEqual([
      '250 g Spelt flour',
      '2 eggs large Duck egg',
      'a pinch Flaky salt',
      '2–3 tbsp Lemon juice',
      '2 sprigs Lemon thyme (optional)',
    ]);
    const bake = within(table).getByText('Bake until golden.').closest('td')!;
    expect(bake).toHaveTextContent('Step 2');
    expect(bake).toHaveTextContent('180 °C');
    // A step cell is headed by Steps; its rows' headers are reached by moving along them.
    const stepsHeader = within(table).getByRole('columnheader', { name: 'Steps' });
    expect(bake).toHaveAttribute('headers', stepsHeader.id);
    const rub = within(table).getByText('Rub the butter into the flour.').closest('td')!;
    expect(rub).toHaveTextContent('5 min');
    expect(screen.queryByRole('region', { name: 'Ingredients' })).not.toBeInTheDocument();

    menu = await openMenu('More actions');
    fireEvent.click(menu.getByRole('menuitem', { name: 'Show as a list' }));
    expect(await screen.findByRole('region', { name: 'Ingredients' })).toBeInTheDocument();
    expect(router.state.location.search).toBe('');
  });

  it('shows the scaled amounts and flags, as the list does', async () => {
    const fetchMock = stubView((url) =>
      url.searchParams.get('factor') === '1.25' ? scaledBiscuits() : biscuits(),
    );
    renderApp('/recipes/r1?view=chart&factor=1.25');

    const table = await screen.findByRole('table');
    expect(viewRequests(fetchMock).at(-1)?.get('factor')).toBe('1.25');
    expect(within(table).getByText('2½ eggs').closest('th')).toHaveTextContent(
      'Not a whole number',
    );
    expect(within(table).getByText('Bake until golden.').closest('td')).toHaveTextContent(
      'Check times, heat and any amounts in this step',
    );
  });

  it('opens a sub-recipe row into its own ingredients and steps', async () => {
    stubView(() => withCurd());
    renderApp('/recipes/r1?view=chart');

    const table = await screen.findByRole('table');
    expect(within(table).queryByText('Egg yolk')).not.toBeInTheDocument();
    const open = within(table).getByRole('button', { name: 'Show steps of Lemon curd' });
    expect(open).toHaveAttribute('aria-expanded', 'false');

    fireEvent.click(open);

    const rows = within(table)
      .getAllByRole('rowheader')
      .map((row) => row.textContent);
    expect(rows.slice(0, 4)).toEqual([
      '250 g Spelt flour',
      expect.stringContaining('Lemon curd'),
      '2 Egg yolk',
      '50 ml Lemon juice',
    ]);
    const whisk = within(table).getByText('Whisk over simmering water until thick.').closest('td')!;
    expect(whisk).toHaveTextContent('Lemon curd, step 1');
    const spoon = within(table).getByText('Spoon on the curd.').closest('td')!;
    // The last step spans the flour's work and the whole curd: four rows.
    expect(spoon).toHaveAttribute('rowspan', '4');

    fireEvent.click(within(table).getByRole('button', { name: 'Hide steps of Lemon curd' }));
    expect(within(table).queryByText('Egg yolk')).not.toBeInTheDocument();
  });

  it('names a counted line as the list does: its plural, and a portion by its own count', async () => {
    const base = biscuits();
    // Three eggs: step 1 takes two, step 2 the last one. The backend names each as its count reads.
    stubView(() => ({
      ...base,
      lines: [
        line({ id: 'egg', name: 'Egg', display_name: 'eggs', text: '3', item_size: 'l' }),
        line({
          id: 'grams',
          name: 'Egg',
          display_name: 'egg',
          text: '300 g',
          translation: {
            count: 5,
            count_text: '5',
            item_size: 'l',
            display_name: 'eggs',
            weight_text: '300 g',
          },
        }),
      ],
      steps: [
        {
          ...base.steps[0]!,
          input_line_ids: ['egg', 'grams'],
          portions: {
            egg: {
              kind: 'amount',
              value: 2,
              text: '2',
              display_name: 'eggs',
              amount_text: null,
              weight_text: null,
            },
          },
        },
        {
          ...base.steps[1]!,
          input_line_ids: ['egg'],
          portions: {
            egg: {
              kind: 'amount',
              value: 1,
              text: '1',
              display_name: 'egg',
              amount_text: null,
              weight_text: null,
            },
          },
        },
      ],
    }));
    renderApp('/recipes/r1?view=chart');

    const table = await screen.findByRole('table');
    const rows = within(table)
      .getAllByRole('rowheader')
      .map((row) => row.textContent);
    expect(rows[0]).toContain('3 large eggs');
    // The translated line names its own count: five eggs, not "egg" from the 300 g.
    expect(rows).toContain('≈ 5 large eggs (300 g)');
    // Step 2's own row for the egg it takes: "1 egg", not "1 eggs".
    expect(rows).toContain('1 egg');
  });

  it('shows what the recipe says of an egg translated for the region, on tap as the list does (#345)', async () => {
    const base = biscuits();
    stubView(() => ({
      ...base,
      lines: [
        line({
          id: 'egg',
          name: 'Egg',
          text: '3',
          weight_text: '150 g',
          item_size: 'l',
          region_tag: 'us',
          display_name: 'eggs',
          translation: {
            count: 3,
            count_text: '3',
            item_size: 'm',
            display_name: 'eggs',
            weight_text: '150 g',
          },
        }),
      ],
      steps: [{ ...base.steps[0]!, input_line_ids: ['egg'], portions: {} }],
    }));
    renderApp('/recipes/r1?view=chart');

    const table = await screen.findByRole('table');
    const [row] = within(table).getAllByRole('rowheader');
    // The kitchen's own medium eggs: no "(US)", which is the recipe's region, not theirs.
    expect(row).toHaveTextContent(/^≈ 3 medium eggs \(150 g\)$/);
    const amount = within(row!).getByRole('button', { name: '≈ 3 medium' });
    expect(amount).toHaveAccessibleDescription('Recipe says: 3 large (US) eggs');
    expect(amount).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(amount);
    expect(amount).toHaveAttribute('aria-expanded', 'true');
    expect(row).toHaveTextContent('Recipe says: 3 large (US) eggs');
    fireEvent.click(amount);
    expect(row).not.toHaveTextContent('Recipe says');
  });

  it('shows the written recipe when no step records what it uses', async () => {
    stubView(() => ({
      ...biscuits(),
      steps: biscuits().steps.map((s) => ({ ...s, input_line_ids: [], input_step_ids: [] })),
    }));
    renderApp('/recipes/r1?view=chart');

    expect(await screen.findByText(/no chart: here is the written recipe/)).toBeInTheDocument();
    expect(screen.queryByRole('table')).not.toBeInTheDocument();
    expect(screen.getByRole('region', { name: 'Method' })).toHaveTextContent('Bake until golden.');
  });
});

describe('extra yields (#257)', () => {
  // A layer cake: 2 layers in two 8″ rounds, or the same batter as 18 cupcakes.
  function cake(): RecipeView {
    return {
      ...biscuits(),
      title: 'Brown-butter cake',
      yield_quantity: 2,
      yield_unit: 'layers',
      yield_text: '2 layers',
      tin_size: '8″ round',
      extra_yields: [
        {
          quantity: 18,
          unit: 'cupcakes',
          note: null,
          tin: 'muffin tin',
          text: '18 cupcakes',
          flags: [],
        },
      ],
    };
  }
  // At 1.25×: 2 × 1.25 = 2½ layers and 18 × 1.25 = 22½ cupcakes, neither whole; both tins to check.
  function scaledCake(): RecipeView {
    const base = cake();
    return {
      ...scaledBiscuits(),
      ...{ title: base.title, tin_size: base.tin_size },
      yield_quantity: 2.5,
      yield_unit: 'layers',
      yield_text: '2½ layers',
      flags: ['tin_size'],
      extra_yields: [
        {
          ...base.extra_yields[0]!,
          quantity: 22.5,
          text: '22½ cupcakes',
          flags: ['fractional_count', 'tin_size'],
        },
      ],
    };
  }

  it('reads every yield in one line, each with its tin, and no separate tin', async () => {
    stubView(() => cake());
    renderApp('/recipes/r1');
    const makes = (await screen.findByText('Makes')).nextSibling;
    expect(makes).toHaveTextContent('2 layers (8″ round) · or 18 cupcakes (muffin tin)');
    expect(screen.queryByText('Tin')).not.toBeInTheDocument();
  });

  it('flags each scaled yield on its own', async () => {
    stubView((url) => (url.searchParams.get('factor') === '1.25' ? scaledCake() : cake()));
    renderApp('/recipes/r1?factor=1.25');
    await screen.findByText(/22½ cupcakes/);
    const [layers, cupcakes] = [...document.querySelectorAll('.yields > .yield')];
    expect(layers).toHaveTextContent('2½ layers (8″ round)');
    expect(layers).toHaveTextContent('Check the tin size for the new amount');
    expect(layers).not.toHaveTextContent('Not a whole number');
    expect(cupcakes).toHaveTextContent('or 22½ cupcakes (muffin tin)');
    expect(cupcakes).toHaveTextContent('Not a whole number');
    expect(cupcakes).toHaveTextContent('Check the tin size for the new amount');
  });

  it('scales to a target in any yield, kept in the URL', async () => {
    const fetchMock = stubView((url) =>
      url.searchParams.get('yield_amount') === '36' &&
      url.searchParams.get('yield_unit') === 'cupcakes'
        ? { ...cake(), factor: 2, yield_text: '4 layers' }
        : cake(),
    );
    renderApp('/recipes/r1');

    await pick('Scale', 'To a yield…');
    const unit = screen.getByRole('combobox', { name: 'Yield unit' });
    expect(
      within(unit)
        .getAllByRole('option')
        .map((o) => o.textContent),
    ).toEqual(['layers', 'cupcakes']);
    fireEvent.change(unit, { target: { value: '1' } });
    const makes = screen.getByRole('textbox', { name: /Makes/ });
    expect(makes).toHaveValue('18'); // the same batch in cupcakes: nothing changes yet
    fireEvent.change(makes, { target: { value: '36' } });

    expect(
      await screen.findByRole('button', { name: 'Scale: to 36 cupcakes' }),
    ).toBeInTheDocument();
    // The button is named from what was typed, before the request for it goes out: wait for that request.
    await waitFor(() => expect(viewRequests(fetchMock).at(-1)?.get('yield_amount')).toBe('36'));
    expect(viewRequests(fetchMock).at(-1)?.get('yield_unit')).toBe('cupcakes');
    const menu = await openMenu('More actions');
    expect(menu.getByRole('menuitem', { name: 'Shopping list for this recipe' })).toHaveAttribute(
      'href',
      '/recipes/r1/shopping-list?yield=36&yield_unit=cupcakes',
    );
  });

  it('adds no extra-yield target to the list once it is refused, as the list would refuse it too', async () => {
    stubApi(
      withoutVariants((url) =>
        url.searchParams.get('yield_unit') === 'cupcakes'
          ? [422, { detail: 'too far off' }]
          : [200, cake()],
      ),
    );
    renderApp('/recipes/r1?yield=99999&yield_unit=cupcakes');
    expect(await screen.findByText(/cannot be scaled that way/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Add to list' })).not.toBeInTheDocument();
  });

  it('shows a sub-recipe’s extra yields when it is opened in place', async () => {
    const sub: SubRecipeView = subRecipeView({
      id: 'r-cream',
      title: 'Vanilla buttercream',
      factor: 0.5,
      factor_text: '½×',
      yield_text: '3 cups',
      extra_yields: [
        {
          quantity: 15,
          unit: 'cupcakes',
          note: 'to frost',
          tin: null,
          text: '15 cupcakes',
          flags: [],
        },
      ],
    });
    stubView(() => ({
      ...biscuits(),
      lines: [
        line({
          id: 'cream',
          name: 'Vanilla buttercream',
          text: '3 cups',
          ingredient_id: null,
          sub_recipe_id: 'r-cream',
          sub_recipe: sub,
        }),
      ],
    }));
    renderApp('/recipes/r1');
    fireEvent.click(await screen.findByRole('button', { name: 'Show Vanilla buttercream' }));
    expect(screen.getByText('or 15 cupcakes (to frost)')).toBeInTheDocument();
  });

  it('opens at a target in an extra yield bookmarked in the URL', async () => {
    stubView(() => cake());
    renderApp('/recipes/r1?yield=36&yield_unit=cupcakes');
    expect(
      await screen.findByRole('button', { name: 'Scale: to 36 cupcakes' }),
    ).toBeInTheDocument();
    await pick('Scale', 'To a yield…');
    expect(screen.getByRole('combobox', { name: 'Yield unit' })).toHaveDisplayValue('cupcakes');
  });
});

describe('a recipe in Hebrew (#386)', () => {
  /** An invented cake: "250 g flour, sifted", under "for the dough", with one step. */
  const hebrew = (): RecipeView =>
    recipeView({
      id: 'r1',
      title: 'עוגת דבש',
      description: 'עוגה רכה.',
      notes: 'להגיש חם.',
      aliases: ['עוגת הבית', 'Honey cake'],
      tags: [tagOut({ id: 't1', name: 'חגים', kind: 'occasion' })],
      lines: [
        line({
          id: 'flour',
          name: 'קמח',
          text: '250 g',
          prep_note: 'מנופה',
          group_label: 'לבצק',
        }),
      ],
      steps: [
        stepView({
          id: 's1',
          text: 'לערבב 250 g קמח.',
          duration_s: 300,
          input_line_ids: ['flour'],
          portions: {
            flour: {
              kind: 'amount',
              value: 100,
              text: '100 g',
              amount_text: null,
              weight_text: null,
              display_name: null,
            },
          },
        }),
      ],
    });

  it('lets each piece of the cook’s text say which way it reads', async () => {
    stubView(hebrew);
    renderApp('/recipes/r1');
    expect(await screen.findByRole('heading', { level: 1 })).toHaveAttribute('dir', 'auto');
    for (const text of ['עוגה רכה.', 'להגיש חם.', 'לבצק'])
      expect(screen.getByText(text)).toHaveAttribute('dir', 'auto');
    expect(screen.getByText('לערבב 250 g קמח.').closest('li')).toHaveAttribute('dir', 'auto');
    expect(screen.getByText('חגים').tagName).toBe('BDI');
  });

  it('keeps an amount apart from the name, so the name alone sets the line’s direction', async () => {
    stubView(hebrew);
    renderApp('/recipes/r1');
    const amount = await screen.findByText('250 g');
    expect(amount.tagName).toBe('BDI');
    expect(amount.closest('.line-main')).toHaveAttribute('dir', 'auto');
    expect(amount.closest('.line-main')).toHaveTextContent('250 g קמח, מנופה');
    expect(screen.getByText('5 min').tagName).toBe('BDI');
  });

  it('sets names apart in the English around them', async () => {
    stubView(hebrew);
    renderApp('/recipes/r1');
    expect(
      await screen.findByText('Also known as: \u2068עוגת הבית\u2069, Honey cake'),
    ).toBeVisible();
    expect(screen.getByText('100 g \u2068קמח\u2069')).toHaveAttribute('dir', 'ltr');
  });
});
