import { fireEvent, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { NotFoundPage } from './pages/NotFoundPage';
import { BackupBanner } from './backup/BackupBanner';
import { setSession } from './auth/session';
import { renderApp, stubFetch } from './test/render';

vi.mock('./pages/NotFoundPage', () => ({ NotFoundPage: vi.fn<() => null>(() => null) }));
vi.mock('./backup/BackupBanner', () => ({ BackupBanner: vi.fn<() => null>(() => null) }));

const BROKEN = new Error('an invented bug');
const broken = () => {
  throw BROKEN;
};

afterEach(() => {
  vi.restoreAllMocks();
  vi.mocked(NotFoundPage).mockImplementation(() => null as never);
  vi.mocked(BackupBanner).mockImplementation(() => null);
});

describe('a page that fails to draw', () => {
  it('says so under the header, logs the error, and leaves for another page', async () => {
    const log = vi.spyOn(console, 'error').mockImplementation(() => undefined);
    vi.mocked(NotFoundPage).mockImplementation(broken);
    stubFetch(200, []);
    renderApp('/no/such/page');

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Something went wrong on this page');
    expect(within(alert).getByRole('button', { name: 'Reload' })).toBeInTheDocument();
    expect(screen.getByRole('navigation', { name: 'Main' })).toBeInTheDocument();
    expect(log.mock.calls.flat()).toContain(BROKEN);

    fireEvent.click(within(alert).getByRole('link', { name: 'Back to the start' }));
    expect(await screen.findByRole('heading', { level: 1, name: 'Recipes' })).toBeInTheDocument();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('says so in place of everything when the frame around the pages fails', async () => {
    const log = vi.spyOn(console, 'error').mockImplementation(() => undefined);
    vi.mocked(BackupBanner).mockImplementation(broken);
    setSession({ auth_required: false, user: null, csrf_token: null });
    stubFetch(200, []);
    renderApp('/');

    expect(await screen.findByRole('alert')).toHaveTextContent('Something went wrong on this page');
    expect(screen.queryByRole('navigation', { name: 'Main' })).toBeNull();
    expect(log.mock.calls.flat()).toContain(BROKEN);
  });
});
