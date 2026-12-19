import { act, fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { renderApp, stubFetch } from '../test/render';
import { reportReachable } from './connection';
import { OfflineBanner, OfflineLock } from './OfflineParts';
import { EMPTY_STATE, savedAgo } from './policy';
import { updateOfflineState } from './store';

const MINUTE = 60_000;

describe('savedAgo', () => {
  it('says how old the copy is, in rounded-down units', () => {
    const now = 100 * 24 * 60 * MINUTE;
    expect(savedAgo(now - 30_000, now)).toBe('just now');
    expect(savedAgo(now - 5 * MINUTE, now)).toBe('5 min ago');
    expect(savedAgo(now - 59 * MINUTE, now)).toBe('59 min ago');
    expect(savedAgo(now - 3 * 60 * MINUTE - 59 * MINUTE, now)).toBe('3 h ago');
    expect(savedAgo(now - 25 * 60 * MINUTE, now)).toBe('1 day ago');
    expect(savedAgo(now - 3 * 24 * 60 * MINUTE, now)).toBe('3 days ago');
  });
});

describe('OfflineBanner', () => {
  it('shows nothing while the server is reachable', () => {
    render(<OfflineBanner />);
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });

  it("says it is offline, how old the device's copy is, and that edits are kept as drafts", () => {
    updateOfflineState(() => ({ ...EMPTY_STATE, syncedAt: Date.now() - 2 * 60 * MINUTE }));
    reportReachable(false);
    render(<OfflineBanner />);
    expect(screen.getByRole('status')).toHaveTextContent(
      'Offline. Showing the copy saved on this device 2 h ago. A recipe written or edited now is kept as a draft on this device, to upload later.',
    );
  });

  it('says when nothing is saved yet, and when storage ran out', () => {
    reportReachable(false);
    const { unmount } = render(<OfflineBanner />);
    expect(screen.getByRole('status')).toHaveTextContent(
      'Offline. Nothing is saved on this device yet: only what is already open will show.',
    );
    unmount();
    updateOfflineState(() => ({ ...EMPTY_STATE, syncedAt: Date.now(), storageFull: true }));
    render(<OfflineBanner />);
    expect(screen.getByRole('status')).toHaveTextContent(
      'Storage ran out, so some recipes or photos are missing.',
    );
  });

  it('appears and goes as the connection does', () => {
    render(<OfflineBanner />);
    act(() => reportReachable(false));
    expect(screen.getByRole('status')).toHaveTextContent('Offline.');
    act(() => reportReachable(true));
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });
});

describe('OfflineLock', () => {
  function Editor() {
    return (
      <form>
        <label>
          Title <input defaultValue="" />
        </label>
        <button type="submit">Save</button>
      </form>
    );
  }

  it('disables every field and button while offline, keeping what was typed', () => {
    render(
      <OfflineLock>
        <Editor />
      </OfflineLock>,
    );
    const title = screen.getByRole('textbox', { name: 'Title' });
    fireEvent.change(title, { target: { value: 'Rye crackers' } });
    expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled();

    act(() => reportReachable(false));
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled();
    expect(title).toBeDisabled();
    expect(screen.getByRole('status')).toHaveTextContent(
      'Editing is off while offline: nothing can be saved until the connection is back.',
    );

    act(() => reportReachable(true));
    expect(screen.getByRole('textbox', { name: 'Title' })).toHaveValue('Rye crackers');
    expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled();
  });

  // A recipe's own editors are not locked: offline they start a draft (#106).
  it.each(['/ingredients/new', '/settings', '/categories-and-tags'])(
    'locks the editor at %s while offline',
    async (path) => {
      stubFetch(200, []);
      reportReachable(false);
      renderApp(path);
      expect(
        await screen.findByText(
          'Editing is off while offline: nothing can be saved until the connection is back.',
        ),
      ).toBeInTheDocument();
      expect(document.querySelector('fieldset.offline-lock')).toBeDisabled();
    },
  );
});

describe('the recipe list offline', () => {
  it('keeps "New recipe", which starts a draft on the device', async () => {
    stubFetch(200, []);
    reportReachable(false);
    renderApp('/');
    expect(await screen.findByRole('link', { name: 'New recipe' })).toHaveAttribute(
      'href',
      '/recipes/new',
    );
  });
});
