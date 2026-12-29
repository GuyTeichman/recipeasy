import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { QueryClient } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { getGetTagRunQueryKey } from '../api/generated/recipeasy';
import type {
  PendingSuggestionOut,
  TagNodeOut,
  TagRunOut,
  TagSuggestionEstimate,
} from '../api/generated/recipeasy.schemas';
import { setSession } from '../auth/session';
import { reportReachable } from '../offline/connection';
import { createQueryClient } from '../queryClient';
import { fakeApi, type Routes } from '../test/fakeApi';
import { renderApp } from '../test/render';
import { POLL_MS } from './SuggestTagsPage';

// Suggesting type tags for untagged recipes (#288) as a run on the server (#584), with invented
// recipes and a small hierarchy. The server is faked: a run goes on only when a test says a batch
// is done, and the page sees it at its next poll, every 2 s.

const tag = (id: string, name: string, parents: string[] = [], kind = 'type'): TagNodeOut => ({
  id,
  name,
  kind: kind as TagNodeOut['kind'],
  parents,
});
const TAGS = [
  tag('breads', 'Breads'),
  tag('curds', 'Curds', ['fillings']),
  tag('fillings', 'Fillings'),
  tag('french', 'French', [], 'cuisine'),
];
const ESTIMATE: TagSuggestionEstimate = {
  provider: 'anthropic',
  model: 'invented-model',
  local: false,
  type_tags: 3,
  batches: [
    { recipe_ids: ['curd', 'mystery'], likely_usd: 0.02 },
    { recipe_ids: ['toast'], likely_usd: 0.01 },
  ],
  likely_usd: 0.03,
  month_spent_usd: 1.5,
  monthly_cap_usd: 20,
  over_cap: false,
};
const suggestion = (
  recipe_id: string,
  title: string,
  revision: number,
  tag_ids: string[],
): PendingSuggestionOut => ({ recipe_id, title, revision, tag_ids, changed: false, lost: false });
const FOUND: Record<string, PendingSuggestionOut> = {
  curd: suggestion('curd', 'Invented curd', 4, ['curds']),
  mystery: suggestion('mystery', 'Invented mystery', 1, []),
  toast: suggestion('toast', 'Invented toast', 2, ['breads']),
};
const found = (id: string) => FOUND[id]!;

const CLAUDE = {
  provider: 'anthropic',
  model: 'invented-model',
  text_model: null,
  local: false,
  default: true,
  problem: null,
  picture_problem: null,
  note: null,
};
const LOCAL = { ...CLAUDE, provider: 'ollama', model: 'llava', local: true, default: false };
const LOCAL_ESTIMATE = {
  ...ESTIMATE,
  provider: 'ollama',
  model: 'gemma',
  local: true,
  batches: ESTIMATE.batches.map((batch) => ({ ...batch, likely_usd: null })),
  likely_usd: null,
  month_spent_usd: null,
  monthly_cap_usd: null,
};

/** A run as GET /run answers it: by default the third of five batches being asked about. */
const running = (fields: Partial<TagRunOut> = {}): TagRunOut => ({
  id: 'run-old',
  state: 'running',
  provider: 'anthropic',
  model: 'invented-model',
  local: false,
  batches: 5,
  recipes: 120,
  batches_done: 2,
  asking: 3,
  stop_requested: false,
  skipped: 0,
  failures: [],
  waiting: null,
  error: null,
  error_code: null,
  started_at: '2026-12-29T09:00:00Z',
  finished_at: null,
  ...fields,
});

/**
 * The server's side of a run: what it has stored, and the run as GET /run answers it. `next()`
 * ends the batch being asked about, storing its suggestions; `end()` ends the run as the server would.
 */
function fakeServer(begin: { run?: TagRunOut | null; waiting?: PendingSuggestionOut[] } = {}) {
  const state = {
    run: begin.run ?? null,
    waiting: [...(begin.waiting ?? [])],
    planned: [] as string[][],
  };
  const sorted = () => [...state.waiting].sort((a, b) => a.title.localeCompare(b.title));
  const routes: Routes = {
    'GET /api/tag-suggestions/run': () => [200, state.run],
    'GET /api/tag-suggestions': () => [200, { suggestions: sorted() }],
    'POST /api/tag-suggestions/runs': (body) => {
      const { reader, batches } = body as { reader: string; batches: string[][] };
      state.planned = batches;
      state.run = running({
        id: `run-${batches.flat().join('-')}`,
        provider: reader as TagRunOut['provider'],
        model: reader === 'ollama' ? 'gemma' : 'invented-model',
        local: reader === 'ollama',
        batches: batches.length,
        recipes: batches.flat().length,
        batches_done: 0,
        asking: 1,
      });
      return [202, state.run];
    },
    'POST /api/tag-suggestions/run/stop': () => {
      state.run = { ...state.run!, stop_requested: true };
      return [200, state.run];
    },
    'DELETE /api/tag-suggestions': () => {
      state.waiting = [];
      return [204, null];
    },
    'POST /api/tag-suggestions/accept': (body) => {
      const { recipes } = body as { recipes: { recipe_id: string }[] };
      state.waiting = state.waiting.filter(
        (w) => !recipes.some((r) => r.recipe_id === w.recipe_id),
      );
      return [200, { results: recipes.map(({ recipe_id }) => ({ recipe_id, status: 'added' })) }];
    },
  };
  for (const id of Object.keys(FOUND)) {
    routes[`DELETE /api/tag-suggestions/${id}`] = () => {
      state.waiting = state.waiting.filter((w) => w.recipe_id !== id);
      return [204, null];
    };
  }
  const end = (fields: Partial<TagRunOut>) => {
    state.run = {
      ...state.run!,
      asking: null,
      waiting: null,
      finished_at: '2026-12-29T09:05:00Z',
      ...fields,
    };
  };
  const next = () => {
    const run = state.run!;
    state.waiting.push(...(state.planned[run.batches_done] ?? []).map(found));
    const batchesDone = run.batches_done + 1;
    if (batchesDone === run.batches) end({ batches_done: batchesDone, state: 'done' });
    else if (run.stop_requested) end({ batches_done: batchesDone, state: 'stopped' });
    else state.run = { ...run, batches_done: batchesDone, asking: batchesDone + 1 };
  };
  return { state, routes, next, end };
}

type Server = ReturnType<typeof fakeServer>;

/** The one reader the estimate names (or both), and the server's side of a run. */
function serve(
  server: Server,
  estimate: Partial<TagSuggestionEstimate> = {},
  extra: Routes = {},
  both = false,
) {
  const provider = 'provider' in estimate ? estimate.provider : ESTIMATE.provider;
  const readers = both
    ? [CLAUDE, LOCAL]
    : provider === null
      ? []
      : [provider === 'ollama' ? LOCAL : CLAUDE];
  return fakeApi({
    'GET /api/tags': () => [200, TAGS],
    'GET /api/readers': () => [200, { readers, installed: [] }],
    'GET /api/tag-suggestions/estimate': (_body, query) => {
      // The server leaves out the recipes with a suggestion waiting.
      const own = both && query.get('reader') === 'ollama' ? LOCAL_ESTIMATE : ESTIMATE;
      const waiting = new Set(server.state.waiting.map((w) => w.recipe_id));
      const batches = (estimate.batches ?? own.batches)
        .map((batch) => ({
          ...batch,
          recipe_ids: batch.recipe_ids.filter((id) => !waiting.has(id)),
        }))
        .filter((batch) => batch.recipe_ids.length > 0);
      return [200, { ...own, ...estimate, batches }];
    },
    ...server.routes,
    ...extra,
  });
}
const posts = (calls: ReturnType<typeof fakeApi>, path: string) =>
  calls.filter((call) => call.method === 'POST' && call.path === path).map((call) => call.body);
const deletes = (calls: ReturnType<typeof fakeApi>) =>
  calls.filter((call) => call.method === 'DELETE').map((call) => call.path);
const reads = (calls: ReturnType<typeof fakeApi>, path: string) =>
  calls.filter((call) => call.method === 'GET' && call.path === path).length;
/** Press a reader's button once its price is read: it is off while it is read again. */
const start = async (name = 'Suggest tags with Claude') => {
  const button = await screen.findByRole('button', { name });
  await waitFor(() => expect(button).toBeEnabled());
  fireEvent.click(button);
};
const row = (title: string) => screen.findByRole('listitem', { name: title });
/**
 * The page's next look at the run, 2 s on. The clock stops moving on with real time meanwhile: an
 * advance's end moves on with it, so on a busy machine (CI's coverage run) the advance never ends.
 */
const poll = async () => {
  vi.setTimerTickMode('manual');
  try {
    await act(() => vi.advanceTimersByTimeAsync(POLL_MS));
  } finally {
    vi.setTimerTickMode('interval', ADVANCE_MS);
  }
};
/** How often the faked clock moves on with real time between polls: fake-timers' own default. */
const ADVANCE_MS = 20;
const tick = (item: HTMLElement) =>
  within(item).getByRole('checkbox', { name: 'Add to this recipe' });
const done = (fields: Partial<TagRunOut> = {}) =>
  running({ state: 'done', batches_done: 5, asking: null, ...fields });

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true, advanceTimeDelta: ADVANCE_MS });
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe('suggest type tags', () => {
  it('says what is sent and its cost, and sends nothing before the button', async () => {
    const calls = serve(fakeServer());
    renderApp('/suggest-tags');
    await screen.findByText('3 recipes have no type tag.');
    expect(
      screen.getByText(/^Sends their titles and the names of their ingredients/),
    ).toBeInTheDocument();
    expect(screen.getByText('About $0.03. This month: $1.50 of $20.00.')).toBeInTheDocument();
    expect(calls.filter((call) => call.method !== 'GET')).toEqual([]);
  });

  it('starts a run of the batches priced, shows each as it arrives, and stops polling at the end', async () => {
    const server = fakeServer();
    const calls = serve(server);
    renderApp('/suggest-tags');
    await start();
    expect(posts(calls, '/api/tag-suggestions/runs')).toEqual([
      { reader: 'anthropic', batches: [['curd', 'mystery'], ['toast']] },
    ]);
    expect(
      await screen.findByText('Asking about batch 1 of 2… this can take a minute.'),
    ).toBeInTheDocument();
    // The offers go while it runs: one run at a time.
    expect(screen.queryByRole('button', { name: /Suggest tags with/ })).toBeNull();

    server.next();
    await poll();
    await row('Invented curd');
    expect(
      await screen.findByText('Asking about batch 2 of 2… this can take a minute.'),
    ).toBeInTheDocument();
    expect(screen.queryByRole('listitem', { name: 'Invented toast' })).toBeNull();

    server.next();
    await poll();
    await row('Invented toast');
    expect(await screen.findByText('Done: all 2 batches asked about.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^Stop/ })).toBeNull();
    // Ended: it is not read again.
    const seen = reads(calls, '/api/tag-suggestions/run');
    await poll();
    await poll();
    expect(reads(calls, '/api/tag-suggestions/run')).toBe(seen);
  });

  it('adds only what the cook ticked, as edited', async () => {
    const server = fakeServer({
      run: done(),
      waiting: [found('curd'), found('mystery'), found('toast')],
    });
    const calls = serve(server);
    renderApp('/suggest-tags');
    const curd = await row('Invented curd');
    const mystery = await row('Invented mystery');
    const toast = await row('Invented toast');
    expect(within(curd).getByText('under Fillings')).toBeInTheDocument();
    expect(within(mystery).getByText('The model suggested no tag for it.')).toBeInTheDocument();
    expect(tick(curd)).not.toBeChecked();
    expect(tick(mystery)).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Tick a recipe to add its tags' })).toBeDisabled();

    fireEvent.click(tick(curd));
    const other = within(mystery).getByRole('combobox', { name: /Another type tag/ });
    expect(
      within(other)
        .getAllByRole('option')
        .map((option) => option.textContent),
    ).toEqual(['Choose another tag…', 'Breads', 'Fillings', 'Curds (under Fillings)']);
    fireEvent.change(other, { target: { value: 'fillings' } });
    expect(tick(mystery)).toBeChecked();
    fireEvent.click(within(toast).getByRole('button', { name: 'Skip' }));
    await waitFor(() =>
      expect(screen.queryByRole('listitem', { name: 'Invented toast' })).toBeNull(),
    );
    expect(deletes(calls)).toEqual(['/api/tag-suggestions/toast']);
    fireEvent.click(screen.getByRole('button', { name: 'Add tags to 2 recipes' }));

    await screen.findByText('Type tags added to 2 recipes.');
    expect(posts(calls, '/api/tag-suggestions/accept')).toEqual([
      {
        recipes: [
          { recipe_id: 'curd', revision: 4, tag_ids: ['curds'] },
          { recipe_id: 'mystery', revision: 1, tag_ids: ['fillings'] },
        ],
      },
    ]);
    await waitFor(() => expect(screen.queryByRole('listitem')).toBeNull());
  });

  it('ticks every recipe that has a tag at once', async () => {
    serve(fakeServer({ run: done(), waiting: [found('curd'), found('mystery'), found('toast')] }));
    renderApp('/suggest-tags');
    await row('Invented toast');
    fireEvent.click(screen.getByRole('button', { name: 'Tick all 2 with tags' }));
    expect(screen.getByRole('button', { name: 'Add tags to 2 recipes' })).toBeEnabled();
    expect(tick(await row('Invented mystery'))).not.toBeChecked();
  });

  it('says which recipe was not tagged, and keeps it until dismissed', async () => {
    const server = fakeServer({ waiting: [found('curd'), found('toast')] });
    serve(
      server,
      {},
      {
        'POST /api/tag-suggestions/accept': () => {
          // The curd was deleted meanwhile, and its suggestion with it.
          server.state.waiting = [];
          return [
            200,
            {
              results: [
                { recipe_id: 'curd', status: 'gone' },
                { recipe_id: 'toast', status: 'added' },
              ],
            },
          ];
        },
      },
    );
    renderApp('/suggest-tags');
    await row('Invented toast');
    fireEvent.click(screen.getByRole('button', { name: 'Tick all 2 with tags' }));
    fireEvent.click(screen.getByRole('button', { name: 'Add tags to 2 recipes' }));
    await screen.findByText('Type tags added to 1 recipe. Not to 1: see why below.');
    const curd = await row('Invented curd');
    expect(
      within(curd).getByText('This recipe was deleted, so nothing was added.'),
    ).toBeInTheDocument();
    expect(within(curd).queryByRole('checkbox')).toBeNull();
    await waitFor(() =>
      expect(screen.queryByRole('listitem', { name: 'Invented toast' })).toBeNull(),
    );
    fireEvent.click(within(curd).getByRole('button', { name: 'Dismiss' }));
    await waitFor(() =>
      expect(screen.queryByRole('listitem', { name: 'Invented curd' })).toBeNull(),
    );
  });

  it('lets a recipe changed since go, to be asked about again through a priced offer only', async () => {
    const server = fakeServer({
      run: done(),
      waiting: [{ ...found('curd'), changed: true }, found('toast')],
    });
    const calls = serve(server, {
      batches: [{ recipe_ids: ['curd'], likely_usd: 0.01 }],
      likely_usd: 0.01,
    });
    renderApp('/suggest-tags');
    const curd = await row('Invented curd');
    expect(within(curd).getByText(/^Changed since this was suggested/)).toBeInTheDocument();
    expect(within(curd).queryByRole('checkbox')).toBeNull();
    expect(screen.getByRole('button', { name: 'Tick all 1 with tags' })).toBeInTheDocument();
    // Waiting, the curd is not in the estimate: nothing to offer.
    expect(screen.queryByRole('button', { name: /Suggest tags with/ })).toBeNull();

    const letGo = within(curd).getByRole('button', { name: 'Let go, to ask again' });
    fireEvent.click(letGo);
    fireEvent.click(letGo); // twice, quickly: one request
    await waitFor(() =>
      expect(screen.queryByRole('listitem', { name: 'Invented curd' })).toBeNull(),
    );
    expect(deletes(calls)).toEqual(['/api/tag-suggestions/curd']);
    // Back in the estimate, priced: only its button asks, and nothing was sent before it.
    expect(
      await screen.findByText('About $0.01. This month: $1.50 of $20.00.'),
    ).toBeInTheDocument();
    expect(posts(calls, '/api/tag-suggestions/runs')).toEqual([]);
    await start();
    expect(posts(calls, '/api/tag-suggestions/runs')).toEqual([
      { reader: 'anthropic', batches: [['curd']] },
    ]);
  });

  it('sends one skip for a double click', async () => {
    const calls = serve(fakeServer({ run: done(), waiting: [found('curd'), found('toast')] }));
    renderApp('/suggest-tags');
    const skip = within(await row('Invented curd')).getByRole('button', { name: 'Skip' });
    fireEvent.click(skip);
    fireEvent.click(skip);
    await waitFor(() =>
      expect(screen.queryByRole('listitem', { name: 'Invented curd' })).toBeNull(),
    );
    expect(deletes(calls)).toEqual(['/api/tag-suggestions/curd']);
  });

  it('offers no start on a price being read again, and reads it again once a run starts', async () => {
    let answer: () => void = () => {};
    let hold = false;
    const server = fakeServer({ run: done(), waiting: [found('curd')] });
    const calls = serve(server);
    renderApp('/suggest-tags');
    const button = await screen.findByRole('button', { name: 'Suggest tags with Claude' });
    expect(button).toBeEnabled();
    // From here an estimate is answered only when the test says.
    hold = true;
    vi.stubGlobal(
      'fetch',
      ((real) => async (input: RequestInfo | URL, init?: RequestInit) => {
        if (hold && String(input).includes('/estimate')) {
          await new Promise<void>((done) => (answer = done));
        }
        return real(input, init);
      })(globalThis.fetch),
    );
    fireEvent.click(within(await row('Invented curd')).getByRole('button', { name: 'Skip' }));
    // The skip makes the price stale: the button waits for the new one.
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Suggest tags with Claude' })).toBeDisabled(),
    );
    hold = false;
    act(() => answer());
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Suggest tags with Claude' })).toBeEnabled(),
    );
    const before = reads(calls, '/api/tag-suggestions/estimate');
    await start();
    await screen.findByText(/^Asking about/);
    await waitFor(() =>
      expect(reads(calls, '/api/tag-suggestions/estimate')).toBeGreaterThan(before),
    );
  });

  it('forgets why a start was refused once a run is seen going on', async () => {
    const server = fakeServer();
    serve(
      server,
      {},
      {
        'POST /api/tag-suggestions/runs': () => {
          server.state.run = running(); // started from another tab
          return [409, { code: 'run_going_on', detail: 'type tags are being suggested already' }];
        },
      },
    );
    renderApp('/suggest-tags');
    await start();
    expect(await screen.findByText(/^Asking about batch 3 of 5/)).toBeInTheDocument();
    server.end({ state: 'done', batches_done: 5 });
    await poll();
    await screen.findByText('Done: all 5 batches asked about.');
    expect(screen.queryByText('Type tags are being suggested already.')).toBeNull();
  });

  it('clears every suggestion when asked, but not while a run goes on', async () => {
    const server = fakeServer({ waiting: [found('curd'), found('mystery')] });
    const calls = serve(server);
    const asked = vi.spyOn(window, 'confirm').mockReturnValue(true);
    renderApp('/suggest-tags');
    await row('Invented curd');
    // Two wait already: the estimate is of the rest.
    expect(await screen.findByText('1 more recipe has no type tag.')).toBeInTheDocument();
    await start();
    await screen.findByText(/^Asking about/);
    expect(screen.getByRole('button', { name: 'Clear all' })).toBeDisabled();
    server.next();
    await poll();
    await row('Invented toast');
    const clear = screen.getByRole('button', { name: 'Clear all' });
    await waitFor(() => expect(clear).toBeEnabled());
    fireEvent.click(clear);
    expect(asked).toHaveBeenCalledWith('Let go of all 3 suggestions? No tag is added.');
    await waitFor(() => expect(screen.queryByRole('listitem')).toBeNull());
    expect(deletes(calls)).toEqual(['/api/tag-suggestions']);
  });

  it('picks the run up where it is when the page opens, with its suggestions so far', async () => {
    const server = fakeServer({ run: running(), waiting: [found('curd')] });
    const calls = serve(server);
    renderApp('/suggest-tags');
    expect(
      await screen.findByText('Asking about batch 3 of 5… this can take a minute.'),
    ).toBeInTheDocument();
    await row('Invented curd');
    expect(screen.queryByRole('button', { name: /Suggest tags with/ })).toBeNull();
    expect(posts(calls, '/api/tag-suggestions/runs')).toEqual([]);
    server.state.run = { ...server.state.run!, batches_done: 3, asking: 4 };
    await poll();
    expect(await screen.findByText(/^Asking about batch 4 of 5/)).toBeInTheDocument();
  });

  it('says what the run waits for, with the import to go to, and no time running', async () => {
    const busy = {
      kind: 'import_reading' as const,
      import_id: 'imp-1',
      title: 'Invented coconut sponge',
      elapsed_s: 150,
    };
    serve(fakeServer({ run: running({ waiting: busy }) }));
    const { container } = renderApp('/suggest-tags');
    const status = await screen.findByText(
      'Waiting for the model before batch 3 of 5: it is reading “Invented coconut sponge”, started 2 minutes ago.',
    );
    expect(status).toHaveAttribute('role', 'status');
    expect(screen.queryByText(/^Asking about/)).toBeNull();
    expect(container.querySelector('.elapsed')).toBeNull();
    expect(screen.getByRole('link', { name: 'Open the import being read' })).toHaveAttribute(
      'href',
      '/imports/imp-1',
    );
  });

  it.each([
    ['Claude', false, 'Stop after this batch', /^Stopping after batch 3 of 5: it is paid for/],
    ['the local model', true, 'Stop now', /^Stopping…$/],
  ])('with %s, Stop says what it does', async (_, local, label, stopping) => {
    const server = fakeServer({
      run: running({ local, provider: local ? 'ollama' : 'anthropic' }),
    });
    // A look at the run is under way as Stop is pressed: read before the stop, it answers after.
    let held: (() => void) | null = null;
    const calls = serve(
      server,
      {},
      {
        'GET /api/tag-suggestions/run': () => {
          const answer: [number, unknown] = [200, server.state.run];
          if (held === null) return answer;
          return new Promise((answered) => (held = () => answered(answer)));
        },
      },
    );
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    renderApp('/suggest-tags', client);
    const button = await screen.findByRole('button', { name: label });
    held = () => {};
    await poll();
    fireEvent.click(button);
    expect(await screen.findByText(stopping)).toBeInTheDocument();
    const answer = held as () => void;
    held = null;
    answer();
    await waitFor(() => expect(client.isFetching({ queryKey: getGetTagRunQueryKey() })).toBe(0));
    // That older answer does not undo the stop.
    expect(screen.getByText(stopping)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: label })).toBeDisabled();
    expect(posts(calls, '/api/tag-suggestions/run/stop')).toHaveLength(1);
    // On this PC the call is cut off; Claude's batch is let finish.
    server.end({ state: 'stopped', batches_done: local ? 2 : 3 });
    await poll();
    expect(
      await screen.findByText(`Stopped after ${local ? 2 : 3} of 5 batches.`),
    ).toBeInTheDocument();
    // What is left is asked about in a new run, priced again.
    const rest = await screen.findByRole('button', { name: 'Ask about the rest with Claude' });
    await waitFor(() => expect(rest).toBeEnabled());
  });

  it('says a run the server stopped was interrupted, and asks about the rest in a new run', async () => {
    const server = fakeServer({
      run: running({
        state: 'failed',
        asking: null,
        batches_done: 3,
        error_code: 'interrupted',
        error:
          'The server stopped during this run. What was suggested before it stopped is kept; ask about the rest again.',
      }),
      waiting: [found('curd'), found('mystery')],
    });
    const calls = serve(server);
    renderApp('/suggest-tags');
    expect(await screen.findByText('Interrupted after 3 of 5 batches.')).toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent(
      /What was suggested before it stopped is kept/,
    );
    await row('Invented curd');
    // The estimate leaves out the two waiting: only the toast is left.
    expect(await screen.findByText('1 more recipe has no type tag.')).toBeInTheDocument();
    await start('Ask about the rest with Claude');
    expect(posts(calls, '/api/tag-suggestions/runs')).toEqual([
      { reader: 'anthropic', batches: [['toast']] },
    ]);
  });

  it.each([
    ['unusable_replies', 'Stopped, as two answers in a row could not be used.', false],
    ['over_budget', 'this month $19.99 of $20.00 is spent', true],
    ['model_auth', 'the account is out of credits', true],
  ])('says a run that ended with %s, and why', async (code, error, instead) => {
    serve(
      fakeServer({
        run: running({
          state: 'failed',
          asking: null,
          batches_done: 2,
          error_code: code,
          error,
          failures: code === 'unusable_replies' ? ["The model's answer could not be read"] : [],
        }),
      }),
      {},
      {},
      true,
    );
    renderApp('/suggest-tags');
    expect(await screen.findByText('Ended after 2 of 5 batches.')).toBeInTheDocument();
    const alert = screen.getByRole('alert');
    expect(alert).toHaveTextContent(error.charAt(0).toUpperCase() + error.slice(1));
    // Claude's own failures: the model on this PC may do it instead.
    expect(alert.textContent?.includes('The model on this PC can do it instead')).toBe(instead);
    // Each answer it could not use, said once.
    expect(screen.queryByText("The model's answer could not be read.") !== null).toBe(
      code === 'unusable_replies',
    );
  });

  it('says which recipes were not sent, and an answer it could not use', async () => {
    serve(
      fakeServer({ run: done({ skipped: 2, failures: ["The model's answer could not be read"] }) }),
    );
    renderApp('/suggest-tags');
    expect(await screen.findByText('Done: all 5 batches asked about.')).toBeInTheDocument();
    expect(
      screen.getByText('2 recipes were tagged, deleted or suggested for meanwhile, and not sent.'),
    ).toBeInTheDocument();
    expect(screen.getByText("The model's answer could not be read.")).toBeInTheDocument();
  });

  it('says nothing of a run that ended well before the page opened', async () => {
    serve(fakeServer({ run: done() }));
    renderApp('/suggest-tags');
    await screen.findByText('3 recipes have no type tag.');
    expect(screen.queryByText(/^Done/)).toBeNull();
  });

  it('says why a run was not started, with what holds the model', async () => {
    serve(
      fakeServer(),
      {},
      {
        'POST /api/tag-suggestions/runs': () => [
          409,
          {
            code: 'extraction_running',
            detail: 'another extraction is running',
            busy: {
              kind: 'import_reading',
              import_id: 'imp-1',
              title: 'Invented card',
              elapsed_s: 30,
            },
          },
        ],
      },
    );
    renderApp('/suggest-tags');
    await start();
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'The model is reading “Invented card”, started just now. Try again when it is done.',
    );
    expect(screen.getByRole('button', { name: 'Suggest tags with Claude' })).toBeEnabled();
  });

  it('leaving the page does not stop the run, and warns only of what was ticked', async () => {
    const server = fakeServer({ run: running(), waiting: [found('curd')] });
    const calls = serve(server, {}, { 'GET /api/recipes': () => [200, []] });
    const asked = vi.spyOn(window, 'confirm').mockReturnValue(true);
    const { router } = renderApp('/suggest-tags');
    await row('Invented curd');
    fireEvent.click(screen.getByRole('link', { name: '← Recipes' }));
    await screen.findByRole('heading', { name: 'Recipes' });
    expect(asked).not.toHaveBeenCalled();
    expect(posts(calls, '/api/tag-suggestions/run/stop')).toEqual([]);

    await act(() => router.navigate('/suggest-tags'));
    fireEvent.click(tick(await row('Invented curd')));
    fireEvent.click(screen.getByRole('link', { name: '← Recipes' }));
    await screen.findByRole('heading', { name: 'Recipes' });
    expect(asked).toHaveBeenCalledTimes(1);
  });

  it('drops a tag deleted in another tab, says so, and adds only its replacement', async () => {
    let tags = TAGS;
    const server = fakeServer({ waiting: [found('curd'), found('toast')] });
    const calls = serve(
      server,
      {},
      {
        'GET /api/tags': () => [200, tags],
        'POST /api/tag-suggestions/accept': (body) => {
          const { recipes } = body as { recipes: { recipe_id: string; tag_ids: string[] }[] };
          const has = (id: string) => tags.some((t) => t.id === id);
          return [
            200,
            {
              results: recipes.map(({ recipe_id, tag_ids }) => ({
                recipe_id,
                status: tag_ids.every(has) ? 'added' : 'tag_gone',
              })),
            },
          ];
        },
      },
    );
    renderApp('/suggest-tags');
    await row('Invented toast');
    const curd = await row('Invented curd');
    fireEvent.click(tick(curd));
    tags = TAGS.filter((t) => t.id !== 'curds'); // merged into another, in another tab
    fireEvent.click(screen.getByRole('button', { name: 'Add tags to 1 recipe' }));
    await within(curd).findByText(/One of its tags was deleted, merged/);
    await waitFor(() => expect(within(curd).queryByText('Curds')).toBeNull());
    expect(within(curd).getByText('No tag is left: choose another.')).toBeInTheDocument();
    expect(tick(curd)).toBeDisabled();

    fireEvent.change(within(curd).getByRole('combobox'), { target: { value: 'fillings' } });
    expect(within(curd).queryByText(/was deleted, merged/)).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Add tags to 1 recipe' }));
    await screen.findByText('Type tags added to 1 recipe.');
    expect(posts(calls, '/api/tag-suggestions/accept').at(-1)).toEqual({
      recipes: [{ recipe_id: 'curd', revision: 4, tag_ids: ['fillings'] }],
    });
  });

  it('says so when the tag list loses a suggested tag before anything is added', async () => {
    let tags = TAGS;
    serve(fakeServer({ waiting: [found('curd')] }), {}, { 'GET /api/tags': () => [200, tags] });
    const queryClient = createQueryClient();
    renderApp('/suggest-tags', queryClient);
    const curd = await row('Invented curd');
    fireEvent.click(tick(curd));
    tags = TAGS.filter((t) => t.id !== 'curds');
    await act(() => queryClient.invalidateQueries({ queryKey: ['/api/tags'] }));
    expect(
      await within(curd).findByText(/tag for it is not among your type tags now/),
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Tick a recipe to add its tags' })).toBeDisabled();
  });

  it('shows a tag made during the run, reading the tags again for it', async () => {
    let tags = TAGS;
    const server = fakeServer({ run: running() });
    serve(server, {}, { 'GET /api/tags': () => [200, tags] });
    renderApp('/suggest-tags');
    await screen.findByText(/^Asking about batch 3/);
    tags = [...TAGS, tag('toasts', 'Toasts', ['breads'])];
    server.state.waiting.push({ ...found('toast'), tag_ids: ['toasts'] });
    server.state.run = { ...server.state.run!, batches_done: 3, asking: 4 };
    await poll();
    const toast = await row('Invented toast');
    expect(await within(toast).findByText('Toasts')).toBeInTheDocument();
    expect(within(toast).queryByText(/suggested no tag|not among/)).toBeNull();
    expect(tick(toast)).toBeEnabled();
  });

  it('keeps the focus on the page as buttons go', async () => {
    const server = fakeServer();
    serve(server);
    const press = (button: HTMLElement) => {
      button.focus();
      fireEvent.click(button);
    };
    renderApp('/suggest-tags');
    press(await screen.findByRole('button', { name: 'Suggest tags with Claude' }));
    await waitFor(() => expect(screen.getByText(/^Asking about/)).toHaveFocus());
    press(await screen.findByRole('button', { name: 'Stop after this batch' }));
    await waitFor(() => expect(screen.getByText(/^Stopping after/)).toHaveFocus());
    server.next();
    await poll();
    // The run is over: its line, which had the focus, says how it ended, and keeps it.
    await waitFor(() => expect(screen.getByText('Stopped after 1 of 2 batches.')).toHaveFocus());

    // Skip goes to the next recipe's.
    press(within(await row('Invented curd')).getByRole('button', { name: 'Skip' }));
    await waitFor(() =>
      expect(
        within(screen.getByRole('listitem', { name: 'Invented mystery' })).getByRole('button', {
          name: 'Skip',
        }),
      ).toHaveFocus(),
    );
  });

  it('makes no call once the cap refuses the run', async () => {
    const calls = serve(
      fakeServer(),
      {},
      {
        'POST /api/tag-suggestions/runs': () => [
          402,
          { code: 'over_budget', detail: 'this month $19.99 of $20.00 is spent' },
        ],
      },
    );
    renderApp('/suggest-tags');
    await start();
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'This month $19.99 of $20.00 is spent.',
    );
    expect(posts(calls, '/api/tag-suggestions/runs')).toHaveLength(1);
  });

  it.each([
    ['no model', { provider: null, model: null, local: null }, /No model is set up/],
    ['no type tags', { type_tags: 0 }, /no type tags to suggest from/],
    ['nothing untagged', { batches: [] }, /Every recipe has a type tag/],
  ])('with %s says so and offers no button', async (_, estimate, words) => {
    serve(fakeServer(), estimate);
    renderApp('/suggest-tags');
    await screen.findByText(words);
    expect(screen.queryByRole('button', { name: /Suggest tags/ })).toBeNull();
  });

  it('with the cap reached says so and cannot start', async () => {
    serve(fakeServer(), { over_cap: true });
    renderApp('/suggest-tags');
    await screen.findByText(/cap has no room for it/);
    expect(screen.getByRole('button', { name: 'Suggest tags with Claude' })).toBeDisabled();
  });

  it('with a local model says nothing leaves the PC, and names no cost', async () => {
    serve(fakeServer(), {
      provider: 'ollama',
      local: true,
      likely_usd: null,
      month_spent_usd: null,
      monthly_cap_usd: null,
    });
    renderApp('/suggest-tags');
    await screen.findByText(/Nothing leaves this PC, and it costs nothing/);
    expect(screen.queryByText(/\$/)).toBeNull();
  });

  it('is off while offline', async () => {
    serve(fakeServer());
    renderApp('/suggest-tags');
    const button = await screen.findByRole('button', { name: 'Suggest tags with Claude' });
    act(() => reportReachable(false));
    await waitFor(() => expect(button).toBeDisabled());
  });

  it('is not for a reader', async () => {
    vi.useRealTimers(); // the sign-in page's own waits: nothing here is polled
    setSession({
      auth_required: true,
      user: { id: 'u', username: 'Ezra', role: 'reader' },
      csrf_token: 'x',
    } as Parameters<typeof setSession>[0]);
    const calls = serve(fakeServer());
    renderApp('/suggest-tags');
    await screen.findByRole('heading', { name: 'For owners only' });
    expect(calls.some((call) => call.path.startsWith('/api/tag-suggestions'))).toBe(false);
  });
});

describe('choosing who suggests (#442)', () => {
  it('offers a button for each reader, as the import review does (#577)', async () => {
    const calls = serve(fakeServer(), {}, {}, true);
    renderApp('/suggest-tags');
    expect(await screen.findByRole('button', { name: 'Suggest tags with Claude' })).toBeEnabled();
    const here = await screen.findByRole('button', { name: 'Suggest tags with the local model' });
    expect(here).toBeEnabled();
    expect(screen.getByText(/to Anthropic for invented-model to read/)).toBeInTheDocument();
    expect(screen.getByText(/Runs on this PC \(gemma\)/)).toBeInTheDocument();
    expect(screen.queryByRole('radio')).toBeNull();

    fireEvent.click(here);
    await screen.findByText('Asking about batch 1 of 2… this can take several minutes.');
    expect(screen.getByRole('button', { name: 'Stop now' })).toBeInTheDocument();
    expect(posts(calls, '/api/tag-suggestions/runs')).toEqual([
      { reader: 'ollama', batches: [['curd', 'mystery'], ['toast']] },
    ]);
  });

  it("offers a working model when another's estimate fails, saying so on that one's row only", async () => {
    const asked: (string | null)[] = [];
    serve(
      fakeServer(),
      {},
      {
        'GET /api/tag-suggestions/estimate': (_body, query) => {
          asked.push(query.get('reader'));
          return query.get('reader') === 'ollama'
            ? [200, LOCAL_ESTIMATE]
            : [500, { detail: 'broken' }];
        },
      },
      true,
    );
    renderApp('/suggest-tags');
    expect(
      await screen.findByRole('button', { name: 'Suggest tags with the local model' }),
    ).toBeEnabled();
    expect(screen.getByText('3 recipes have no type tag.')).toBeInTheDocument();
    expect(await screen.findByText(/Could not load what Claude would be sent/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Suggest tags with Claude' })).toBeNull();
    expect(asked).not.toContain(null);
  });

  it('offers the local model without its model for pictures, which tags do not need', async () => {
    const text = {
      ...LOCAL,
      text_model: 'gemma',
      picture_problem: 'The model llava is not on this PC',
    };
    serve(
      fakeServer(),
      {},
      {
        'GET /api/tag-suggestions/estimate': (_body, query) => [
          200,
          query.get('reader') === 'ollama' ? LOCAL_ESTIMATE : ESTIMATE,
        ],
        'GET /api/readers': () => [200, { readers: [text, CLAUDE], installed: [] }],
      },
    );
    renderApp('/suggest-tags');
    expect(
      await screen.findByRole('button', { name: 'Suggest tags with the local model' }),
    ).toBeEnabled();
    expect(screen.getByText(/^Runs on this PC \(gemma\)/)).toBeInTheDocument();
    expect(screen.queryByText(/llava/)).toBeNull();
  });

  it('offers no run with one that cannot be used', async () => {
    const down = { ...CLAUDE, problem: 'No credentials for Claude' };
    serve(
      fakeServer(),
      {},
      {
        'GET /api/readers': () => [
          200,
          { readers: [down, LOCAL], installed: [{ name: 'llava', size_gb: null }] },
        ],
        'GET /api/tag-suggestions/estimate': (_body, query) => [
          200,
          query.get('reader') === 'ollama' ? LOCAL_ESTIMATE : ESTIMATE,
        ],
      },
    );
    renderApp('/suggest-tags');
    await screen.findByText('Claude cannot be used now: No credentials for Claude.');
    expect(
      await screen.findByRole('button', { name: 'Suggest tags with the local model' }),
    ).toBeEnabled();
    expect(screen.queryByRole('button', { name: 'Suggest tags with Claude' })).toBeNull();
  });
});
