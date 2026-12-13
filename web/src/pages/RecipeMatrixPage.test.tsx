import { fireEvent, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { RecipeSummaryOut, TagOut } from '../api/generated/recipeasy.schemas';
import { renderApp, stubFetch } from '../test/render';

const LAYER: TagOut = { id: 't-layer', name: 'Multi-layer cake', kind: 'type' };
const FRENCH: TagOut = { id: 't-french', name: 'French', kind: 'cuisine' };
const SOUP: TagOut = { id: 't-soup', name: 'Soup', kind: 'type' };

function summary(fields: Partial<RecipeSummaryOut>): RecipeSummaryOut {
  return {
    id: 'r1',
    title: 'Quince tart',
    description: null,
    yield_quantity: null,
    yield_unit: null,
    yield_label: null,
    work_time_s: null,
    total_time_s: null,
    complexity: null,
    tin_size: null,
    photo_url: null,
    tags: [],
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    ...fields,
  };
}

const RECIPES = [
  summary({
    id: 'cookies',
    title: 'Oat cookies',
    complexity: 2,
    work_time_s: 900,
    total_time_s: 1500,
  }),
  summary({
    id: 'opera',
    title: 'Hazelnut opera cake',
    complexity: 9,
    work_time_s: 2 * 3600,
    total_time_s: 5 * 3600,
    tags: [LAYER, FRENCH],
  }),
  summary({
    id: 'sponge',
    title: 'Lemon sponge',
    complexity: 4,
    total_time_s: 3600,
    tags: [LAYER],
  }),
  summary({ id: 'soup', title: 'Leek soup', total_time_s: 1800, tags: [SOUP] }),
];

/** The grid cell for a duration row and complexity column, found by their header text. */
function cell(rowLabel: string, column: number): HTMLElement {
  const row = screen.getByRole('rowheader', { name: rowLabel }).closest('tr')!;
  return within(row).getAllByRole('cell')[column]!;
}

describe('recipe matrix', () => {
  it('places each recipe by total time and complexity, linking to it', async () => {
    stubFetch(200, RECIPES);
    renderApp('/matrix');

    const table = await screen.findByRole('table', { name: /complexity.*total time/i });
    expect(
      within(table)
        .getAllByRole('columnheader')
        .map((th) => th.textContent),
    ).toEqual(['Total time', '1–2', '3–4', '5–6', '7–8', '9–10']);
    const cookies = within(cell('≤ 30 min', 0)).getByRole('link');
    expect(cookies).toHaveAttribute('href', '/recipes/cookies');
    expect(cookies).toHaveAccessibleName('Oat cookies, complexity 2, total 25 min');
    // Said once: a title attribute would repeat the details as the description.
    expect(cookies).not.toHaveAttribute('title');
    expect(within(cell('30 min – 1 h', 1)).getByRole('link')).toHaveAccessibleName(
      'Lemon sponge, complexity 4, total 1 h',
    );
    expect(within(cell('4 – 12 h', 4)).getByRole('link')).toHaveAttribute('href', '/recipes/opera');
    expect(within(table).getAllByRole('link')).toHaveLength(3);
  });

  it('lists recipes it cannot place, saying what is missing', async () => {
    stubFetch(200, RECIPES);
    renderApp('/matrix');

    const area = await screen.findByRole('region', { name: 'Not rated or no time' });
    const items = within(area).getAllByRole('listitem');
    expect(items).toHaveLength(1);
    expect(within(items[0]!).getByRole('link', { name: 'Leek soup' })).toHaveAttribute(
      'href',
      '/recipes/soup',
    );
    expect(items[0]).toHaveTextContent('No complexity');
  });

  it('switches the duration axis to work time', async () => {
    stubFetch(200, RECIPES);
    renderApp('/matrix');

    fireEvent.click(await screen.findByRole('radio', { name: 'Work time' }));

    expect(screen.getByRole('table', { name: /complexity.*work time/i })).toBeInTheDocument();
    expect(within(cell('1 – 2 h', 4)).getByRole('link')).toHaveAccessibleName(
      'Hazelnut opera cake, complexity 9, work 2 h',
    );
    // The sponge has no work time, so it moves to the unplaced list.
    const area = screen.getByRole('region', { name: 'Not rated or no time' });
    expect(within(area).getByRole('link', { name: 'Lemon sponge' })).toBeInTheDocument();
    expect(area).toHaveTextContent('No work time');
  });

  it('shows only recipes with every chosen tag', async () => {
    stubFetch(200, RECIPES);
    renderApp('/matrix');

    fireEvent.click(await screen.findByRole('checkbox', { name: 'Multi-layer cake' }));
    let table = screen.getByRole('table');
    expect(
      within(table)
        .getAllByRole('link')
        .map((a) => a.getAttribute('href')),
    ).toEqual(['/recipes/sponge', '/recipes/opera']);
    expect(screen.queryByRole('region', { name: 'Not rated or no time' })).not.toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent('2 of 4 recipes');

    fireEvent.click(screen.getByRole('checkbox', { name: 'French' }));
    table = screen.getByRole('table');
    expect(
      within(table)
        .getAllByRole('link')
        .map((a) => a.getAttribute('href')),
    ).toEqual(['/recipes/opera']);

    fireEvent.click(screen.getByRole('button', { name: 'Clear tags' }));
    expect(screen.getByRole('status')).toHaveTextContent('4 recipes');
  });

  it('reads chosen tags and the time axis from the address', async () => {
    stubFetch(200, RECIPES);
    renderApp('/matrix?time=work&tag=t-french');

    expect(await screen.findByRole('radio', { name: 'Work time' })).toBeChecked();
    expect(screen.getByRole('checkbox', { name: 'French' })).toBeChecked();
    expect(within(screen.getByRole('table')).getAllByRole('link')).toHaveLength(1);
  });

  it('says so when no recipe has every chosen tag', async () => {
    stubFetch(200, RECIPES);
    renderApp('/matrix?tag=t-soup&tag=t-layer');
    expect(await screen.findByText('No recipes have all the chosen tags.')).toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent('0 of 4 recipes');
  });

  it('ignores a tag in the address that no recipe has', async () => {
    stubFetch(200, RECIPES);
    renderApp('/matrix?tag=t-gone');

    // A deleted or mistyped tag would otherwise empty the matrix with nothing on screen to explain it.
    await screen.findByRole('table');
    expect(screen.getByRole('status')).toHaveTextContent(/^4 recipes$/);
    expect(within(screen.getByRole('table')).getAllByRole('link')).toHaveLength(3);
    expect(screen.queryByRole('button', { name: 'Clear tags' })).not.toBeInTheDocument();
  });

  it('keeps the known tags in the address and drops the unknown one', async () => {
    stubFetch(200, RECIPES);
    renderApp('/matrix?tag=t-gone&tag=t-french');

    await screen.findByRole('table');
    expect(screen.getByRole('status')).toHaveTextContent('1 of 4 recipes');
    expect(screen.getByRole('checkbox', { name: 'French' })).toBeChecked();
    expect(
      within(screen.getByRole('table'))
        .getAllByRole('link')
        .map((a) => a.getAttribute('href')),
    ).toEqual(['/recipes/opera']);
  });

  it('reports a failed request', async () => {
    stubFetch(502, { detail: 'Bad Gateway' });
    renderApp('/matrix');
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load recipes');
  });

  it('is linked from the recipe list', async () => {
    stubFetch(200, []);
    renderApp('/');
    expect(await screen.findByRole('link', { name: 'Recipe matrix' })).toHaveAttribute(
      'href',
      '/matrix',
    );
  });
});
