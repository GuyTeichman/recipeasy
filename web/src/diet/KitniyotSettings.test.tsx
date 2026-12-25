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

const PATH = '/api/settings/kitniyot';
const EXCLUDE = /^Exclude kitniyot/;
const ALLOW = /^Allow kitniyot/;

const section = () => screen.findByRole('region', { name: 'Kitniyot at Passover' });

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
    expect(allow.closest('label')).toHaveTextContent('Sephardi custom');
    expect(await section()).toHaveTextContent('every recipe’s tags are worked out again');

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

  it('says it is working while the server recalculates, and takes no second choice', async () => {
    let answer: (answer: Answer) => void = () => undefined;
    let on = true;
    const calls = fakeApi({
      [`GET ${PATH}`]: () => [200, { on }],
      [`PUT ${PATH}`]: () => new Promise<Answer>((resolve) => (answer = resolve)),
    });
    renderApp('/settings');
    const found = within(await section());
    fireEvent.click(await found.findByRole('radio', { name: ALLOW }));
    await waitFor(() =>
      expect(found.getByRole('status')).toHaveTextContent('Working out every recipe’s tags again…'),
    );
    // Not shown as chosen before the server has done it.
    expect(found.getByRole('radio', { name: EXCLUDE })).toBeChecked();
    // Not disabled either, which would drop the keyboard's focus (#477): a second choice is ignored.
    expect(found.getByRole('radio', { name: ALLOW })).toBeEnabled();
    fireEvent.click(found.getByRole('radio', { name: ALLOW }));
    expect(found.getByRole('radio', { name: EXCLUDE })).toBeChecked();
    expect(calls.filter((call) => call.method === 'PUT')).toHaveLength(1);

    on = false;
    answer([200, { on }]);
    await waitFor(() => expect(found.getByRole('radio', { name: ALLOW })).toBeChecked());
    await waitFor(() => expect(found.getByRole('status')).toBeEmptyDOMElement());
    expect(found.getByRole('radio', { name: EXCLUDE })).toBeEnabled();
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
    expect(screen.queryByRole('region', { name: 'Kitniyot at Passover' })).not.toBeInTheDocument();
    expect(calls.filter((call) => call.path === PATH)).toEqual([]);
  });
});
