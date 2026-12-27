import { fireEvent, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { RecipeSummaryOut, TagNodeOut, TagOut } from '../api/generated/recipeasy.schemas';
import { renderApp, stubApi, stubFetch } from '../test/render';
import { recipeSummary, tagOut } from '../test/builders';

const LAYER: TagOut = tagOut({ id: 't-layer', name: 'Multi-layer cake', kind: 'type' });
const FRENCH: TagOut = tagOut({ id: 't-french', name: 'French', kind: 'cuisine' });
const SOUP: TagOut = tagOut({ id: 't-soup', name: 'Soup', kind: 'type' });

function summary(fields: Partial<RecipeSummaryOut>): RecipeSummaryOut {
  return recipeSummary({
    id: 'r1',
    title: 'Quince tart',
    ...fields,
  });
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

/** The scatter plot, found by its accessible name. */
function plot(name: RegExp = /scatter plot/i): HTMLElement {
  return screen.getByRole('group', { name });
}

/** Where each plotted point links, in tab order (left to right along the time axis). */
function plottedHrefs(): (string | null)[] {
  return within(plot())
    .getAllByRole('link')
    .map((a) => a.getAttribute('href'));
}

describe('recipe matrix', () => {
  it('plots each recipe by total time and complexity, linking to it', async () => {
    stubFetch(200, RECIPES);
    renderApp('/matrix');

    const chart = await screen.findByRole('group', { name: /scatter plot.*total time/i });
    // Left to right: 25 min, 1 h, 5 h.
    expect(plottedHrefs()).toEqual(['/recipes/cookies', '/recipes/sponge', '/recipes/opera']);
    const cookies = within(chart).getAllByRole('link')[0]!;
    expect(cookies).toHaveAccessibleName('Oat cookies, complexity 2, total 25 min');
    // Said once: a title attribute would repeat the details as the description.
    expect(cookies).not.toHaveAttribute('title');
    expect(within(chart).getAllByRole('link')[2]).toHaveAccessibleName(
      'Hazelnut opera cake, complexity 9, total 5 h',
    );
    // Each point is labelled with its title on the chart.
    expect(chart).toHaveTextContent('Oat cookies');
  });

  it('shows the full title and exact values when a point is focused', async () => {
    stubFetch(200, RECIPES);
    renderApp('/matrix');

    await screen.findByRole('group', { name: /scatter plot/i });
    fireEvent.focus(within(plot()).getAllByRole('link')[2]!);
    expect(screen.getByText('5 h total · complexity 9')).toBeInTheDocument();
    expect(screen.getAllByText('Hazelnut opera cake').length).toBeGreaterThan(0);
  });

  it('keeps a focused point’s tooltip while the mouse passes over another', async () => {
    stubFetch(200, RECIPES);
    renderApp('/matrix');

    await screen.findByRole('group', { name: /scatter plot/i });
    const [cookies, , opera] = within(plot()).getAllByRole('link');
    fireEvent.focus(opera!);
    fireEvent.mouseEnter(cookies!);
    expect(screen.getByText('25 min total · complexity 2')).toBeInTheDocument();
    fireEvent.mouseLeave(cookies!);
    // The keyboard user's point is still the one described.
    expect(screen.getByText('5 h total · complexity 9')).toBeInTheDocument();
  });

  it('makes each dot a link to its recipe too, drawn on top and out of the tab order', async () => {
    stubFetch(200, RECIPES);
    const { container } = renderApp('/matrix');

    await screen.findByRole('group', { name: /scatter plot/i });
    // On top of every label, so a tap on a dot always opens that dot's recipe.
    const dots = [...container.querySelectorAll('.scatter-dots a')];
    expect(dots.map((a) => a.getAttribute('href'))).toEqual([
      '/recipes/cookies',
      '/recipes/sponge',
      '/recipes/opera',
    ]);
    for (const dot of dots) expect(dot).toHaveAttribute('tabindex', '-1');
    // The labelled links stay the keyboard path, one per recipe.
    expect(within(plot()).getAllByRole('link')).toHaveLength(3);
  });

  it('labels both open-ended edges of the time axis', async () => {
    stubFetch(200, RECIPES);
    renderApp('/matrix');

    await screen.findByRole('group', { name: /scatter plot/i });
    expect(within(plot()).getByText('≤10 min')).toBeInTheDocument();
    expect(within(plot()).getByText('12 h+')).toBeInTheDocument();
  });

  it('has a table view of the plotted recipes, by complexity', async () => {
    stubFetch(200, RECIPES);
    renderApp('/matrix');

    await screen.findByRole('group', { name: /scatter plot/i });
    const table = screen.getByRole('table', { name: /plotted recipes/i });
    const rows = within(table).getAllByRole('row').slice(1);
    expect(rows.map((row) => row.textContent)).toEqual([
      'Oat cookies225 min',
      'Lemon sponge41 h',
      'Hazelnut opera cake95 h',
    ]);
    expect(within(rows[0]!).getByRole('link')).toHaveAttribute('href', '/recipes/cookies');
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

    const chart = plot(/scatter plot.*work time/i);
    expect(
      within(chart)
        .getAllByRole('link')
        .map((a) => a.getAttribute('href')),
    ).toEqual(['/recipes/cookies', '/recipes/opera']);
    expect(within(chart).getAllByRole('link')[1]).toHaveAccessibleName(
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
    expect(plottedHrefs()).toEqual(['/recipes/sponge', '/recipes/opera']);
    expect(screen.queryByRole('region', { name: 'Not rated or no time' })).not.toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent('2 of 4 recipes');

    fireEvent.click(screen.getByRole('checkbox', { name: 'French' }));
    expect(plottedHrefs()).toEqual(['/recipes/opera']);

    fireEvent.click(screen.getByRole('button', { name: 'Clear tags' }));
    expect(screen.getByRole('status')).toHaveTextContent('4 recipes');
  });

  it('counts one recipe as one recipe (#388)', async () => {
    stubFetch(200, [RECIPES[0]]);
    renderApp('/matrix');
    await screen.findByRole('group', { name: /scatter plot/i });
    expect(screen.getByRole('status')).toHaveTextContent(/^1 recipe$/);
  });

  it('counts one of one recipe without a plural slip, with a tag chosen (#388)', async () => {
    stubFetch(200, [RECIPES[2]]);
    renderApp('/matrix?tag=t-layer');
    await screen.findByRole('group', { name: /scatter plot/i });
    expect(screen.getByRole('status')).toHaveTextContent(/^1 of 1 recipe$/);
  });

  it('reads chosen tags and the time axis from the address', async () => {
    stubFetch(200, RECIPES);
    renderApp('/matrix?time=work&tag=t-french');

    expect(await screen.findByRole('radio', { name: 'Work time' })).toBeChecked();
    expect(screen.getByRole('checkbox', { name: 'French' })).toBeChecked();
    expect(plottedHrefs()).toEqual(['/recipes/opera']);
  });

  it('says so when no recipe has every chosen tag', async () => {
    stubFetch(200, RECIPES);
    renderApp('/matrix?tag=t-soup&tag=t-layer');
    expect(await screen.findByText('No recipes have all the chosen tags.')).toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent('0 of 4 recipes');
  });

  it('draws no empty chart when none of the chosen recipes can be plotted', async () => {
    stubFetch(200, RECIPES);
    renderApp('/matrix?tag=t-soup');

    expect(
      await screen.findByText('None of these recipes has both a complexity and a total time yet.'),
    ).toBeInTheDocument();
    expect(screen.queryByRole('group', { name: /scatter plot/i })).not.toBeInTheDocument();
    const area = screen.getByRole('region', { name: 'Not rated or no time' });
    expect(within(area).getByRole('link', { name: 'Leek soup' })).toBeInTheDocument();
  });

  it('ignores a tag in the address that no recipe has', async () => {
    stubFetch(200, RECIPES);
    renderApp('/matrix?tag=t-gone');

    // A deleted or mistyped tag would otherwise empty the matrix with nothing on screen to explain it.
    await screen.findByRole('group', { name: /scatter plot/i });
    expect(screen.getByRole('status')).toHaveTextContent(/^4 recipes$/);
    expect(plottedHrefs()).toHaveLength(3);
    expect(screen.queryByRole('button', { name: 'Clear tags' })).not.toBeInTheDocument();
  });

  it('keeps the known tags in the address and drops the unknown one', async () => {
    stubFetch(200, RECIPES);
    renderApp('/matrix?tag=t-gone&tag=t-french');

    await screen.findByRole('group', { name: /scatter plot/i });
    expect(screen.getByRole('status')).toHaveTextContent('1 of 4 recipes');
    expect(screen.getByRole('checkbox', { name: 'French' })).toBeChecked();
    expect(plottedHrefs()).toEqual(['/recipes/opera']);
  });

  it('offers the tags above the ones recipes carry, and each takes in the tags under it', async () => {
    // Desserts › Multi-layer cake (the opera and the sponge carry it); Soup stands alone.
    const tags: TagNodeOut[] = [
      { id: 't-dessert', name: 'Desserts', kind: 'type', parents: [] },
      { ...LAYER, parents: ['t-dessert'] },
      { ...FRENCH, parents: [] },
      { ...SOUP, parents: [] },
    ];
    stubApi((url) => [200, url.pathname === '/api/tags' ? tags : RECIPES]);
    renderApp('/matrix');

    fireEvent.click(await screen.findByRole('checkbox', { name: 'Desserts' }));
    expect(plottedHrefs()).toEqual(['/recipes/sponge', '/recipes/opera']);
    expect(screen.getByRole('status')).toHaveTextContent('2 of 4 recipes');
  });

  it('keeps a bookmarked tag reached only through the hierarchy', async () => {
    const tags: TagNodeOut[] = [
      { id: 't-dessert', name: 'Desserts', kind: 'type', parents: [] },
      { ...LAYER, parents: ['t-dessert'] },
      { ...FRENCH, parents: [] },
      { ...SOUP, parents: [] },
    ];
    stubApi((url) => [200, url.pathname === '/api/tags' ? tags : RECIPES]);
    renderApp('/matrix?tag=t-dessert');

    expect(await screen.findByRole('checkbox', { name: 'Desserts' })).toBeChecked();
    expect(plottedHrefs()).toEqual(['/recipes/sponge', '/recipes/opera']);
  });

  it('reports a failed request', async () => {
    stubFetch(502, { detail: 'Bad Gateway' });
    renderApp('/matrix');
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load recipes');
  });

  it("is one of the Recipes page's views (#285)", async () => {
    stubFetch(200, []);
    renderApp('/');
    const views = await screen.findByRole('navigation', { name: 'View' });
    expect(within(views).getByRole('link', { name: 'Matrix' })).toHaveAttribute('href', '/matrix');
  });

  it('carries its chosen tags to the other views (#285)', async () => {
    stubFetch(200, []);
    renderApp('/matrix?tag=t-french');
    const views = await screen.findByRole('navigation', { name: 'View' });
    expect(within(views).getByRole('link', { name: 'Matrix' })).toHaveAttribute(
      'aria-current',
      'page',
    );
    expect(within(views).getByRole('link', { name: 'Shelves' })).toHaveAttribute(
      'href',
      '/?view=shelves&tag=t-french',
    );
    expect(within(views).getByRole('link', { name: 'List' })).toHaveAttribute(
      'href',
      '/?view=list&tag=t-french',
    );
  });
});
