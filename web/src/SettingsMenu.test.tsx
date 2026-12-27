import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { getSession, resetSession, setSession, SIGNED_OUT } from './auth/session';
import { openDB } from 'idb';
import { DRAFTS_DB, freshDraft, listDrafts, putDraft } from './drafts/store';
import { reportReachable, resetConnection } from './offline/connection';
import { startOffline, stopOffline } from './offline/controller';
import { getOfflineState, OFFLINE_STATE_KEY, reloadOfflineState } from './offline/store';
import { emptyDraft } from './recipe-form/draft';
import { fakeApi } from './test/fakeApi';
import { FakeCache } from './test/fakeCache';
import { renderApp } from './test/render';

// The header's gear (#388): a small menu of Settings, Save for offline and Sign out. Invented account.
const DANA = { id: 'u-dana', username: 'Dana', role: 'owner' as const };
const signedIn = () => setSession({ auth_required: true, user: DANA, csrf_token: 'token' });

afterEach(() => {
  resetSession();
  resetConnection();
  stopOffline();
  localStorage.clear();
  reloadOfflineState();
});

function draft() {
  return freshDraft({
    id: 'd1',
    kind: 'new',
    recipeId: null,
    baseRevision: null,
    base: null,
    form: emptyDraft(),
  });
}

/** Store a draft as another tab does: in the same database, unheard of by this tab's lists. */
async function writeBehindTheTab(value: ReturnType<typeof draft>) {
  const db = await openDB(DRAFTS_DB);
  await db.put('drafts', value);
  db.close();
}

function openMenu() {
  const gear = screen.getByRole('button', { name: 'Settings' });
  fireEvent.click(gear);
  return { gear, menu: screen.getByRole('menu', { name: 'Settings' }) };
}

describe('the header’s gear', () => {
  it('opens a menu that leads to Settings, and closes on Escape with focus back on it', async () => {
    fakeApi({ 'GET /api/recipes': () => [200, []] });
    const app = renderApp('/');
    const gear = await screen.findByRole('button', { name: 'Settings' });
    expect(gear).toHaveAttribute('aria-haspopup', 'menu');
    expect(gear).toHaveAttribute('aria-expanded', 'false');
    const { menu } = openMenu();
    expect(gear).toHaveAttribute('aria-expanded', 'true');
    // No accounts, so nobody to sign out; no offline copy kept in a test, so nothing to save.
    expect(
      within(menu)
        .getAllByRole('menuitem')
        .map((item) => item.textContent),
    ).toEqual(['Settings']);
    expect(within(menu).getByRole('menuitem', { name: 'Settings' })).toHaveFocus();
    fireEvent.keyDown(menu, { key: 'Escape' });
    expect(screen.queryByRole('menu')).toBeNull();
    expect(gear).toHaveFocus();

    openMenu();
    fireEvent.click(screen.getByRole('menuitem', { name: 'Settings' }));
    await waitFor(() => expect(app.router.state.location.pathname).toBe('/settings'));
    expect(await screen.findByRole('heading', { level: 1, name: 'Settings' })).toBeInTheDocument();
  });

  it('signs out from any page once accounts exist', async () => {
    signedIn();
    const calls = fakeApi({
      'GET /api/recipes': () => [200, []],
      'DELETE /api/session': () => [204, null],
    });
    renderApp('/');
    await screen.findByRole('button', { name: 'Settings' });
    const { menu } = openMenu();
    expect(
      within(menu)
        .getAllByRole('menuitem')
        .map((item) => item.textContent),
    ).toEqual(['Settings', 'Sign out']);
    fireEvent.click(within(menu).getByRole('menuitem', { name: 'Sign out' }));
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument();
    expect(calls.some((c) => c.method === 'DELETE' && c.path === '/api/session')).toBe(true);
    expect(getSession()).toEqual(SIGNED_OUT);
  });

  it('first warns, in Settings, while drafts on this device are not uploaded', async () => {
    signedIn();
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
    const calls = fakeApi({ 'GET /api/recipes': () => [200, []] });
    const app = renderApp('/');
    // The drafts are read after the first render.
    await screen.findByRole('link', { name: 'Drafts (1)' });
    openMenu();
    fireEvent.click(screen.getByRole('menuitem', { name: 'Sign out' }));
    await waitFor(() => expect(app.router.state.location.pathname).toBe('/settings'));
    expect(await screen.findByText(/1 draft on this device is not uploaded/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Sign out and delete it' })).toBeInTheDocument();
    expect(calls.some((c) => c.method === 'DELETE')).toBe(false);
    expect(getSession().user).toEqual(DANA);
    // Asked once: a reload or Back does not ask again (#388).
    expect(app.router.state.location.state).toBeNull();
  });

  it('reads the drafts afresh: one saved by another tab is warned about, never deleted unasked', async () => {
    signedIn();
    const calls = fakeApi({ 'GET /api/recipes': () => [200, []] });
    const app = renderApp('/');
    await screen.findByRole('button', { name: 'Settings' });
    // Written behind this tab's back, as another tab's editor would: nothing here hears of it.
    await act(() => writeBehindTheTab(draft()));
    expect(screen.queryByRole('link', { name: /Drafts/ })).toBeNull();
    openMenu();
    fireEvent.click(screen.getByRole('menuitem', { name: 'Sign out' }));
    await waitFor(() => expect(app.router.state.location.pathname).toBe('/settings'));
    expect(await screen.findByText(/1 draft on this device is not uploaded/)).toBeInTheDocument();
    expect(calls.some((c) => c.method === 'DELETE')).toBe(false);
    expect(await listDrafts()).toHaveLength(1);
  });

  it('asks on Settings too, where the gear is opened over the Account row', async () => {
    signedIn();
    await putDraft(draft());
    const calls = fakeApi({});
    renderApp('/settings');
    await screen.findByRole('link', { name: 'Drafts (1)' });
    expect(screen.getByRole('button', { name: 'Sign out' })).toBeInTheDocument();
    openMenu();
    fireEvent.click(screen.getByRole('menuitem', { name: 'Sign out' }));
    expect(await screen.findByText(/1 draft on this device is not uploaded/)).toBeInTheDocument();
    expect(calls.some((c) => c.method === 'DELETE')).toBe(false);
  });

  it('cannot sign out offline: the line says it needs a connection', async () => {
    signedIn();
    const calls = fakeApi({ 'GET /api/recipes': () => [200, []] });
    renderApp('/');
    await screen.findByRole('button', { name: 'Settings' });
    act(() => reportReachable(false));
    openMenu();
    const out = screen.getByRole('menuitem', { name: /Sign out/ });
    expect(out).toHaveAttribute('aria-disabled', 'true');
    expect(out).toHaveTextContent('Sign outNeeds a connection');
    fireEvent.click(out);
    expect(calls.some((c) => c.method === 'DELETE')).toBe(false);
    expect(getSession().user).toEqual(DANA);
  });

  it('saves the offline copy now, and says when it is done', async () => {
    fakeApi({ 'GET /api/recipes': () => [200, []] });
    // Last saved long ago, so the start refreshes it, five minutes before the menu is opened.
    const base = Date.now();
    localStorage.setItem(OFFLINE_STATE_KEY, JSON.stringify({ syncedAt: base - 90 * 60_000 }));
    reloadOfflineState();
    let now = base - 5 * 60_000;
    const asked: string[] = [];
    startOffline({
      fetch: async (url) => {
        asked.push(url);
        return url === '/api/recipes' ? Response.json([]) : new Response('{}', { status: 404 });
      },
      openCache: async () => new FakeCache().asCache(),
      units: () => 'metric_weight',
      now: () => now,
    });
    renderApp('/');
    await screen.findByRole('button', { name: 'Settings' });
    // On start the copy was refreshed already; the next is the menu's.
    await waitFor(() => expect(getOfflineState().syncedAt).toBe(now));
    asked.length = 0;
    now = base;
    const { menu } = openMenu();
    const save = within(menu).getByRole('menuitem', { name: /Save for offline/ });
    expect(save).toHaveTextContent('Save for offlineLast saved 5 min ago');
    fireEvent.click(save);
    expect(await screen.findByText('Saved for offline.')).toBeInTheDocument();
    expect(asked).toContain('/api/recipes');
    expect(getOfflineState().syncedAt).toBe(now);
  });

  it('says so when storage ran out, rather than blaming the connection', async () => {
    fakeApi({ 'GET /api/recipes': () => [200, []] });
    const cache = new FakeCache();
    startOffline({
      fetch: async (url) =>
        url === '/api/recipes' ? Response.json([]) : new Response('{}', { status: 404 }),
      openCache: async () => cache.asCache(),
      units: () => 'metric_weight',
      now: Date.now,
    });
    renderApp('/');
    await screen.findByRole('button', { name: 'Settings' });
    await waitFor(() => expect(getOfflineState().syncedAt).not.toBeNull());
    // The browser takes nothing more: the copy was cleared meanwhile, and has no room now.
    cache.entries.clear();
    cache.quota = 0;
    openMenu();
    fireEvent.click(screen.getByRole('menuitem', { name: /Save for offline/ }));
    expect(
      await screen.findByText(
        'Storage ran out, so some recipes or photos are not saved for offline.',
      ),
    ).toBeInTheDocument();
    expect(getOfflineState().storageFull).toBe(true);
  });

  it('cannot save for offline while offline', async () => {
    fakeApi({ 'GET /api/recipes': () => [200, []] });
    startOffline({
      fetch: async () => new Response('{}', { status: 404 }),
      openCache: async () => new FakeCache().asCache(),
      units: () => 'metric_weight',
      now: Date.now,
    });
    renderApp('/');
    await screen.findByRole('button', { name: 'Settings' });
    act(() => reportReachable(false));
    openMenu();
    const save = screen.getByRole('menuitem', { name: /Save for offline/ });
    expect(save).toHaveAttribute('aria-disabled', 'true');
    expect(save).toHaveTextContent('Needs a connection');
  });
});
