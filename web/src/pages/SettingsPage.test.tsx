import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { fakeApi } from '../test/fakeApi';
import { renderApp } from '../test/render';

describe('settings', () => {
  it('is linked from the header', async () => {
    fakeApi({ 'GET /api/recipes': () => [200, []] });
    renderApp('/');
    fireEvent.click(screen.getByRole('link', { name: 'Settings' }));
    expect(await screen.findByRole('heading', { name: 'Settings', level: 1 })).toBeInTheDocument();
  });

  it('links to the categories and tags page', async () => {
    fakeApi({ 'GET /api/recipes': () => [200, []] });
    renderApp('/settings');
    expect(await screen.findByRole('link', { name: 'Manage categories and tags' })).toHaveAttribute(
      'href',
      '/categories-and-tags',
    );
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
      // Backups, model usage and translation read fine, so the only alert on the page is the kitchen region's.
      'GET /api/settings/translate-imports': () => [200, { on: true }],
      'GET /api/backup/status': () => [200, { state: 'not_configured', running: false }],
      'GET /api/model-usage': () => [
        200,
        { provider: null, model: null, local: null, month_spent_usd: null, monthly_cap_usd: null },
      ],
    });
    renderApp('/settings');

    const us = await screen.findByRole('radio', { name: /^US/ });
    await waitFor(() => expect(us).toBeChecked());
    fireEvent.click(screen.getByRole('radio', { name: /EU\/UK/ }));

    expect(await screen.findByRole('alert')).toHaveTextContent(/could not save/i);
    expect(screen.getByRole('radio', { name: /^US/ })).toBeChecked();
  });
});

/** The export and import section: the backup section below it has alerts of its own. */
function exportSection(): HTMLElement {
  return screen.getByRole('region', { name: 'Export and import' });
}

describe('model reading (#45)', () => {
  it('names the model that reads imports and this month’s spend', async () => {
    fakeApi({
      'GET /api/model-usage': () => [
        200,
        {
          provider: 'anthropic',
          model: 'claude-opus-5-5',
          local: false,
          month_spent_usd: 1.234,
          monthly_cap_usd: 20,
        },
      ],
    });
    renderApp('/settings');
    const section = await screen.findByRole('region', { name: 'Reading imports with a model' });
    expect(
      await within(section).findByText(
        'Imports are read by Claude (claude-opus-5-5) at Anthropic. This month: $1.24 of $20.00.',
      ),
    ).toBeInTheDocument();
  });

  it('says when it is off', async () => {
    fakeApi({
      'GET /api/model-usage': () => [
        200,
        { provider: null, model: null, local: null, month_spent_usd: null, monthly_cap_usd: null },
      ],
    });
    renderApp('/settings');
    expect(await screen.findByText(/^Off: imports are drafted by rules only/)).toBeInTheDocument();
  });
});

describe('export and import', () => {
  afterEach(() => vi.restoreAllMocks());

  // The page's other section, answered so its own alert stays out of the way.
  const REGION = {
    'GET /api/settings/kitchen-region': (): [number, unknown] => [200, { region: null }],
  };

  const zip = () =>
    new File(['PK invented'], 'recipeasy-export-2026-12-18.zip', { type: 'application/zip' });
  const pick = (file: File) =>
    fireEvent.change(screen.getByLabelText('Import an export…'), { target: { files: [file] } });

  it('offers the whole library as a download', async () => {
    fakeApi({
      ...REGION,
      'GET /api/recipes': () => [200, [{ id: 'r1', title: 'Invented toast' }]],
    });
    renderApp('/settings');
    const link = await screen.findByRole('link', { name: 'Export everything' });
    expect(link).toHaveAttribute('href', '/api/export');
    expect(link).toHaveAttribute('download');
  });

  it('offers import only while there are no recipes', async () => {
    fakeApi({
      ...REGION,
      'GET /api/recipes': () => [200, [{ id: 'r1', title: 'Invented toast' }]],
    });
    renderApp('/settings');
    await screen.findByRole('link', { name: 'Export everything' });
    await waitFor(() => expect(screen.queryByText(/import its export/)).not.toBeInTheDocument());
    expect(screen.queryByLabelText('Import an export…')).not.toBeInTheDocument();
  });

  it('imports an export into an empty library after asking, and says what it holds', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true);
    const calls = fakeApi({
      ...REGION,
      'GET /api/recipes': () => [200, []],
      'POST /api/export/import': () => [
        201,
        { recipes: 3, variants: 1, ingredients: 69, tags: 2, photos: 1 },
      ],
    });
    renderApp('/settings');
    await screen.findByLabelText('Import an export…');
    const file = zip();
    pick(file);

    expect(
      await screen.findByText('Imported 3 recipes, 1 variant, 69 ingredients, 2 tags and 1 photo.'),
    ).toBeInTheDocument();
    expect(confirm).toHaveBeenCalledWith(expect.stringMatching(/replace this app's/));
    const post = calls.find((c) => c.method === 'POST');
    expect(post).toBeDefined();
    expect((post!.body as FormData).get('file')).toBe(file);
    // Done: the picker is gone, so the same export cannot be sent twice.
    expect(screen.queryByLabelText('Import an export…')).not.toBeInTheDocument();
    // Said in the live region that was there all along, and focus kept in the section.
    expect(screen.getByText(/^Imported 3 recipes/)).toHaveAttribute('role', 'status');
    expect(screen.getByRole('heading', { name: 'Export and import' })).toHaveFocus();
  });

  it('sends nothing when the import is not confirmed', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(false);
    const calls = fakeApi({ ...REGION, 'GET /api/recipes': () => [200, []] });
    renderApp('/settings');
    await screen.findByLabelText('Import an export…');
    pick(zip());
    expect(calls.filter((c) => c.method === 'POST')).toEqual([]);
  });

  it("shows the server's reason when an export is refused", async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    fakeApi({
      ...REGION,
      'GET /api/recipes': () => [200, []],
      'POST /api/export/import': () => [
        422,
        {
          detail: [
            {
              type: 'value_error',
              loc: ['body', 'recipes', 3, 'lines', 2, 'ingredient_id'],
              msg: 'recipes.3.lines.2.ingredient_id: names no ingredient in the export',
            },
          ],
        },
      ],
    });
    renderApp('/settings');
    await screen.findByLabelText('Import an export…');
    pick(zip());
    expect(await within(exportSection()).findByRole('alert')).toHaveTextContent(
      'Could not import: recipes.3.lines.2.ingredient_id: names no ingredient in the export.',
    );
    // Still offered, to try another file.
    expect(screen.getByLabelText('Import an export…')).toBeInTheDocument();
  });

  it('says the file is too large when the server refuses its size', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    fakeApi({
      ...REGION,
      'GET /api/recipes': () => [200, []],
      'POST /api/export/import': () => [413, 'Request Entity Too Large'],
    });
    renderApp('/settings');
    await screen.findByLabelText('Import an export…');
    pick(zip());
    expect(await within(exportSection()).findByRole('alert')).toHaveTextContent(
      'Could not import: the file is too large.',
    );
  });

  it('says why when the library is not empty after all', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    fakeApi({
      ...REGION,
      'GET /api/recipes': () => [200, []],
      'POST /api/export/import': () => [
        409,
        {
          detail:
            'the library already holds 2 tag(s); an export is imported only into an empty library (a fresh install)',
        },
      ],
    });
    renderApp('/settings');
    await screen.findByLabelText('Import an export…');
    pick(zip());
    expect(await within(exportSection()).findByRole('alert')).toHaveTextContent(
      'Could not import: the library already holds 2 tag(s); an export is imported only into an empty library (a fresh install).',
    );
  });

  it('refuses a file past the upload limit without sending it', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true);
    const calls = fakeApi({ ...REGION, 'GET /api/recipes': () => [200, []] });
    renderApp('/settings');
    await screen.findByLabelText('Import an export…');
    const huge = zip();
    Object.defineProperty(huge, 'size', { value: 2 * 1024 ** 3 + 1 });
    pick(huge);
    expect(await within(exportSection()).findByRole('alert')).toHaveTextContent(
      'Could not import: the file is too large.',
    );
    expect(confirm).not.toHaveBeenCalled();
    expect(calls.filter((c) => c.method === 'POST')).toEqual([]);
  });
});

describe('translating imports (#294)', () => {
  it('is on by default, and turns off and on again', async () => {
    let on = true;
    const calls = fakeApi({
      'GET /api/settings/translate-imports': () => [200, { on }],
      'PUT /api/settings/translate-imports': (body) => {
        on = (body as { on: boolean }).on;
        return [200, { on }];
      },
    });
    renderApp('/settings');

    const box = await screen.findByRole('checkbox', {
      name: 'Translate imported recipes into English',
    });
    await waitFor(() => expect(box).toBeChecked());
    fireEvent.click(box);
    await waitFor(() => expect(box).not.toBeChecked());
    fireEvent.click(box);
    await waitFor(() => expect(box).toBeChecked());
    expect(calls.filter((c) => c.method === 'PUT' && c.path.endsWith('translate-imports'))).toEqual(
      [
        { method: 'PUT', path: '/api/settings/translate-imports', body: { on: false } },
        { method: 'PUT', path: '/api/settings/translate-imports', body: { on: true } },
      ],
    );
  });

  it('says so when it cannot be saved, and keeps the stored value', async () => {
    fakeApi({
      'GET /api/settings/translate-imports': () => [200, { on: true }],
      'PUT /api/settings/translate-imports': () => [500, { detail: 'boom' }],
    });
    renderApp('/settings');
    const section = await screen.findByRole('region', { name: 'Translating imports' });
    const box = await within(section).findByRole('checkbox');
    await waitFor(() => expect(box).toBeChecked());
    fireEvent.click(box);
    expect(await within(section).findByRole('alert')).toHaveTextContent(/could not save/i);
    expect(box).toBeChecked();
  });
});
