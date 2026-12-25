import { act, fireEvent, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { sayLate } from './lateNotice';
import { fakeApi } from './test/fakeApi';
import { renderApp } from './test/render';

/** The form for a new recipe, with these said over it. */
async function newRecipeWith(...messages: string[]) {
  fakeApi({ 'GET /api/units': () => [200, []] });
  const app = renderApp('/recipes/new');
  const title = await screen.findByLabelText('Title');
  act(() => messages.forEach(sayLate));
  return { ...app, title };
}

const said = () => screen.queryAllByRole('alert').map((alert) => alert.textContent);

describe('what ended after the cook left its page (#457)', () => {
  it('keeps every message, each until it is dismissed', async () => {
    await newRecipeWith('Test tart: not deleted.', 'Deleted Test soda bread.');
    expect(said()).toEqual(['Test tart: not deleted.', 'Deleted Test soda bread.']);

    fireEvent.click(screen.getByRole('button', { name: 'Dismiss: Deleted Test soda bread.' }));
    expect(said()).toEqual(['Test tart: not deleted.']);
    fireEvent.click(screen.getByRole('button', { name: 'Dismiss: Test tart: not deleted.' }));
    expect(said()).toEqual([]);
  });

  it('lets them all go when another page is opened, and not when this one’s address changes', async () => {
    const { router } = await newRecipeWith('Test tart: not deleted.', 'Deleted Test soda bread.');
    await act(() => router.navigate('/recipes/new?from=somewhere'));
    expect(said()).toHaveLength(2);
    await act(() => router.navigate('/shopping-list'));
    expect(said()).toEqual([]);
  });

  it('gives the keyboard back to what was being typed in', async () => {
    const { title } = await newRecipeWith('Deleted Test soda bread.');
    title.focus();
    const dismiss = screen.getByRole('button', { name: /^Dismiss/ });
    act(() => dismiss.focus());
    fireEvent.click(dismiss);
    expect(title).toHaveFocus();
  });
});
