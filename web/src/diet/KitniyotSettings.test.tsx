import { QueryClient, type QueryKey } from '@tanstack/react-query';
import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import {
  getGetDerivedTagGuideQueryKey,
  getSearchRecipesQueryKey,
  getViewRecipeQueryKey,
} from '../api/generated/recipeasy';
import type { Answer } from '../test/fakeApi';
import { fakeApi } from '../test/fakeApi';
import { renderApp } from '../test/render';
import { setSession } from '../auth/session';
import { reportReachable, resetConnection } from '../offline/connection';
import { settingsRow } from '../test/settings';

const PATH = '/api/settings/kitniyot';
const EXCLUDE = /^Exclude kitniyot/;
const ALLOW = /^Allow kitniyot/;

const section = () => settingsRow('Kitniyot at Passover');

describe('the kitniyot setting (#339)', () => {
  afterEach(() => act(resetConnection));

  it('says what each choice means, and saves a change and the change back', async () => {
    let on = true;
    const calls = fakeApi({
      [`GET ${PATH}`]: () => [200, { on }],
      [`PUT ${PATH}`]: (body) => {
        on = (body as { on: boolean }).on;
        return [200, { on }];
      },
    });
    renderApp('/settings');
    const found = within(await section());
    const exclude = await found.findByRole('radio', { name: EXCLUDE });
    const allow = found.getByRole('radio', { name: ALLOW });
    expect(exclude).toBeChecked();
    expect(allow).not.toBeChecked();
    expect(exclude.closest('label')).toHaveTextContent('Ashkenazi custom');
    // Rule 7: an unrecorded fact is never taken for "no kitniyot" (#477).
    expect(exclude.closest('label')).toHaveTextContent(
      'An ingredient not yet recorded as kitniyot or not can leave the tag unknown, so the Passover filter leaves the recipe out.',
    );
    expect(allow.closest('label')).toHaveTextContent('Sephardi custom');

    fireEvent.click(allow);
    await waitFor(() => expect(allow).toBeChecked());
    await waitFor(() => expect(exclude).toBeEnabled());
    fireEvent.click(exclude);
    await waitFor(() => expect(exclude).toBeChecked());
    expect(calls.filter((call) => call.method === 'PUT')).toEqual([
      { method: 'PUT', path: PATH, body: { on: false } },
      { method: 'PUT', path: PATH, body: { on: true } },
    ]);
  });

  it('marks every recipe page, search and tag guide read before the change as out of date', async () => {
    let on = true;
    fakeApi({
      [`GET ${PATH}`]: () => [200, { on }],
      [`PUT ${PATH}`]: () => [200, { on: (on = false) }],
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const kept: QueryKey[] = [
      getViewRecipeQueryKey('r1'),
      getSearchRecipesQueryKey({ derived: ['kosher_for_passover'] }),
      getGetDerivedTagGuideQueryKey(),
    ];
    for (const key of kept) client.setQueryData(key, {});
    renderApp('/settings', client);
    const allow = await within(await section()).findByRole('radio', { name: ALLOW });
    expect(kept.map((key) => client.getQueryState(key)?.isInvalidated)).toEqual([
      false,
      false,
      false,
    ]);
    fireEvent.click(allow);
    await waitFor(() => expect(allow).toBeChecked());
    expect(kept.map((key) => client.getQueryState(key)?.isInvalidated)).toEqual([true, true, true]);
  });

  it('marks them out of date after a failure too, which may have changed every tag (#477)', async () => {
    fakeApi({
      [`GET ${PATH}`]: () => [200, { on: true }],
      [`PUT ${PATH}`]: () => [502, { detail: 'Bad gateway' }],
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const kept: QueryKey[] = [
      getViewRecipeQueryKey('r1'),
      getSearchRecipesQueryKey({ derived: ['kosher_for_passover'] }),
      getGetDerivedTagGuideQueryKey(),
    ];
    for (const key of kept) client.setQueryData(key, {});
    renderApp('/settings', client);
    const found = within(await section());
    fireEvent.click(await found.findByRole('radio', { name: ALLOW }));
    expect(await found.findByRole('alert')).toHaveTextContent(/could not save/i);
    expect(kept.map((key) => client.getQueryState(key)?.isInvalidated)).toEqual([true, true, true]);
  });

  it('shows the choice at once, says it is working, and saves a second choice made meanwhile', async () => {
    let answer: (answer: Answer) => void = () => undefined;
    const calls = fakeApi({
      [`GET ${PATH}`]: () => [200, { on: true }],
      [`PUT ${PATH}`]: () => new Promise<Answer>((resolve) => (answer = resolve)),
    });
    renderApp('/settings');
    const found = within(await section());
    const allow = await found.findByRole('radio', { name: ALLOW });
    const exclude = found.getByRole('radio', { name: EXCLUDE });
    allow.focus();
    fireEvent.click(allow);
    await waitFor(() =>
      expect(found.getByRole('status')).toHaveTextContent('Working out every recipe’s tags again…'),
    );
    // Shown as chosen while the server works, the line above saying it is not done yet.
    expect(allow).toBeChecked();
    // Not disabled, which would drop the keyboard's focus (#477).
    expect(allow).toBeEnabled();
    expect(allow).toHaveFocus();
    expect(found.getByRole('group')).not.toHaveAttribute('aria-busy');

    // A change back meanwhile is shown, and sent once the first is saved: never lost.
    fireEvent.click(exclude);
    expect(exclude).toBeChecked();
    expect(calls.filter((call) => call.method === 'PUT')).toHaveLength(1);
    answer([200, { on: false }]);
    await waitFor(() => expect(calls.filter((call) => call.method === 'PUT')).toHaveLength(2));
    expect(exclude).toBeChecked();
    answer([200, { on: true }]);
    await waitFor(() => expect(found.getByRole('status')).toBeEmptyDOMElement());
    expect(exclude).toBeChecked();
    expect(calls.filter((call) => call.method === 'PUT').map((call) => call.body)).toEqual([
      { on: false },
      { on: true },
    ]);
  });

  it('says so when it cannot be saved, and keeps the stored choice', async () => {
    fakeApi({
      [`GET ${PATH}`]: () => [200, { on: false }],
      [`PUT ${PATH}`]: () => [500, { detail: 'boom' }],
    });
    renderApp('/settings');
    const found = within(await section());
    fireEvent.click(await found.findByRole('radio', { name: EXCLUDE }));
    expect(await found.findByRole('alert')).toHaveTextContent(/could not save/i);
    // Shown as chosen while it saved, then back to the stored choice.
    expect(found.getByRole('radio', { name: ALLOW })).toBeChecked();
    expect(found.getByRole('status')).toBeEmptyDOMElement();
  });

  it('reads the setting again after a failure, and says nothing failed when the server holds the choice (#477)', async () => {
    // The save reaches the server, but its answer is lost on the way back.
    let on = true;
    const calls = fakeApi({
      [`GET ${PATH}`]: () => [200, { on }],
      [`PUT ${PATH}`]: (body) => {
        on = (body as { on: boolean }).on;
        return [502, { detail: 'Bad gateway' }];
      },
    });
    renderApp('/settings');
    const found = within(await section());
    const allow = await found.findByRole('radio', { name: ALLOW });
    fireEvent.click(allow);
    await waitFor(() =>
      expect(
        calls.filter((call) => call.method === 'GET' && call.path === PATH).length,
      ).toBeGreaterThan(1),
    );
    await waitFor(() => expect(found.getByRole('status')).toBeEmptyDOMElement());
    await waitFor(() => expect(allow).toBeChecked());
    expect(found.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('keeps "Could not save" when a change back was dropped and the setting cannot be read (#477)', async () => {
    // Allow is sent and reaches the server, its answer lost; Exclude, chosen back meanwhile, is never sent.
    let reads = 0;
    let sent = false;
    let answer: (answer: Answer) => void = () => undefined;
    const calls = fakeApi({
      [`GET ${PATH}`]: () => (reads++ === 0 ? [200, { on: true }] : [500, { detail: 'boom' }]),
      [`PUT ${PATH}`]: () => {
        sent = true;
        return new Promise<Answer>((resolve) => (answer = resolve));
      },
    });
    renderApp('/settings');
    const found = within(await section());
    fireEvent.click(await found.findByRole('radio', { name: ALLOW }));
    fireEvent.click(found.getByRole('radio', { name: EXCLUDE }));
    await waitFor(() => expect(sent).toBe(true));
    answer([502, { detail: 'Bad gateway' }]);
    expect(await found.findByText(/could not save/i)).toBeVisible();
    await waitFor(() =>
      expect(
        calls.filter((call) => call.method === 'GET' && call.path === PATH).length,
      ).toBeGreaterThan(1),
    );
    await waitFor(() => expect(found.getByRole('status')).toBeEmptyDOMElement());
    // Nothing read since says what the server holds: the error stays, beside the failed read's own.
    expect(found.getByText(/could not save/i)).toHaveAttribute('role', 'alert');
  });

  it('clears "Could not save" once the setting is read again holding the choice (#477)', async () => {
    let on = true;
    fakeApi({
      [`GET ${PATH}`]: () => [200, { on }],
      [`PUT ${PATH}`]: () => [500, { detail: 'boom' }],
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    renderApp('/settings', client);
    const found = within(await section());
    fireEvent.click(await found.findByRole('radio', { name: ALLOW }));
    expect(await found.findByRole('alert')).toHaveTextContent(/could not save/i);
    // The server answered after all (the cook's other device, say), and the page reads it again.
    on = false;
    await act(() => client.invalidateQueries());
    await waitFor(() => expect(found.queryByRole('alert')).not.toBeInTheDocument());
    expect(found.getByRole('radio', { name: ALLOW })).toBeChecked();
  });

  it('is off while offline, the page saying why, and on again with the connection', async () => {
    fakeApi({ [`GET ${PATH}`]: () => [200, { on: true }] });
    renderApp('/settings');
    const allow = await within(await section()).findByRole('radio', { name: ALLOW });
    expect(allow).toBeEnabled();
    act(() => reportReachable(false));
    expect(allow).toBeDisabled();
    expect(screen.getByText(/nothing can be saved until the connection is back/)).toBeVisible();
    act(() => reportReachable(true));
    expect(allow).toBeEnabled();
  });

  it('is not shown to a reader, nor asked for', async () => {
    setSession({
      auth_required: true,
      user: { id: 'u-ezra', username: 'Ezra', role: 'reader' },
      csrf_token: 'token',
    });
    const calls = fakeApi({ [`GET ${PATH}`]: () => [200, { on: true }] });
    renderApp('/settings');
    expect(await screen.findByRole('heading', { name: 'Ingredients' })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Kitniyot at Passover' })).not.toBeInTheDocument();
    expect(calls.filter((call) => call.path === PATH)).toEqual([]);
  });
});
