import { fireEvent, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { renderApp, stubFetch } from './test/render';

describe('routes', () => {
  it('shows the recipe list at /', async () => {
    stubFetch(200, []);
    renderApp('/');
    expect(await screen.findByRole('heading', { level: 1, name: 'Recipes' })).toBeInTheDocument();
  });

  it('shows a not-found page with a way on to the recipes and to Search for an unknown path', async () => {
    stubFetch(200, []);
    renderApp('/no/such/page');
    expect(await screen.findByRole('heading', { name: 'Page not found' })).toBeInTheDocument();
    const main = within(screen.getByRole('main'));
    expect(main.getByRole('link', { name: 'All recipes' })).toHaveAttribute('href', '/');
    expect(main.getByRole('link', { name: 'Search' })).toHaveAttribute('href', '/search');
  });
});

describe('the skip link (#391)', () => {
  it('is the first thing the keyboard reaches, and moves the focus into the page', async () => {
    stubFetch(200, []);
    renderApp('/search');
    await screen.findByRole('heading', { level: 1, name: 'Search' });
    const skip = screen.getByRole('link', { name: 'Skip to content' });
    // First in the document of all that takes the focus: before the header and its links.
    expect(document.querySelector('a[href], button, input, select, textarea, [tabindex]')).toBe(
      skip,
    );

    fireEvent.click(skip);
    const main = screen.getByRole('main');
    expect(main).toHaveFocus();
    // Focus landed there for the next Tab only: the address stays as it was,
    expect(window.location.hash).toBe('');
    // and once the focus moves on, a click on the page's text no longer takes it.
    fireEvent.blur(main);
    expect(main).not.toHaveAttribute('tabindex');
  });
});
