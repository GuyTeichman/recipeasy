import { act, fireEvent, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { closeDrafts, freshDraft, listDrafts, putDraft } from '../drafts/store';
import { emptyDraft } from '../recipe-form/draft';
import { fakeApi } from '../test/fakeApi';
import { renderApp } from '../test/render';
import { getSession, resetSession, sessionEnded, setSession, SIGNED_OUT } from './session';

// Invented accounts.
const DANA = { id: 'u-dana', username: 'Dana', role: 'owner' as const };
const EZRA = { id: 'u-ezra', username: 'Ezra', role: 'reader' as const };
const RECIPES = [{ id: 'r1', title: 'Quince tart', aliases: [], tags: [], photo_url: null }];

const signedIn = (user: typeof DANA | typeof EZRA) =>
  setSession({ auth_required: true, user, csrf_token: 'token' });

afterEach(() => resetSession());

describe('the sign-in page', () => {
  it('stands in for every page while nobody is signed in, and signs in', async () => {
    setSession({ auth_required: true, user: null, csrf_token: null });
    const calls = fakeApi({
      'POST /api/session': (body) =>
        (body as { password: string }).password === 'dana kitchen password'
          ? [200, { auth_required: true, user: DANA, csrf_token: 'token' }]
          : [401, { detail: 'Wrong username or password.', code: 'signed_out' }],
      'GET /api/recipes': () => [200, RECIPES],
    });
    renderApp('/recipes/r1');
    expect(screen.getByRole('heading', { name: 'Sign in' })).toBeInTheDocument();
    expect(screen.queryByRole('navigation', { name: 'Main' })).not.toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('Username'), { target: { value: 'Dana' } });
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'a wrong guess' } });
    fireEvent.click(screen.getByRole('button', { name: 'Sign in' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Wrong username or password.');
    expect(getSession()).toEqual(SIGNED_OUT);

    fireEvent.change(screen.getByLabelText('Password'), {
      target: { value: 'dana kitchen password' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Sign in' }));
    expect(await screen.findByRole('navigation', { name: 'Main' })).toBeInTheDocument();
    expect(getSession().user).toEqual(DANA);
    expect(calls.filter((c) => c.method === 'POST').map((c) => c.body)).toEqual([
      { username: 'Dana', password: 'a wrong guess' },
      { username: 'Dana', password: 'dana kitchen password' },
    ]);
  });

  it('says how long to wait after too many attempts', async () => {
    setSession({ auth_required: true, user: null, csrf_token: null });
    fakeApi({
      'POST /api/session': () => [
        429,
        { detail: 'Too many attempts: try again in 30 s.', code: 'rate_limited' },
      ],
    });
    renderApp('/');
    fireEvent.change(screen.getByLabelText('Username'), { target: { value: 'Dana' } });
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'whatever it is' } });
    fireEvent.click(screen.getByRole('button', { name: 'Sign in' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('try again in 30 s');
  });

  it('comes back when the server answers 401 (a session ended or revoked)', async () => {
    signedIn(DANA);
    fakeApi({ 'GET /api/recipes': () => [401, { detail: 'Sign in', code: 'signed_out' }] });
    renderApp('/');
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument();
  });

  it('keeps a half-typed edit behind it for the same account, not for another', async () => {
    signedIn(DANA);
    const answer = (user: typeof DANA | typeof EZRA) => () =>
      [200, { auth_required: true, user, csrf_token: 'token' }] as [number, unknown];
    let who: typeof DANA | typeof EZRA = DANA;
    fakeApi({
      'GET /api/ingredient-categories': () => [200, []],
      'POST /api/session': () => answer(who)(),
    });
    renderApp('/ingredients/new');
    fireEvent.change(await screen.findByLabelText('Name'), { target: { value: 'Test quince' } });
    act(() => sessionEnded());
    expect(screen.getByRole('heading', { name: 'Sign in' })).toBeInTheDocument();
    expect(screen.queryByRole('textbox', { name: 'Name' })).not.toBeInTheDocument();

    const signInAs = async (name: string, password: string) => {
      fireEvent.change(screen.getByLabelText('Username'), { target: { value: name } });
      fireEvent.change(screen.getByLabelText('Password'), { target: { value: password } });
      fireEvent.click(screen.getByRole('button', { name: 'Sign in' }));
      await waitFor(() =>
        expect(screen.queryByRole('heading', { name: 'Sign in' })).not.toBeInTheDocument(),
      );
    };
    await signInAs('Dana', 'dana kitchen password');
    expect(screen.getByLabelText('Name')).toHaveValue('Test quince');

    act(() => sessionEnded());
    who = EZRA;
    await signInAs('Ezra', 'ezra reading password');
    expect(await screen.findByRole('heading', { name: 'For owners only' })).toBeInTheDocument();
    expect(screen.queryByDisplayValue('Test quince')).not.toBeInTheDocument();
  });

  it('never shows while there are no accounts', async () => {
    fakeApi({ 'GET /api/recipes': () => [200, RECIPES] });
    renderApp('/');
    expect(await screen.findByRole('link', { name: 'New recipe' })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Sign in' })).not.toBeInTheDocument();
  });
});

describe('a reader', () => {
  it('sees no way to change anything', async () => {
    signedIn(EZRA);
    fakeApi({
      'GET /api/recipes': () => [200, RECIPES],
      'GET /api/ingredients': () => [200, [{ id: 'i1', name: 'butter', aliases: [] }]],
    });
    const { router } = renderApp('/');
    expect(await screen.findByText('Quince tart')).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'New recipe' })).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Import' })).not.toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Shopping' })).toBeInTheDocument();

    await router.navigate('/ingredients');
    expect(await screen.findByText('butter')).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'butter' })).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'New ingredient' })).not.toBeInTheDocument();
  });

  it.each(['/recipes/new', '/recipes/r1/edit', '/imports', '/drafts', '/ingredients/new'])(
    'is told %s is for owners only',
    async (path) => {
      signedIn(EZRA);
      fakeApi({});
      renderApp(path);
      expect(await screen.findByRole('heading', { name: 'For owners only' })).toBeInTheDocument();
      expect(screen.getByText(/signed in as Ezra/)).toBeInTheDocument();
    },
  );

  it('sees only their account in Settings', async () => {
    signedIn(EZRA);
    fakeApi({});
    renderApp('/settings');
    expect(await screen.findByRole('heading', { name: 'Account' })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Export and import' })).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Export everything' })).not.toBeInTheDocument();
  });
});

describe('signing out', () => {
  it('ends the session on the server and shows the sign-in page', async () => {
    signedIn(DANA);
    const calls = fakeApi({ 'DELETE /api/session': () => [204, null] });
    renderApp('/settings');
    fireEvent.click(await screen.findByRole('button', { name: 'Sign out' }));
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument();
    expect(calls.some((c) => c.method === 'DELETE' && c.path === '/api/session')).toBe(true);
    expect(getSession()).toEqual(SIGNED_OUT);
  });

  it('warns about drafts not uploaded, then deletes them', async () => {
    signedIn(DANA);
    await putDraft(
      freshDraft({
        id: 'd1',
        kind: 'new',
        recipeId: null,
        baseRevision: null,
        base: null,
        form: emptyDraft(),
      }),
    );
    fakeApi({ 'DELETE /api/session': () => [204, null] });
    renderApp('/settings');
    await waitFor(() => expect(screen.getByRole('button', { name: 'Sign out' })).toBeEnabled());
    // The drafts are read after the first render.
    await screen.findByRole('link', { name: 'Drafts (1)' });
    fireEvent.click(screen.getByRole('button', { name: 'Sign out' }));
    expect(await screen.findByText(/1 draft on this device is not uploaded/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Sign out and delete it' }));
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument();
    signedIn(DANA);
    expect(await listDrafts()).toEqual([]);
  });

  it('warns when the drafts cannot be read, rather than deleting them unseen (#388)', async () => {
    signedIn(DANA);
    const calls = fakeApi({ 'DELETE /api/session': () => [204, null] });
    renderApp('/settings');
    const out = await screen.findByRole('button', { name: 'Sign out' });
    // The drafts' database will not open (blocked, or storage refused).
    await closeDrafts();
    vi.spyOn(indexedDB, 'open').mockImplementation(() => {
      throw new DOMException('refused', 'UnknownError');
    });
    fireEvent.click(out);
    expect(
      await screen.findByText(/The drafts on this device could not be read/),
    ).toBeInTheDocument();
    expect(calls.some((c) => c.method === 'DELETE')).toBe(false);
    vi.restoreAllMocks();
    fireEvent.click(screen.getByRole('button', { name: 'Sign out and delete them' }));
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument();
  });

  it('needs the server: offline, nothing is deleted', async () => {
    signedIn(DANA);
    fakeApi({ 'DELETE /api/session': () => Promise.reject(new TypeError('Failed to fetch')) });
    renderApp('/settings');
    fireEvent.click(await screen.findByRole('button', { name: 'Sign out' }));
    expect(await screen.findByText(/Signing out needs the server/)).toBeInTheDocument();
    expect(getSession().user).toEqual(DANA);
  });
});
