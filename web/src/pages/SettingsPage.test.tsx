import { fireEvent, screen, waitFor } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { fakeApi } from '../test/fakeApi';
import { renderApp } from '../test/render';

describe('settings', () => {
  it('is linked from the header', async () => {
    fakeApi({ 'GET /api/recipes': () => [200, []] });
    renderApp('/');
    fireEvent.click(screen.getByRole('link', { name: 'Settings' }));
    expect(await screen.findByRole('heading', { name: 'Settings', level: 1 })).toBeInTheDocument();
  });

  it('shows the kitchen region and changes it', async () => {
    let stored: string | null = null;
    const calls = fakeApi({
      'GET /api/settings/kitchen-region': () => [200, { region: stored }],
      'PUT /api/settings/kitchen-region': (body) => {
        stored = (body as { region: string | null }).region;
        return [200, { region: stored }];
      },
    });
    renderApp('/settings');

    const group = await screen.findByRole('group', { name: 'Kitchen region' });
    const unset = await screen.findByRole('radio', { name: /not set/i });
    await waitFor(() => expect(unset).toBeChecked());
    expect(group).toHaveTextContent('EU/UK');

    fireEvent.click(screen.getByRole('radio', { name: /EU\/UK/ }));

    await waitFor(() => expect(screen.getByRole('radio', { name: /EU\/UK/ })).toBeChecked());
    expect(calls.filter((c) => c.method === 'PUT')).toEqual([
      { method: 'PUT', path: '/api/settings/kitchen-region', body: { region: 'eu' } },
    ]);

    fireEvent.click(screen.getByRole('radio', { name: /not set/i }));
    await waitFor(() => expect(screen.getByRole('radio', { name: /not set/i })).toBeChecked());
    expect(calls.filter((c) => c.method === 'PUT').at(-1)?.body).toEqual({ region: null });
  });

  it('says so when the setting cannot be saved, and keeps the stored value', async () => {
    fakeApi({
      'GET /api/settings/kitchen-region': () => [200, { region: 'us' }],
      'PUT /api/settings/kitchen-region': () => [500, { detail: 'boom' }],
      // Backups read fine, so the only alert on the page is the kitchen region's.
      'GET /api/backup/status': () => [200, { state: 'not_configured', running: false }],
    });
    renderApp('/settings');

    const us = await screen.findByRole('radio', { name: /^US/ });
    await waitFor(() => expect(us).toBeChecked());
    fireEvent.click(screen.getByRole('radio', { name: /EU\/UK/ }));

    expect(await screen.findByRole('alert')).toHaveTextContent(/could not save/i);
    expect(screen.getByRole('radio', { name: /^US/ })).toBeChecked();
  });
});
