import { QueryClient } from '@tanstack/react-query';
import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { setSession } from '../auth/session';
import { fakeApi } from '../test/fakeApi';
import { renderApp, stubFetch } from '../test/render';
import { settled } from '../test/settled';

// Invented accounts.
const DANA = { id: 'u-dana', username: 'Dana', role: 'owner' as const };
const EZRA = { id: 'u-ezra', username: 'Ezra', role: 'reader' as const };
const NOW = new Date().toISOString();
const ACCOUNTS = [
  {
    ...DANA,
    disabled: false,
    created_at: NOW,
    sessions: 2,
    last_seen_at: NOW,
    is_you: true,
  },
  { ...EZRA, disabled: false, created_at: NOW, sessions: 0, last_seen_at: null, is_you: false },
];

const signedIn = (user: typeof DANA | typeof EZRA) =>
  setSession({ auth_required: true, user, csrf_token: 'token' });

const row = async (name: string) =>
  (await screen.findByText(name, { selector: 'strong' })).closest('li') as HTMLElement;

describe('the Users page (#47)', () => {
  it('lists every account with its role and devices', async () => {
    signedIn(DANA);
    fakeApi({ 'GET /api/users': () => [200, ACCOUNTS] });
    renderApp('/users');
    const dana = await row('Dana');
    expect(dana).toHaveTextContent('(you)');
    expect(dana).toHaveTextContent('Owner');
    expect(dana).toHaveTextContent('Signed in on 2 devices, last used today');
    expect(await row('Ezra')).toHaveTextContent('ReaderNot signed in anywhere');
  });

  it('keeps a password being typed when a background reload fails', async () => {
    signedIn(DANA);
    fakeApi({ 'GET /api/users': () => [200, ACCOUNTS] });
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    renderApp('/users', queryClient);
    const ezra = within(await row('Ezra'));
    fireEvent.click(ezra.getByRole('button', { name: 'Reset password' }));
    fireEvent.change(ezra.getByLabelText(/New password/), { target: { value: 'half typed' } });

    stubFetch(500, { detail: 'down' });
    await act(() => queryClient.refetchQueries());

    expect(screen.getByDisplayValue('half typed')).toBeInTheDocument();
    expect(await screen.findByText(/Could not reload the accounts/)).toBeInTheDocument();
  });

  it('creates an account and shows it', async () => {
    signedIn(DANA);
    let accounts = ACCOUNTS;
    const calls = fakeApi({
      'GET /api/users': () => [200, accounts],
      'POST /api/users': (body) => {
        const created = {
          id: 'u-noa',
          username: 'Noa',
          role: 'reader',
          disabled: false,
          created_at: NOW,
          sessions: 0,
          last_seen_at: null,
          is_you: false,
        };
        accounts = [...accounts, created as (typeof ACCOUNTS)[number]];
        expect(body).toEqual({ username: 'Noa', password: 'noa reading password', role: 'reader' });
        return [201, created];
      },
    });
    renderApp('/users');
    const form = await screen.findByRole('form', { name: 'New account' });
    fireEvent.change(within(form).getByLabelText('Username'), { target: { value: 'Noa' } });
    fireEvent.change(within(form).getByLabelText(/^Password/), {
      target: { value: 'noa reading password' },
    });
    fireEvent.click(within(form).getByRole('button', { name: 'Create account' }));
    expect(await row('Noa')).toHaveTextContent('Reader');
    expect(screen.getByText('Created Noa.')).toBeInTheDocument();
    expect(within(form).getByLabelText('Username')).toHaveValue('');
    expect(calls.find((c) => c.method === 'POST')).toBeDefined();
  });

  it("shows the server's reason a change is refused", async () => {
    signedIn(DANA);
    fakeApi({
      'GET /api/users': () => [200, ACCOUNTS],
      'PATCH /api/users/u-dana': () => [
        409,
        { detail: 'This is the only owner: make another account an owner first.' },
      ],
    });
    vi.spyOn(window, 'confirm').mockReturnValueOnce(true);
    renderApp('/users');
    const dana = await row('Dana');
    fireEvent.click(within(dana).getByRole('button', { name: 'Make reader' }));
    await settled();
    expect(await within(dana).findByRole('alert')).toHaveTextContent('only owner');
    vi.restoreAllMocks();
  });

  it('changes a role, disables, and resets a password', async () => {
    signedIn(DANA);
    const calls = fakeApi({
      'GET /api/users': () => [200, ACCOUNTS],
      'PATCH /api/users/u-ezra': () => [200, ACCOUNTS[1]],
    });
    renderApp('/users');
    const ezra = await row('Ezra');
    fireEvent.click(within(ezra).getByRole('button', { name: 'Make owner' }));
    await waitFor(() =>
      expect(within(ezra).getByRole('button', { name: 'Disable' })).toBeEnabled(),
    );
    fireEvent.click(within(ezra).getByRole('button', { name: 'Disable' }));
    await waitFor(() =>
      expect(within(ezra).getByRole('button', { name: 'Reset password' })).toBeEnabled(),
    );
    fireEvent.click(within(ezra).getByRole('button', { name: 'Reset password' }));
    fireEvent.change(within(ezra).getByLabelText('New password for Ezra'), {
      target: { value: 'a password reset by dana' },
    });
    fireEvent.click(within(ezra).getByRole('button', { name: /Set it and sign Ezra out/ }));
    await waitFor(() =>
      expect(within(ezra).queryByLabelText('New password for Ezra')).not.toBeInTheDocument(),
    );
    expect(calls.filter((c) => c.method === 'PATCH').map((c) => c.body)).toEqual([
      { role: 'owner' },
      { disabled: true },
      { password: 'a password reset by dana' },
    ]);
  });

  it('deletes an account only after asking', async () => {
    signedIn(DANA);
    const calls = fakeApi({
      'GET /api/users': () => [200, ACCOUNTS],
      'DELETE /api/users/u-ezra': () => [204, null],
    });
    const confirm = vi
      .spyOn(window, 'confirm')
      .mockReturnValueOnce(false)
      .mockReturnValueOnce(true);
    renderApp('/users');
    const ezra = await row('Ezra');
    // Apart from Reset password and the other buttons (#389), not one slip away.
    const reset = within(ezra).getByRole('button', { name: 'Reset password' });
    const remove = within(ezra).getByRole('button', { name: 'Delete account' });
    expect(reset.parentElement).not.toBe(remove.parentElement);
    fireEvent.click(remove);
    await settled();
    expect(calls.some((c) => c.method === 'DELETE')).toBe(false);
    fireEvent.click(within(ezra).getByRole('button', { name: 'Delete account' }));
    await waitFor(() => expect(calls.some((c) => c.method === 'DELETE')).toBe(true));
    expect(confirm).toHaveBeenCalledTimes(2);
    confirm.mockRestore();
  });

  it('is not offered while there are no accounts (the first owner is made on the server)', async () => {
    fakeApi({});
    renderApp('/settings');
    expect(await screen.findByRole('heading', { name: 'Categories and tags' })).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Manage accounts' })).not.toBeInTheDocument();
  });

  it('is linked from an owner’s Settings', async () => {
    signedIn(DANA);
    fakeApi({});
    renderApp('/settings');
    expect(await screen.findByRole('link', { name: 'Manage accounts' })).toHaveAttribute(
      'href',
      '/users',
    );
  });

  it('is for owners only', async () => {
    signedIn(EZRA);
    const calls = fakeApi({});
    renderApp('/users');
    expect(await screen.findByRole('heading', { name: 'For owners only' })).toBeInTheDocument();
    expect(calls.some((c) => c.path === '/api/users')).toBe(false);
  });
});

describe('changing your own account', () => {
  it('asks the server who you are now', async () => {
    signedIn(DANA);
    const calls = fakeApi({
      'GET /api/users': () => [200, ACCOUNTS],
      'PATCH /api/users/u-dana': () => [200, { ...ACCOUNTS[0], role: 'reader' }],
      'GET /api/session': () => [
        200,
        { auth_required: true, user: { ...DANA, role: 'reader' }, csrf_token: 'token' },
      ],
    });
    const confirm = vi
      .spyOn(window, 'confirm')
      .mockReturnValueOnce(false)
      .mockReturnValueOnce(true);
    renderApp('/users');
    const dana = await row('Dana');
    fireEvent.click(within(dana).getByRole('button', { name: 'Make reader' }));
    expect(calls.some((c) => c.method === 'PATCH')).toBe(false);
    fireEvent.click(within(dana).getByRole('button', { name: 'Make reader' }));
    expect(await screen.findByRole('heading', { name: 'For owners only' })).toBeInTheDocument();
    confirm.mockRestore();
    expect(calls.some((c) => c.path === '/api/session')).toBe(true);
  });
});
