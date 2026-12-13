import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { renderApp, stubFetch } from './test/render';

describe('routes', () => {
  it('shows the home page at /', async () => {
    stubFetch(200, { status: 'ok' });
    renderApp('/');
    expect(await screen.findByRole('heading', { level: 1, name: 'Recipeasy' })).toBeInTheDocument();
  });

  it('shows a not-found page with a link home for an unknown path', async () => {
    stubFetch(200, { status: 'ok' });
    renderApp('/no/such/page');
    expect(await screen.findByRole('heading', { name: 'Page not found' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Back to the start' })).toHaveAttribute('href', '/');
  });
});
