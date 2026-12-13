import { screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { RecipeSummaryOut } from '../api/generated/recipeasy.schemas';
import { renderApp, stubFetch } from '../test/render';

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

describe('recipe list', () => {
  it('lists each recipe as a link to its view, with its times', async () => {
    stubFetch(200, [
      summary({ id: 'a', title: 'Fig galette', work_time_s: 1200, total_time_s: 5400 }),
      summary({ id: 'b', title: 'Quince tart' }),
    ]);
    renderApp('/');

    const items = await screen.findAllByRole('listitem');
    expect(items).toHaveLength(2);
    const galette = within(items[0]!).getByRole('link');
    expect(galette).toHaveAttribute('href', '/recipes/a');
    expect(galette).toHaveTextContent('Fig galette');
    expect(galette).toHaveTextContent('Work 20 min · Total 1 h 30 min');
    // No times recorded: none shown, not "0 min".
    expect(within(items[1]!).getByRole('link')).toHaveTextContent(/^Quince tart$/);
  });

  it('says so when there are no recipes', async () => {
    stubFetch(200, []);
    renderApp('/');
    expect(await screen.findByText('No recipes yet.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'New recipe' })).toHaveAttribute(
      'href',
      '/recipes/new',
    );
  });

  it('reports a failed request', async () => {
    stubFetch(502, { detail: 'Bad Gateway' });
    renderApp('/');
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load recipes');
  });
});
