import { act, fireEvent, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { renderApp, stubApi, withoutVariants } from './test/render';
import { recipeView } from './test/builders';

const RECIPE = '/recipes/r1';

/** The app with one invented recipe and nothing else. */
function stub() {
  return stubApi(
    withoutVariants(({ pathname }) =>
      pathname === '/api/recipes/r1/view'
        ? [200, recipeView({ id: 'r1', title: 'Invented rye crackers' })]
        : pathname.startsWith('/api/recipes/')
          ? [404, { detail: 'no recipe' }]
          : [200, []],
    ),
  );
}

const heading = (name: string) => screen.findByRole('heading', { level: 1, name });

describe('the browser tab', () => {
  it.each([
    ['/search', 'Search · Recipeasy'],
    ['/shopping-list', 'Shopping list · Recipeasy'],
    ['/imports', 'Import a recipe · Recipeasy'],
    [RECIPE, 'Invented rye crackers · Recipeasy'],
    ['/recipes/gone', 'Recipe not found · Recipeasy'],
    ['/no/such/page', 'Page not found · Recipeasy'],
  ])('names the page at %s', async (path, title) => {
    stub();
    renderApp(path);
    await waitFor(() => expect(document.title).toBe(title));
  });

  it('says only Recipeasy while a page has no name yet, and once the app is gone', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(() => new Promise(() => {})),
    );
    document.title = 'something else';
    const { unmount, router } = renderApp(RECIPE);
    expect(await screen.findByText('Loading recipe…')).toBeInTheDocument();
    expect(document.title).toBe('Recipeasy');
    await act(() => router.navigate('/search'));
    await waitFor(() => expect(document.title).toBe('Search · Recipeasy'));
    unmount();
    expect(document.title).toBe('Recipeasy');
  });
});

describe('keyboard focus when the page changes', () => {
  it('goes to the new page’s heading, also one that comes with the data', async () => {
    stub();
    const { router } = renderApp('/imports');
    await heading('Import a recipe');
    expect(document.body).toHaveFocus(); // the first page opened is left as the browser has it

    const link = screen.getByRole('link', { name: 'Search' });
    link.focus();
    fireEvent.click(link);
    expect(await heading('Search')).toHaveFocus();
    // Focusable by script only: not a stop for Tab.
    expect(await heading('Search')).toHaveAttribute('tabindex', '-1');

    await act(() => router.navigate(RECIPE));
    const title = await heading('Invented rye crackers');
    await waitFor(() => expect(title).toHaveFocus());
  });

  it('stays where it is while only the query string changes', async () => {
    stub();
    const { router } = renderApp('/search');
    await heading('Search');
    const link = screen.getByRole('link', { name: 'Ingredients' });
    link.focus();
    await act(() => router.navigate('/search?q=rye'));
    expect(link).toHaveFocus();
  });

  it('never leaves a box being typed in, nor something focused while the page loads', async () => {
    let answer: (response: Response) => void = () => {};
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) =>
        String(input).includes('/view')
          ? new Promise<Response>((resolve) => (answer = resolve))
          : Response.json([]),
      ),
    );
    const { router } = renderApp('/search');
    await heading('Search');
    await act(() => router.navigate(RECIPE));
    await screen.findByText('Loading recipe…');
    const settings = screen.getByRole('link', { name: 'Settings' });
    settings.focus();
    await act(async () =>
      answer(Response.json(recipeView({ id: 'r1', title: 'Invented rye crackers' }))),
    );
    await heading('Invented rye crackers');
    expect(settings).toHaveFocus();

    const box = document.body.appendChild(document.createElement('input'));
    box.focus();
    await act(() => router.navigate('/imports'));
    await heading('Import a recipe');
    expect(box).toHaveFocus();
    box.remove();
  });
});
