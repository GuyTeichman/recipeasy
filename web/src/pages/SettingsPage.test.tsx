import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { setSession } from '../auth/session';
import { type Answer, fakeApi } from '../test/fakeApi';
import { renderApp } from '../test/render';
import { settingsRow } from '../test/settings';
import { download } from '../download';

// The download itself is the browser's: the tests check that it is started, and with what.
vi.mock('../download', () => ({ download: vi.fn<(url: string) => void>() }));

// Invented accounts.
const DANA = { id: 'u-dana', username: 'Dana', role: 'owner' as const };
const EZRA = { id: 'u-ezra', username: 'Ezra', role: 'reader' as const };
const signedIn = (user: typeof DANA | typeof EZRA) =>
  setSession({ auth_required: true, user, csrf_token: 'token' });

/** The names of the rows (settings) in one group, in order. */
async function rows(group: string): Promise<string[]> {
  const found = await screen.findByRole('region', { name: group });
  return within(found)
    .getAllByRole('heading', { level: 3 })
    .map((heading) => heading.textContent ?? '');
}

/** The page's text outside the folds for whoever runs the server. */
function mainText(): string {
  const copy = document.body.cloneNode(true) as HTMLElement;
  for (const fold of copy.querySelectorAll('details')) fold.remove();
  return copy.textContent ?? '';
}

/** What only whoever runs the server needs: never in the page's main text (#389). */
const SERVER_WORDS = ['RECIPEASY_', '.env', 'docs/', '`', 'ant auth'];

const NOT_SET_UP = {
  state: 'not_configured',
  running: false,
  target: null,
  last_attempt_at: null,
  last_success_at: null,
  failing_since: null,
  last_snapshot: null,
  last_error: null,
  warning: null,
  warning_summary: null,
  files: null,
  bytes: null,
  snapshots: null,
  offsite: null,
};

const CLAUDE = {
  provider: 'anthropic',
  model: 'claude-opus-5-5',
  text_model: null,
  local: false,
  default: true,
  problem: null,
  picture_problem: null,
  note: null,
};
const LOCAL = {
  ...CLAUDE,
  provider: 'ollama',
  model: 'llava',
  text_model: 'gemma',
  local: true,
  default: false,
};

describe('the groups (#389)', () => {
  it('puts an owner’s settings in five groups, a row each', async () => {
    signedIn(DANA);
    fakeApi({});
    renderApp('/settings');
    const groups = (await screen.findAllByRole('heading', { level: 2 })).map((h) => h.textContent);
    expect(groups).toEqual(['Kitchen', 'Library', 'Imports and backups', 'This device', 'You']);
    expect(await rows('Kitchen')).toEqual(['Eggs you buy', 'Kitniyot at Passover']);
    expect(await rows('Library')).toEqual([
      'Ingredients',
      'Categories and tags',
      'Export and import',
    ]);
    expect(await rows('Imports and backups')).toEqual([
      'Backups',
      'Reading imports with a model',
      'Translating imports',
    ]);
    // No photo row without a service worker, as in tests (#412).
    expect(await rows('This device')).toEqual(['Offline copy']);
    expect(await rows('You')).toEqual(['Account', 'Password', 'Accounts']);
  });

  it('has the five groups as its only named regions, not each row', async () => {
    signedIn(DANA);
    fakeApi({});
    renderApp('/settings');
    await settingsRow('Translating imports');
    const regions = screen
      .getAllByRole('region')
      .map((region) => region.getAttribute('aria-label') ?? region.getAttribute('aria-labelledby'));
    expect(regions).toEqual([
      'kitchen-heading',
      'library-heading',
      'imports-heading',
      'device-heading',
      'you-heading',
    ]);
  });

  it('signs out from the Account row, saying what signing out deletes', async () => {
    signedIn(DANA);
    fakeApi({});
    renderApp('/settings');
    const account = await settingsRow('Account');
    expect(account).toHaveTextContent('Signed in as Dana (owner).');
    expect(within(account).getByRole('button', { name: 'Sign out' })).toBeVisible();
    expect(account).toHaveTextContent('Signing out deletes this device’s offline copy and drafts.');
    expect(screen.queryByRole('heading', { name: 'Sign out' })).not.toBeInTheDocument();
  });

  it('shows a reader only what they may use, and asks for nothing else', async () => {
    signedIn(EZRA);
    const calls = fakeApi({});
    renderApp('/settings');
    expect(await rows('You')).toEqual(['Account', 'Password']);
    expect(await rows('Library')).toEqual(['Ingredients']);
    const groups = screen.getAllByRole('heading', { level: 2 }).map((h) => h.textContent);
    // What this device keeps offline is the reader's own choice too (#412).
    expect(groups).toEqual(['Library', 'This device', 'You']);
    expect(calls.filter((call) => call.path.startsWith('/api/settings'))).toEqual([]);
    expect(calls.filter((call) => call.path.startsWith('/api/backup'))).toEqual([]);
  });

  it('has no You group before accounts exist (the first owner is made on the server)', async () => {
    fakeApi({});
    renderApp('/settings');
    await screen.findByRole('region', { name: 'Kitchen' });
    expect(screen.queryByRole('region', { name: 'You' })).not.toBeInTheDocument();
  });

  it('says in plain words what is off, with the server’s names in one fold', async () => {
    fakeApi({
      'GET /api/readers': () => [200, { readers: [], installed: null }],
      'GET /api/backup/status': () => [200, NOT_SET_UP],
    });
    renderApp('/settings');
    const group = await screen.findByRole('region', { name: 'Imports and backups' });
    await within(group).findByText(/^Off: imports are drafted by rules only/);
    await within(group).findByText('Not set up');
    expect(await settingsRow('Backups')).toHaveTextContent('Your recipes are not being backed up.');
    for (const word of SERVER_WORDS) expect(mainText()).not.toContain(word);

    const folds = document.querySelectorAll('details');
    expect(folds).toHaveLength(1);
    const fold = within(group).getByText('Details for whoever runs the server').closest('details')!;
    for (const word of [
      'RECIPEASY_BACKUP_DIR',
      '.env',
      'docs/backup.md',
      'RECIPEASY_EXTRACT_PROVIDER',
      'docs/model-extraction.md',
    ])
      expect(fold).toHaveTextContent(word);
  });

  it('keeps the server’s names in the fold while things fail, and fits the fold to the state', async () => {
    // The server's own plain words for these failures (backup.py, offsite.py, providers/anthropic.py).
    fakeApi({
      'GET /api/readers': () => [
        200,
        {
          readers: [
            {
              ...CLAUDE,
              problem:
                'No Claude credentials on the server: whoever runs it can sign in to Claude again or give it a key',
            },
            LOCAL,
          ],
          installed: [{ name: 'llava', size_gb: null }],
        },
      ],
      'GET /api/backup/status': () => [
        200,
        {
          ...NOT_SET_UP,
          state: 'failing',
          target: 'D:\\recipeasy-backups',
          last_attempt_at: '2026-12-19T03:00:00Z',
          failing_since: '2026-12-19T03:00:00Z',
          last_error:
            'The backup folder is on the same drive (volume) as the data (D:\\recipeasy-backups), so a failing ' +
            'drive would take both. Choose a folder on a second drive.',
          offsite: {
            state: 'failing',
            last_attempt_at: '2026-12-18T03:00:00Z',
            last_success_at: null,
            failing_since: '2026-12-18T03:00:00Z',
            last_error:
              'The off-site copy is half set up: it needs both a repository and a password file.',
            last_check_at: null,
            last_snapshot: null,
          },
        },
      ],
    });
    renderApp('/settings');
    const backups = await settingsRow('Backups');
    await waitFor(() => expect(within(backups).getByRole('status')).toHaveTextContent('Failing'));
    expect(backups).toHaveTextContent('Choose a folder on a second drive.');
    expect(backups).toHaveTextContent('it needs both a repository and a password file');
    expect(
      await screen.findByText(/^Not usable now: No Claude credentials on the server/),
    ).toBeVisible();
    for (const word of SERVER_WORDS) expect(mainText()).not.toContain(word);

    const fold = screen.getByText('Details for whoever runs the server').closest('details')!;
    // Set up already: how to fix a failure, not how to turn them on.
    expect(fold).not.toHaveTextContent('To turn them on');
    for (const word of [
      'docs/backup.md',
      'The banner',
      'RECIPEASY_OFFSITE_REPO',
      'RECIPEASY_OFFSITE_PASSWORD_FILE',
      'ant auth login',
      'RECIPEASY_ANTHROPIC_API_KEY',
      'ollama pull llava',
    ])
      expect(fold).toHaveTextContent(word);
  });
});

describe('a choice while it saves (#477)', () => {
  it('shows the eggs’ choice at once, keeps the radios usable, and saves the last one made meanwhile', async () => {
    let answer: (answer: Answer) => void = () => undefined;
    let stored: string | null = null;
    const calls = fakeApi({
      // Every page is refetched after a save (the eggs show on each), this setting too.
      'GET /api/settings/kitchen-region': () => [200, { region: stored }],
      'PUT /api/settings/kitchen-region': () => new Promise<Answer>((done) => (answer = done)),
    });
    renderApp('/settings');
    const row = await settingsRow('Eggs you buy');
    const eu = await within(row).findByRole('radio', { name: /EU\/UK/ });
    const us = within(row).getByRole('radio', { name: /^US/ });
    eu.focus();
    fireEvent.click(eu);
    await waitFor(() => expect(calls.filter((c) => c.method === 'PUT')).toHaveLength(1));
    // Shown as chosen while it saves, and not disabled, which would drop the keyboard's focus.
    expect(eu).toBeChecked();
    expect(eu).toBeEnabled();
    expect(eu).toHaveFocus();
    expect(within(row).getByRole('status')).toHaveTextContent('Saving…');
    expect(within(row).getByRole('group')).not.toHaveAttribute('aria-busy');

    // A second choice meanwhile is shown, and sent once the first is saved: never lost.
    fireEvent.click(us);
    expect(us).toBeChecked();
    expect(calls.filter((c) => c.method === 'PUT')).toHaveLength(1);
    stored = 'eu';
    answer([200, { region: stored }]);
    await waitFor(() => expect(calls.filter((c) => c.method === 'PUT')).toHaveLength(2));
    expect(us).toBeChecked();
    stored = 'us';
    answer([200, { region: stored }]);
    await waitFor(() => expect(within(row).getByRole('status')).toBeEmptyDOMElement());
    expect(us).toBeChecked();
    expect(calls.filter((c) => c.method === 'PUT')).toEqual([
      { method: 'PUT', path: '/api/settings/kitchen-region', body: { region: 'eu' } },
      { method: 'PUT', path: '/api/settings/kitchen-region', body: { region: 'us' } },
    ]);
  });

  it('says on the page the cook went on to when a save ends in failure after they left', async () => {
    let answer: (answer: Answer) => void = () => undefined;
    fakeApi({
      'GET /api/recipes': () => [200, []],
      'GET /api/settings/kitchen-region': () => [200, { region: 'us' }],
      'PUT /api/settings/kitchen-region': () => new Promise<Answer>((done) => (answer = done)),
    });
    renderApp('/settings');
    const row = await settingsRow('Eggs you buy');
    const eu = await within(row).findByRole('radio', { name: /EU\/UK/ });
    await waitFor(() => expect(within(row).getByRole('radio', { name: /^US/ })).toBeChecked());
    fireEvent.click(eu);
    expect(eu).toBeChecked(); // shown as chosen while it saves
    fireEvent.click(screen.getByRole('link', { name: 'Recipes' }));
    await screen.findByRole('heading', { level: 1, name: /Recipes/ });
    answer([500, { detail: 'boom' }]);
    // The cook last saw it chosen: the page they are on now says it was not saved.
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Your change to “Eggs you buy” was not saved. Open Settings to see what is saved, and try again.',
    );
  });

  it('shows the translation box’s change at once, and saves a second click made meanwhile', async () => {
    let answer: (answer: Answer) => void = () => undefined;
    const calls = fakeApi({
      'GET /api/settings/translate-imports': () => [200, { on: true }],
      'PUT /api/settings/translate-imports': () => new Promise<Answer>((done) => (answer = done)),
    });
    renderApp('/settings');
    const row = await settingsRow('Translating imports');
    const box = await within(row).findByRole('checkbox', {
      name: 'Translate imported recipes into English',
    });
    await waitFor(() => expect(box).toBeChecked());
    fireEvent.click(box);
    await waitFor(() => expect(calls.filter((c) => c.method === 'PUT')).toHaveLength(1));
    expect(box).not.toBeChecked();
    expect(box).toBeEnabled();
    expect(box).not.toHaveAttribute('aria-busy');
    expect(within(row).getByRole('status')).toHaveTextContent('Saving…');
    fireEvent.click(box);
    expect(box).toBeChecked();
    answer([200, { on: false }]);
    await waitFor(() => expect(calls.filter((c) => c.method === 'PUT')).toHaveLength(2));
    answer([200, { on: true }]);
    await waitFor(() => expect(within(row).getByRole('status')).toBeEmptyDOMElement());
    expect(box).toBeChecked();
    expect(calls.filter((c) => c.method === 'PUT')).toEqual([
      { method: 'PUT', path: '/api/settings/translate-imports', body: { on: false } },
      { method: 'PUT', path: '/api/settings/translate-imports', body: { on: true } },
    ]);
  });

  it('shows the default reader at once, keeps it usable, and saves the models changed meanwhile', async () => {
    let answer: (answer: Answer) => void = () => undefined;
    const installed = [
      { name: 'gemma', size_gb: 8.1 },
      { name: 'llava', size_gb: null },
    ];
    const calls = fakeApi({
      'GET /api/readers': () => [200, { readers: [CLAUDE, LOCAL], installed }],
      'PUT /api/readers': () => new Promise<Answer>((done) => (answer = done)),
    });
    renderApp('/settings');
    const row = await settingsRow('Reading imports with a model');
    const local = await within(row).findByRole('radio', { name: /^A model on this PC/ });
    const claude = within(row).getByRole('radio', { name: /^Claude/ });
    await waitFor(() => expect(claude).toBeChecked());
    local.focus();
    fireEvent.click(local);
    await waitFor(() => expect(calls.filter((c) => c.method === 'PUT')).toHaveLength(1));
    expect(local).toBeChecked();
    expect(local).toBeEnabled();
    expect(local).toHaveFocus();
    expect(within(row).getByRole('status')).toHaveTextContent('Saving…');

    const pictures = within(row).getByLabelText('On this PC, pictures and scans are read by');
    expect(pictures).toBeEnabled();
    fireEvent.change(pictures, { target: { value: 'gemma' } });
    expect(pictures).toHaveValue('gemma');
    // Then the text model too: both changes go in the one sent next, neither replacing the other.
    const words = within(row).getByLabelText('On this PC, text is read and translated by');
    fireEvent.change(words, { target: { value: 'llava' } });
    expect(words).toHaveValue('llava');
    expect(pictures).toHaveValue('gemma');
    expect(calls.filter((c) => c.method === 'PUT')).toHaveLength(1);

    answer([200, { readers: [{ ...LOCAL, default: true }, CLAUDE], installed }]);
    await waitFor(() => expect(calls.filter((c) => c.method === 'PUT')).toHaveLength(2));
    answer([
      200,
      {
        readers: [{ ...LOCAL, model: 'gemma', text_model: 'llava', default: true }, CLAUDE],
        installed,
      },
    ]);
    await waitFor(() => expect(within(row).getByRole('status')).toBeEmptyDOMElement());
    expect(local).toBeChecked();
    expect(pictures).toHaveValue('gemma');
    expect(words).toHaveValue('llava');
    expect(calls.filter((c) => c.method === 'PUT').map((c) => c.body)).toEqual([
      { reader: 'ollama' },
      { image_model: 'gemma', text_model: 'llava' },
    ]);
  });
});

describe('settings', () => {
  it("is in the header's gear menu", async () => {
    fakeApi({ 'GET /api/recipes': () => [200, []] });
    renderApp('/');
    fireEvent.click(screen.getByRole('button', { name: 'Settings' }));
    fireEvent.click(screen.getByRole('menuitem', { name: 'Settings' }));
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

    const group = await screen.findByRole('group', { name: 'Eggs you buy' });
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
      'GET /api/readers': () => [200, { readers: [], installed: null }],
      // The other sections read fine, so the only alert on the page is the kitchen region's.
      'GET /api/settings/kitniyot': () => [200, { on: true }],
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

  it('keeps "Could not save" when a change back was dropped, until the server is read (#477)', async () => {
    // EU/UK is sent and reaches the server, its answer lost; US, chosen back meanwhile, is never sent.
    let stored: string | null = 'us';
    let answer: (answer: Answer) => void = () => undefined;
    let sent = false;
    fakeApi({
      'GET /api/settings/kitchen-region': async () => {
        await new Promise((done) => setTimeout(done, 50));
        return [200, { region: stored }];
      },
      'PUT /api/settings/kitchen-region': (body) => {
        stored = (body as { region: string | null }).region;
        sent = true;
        return new Promise<Answer>((done) => (answer = done));
      },
    });
    renderApp('/settings');
    const section = await settingsRow('Eggs you buy');
    const us = await within(section).findByRole('radio', { name: /^US/ });
    await waitFor(() => expect(us).toBeChecked());
    fireEvent.click(within(section).getByRole('radio', { name: /EU\/UK/ }));
    fireEvent.click(us);
    await waitFor(() => expect(sent).toBe(true));
    answer([502, { detail: 'Bad gateway' }]);
    expect(await within(section).findByRole('alert')).toHaveTextContent(/could not save/i);
    // Read again: the server holds EU/UK, not the US the cook chose last.
    await waitFor(() =>
      expect(within(section).getByRole('radio', { name: /EU\/UK/ })).toBeChecked(),
    );
    expect(within(section).getByRole('alert')).toHaveTextContent(/could not save/i);
  });

  it('says nothing failed when the server holds the region after all (#477)', async () => {
    // The save reaches the server, but its answer is lost on the way back.
    let stored: string | null = 'us';
    const calls = fakeApi({
      'GET /api/settings/kitchen-region': () => [200, { region: stored }],
      'PUT /api/settings/kitchen-region': (body) => {
        stored = (body as { region: string | null }).region;
        return [502, { detail: 'Bad gateway' }];
      },
    });
    renderApp('/settings');
    const section = await settingsRow('Eggs you buy');
    const us = await within(section).findByRole('radio', { name: /^US/ });
    await waitFor(() => expect(us).toBeChecked());
    fireEvent.click(within(section).getByRole('radio', { name: /not set/i }));
    await waitFor(() =>
      expect(
        calls.filter((c) => c.method === 'GET' && c.path === '/api/settings/kitchen-region').length,
      ).toBeGreaterThan(1),
    );
    await waitFor(() => expect(within(section).getByRole('status')).toBeEmptyDOMElement());
    await waitFor(() =>
      expect(within(section).getByRole('radio', { name: /not set/i })).toBeChecked(),
    );
    expect(within(section).queryByRole('alert')).not.toBeInTheDocument();
  });
});

/** The export and import section: the backup section below it has alerts of its own. */
function exportSection(): HTMLElement {
  return screen
    .getByRole('heading', { level: 3, name: 'Export and import' })
    .closest<HTMLElement>('.settings-row')!;
}

describe('model reading (#45, #442)', () => {
  const claude = {
    provider: 'anthropic',
    model: 'claude-opus-5-5',
    text_model: null,
    local: false,
    default: true,
    problem: null,
    picture_problem: null,
    note: null,
  };
  const local = {
    ...claude,
    provider: 'ollama',
    model: 'llava',
    text_model: 'gemma',
    local: true,
    default: false,
  };
  const USAGE = {
    provider: 'anthropic',
    model: 'claude-opus-5-5',
    local: false,
    month_spent_usd: 1.234,
    monthly_cap_usd: 20,
  };
  const section = () => settingsRow('Reading imports with a model');
  const radio = async (name: RegExp) => within(await section()).findByRole('radio', { name });

  it('shows both readers, the models on this PC and the month’s spend, and saves a choice', async () => {
    let stored: unknown = null;
    let provider = 'anthropic';
    let now = local;
    fakeApi({
      'GET /api/model-usage': () => [200, USAGE],
      'GET /api/readers': () => [
        200,
        {
          readers: [claude, local],
          installed: [
            { name: 'gemma', size_gb: 8.1 },
            { name: 'llava', size_gb: null },
          ],
        },
      ],
      'PUT /api/readers': (body) => {
        stored = body;
        const { reader, image_model, text_model } = body as Record<string, string>;
        provider = reader ?? provider;
        now = {
          ...now,
          model: image_model ?? now.model,
          text_model: text_model ?? now.text_model,
        };
        const readers = provider === 'ollama' ? [now, claude] : [claude, now];
        return [
          200,
          {
            readers,
            installed: [
              { name: 'gemma', size_gb: 8.1 },
              { name: 'llava', size_gb: null },
            ],
          },
        ];
      },
    });
    renderApp('/settings');
    expect(await radio(/^Claude/)).toBeChecked();
    expect(within(await section()).getByText('Claude this month: $1.24 of $20.00.')).toBeVisible();

    fireEvent.click(await radio(/^A model on this PC/));
    await waitFor(async () => expect(await radio(/^A model on this PC/)).toBeChecked());
    expect(stored).toEqual({ reader: 'ollama' }); // only what was changed

    fireEvent.change(screen.getByLabelText('On this PC, pictures and scans are read by'), {
      target: { value: 'gemma' },
    });
    await waitFor(() => expect(stored).toEqual({ image_model: 'gemma' }));
    // One model does both now, and stays so when it is changed.
    const words = screen.getByLabelText('On this PC, text is read and translated by');
    await waitFor(() => expect(words).toHaveDisplayValue('The same model'));
    fireEvent.change(screen.getByLabelText('On this PC, pictures and scans are read by'), {
      target: { value: 'llava' },
    });
    await waitFor(() => expect(stored).toEqual({ image_model: 'llava', text_model: 'llava' }));
    expect(screen.getAllByRole('option', { name: 'gemma (8.1 GB)' })).toHaveLength(2);
  });

  it('says why one cannot be used, and checks again when asked', async () => {
    const down = { ...local, problem: 'Ollama is not running on this PC' };
    fakeApi({
      'GET /api/readers': (_body, query) => [
        200,
        query.get('fresh') === 'true'
          ? {
              readers: [claude, local],
              installed: [
                { name: 'gemma', size_gb: 8.1 },
                { name: 'llava', size_gb: null },
              ],
            }
          : { readers: [claude, down], installed: null },
      ],
    });
    renderApp('/settings');
    expect(
      await screen.findByText('Not usable now: Ollama is not running on this PC.'),
    ).toBeInTheDocument();
    const model = screen.getByLabelText('On this PC, text is read and translated by');
    expect(model).toBeDisabled();
    expect(model).toHaveValue('gemma');
    fireEvent.click(screen.getByRole('button', { name: 'Check again' }));
    await waitFor(() => expect(screen.queryByText(/^Not usable now/)).toBeNull());
    expect(model).toBeEnabled();
  });

  it('says when the model for pictures is not here, though the one for text is', async () => {
    const text = { ...local, picture_problem: 'The model llava is not on this PC' };
    fakeApi({
      'GET /api/readers': () => [
        200,
        { readers: [claude, text], installed: [{ name: 'gemma', size_gb: 8.1 }] },
      ],
    });
    renderApp('/settings');
    expect(
      await screen.findByText('Text only for now: The model llava is not on this PC.'),
    ).toBeInTheDocument();
    expect(screen.getByRole('option', { name: 'llava (not on this PC)' })).toBeInTheDocument();
  });

  it('says so when a choice cannot be saved, in the server’s words', async () => {
    fakeApi({
      'GET /api/readers': () => [
        200,
        { readers: [claude, local], installed: [{ name: 'llava', size_gb: null }] },
      ],
      'PUT /api/readers': () => [422, { detail: [{ loc: ['body'], msg: 'gemma is gone' }] }],
    });
    renderApp('/settings');
    expect(within(await section()).queryByText(/not on this PC/)).toBeNull();
    expect(await screen.findByRole('option', { name: 'gemma (not on this PC)' })).toBeVisible();
    fireEvent.click(await radio(/^A model on this PC/));
    expect(await within(await section()).findByRole('alert')).toHaveTextContent('Gemma is gone.');
    expect(await radio(/^Claude/)).toBeChecked();
  });

  it('says when it is off', async () => {
    fakeApi({ 'GET /api/readers': () => [200, { readers: [], installed: null }] });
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

  it('checks the photos first, then downloads the export (#358)', async () => {
    const calls = fakeApi({
      ...REGION,
      'GET /api/recipes': () => [200, [{ id: 'r1', title: 'Invented toast' }]],
      'GET /api/export/check': () => [200, { missing: [] }],
    });
    renderApp('/settings');
    fireEvent.click(await screen.findByRole('link', { name: 'Export everything' }));
    await waitFor(() => expect(download).toHaveBeenCalledWith('/api/export'));
    expect(calls.filter((c) => c.path === '/api/export/check')).toHaveLength(1);
    expect(within(exportSection()).queryByRole('alert')).not.toBeInTheDocument();
  });

  it('names each recipe and variant whose photos are missing, and downloads nothing (#358)', async () => {
    vi.mocked(download).mockClear();
    fakeApi({
      ...REGION,
      'GET /api/recipes': () => [200, [{ id: 'r1', title: 'Invented toast' }]],
      'GET /api/export/check': () => [
        200,
        {
          missing: [
            {
              recipe_id: 'r-tart',
              variant_id: null,
              photo: true,
              step_photos: 0,
              text: '"Invented plum tart": the photo',
            },
            {
              recipe_id: 'r-tart',
              variant_id: 'v-almond',
              photo: true,
              step_photos: 0,
              text: '"Invented plum tart", variant "Almond": the photo',
            },
            {
              recipe_id: 'r-loaf',
              variant_id: null,
              photo: true,
              step_photos: 2,
              text: '"Invented rye loaf": the photo and 2 step photos',
            },
          ],
        },
      ],
    });
    renderApp('/settings');
    fireEvent.click(await screen.findByRole('link', { name: 'Export everything' }));
    const alert = await within(exportSection()).findByRole('alert');
    // 1 + 1 + (1 + 2) = 5 photos.
    expect(alert).toHaveTextContent(
      'Could not export: 5 photos are missing from the data folder, and an export without them could not be imported.',
    );
    const items = within(alert).getAllByRole('listitem');
    expect(items.map((item) => item.textContent)).toEqual([
      '"Invented plum tart": the photo',
      '"Invented plum tart", variant "Almond": the photo',
      '"Invented rye loaf": the photo and 2 step photos',
    ]);
    // Each opens the recipe or variant to fix.
    expect(within(items[0]!).getByRole('link')).toHaveAttribute('href', '/recipes/r-tart');
    expect(within(items[1]!).getByRole('link')).toHaveAttribute(
      'href',
      '/recipes/r-tart/variants/v-almond',
    );
    expect(within(items[2]!).getByRole('link')).toHaveAttribute('href', '/recipes/r-loaf');
    expect(alert).toHaveTextContent(
      'Copy them back from a backup, upload each photo again or remove it, then export again.',
    );
    expect(download).not.toHaveBeenCalled();
  });

  it('words one missing photo as one (#358)', async () => {
    fakeApi({
      ...REGION,
      'GET /api/recipes': () => [200, [{ id: 'r1', title: 'Invented toast' }]],
      'GET /api/export/check': () => [
        200,
        {
          missing: [
            {
              recipe_id: 'r1',
              variant_id: null,
              photo: true,
              step_photos: 0,
              text: '"Invented toast": the photo',
            },
          ],
        },
      ],
    });
    renderApp('/settings');
    fireEvent.click(await screen.findByRole('link', { name: 'Export everything' }));
    const alert = await within(exportSection()).findByRole('alert');
    expect(alert).toHaveTextContent(
      'Could not export: a photo is missing from the data folder, and an export without it could not be imported.',
    );
    expect(alert).toHaveTextContent(
      'Copy it back from a backup, upload the photo again, or remove it, then export again.',
    );
  });

  it('says to check the server when the check gets no answer (#358)', async () => {
    vi.mocked(download).mockClear();
    fakeApi({
      ...REGION,
      'GET /api/recipes': () => [200, [{ id: 'r1', title: 'Invented toast' }]],
      'GET /api/export/check': () => [502, 'Bad Gateway'],
    });
    renderApp('/settings');
    fireEvent.click(await screen.findByRole('link', { name: 'Export everything' }));
    expect(await within(exportSection()).findByRole('alert')).toHaveTextContent(
      'Could not export. Check that the server is running, then try again.',
    );
    expect(download).not.toHaveBeenCalled();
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
    const section = await settingsRow('Translating imports');
    const box = await within(section).findByRole('checkbox');
    await waitFor(() => expect(box).toBeChecked());
    fireEvent.click(box);
    expect(await within(section).findByRole('alert')).toHaveTextContent(/could not save/i);
    expect(box).toBeChecked();
  });

  it('keeps "Could not save" when a click back was dropped, until the server is read (#477)', async () => {
    // Off is sent and reaches the server, its answer lost; on, clicked back meanwhile, is never sent.
    let on = true;
    let answer: (answer: Answer) => void = () => undefined;
    let sent = false;
    fakeApi({
      'GET /api/settings/translate-imports': async () => {
        await new Promise((done) => setTimeout(done, 50));
        return [200, { on }];
      },
      'PUT /api/settings/translate-imports': (body) => {
        on = (body as { on: boolean }).on;
        sent = true;
        return new Promise<Answer>((done) => (answer = done));
      },
    });
    renderApp('/settings');
    const section = await settingsRow('Translating imports');
    const box = await within(section).findByRole('checkbox');
    await waitFor(() => expect(box).toBeChecked());
    fireEvent.click(box);
    fireEvent.click(box);
    await waitFor(() => expect(sent).toBe(true));
    answer([502, { detail: 'Bad gateway' }]);
    expect(await within(section).findByRole('alert')).toHaveTextContent(/could not save/i);
    // Read again: the server holds off, not the on the cook clicked last.
    await waitFor(() => expect(box).not.toBeChecked());
    expect(within(section).getByRole('alert')).toHaveTextContent(/could not save/i);
  });

  it('says nothing failed when the server holds the change after all (#477)', async () => {
    // The save reaches the server, but its answer is lost on the way back.
    let on = true;
    const calls = fakeApi({
      'GET /api/settings/translate-imports': () => [200, { on }],
      'PUT /api/settings/translate-imports': (body) => {
        on = (body as { on: boolean }).on;
        return [502, { detail: 'Bad gateway' }];
      },
    });
    renderApp('/settings');
    const section = await settingsRow('Translating imports');
    const box = await within(section).findByRole('checkbox');
    await waitFor(() => expect(box).toBeChecked());
    fireEvent.click(box);
    await waitFor(() =>
      expect(
        calls.filter((c) => c.method === 'GET' && c.path === '/api/settings/translate-imports')
          .length,
      ).toBeGreaterThan(1),
    );
    await waitFor(() => expect(within(section).getByRole('status')).toBeEmptyDOMElement());
    await waitFor(() => expect(box).not.toBeChecked());
    expect(within(section).queryByRole('alert')).not.toBeInTheDocument();
  });
});
