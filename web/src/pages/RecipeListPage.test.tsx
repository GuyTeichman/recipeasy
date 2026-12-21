import { fireEvent, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { RecipeSummaryOut, VariantListEntryOut } from '../api/generated/recipeasy.schemas';
import { renderApp, stubApi, stubFetch } from '../test/render';

function summary(fields: Partial<RecipeSummaryOut>): RecipeSummaryOut {
  return {
    id: 'r1',
    title: 'Quince tart',
    description: null,
    yield_quantity: null,
    yield_unit: null,
    yield_label: null,
    extra_yields: [],
    aliases: [],
    work_time_s: null,
    total_time_s: null,
    complexity: null,
    tin_size: null,
    servings_low: null,
    servings_high: null,
    measured_weight_g: null,
    region: null,
    region_inferred: false,
    photo_url: null,
    tags: [],
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    ...fields,
  };
}

function variantEntry(fields: Partial<VariantListEntryOut>): VariantListEntryOut {
  return {
    id: 'v1',
    recipe_id: 'r1',
    name: 'Pear tart',
    base_title: 'Quince tart',
    work_time_s: null,
    total_time_s: null,
    complexity: null,
    problem: null,
    photo_url: null,
    tags: [],
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    ...fields,
  };
}

/** Answer the recipe list and the variant list (#283); every other request is a 404. */
function stubLists(recipes: RecipeSummaryOut[], variants: VariantListEntryOut[] = []) {
  return stubApi((url) =>
    url.pathname === '/api/recipes'
      ? [200, recipes]
      : url.pathname === '/api/variants'
        ? [200, variants]
        : [404, { detail: 'not found' }],
  );
}

// The List view (#283), chosen in the address: Shelves is the default since #285.
describe('recipe list', () => {
  it('lists each recipe as a link to its view, with its times', async () => {
    stubLists([
      summary({ id: 'a', title: 'Fig galette', work_time_s: 1200, total_time_s: 5400 }),
      summary({ id: 'b', title: 'Quince tart' }),
    ]);
    renderApp('/?view=list');

    const items = await screen.findAllByRole('listitem');
    expect(items).toHaveLength(2);
    const galette = within(items[0]!).getByRole('link');
    expect(galette).toHaveAttribute('href', '/recipes/a');
    expect(galette).toHaveTextContent('Fig galette');
    expect(galette).toHaveTextContent('Work 20 min · Total 1 h 30 min');
    // No times recorded: none shown, not "0 min".
    expect(within(items[1]!).getByRole('link')).toHaveTextContent(/^Quince tart$/);
  });

  it("shows a recipe's other names under its title (#268)", async () => {
    stubLists([
      summary({
        id: 'a',
        title: 'Vegan chocolate cake',
        aliases: ['Depression cake', 'Wacky cake'],
      }),
    ]);
    renderApp('/?view=list');
    const link = (await screen.findAllByRole('listitem'))[0]!;
    expect(within(link).getByRole('link')).toHaveTextContent(
      /^Vegan chocolate cakeAlso known as Depression cake, Wacky cake$/,
    );
  });

  it('shows the photo as a thumbnail, and the placeholder for a recipe without one', async () => {
    stubLists([
      summary({ id: 'a', title: 'Fig galette', photo_url: '/api/recipes/a/photo?v=abc' }),
      summary({ id: 'b', title: 'Quince tart' }),
    ]);
    renderApp('/?view=list');

    const items = await screen.findAllByRole('listitem');
    const thumbnail = items[0]!.querySelector('img');
    expect(thumbnail).toHaveAttribute('src', '/api/recipes/a/photo?v=abc');
    // Beside the title in the same link, the thumbnail adds nothing a screen reader needs.
    expect(thumbnail).toHaveAttribute('alt', '');
    expect(within(items[0]!).getByRole('link')).toHaveAccessibleName('Fig galette');
    // Fixed dimensions reserve its box before it loads.
    expect(thumbnail).toHaveAttribute('width');
    expect(thumbnail).toHaveAttribute('height');
    expect(items[0]!.querySelector('.photo-placeholder')).toBeNull();
    expect(items[1]!.querySelector('img')).toBeNull();
    expect(items[1]!.querySelector('.photo-placeholder')).not.toBeNull();
  });

  it('falls back to the placeholder when the photo fails to load', async () => {
    stubLists([summary({ id: 'a', photo_url: '/api/recipes/a/photo?v=gone' })]);
    renderApp('/?view=list');

    const [item] = await screen.findAllByRole('listitem');
    fireEvent.error(item!.querySelector('img')!);

    expect(item!.querySelector('img')).toBeNull();
    expect(item!.querySelector('.photo-placeholder')).not.toBeNull();
  });

  it('says so when there are no recipes', async () => {
    stubLists([]);
    renderApp('/?view=list');
    expect(await screen.findByText('No recipes yet.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'New recipe' })).toHaveAttribute(
      'href',
      '/recipes/new',
    );
  });

  it('lists each variant beside the recipes, by its own name, linking to its page (#283)', async () => {
    stubLists(
      [
        summary({ id: 'a', title: 'Fig galette' }),
        summary({ id: 'b', title: 'Vanilla ice cream', work_time_s: 1200 }),
      ],
      [
        variantEntry({
          id: 'p',
          recipe_id: 'b',
          name: 'Pandan ice cream',
          base_title: 'Vanilla ice cream',
          work_time_s: 1800,
        }),
      ],
    );
    renderApp('/?view=list');

    const items = await screen.findAllByRole('listitem');
    // Sorted with the recipes by name: Fig, Pandan, Vanilla, not grouped under its base.
    expect(items.map((item) => item.querySelector('.recipe-card-title')?.textContent)).toEqual([
      'Fig galette',
      'Pandan ice cream',
      'Vanilla ice cream',
    ]);
    const pandan = within(items[1]!).getByRole('link');
    expect(pandan).toHaveAttribute('href', '/recipes/b/variants/p');
    // Its own name, the base it varies, and its own times as resolved (the patch's 30 min, not 20).
    expect(pandan).toHaveTextContent(/^Pandan ice creamVariant of Vanilla ice creamWork 30 min$/);
    expect(within(items[1]!).getByText('Variant of Vanilla ice cream')).toHaveClass('muted');
  });

  it("shows a variant's photo: its own, or the base's the server gives in its place", async () => {
    stubLists(
      [summary({ id: 'b', title: 'Vanilla ice cream' })],
      [variantEntry({ id: 'p', recipe_id: 'b', photo_url: '/api/recipes/b/photo?v=base' })],
    );
    renderApp('/?view=list');

    const items = await screen.findAllByRole('listitem');
    expect(items[0]!.querySelector('img')).toHaveAttribute('src', '/api/recipes/b/photo?v=base');
  });

  it('still lists the recipes when the variants cannot be loaded, and says so', async () => {
    stubApi((url) =>
      url.pathname === '/api/recipes'
        ? [200, [summary({ id: 'a', title: 'Fig galette' })]]
        : [502, { detail: 'Bad Gateway' }],
    );
    renderApp('/?view=list');

    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load the variants');
    expect(screen.getAllByRole('listitem')).toHaveLength(1);
  });

  it('reports a failed request', async () => {
    stubFetch(502, { detail: 'Bad Gateway' });
    renderApp('/?view=list');
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load recipes');
  });
});
