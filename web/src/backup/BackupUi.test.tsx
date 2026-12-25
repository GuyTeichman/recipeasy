import { QueryClient } from '@tanstack/react-query';
import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import type { BackupStatusOut } from '../api/generated/recipeasy.schemas';
import { reportReachable } from '../offline/connection';
import { fakeApi } from '../test/fakeApi';
import { renderApp } from '../test/render';
import { settingsRow } from '../test/settings';
import { BANNER_HIDDEN_KEY } from './hide';

const OK: BackupStatusOut = {
  state: 'ok',
  running: false,
  target: 'E:\\recipeasy-backups',
  last_attempt_at: '2026-12-18T03:00:00Z',
  last_success_at: '2026-12-18T03:00:00Z',
  failing_since: null,
  last_snapshot: '2026-12-18T030000Z',
  last_error: null,
  warning: null,
  warning_summary: null,
  files: 3,
  bytes: 183_500_000,
  snapshots: 7,
  offsite: null,
};

const FAILING: BackupStatusOut = {
  ...OK,
  state: 'failing',
  failing_since: '2026-12-19T03:00:00Z',
  last_attempt_at: '2026-12-19T05:00:00Z',
  last_error:
    "The backup folder isn't there (E:\\recipeasy-backups not found). Is the backup drive connected?",
};

const NOT_SET_UP: BackupStatusOut = { ...OK, state: 'not_configured', target: null };

afterEach(() => localStorage.removeItem(BANNER_HIDDEN_KEY));

describe('the backup banner', () => {
  it('shows on the Recipes page while backups are failing, linking to Settings', async () => {
    fakeApi({
      'GET /api/recipes': () => [200, []],
      'GET /api/backup/status': () => [200, FAILING],
    });
    renderApp('/');

    const banner = await screen.findByRole('complementary', { name: 'Backups' });
    expect(banner).toHaveTextContent(/Backups are failing since/);
    expect(banner).toHaveTextContent("The backup folder isn't there");
    expect(banner).toHaveTextContent('Your recipes are not being backed up.');
    fireEvent.click(within(banner).getByRole('link', { name: 'Backup settings' }));
    expect(await screen.findByRole('heading', { name: 'Backups', level: 3 })).toBeInTheDocument();
  });

  it('is not shown while backups are ok', async () => {
    fakeApi({
      'GET /api/recipes': () => [200, []],
      'GET /api/backup/status': () => [200, OK],
    });
    renderApp('/');
    await screen.findByRole('heading', { name: 'Recipes', level: 1 });
    await waitFor(() =>
      expect(screen.queryByRole('complementary', { name: 'Backups' })).toBeNull(),
    );
  });

  it('is not shown when the status cannot be read', async () => {
    fakeApi({ 'GET /api/recipes': () => [200, []] });
    renderApp('/');
    await screen.findByRole('heading', { name: 'Recipes', level: 1 });
    expect(screen.queryByRole('complementary', { name: 'Backups' })).toBeNull();
  });

  // #382: on a phone it took the top of every page; it belongs where the cook can act on it.
  it('is shown only on the Recipes page and Settings, not on the other pages', async () => {
    const calls = fakeApi({
      'GET /api/recipes': () => [200, []],
      'GET /api/backup/status': () => [200, FAILING],
    });
    const { router } = renderApp('/shopping-list');
    await screen.findByRole('heading', { name: 'Shopping list', level: 1 });
    expect(screen.queryByRole('complementary', { name: 'Backups' })).toBeNull();
    // Not even asked for there.
    expect(calls.some((call) => call.path === '/api/backup/status')).toBe(false);

    await act(() => router.navigate('/search'));
    await screen.findByRole('heading', { name: 'Search', level: 1 });
    expect(screen.queryByRole('complementary', { name: 'Backups' })).toBeNull();

    await act(() => router.navigate('/'));
    await screen.findByRole('complementary', { name: 'Backups' });
    await act(() => router.navigate('/settings'));
    await screen.findByRole('heading', { name: 'Settings', level: 1 });
    expect(screen.getByRole('complementary', { name: 'Backups' })).toBeInTheDocument();
  });

  it('is not shown while offline, when nothing can be done about it', async () => {
    fakeApi({
      'GET /api/recipes': () => [200, []],
      'GET /api/backup/status': () => [200, FAILING],
    });
    renderApp('/');
    await screen.findByRole('complementary', { name: 'Backups' });

    act(() => reportReachable(false));
    expect(screen.queryByRole('complementary', { name: 'Backups' })).toBeNull();
    act(() => reportReachable(true));
    expect(screen.getByRole('complementary', { name: 'Backups' })).toBeInTheDocument();
  });

  it('says it shorter on a phone while backups are not set up', async () => {
    fakeApi({
      'GET /api/recipes': () => [200, []],
      'GET /api/backup/status': () => [200, NOT_SET_UP],
    });
    renderApp('/');
    const banner = await screen.findByRole('complementary', { name: 'Backups' });
    // Both are in the page; the stylesheet shows one by the screen's width.
    expect(banner).toHaveTextContent(
      'Backups are not set up. Your recipes are not being backed up. Backup settings',
    );
    expect(within(banner).getByRole('link', { name: 'Set up' })).toHaveAttribute(
      'href',
      '/settings#backups',
    );
  });

  it('hides for a week on this device, and the heading takes the focus', async () => {
    fakeApi({
      'GET /api/recipes': () => [200, []],
      'GET /api/backup/status': () => [200, NOT_SET_UP],
    });
    const { unmount } = renderApp('/');
    const banner = await screen.findByRole('complementary', { name: 'Backups' });
    fireEvent.click(within(banner).getByRole('button', { name: 'Hide for a week' }));

    expect(screen.queryByRole('complementary', { name: 'Backups' })).toBeNull();
    expect(screen.getByRole('heading', { name: 'Recipes', level: 1 })).toHaveFocus();
    const stored = JSON.parse(localStorage.getItem(BANNER_HIDDEN_KEY) ?? 'null');
    expect(stored.kind).toBe('not_configured/none');

    // Opened again: still hidden, on Settings too.
    unmount();
    renderApp('/settings');
    await settingsRow('Backups');
    expect(screen.queryByRole('complementary', { name: 'Backups' })).toBeNull();
  });

  it('cannot be hidden while backups are failing', async () => {
    fakeApi({
      'GET /api/recipes': () => [200, []],
      'GET /api/backup/status': () => [200, FAILING],
    });
    renderApp('/');
    const banner = await screen.findByRole('complementary', { name: 'Backups' });
    expect(within(banner).queryByRole('button', { name: 'Hide for a week' })).toBeNull();
  });

  it('cannot be hidden while no backup has been made for two days', async () => {
    fakeApi({
      'GET /api/recipes': () => [200, []],
      'GET /api/backup/status': () => [200, { ...OK, state: 'stale' }],
    });
    renderApp('/');
    const banner = await screen.findByRole('complementary', { name: 'Backups' });
    expect(banner).toHaveTextContent('No backup since');
    expect(within(banner).queryByRole('button', { name: 'Hide for a week' })).toBeNull();
  });

  it('shows a failure that starts while the page stays open after "not set up" was hidden', async () => {
    let status: BackupStatusOut = NOT_SET_UP;
    fakeApi({
      'GET /api/recipes': () => [200, []],
      'GET /api/backup/status': () => [200, status],
    });
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { router } = renderApp('/', queryClient);
    const banner = await screen.findByRole('complementary', { name: 'Backups' });
    fireEvent.click(within(banner).getByRole('button', { name: 'Hide for a week' }));
    expect(screen.queryByRole('complementary', { name: 'Backups' })).toBeNull();

    // The status is asked for again (the page's poll) and backups are now failing.
    status = FAILING;
    await act(() => queryClient.invalidateQueries());
    const failing = await screen.findByRole('complementary', { name: 'Backups' });
    expect(failing).toHaveTextContent('Backups are failing since');

    // And on Settings, reached without a reload.
    await act(() => router.navigate('/settings'));
    await screen.findByRole('heading', { name: 'Settings', level: 1 });
    expect(screen.getByRole('complementary', { name: 'Backups' })).toHaveTextContent(
      'Backups are failing since',
    );
  });
});

describe('backup settings', () => {
  it('names a file the last backup lacks', async () => {
    const warning =
      'The backup was made, but without a file that is missing from the data folder: photos/a.jpg.';
    const warning_summary = 'The last backup is missing 1 photo: Plum jam.';
    const incomplete: BackupStatusOut = {
      ...OK,
      state: 'incomplete',
      warning,
      warning_summary,
    };
    fakeApi({ 'GET /api/backup/status': () => [200, incomplete] });
    renderApp('/settings');

    const section = await settingsRow('Backups');
    await within(section).findByText('Incomplete');
    expect(section).toHaveTextContent(warning);
    const banner = screen.getByRole('complementary', { name: 'Backups' });
    expect(banner).toHaveTextContent(warning_summary);
    expect(banner).not.toHaveTextContent('photos/a.jpg');
    expect(banner).not.toHaveTextContent('not being backed up');
  });

  it('shows the last backup, the folder and how many are kept', async () => {
    fakeApi({ 'GET /api/backup/status': () => [200, OK] });
    renderApp('/settings');

    const section = await settingsRow('Backups');
    await within(section).findByText('Working');
    expect(section).toHaveTextContent('E:\\recipeasy-backups');
    expect(section).toHaveTextContent(/Last backup: .*2026/);
    expect(section).toHaveTextContent('Backups kept7');
    expect(section).toHaveTextContent('3 files (photos and imports), 183.5 MB in all');
    expect(within(section).queryByText('Last error')).toBeNull();
  });

  it('shows the last error while failing, and backs up now', async () => {
    let status: BackupStatusOut = FAILING;
    const calls = fakeApi({
      'GET /api/backup/status': () => [200, status],
      'POST /api/backup': () => {
        status = { ...OK, last_success_at: '2026-12-19T06:00:00Z' };
        return [202, { ...FAILING, running: true }];
      },
    });
    renderApp('/settings');

    const section = await settingsRow('Backups');
    await within(section).findByText('Failing');
    expect(section).toHaveTextContent('Last error');
    expect(section).toHaveTextContent('Is the backup drive connected?');

    fireEvent.click(within(section).getByRole('button', { name: 'Back up now' }));

    expect(await within(section).findByRole('button', { name: 'Backing up…' })).toBeDisabled();
    expect(calls.filter((c) => c.method === 'POST')).toEqual([
      { method: 'POST', path: '/api/backup', body: undefined },
    ]);
    expect(within(section).getByRole('status')).toHaveTextContent('Backing up now…');
    // It polls while the backup runs, and shows the result when it is done.
    await waitFor(() => expect(within(section).getByRole('status')).toHaveTextContent('Working'), {
      timeout: 5000,
    });
    expect(within(section).getByRole('button', { name: 'Back up now' })).toBeEnabled();
    expect(within(section).queryByText('Last error')).toBeNull();
  });

  it('says plainly that backups are not set up, and how in the fold for the server', async () => {
    fakeApi({
      'GET /api/backup/status': () => [
        200,
        {
          ...OK,
          state: 'not_configured',
          target: null,
          last_success_at: null,
          files: null,
          bytes: null,
          snapshots: null,
        },
      ],
    });
    renderApp('/settings');

    const section = await settingsRow('Backups');
    await within(section).findByText('Not set up');
    expect(section).toHaveTextContent('Your recipes are not being backed up.');
    expect(section).not.toHaveTextContent('RECIPEASY_BACKUP_DIR');
    expect(within(section).queryByRole('button')).toBeNull();
    const fold = screen.getByText('Details for whoever runs the server').closest('details')!;
    expect(fold).toHaveTextContent(
      'set RECIPEASY_BACKUP_DIR to a folder on a second drive (for example E:\\recipeasy-backups)',
    );
  });

  it('still shows the last backup and its error once backups are turned off', async () => {
    // Set up once, then RECIPEASY_BACKUP_DIR removed: the status file still holds what happened.
    fakeApi({
      'GET /api/backup/status': () => [200, { ...FAILING, state: 'not_configured', target: null }],
    });
    renderApp('/settings');

    const section = await settingsRow('Backups');
    await within(section).findByText('Not set up');
    expect(section).toHaveTextContent('Your recipes are not being backed up.');
    expect(section).toHaveTextContent(/Last backup.*2026/);
    expect(section).toHaveTextContent(
      "Last error, when backups were onThe backup folder isn't there (E:\\recipeasy-backups not found).",
    );
    expect(within(section).queryByText('Backup folder')).toBeNull();
    expect(within(section).queryByRole('button')).toBeNull();
  });

  it('leaves out a stored error that names a setting while backups are off', async () => {
    // Written by a version before #477, whose messages named the setting to change.
    const old = {
      ...FAILING,
      state: 'not_configured',
      target: null,
      last_error:
        'The backup folder is on the same drive (volume) as the data (D:\\b), so a failing drive would take ' +
        'both. Choose a folder on a second drive, or set RECIPEASY_BACKUP_ALLOW_SAME_DEVICE=1 to allow it.',
    };
    fakeApi({ 'GET /api/backup/status': () => [200, old] });
    renderApp('/settings');

    const section = await settingsRow('Backups');
    await within(section).findByText('Not set up');
    expect(section).toHaveTextContent(/Last backup.*2026/);
    expect(section).not.toHaveTextContent('Last error');
    expect(section).not.toHaveTextContent('RECIPEASY_');
  });

  it('points whoever runs the server to the troubleshooting table while backups fail', async () => {
    fakeApi({ 'GET /api/backup/status': () => [200, FAILING] });
    renderApp('/settings');

    const section = await settingsRow('Backups');
    await within(section).findByText('Failing');
    const fold = screen.getByText('Details for whoever runs the server').closest('details')!;
    expect(fold).not.toHaveTextContent('To turn them on');
    expect(fold).toHaveTextContent('RECIPEASY_BACKUP_DIR');
    expect(fold).toHaveTextContent('the table under “The banner” in docs/backup.md');
    // No off-site copy yet: how to add one.
    expect(fold).toHaveTextContent('RECIPEASY_OFFSITE_REPO');
  });

  it('shows the off-site copy and its error', async () => {
    fakeApi({
      'GET /api/backup/status': () => [
        200,
        {
          ...OK,
          offsite: {
            state: 'failing',
            last_attempt_at: '2026-12-19T03:00:00Z',
            last_success_at: '2026-12-18T03:00:00Z',
            failing_since: '2026-12-19T03:00:00Z',
            last_error: "The off-site upload failed: rclone isn't installed (not found on PATH).",
            last_check_at: '2026-12-18T03:00:00Z',
            last_snapshot: '2026-12-18T030000Z',
          },
        },
      ],
    });
    renderApp('/settings');

    const facts = await screen.findByLabelText('Off-site copy');
    expect(facts).toHaveTextContent('StatusFailing');
    expect(facts).toHaveTextContent("rclone isn't installed");
    // The banner warns about it too, though the local backups are fine.
    expect(screen.getByRole('complementary', { name: 'Backups' })).toHaveTextContent(
      /The off-site copy is failing since/,
    );
  });
});
