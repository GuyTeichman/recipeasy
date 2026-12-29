import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type {
  TagNodeOut,
  TagSuggestionEstimate,
  TagSuggestionOut,
} from '../api/generated/recipeasy.schemas';
import { setSession } from '../auth/session';
import { reportReachable } from '../offline/connection';
import { createQueryClient } from '../queryClient';
import { type Answer, fakeApi, type Routes } from '../test/fakeApi';
import { justAfter } from '../test/justAfter';
import { renderApp } from '../test/render';

// Suggesting type tags for untagged recipes (#288), with invented recipes and a small hierarchy.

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
const FOUND: Record<string, TagSuggestionOut> = {
  curd: { recipe_id: 'curd', title: 'Invented curd', revision: 4, tag_ids: ['curds'] },
  mystery: { recipe_id: 'mystery', title: 'Invented mystery', revision: 1, tag_ids: [] },
  toast: { recipe_id: 'toast', title: 'Invented toast', revision: 2, tag_ids: ['breads'] },
  bun: { recipe_id: 'bun', title: 'Invented bun', revision: 1, tag_ids: ['breads'] },
};
const FOUR = ['curd', 'mystery', 'toast', 'bun'].map((id) => ({
  recipe_ids: [id],
  likely_usd: 0.01,
}));
const UNUSABLE: Answer = [
  502,
  { code: 'unusable_reply', detail: "The model's answer could not be read" },
];
const suggest = (body: unknown): Answer => [
  200,
  {
    suggestions: (body as { recipe_ids: string[] }).recipe_ids.map((id) => FOUND[id]),
    skipped: [],
  },
];
const added = (body: unknown): Answer => [
  200,
  {
    results: (body as { recipes: { recipe_id: string }[] }).recipes.map(({ recipe_id }) => ({
      recipe_id,
      status: 'added',
    })),
  },
];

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

/** The one reader the estimate names, or none when it names none. */
function serve(estimate: Partial<TagSuggestionEstimate> = {}, extra: Routes = {}) {
  const provider = 'provider' in estimate ? estimate.provider : ESTIMATE.provider;
  const readers = provider === null ? [] : [provider === 'ollama' ? LOCAL : CLAUDE];
  return fakeApi({
    'GET /api/tags': () => [200, TAGS],
    'GET /api/readers': () => [200, { readers, installed: [] }],
    'GET /api/tag-suggestions/estimate': () => [200, { ...ESTIMATE, ...estimate }],
    'POST /api/tag-suggestions': suggest,
    'POST /api/tag-suggestions/accept': added,
    ...extra,
  });
}
const posts = (calls: ReturnType<typeof fakeApi>, path: string) =>
  calls.filter((call) => call.method === 'POST' && call.path === path).map((call) => call.body);
const start = async () =>
  fireEvent.click(await screen.findByRole('button', { name: 'Suggest tags with Claude' }));
const row = (title: string) => screen.findByRole('listitem', { name: title });
/** Let what follows an answer happen. */
const settled = () => act(() => new Promise((done) => setTimeout(done, 50)));
const tick = (item: HTMLElement) =>
  within(item).getByRole('checkbox', { name: 'Add to this recipe' });

afterEach(() => {
  vi.restoreAllMocks();
});

describe('suggest type tags', () => {
  it('says what is sent and its cost, and sends nothing before the button', async () => {
    const calls = serve();
    renderApp('/suggest-tags');
    await screen.findByText('3 recipes have no type tag.');
    expect(
      screen.getByText(/^Sends their titles and the names of their ingredients/),
    ).toBeInTheDocument();
    expect(screen.getByText('About $0.03. This month: $1.50 of $20.00.')).toBeInTheDocument();
    expect(calls.filter((call) => call.method !== 'GET')).toEqual([]);
  });

  it('asks batch by batch, and adds only what the cook ticked, as edited', async () => {
    const calls = serve();
    renderApp('/suggest-tags');
    await start();
    const curd = await row('Invented curd');
    const mystery = await row('Invented mystery');
    const toast = await row('Invented toast');
    expect(posts(calls, '/api/tag-suggestions')).toEqual([
      { recipe_ids: ['curd', 'mystery'], reader: 'anthropic' },
      { recipe_ids: ['toast'], reader: 'anthropic' },
    ]);
    expect(within(curd).getByText('under Fillings')).toBeInTheDocument();
    expect(within(mystery).getByText('The model suggested no tag for it.')).toBeInTheDocument();
    // Nothing is ticked for the cook, and nothing stored.
    expect(tick(curd)).not.toBeChecked();
    expect(tick(mystery)).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Tick a recipe to add its tags' })).toBeDisabled();
    expect(posts(calls, '/api/tag-suggestions/accept')).toEqual([]);

    // Accept one, choose for one (existing type tags only), skip one.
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
    expect(await screen.findByText(/Nothing left to review/)).toBeInTheDocument();
  });

  it('ticks every recipe that has a tag at once', async () => {
    serve();
    renderApp('/suggest-tags');
    await start();
    await row('Invented toast');
    fireEvent.click(screen.getByRole('button', { name: 'Tick all 2 with tags' }));
    expect(screen.getByRole('button', { name: 'Add tags to 2 recipes' })).toBeEnabled();
    expect(tick(await row('Invented mystery'))).not.toBeChecked();
  });

  it('says which recipe was not tagged, and keeps it from being tried again as it was', async () => {
    serve(
      {},
      {
        'POST /api/tag-suggestions/accept': () => [
          200,
          {
            results: [
              { recipe_id: 'curd', status: 'changed' },
              { recipe_id: 'toast', status: 'added' },
            ],
          },
        ],
      },
    );
    renderApp('/suggest-tags');
    await start();
    await row('Invented toast');
    fireEvent.click(screen.getByRole('button', { name: 'Tick all 2 with tags' }));
    fireEvent.click(screen.getByRole('button', { name: 'Add tags to 2 recipes' }));
    await screen.findByText('Type tags added to 1 recipe. Not to 1: see why below.');
    const curd = await row('Invented curd');
    expect(within(curd).getByText(/was changed since the model read it/)).toBeInTheDocument();
    expect(within(curd).queryByRole('checkbox')).toBeNull();
    expect(screen.queryByRole('listitem', { name: 'Invented toast' })).toBeNull();
  });

  it('keeps the other suggestions when one batch cannot be read, and offers the rest again', async () => {
    let bad = true;
    const calls = serve(
      {},
      {
        'POST /api/tag-suggestions': (body) =>
          bad && (body as { recipe_ids: string[] }).recipe_ids.includes('curd')
            ? [502, { code: 'unusable_reply', detail: "The model's answer could not be read" }]
            : suggest(body),
      },
    );
    renderApp('/suggest-tags');
    await start();
    await row('Invented toast');
    expect(await screen.findByText("The model's answer could not be read.")).toBeInTheDocument();
    expect(screen.getByText('2 recipes left to ask about. About $0.02.')).toBeInTheDocument();
    bad = false;
    fireEvent.click(screen.getByRole('button', { name: 'Ask about the 2 left' }));
    await row('Invented curd');
    expect(posts(calls, '/api/tag-suggestions').at(-1)).toEqual({
      recipe_ids: ['curd', 'mystery'],
      reader: 'anthropic',
    });
    expect(posts(calls, '/api/tag-suggestions')).toHaveLength(3);
    expect(await row('Invented toast')).toBeInTheDocument();
  });

  it('stops after two unusable replies in a row, and asks about the unasked first', async () => {
    let bad = true;
    const calls = serve(
      { batches: FOUR },
      { 'POST /api/tag-suggestions': (body) => (bad ? UNUSABLE : suggest(body)) },
    );
    renderApp('/suggest-tags');
    await start();
    const again = await screen.findByRole('button', { name: 'Ask about the 4 left' });
    expect(posts(calls, '/api/tag-suggestions')).toHaveLength(2); // two are paid for, not four
    expect(
      screen.getByText(/Stopped, as two answers in a row could not be used/),
    ).toBeInTheDocument();
    bad = false;
    fireEvent.click(again);
    await row('Invented mystery');
    await waitFor(() =>
      expect(posts(calls, '/api/tag-suggestions').slice(2)).toEqual(
        ['toast', 'bun', 'curd', 'mystery'].map((id) => ({
          recipe_ids: [id],
          reader: 'anthropic',
        })),
      ),
    );
    expect(await row('Invented mystery')).toBeInTheDocument();
    expect(screen.queryByText(/Stopped/)).toBeNull();
  });

  it('goes on after one unusable reply when the next is good, however many there are', async () => {
    const calls = serve(
      { batches: FOUR },
      {
        'POST /api/tag-suggestions': (body) =>
          ['curd', 'toast'].includes((body as { recipe_ids: string[] }).recipe_ids[0]!)
            ? UNUSABLE
            : suggest(body),
      },
    );
    renderApp('/suggest-tags');
    await start();
    await row('Invented bun');
    await row('Invented mystery');
    expect(await screen.findByRole('button', { name: 'Ask about the 2 left' })).toBeInTheDocument();
    expect(posts(calls, '/api/tag-suggestions')).toHaveLength(4);
    expect(screen.queryByText(/Stopped/)).toBeNull();
  });

  it('sends no further batch once the page is left', async () => {
    let answer: (value: Answer) => void = () => {};
    const calls = serve(
      {},
      {
        'GET /api/recipes': () => [200, []],
        'POST /api/tag-suggestions': () => new Promise<Answer>((done) => (answer = done)),
      },
    );
    const asked = vi.spyOn(window, 'confirm').mockReturnValue(true);
    renderApp('/suggest-tags');
    await start();
    await screen.findByRole('button', { name: 'Stop after these' });
    fireEvent.click(screen.getByRole('link', { name: '← Recipes' }));
    await screen.findByRole('heading', { name: 'Recipes' });
    expect(asked).toHaveBeenCalledTimes(1);
    await act(async () => {
      answer(suggest({ recipe_ids: ['curd', 'mystery'] }));
      await new Promise((done) => setTimeout(done, 50));
    });
    expect(posts(calls, '/api/tag-suggestions')).toEqual([
      { recipe_ids: ['curd', 'mystery'], reader: 'anthropic' },
    ]);
  });

  it('drops a tag deleted in another tab, says so, and adds only its replacement', async () => {
    let tags = TAGS;
    const calls = serve(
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
    await start();
    await row('Invented toast');
    const curd = await row('Invented curd');
    fireEvent.click(tick(curd));
    tags = TAGS.filter((t) => t.id !== 'curds'); // merged into another, in another tab
    fireEvent.click(screen.getByRole('button', { name: 'Add tags to 1 recipe' }));
    await within(curd).findByText(/One of its tags was deleted, merged/);
    await waitFor(() => expect(within(curd).queryByText('Curds')).toBeNull());
    expect(within(curd).getByText('No tag is left: choose another.')).toBeInTheDocument();
    expect(within(curd).queryByText('The model suggested no tag for it.')).toBeNull();
    expect(tick(curd)).toBeDisabled();
    // Only the toast has a tag left to tick.
    expect(screen.getByRole('button', { name: 'Tick all 1 with tags' })).toBeInTheDocument();

    fireEvent.change(within(curd).getByRole('combobox'), { target: { value: 'fillings' } });
    expect(within(curd).queryByText(/was deleted, merged/)).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Add tags to 1 recipe' }));
    await screen.findByText('Type tags added to 1 recipe.');
    expect(posts(calls, '/api/tag-suggestions/accept').at(-1)).toEqual({
      recipes: [{ recipe_id: 'curd', revision: 4, tag_ids: ['fillings'] }],
    });
    expect(screen.queryByRole('listitem', { name: 'Invented curd' })).toBeNull();
  });

  it('says so when the tag list loses a suggested tag before anything is added', async () => {
    let tags = TAGS;
    serve({}, { 'GET /api/tags': () => [200, tags] });
    const queryClient = createQueryClient();
    renderApp('/suggest-tags', queryClient);
    await start();
    await row('Invented toast');
    const curd = await row('Invented curd');
    fireEvent.click(tick(curd));
    tags = TAGS.filter((t) => t.id !== 'curds');
    await act(() => queryClient.invalidateQueries());
    expect(
      await within(curd).findByText(/tag for it is not among your type tags now/),
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Tick a recipe to add its tags' })).toBeDisabled();
  });

  it('shows a tag made during the run, reading the tags again for it', async () => {
    let tags = TAGS;
    serve(
      {},
      {
        'GET /api/tags': () => [200, tags],
        'POST /api/tag-suggestions': (body) => {
          if ((body as { recipe_ids: string[] }).recipe_ids.includes('curd')) return suggest(body);
          tags = [...TAGS, tag('toasts', 'Toasts', ['breads'])];
          return [200, { suggestions: [{ ...FOUND.toast, tag_ids: ['toasts'] }], skipped: [] }];
        },
      },
    );
    renderApp('/suggest-tags');
    await start();
    const toast = await row('Invented toast');
    expect(within(toast).getByText('Toasts')).toBeInTheDocument();
    expect(within(toast).queryByText(/suggested no tag|not among/)).toBeNull();
    expect(tick(toast)).toBeEnabled();
  });

  it('keeps the focus on the page as buttons go', async () => {
    let answer: (value: Answer) => void = () => {};
    const status = () => screen.getByText(/^Asking about/);
    const press = (button: HTMLElement) => {
      button.focus();
      fireEvent.click(button);
    };
    serve(
      {},
      {
        'POST /api/tag-suggestions': () => new Promise<Answer>((done) => (answer = done)),
        'POST /api/tag-suggestions/accept': (body) => {
          const { recipes } = body as { recipes: { recipe_id: string }[] };
          return [
            200,
            {
              results: recipes.map(({ recipe_id }) => ({
                recipe_id,
                status: recipe_id === 'curd' ? 'changed' : 'added',
              })),
            },
          ];
        },
      },
    );
    renderApp('/suggest-tags');
    press(await screen.findByRole('button', { name: 'Suggest tags with Claude' }));
    expect(status()).toHaveFocus();
    press(await screen.findByRole('button', { name: 'Stop after these' }));
    expect(status()).toHaveFocus();
    act(() =>
      answer([
        200,
        {
          suggestions: [{ ...FOUND.curd, tag_ids: ['curds', 'breads'] }, FOUND.mystery],
          skipped: [],
        },
      ]),
    );
    press(await screen.findByRole('button', { name: 'Ask about the 1 left' }));
    expect(status()).toHaveFocus();
    const focused = vi.spyOn(HTMLElement.prototype, 'focus');
    act(() => answer(suggest({ recipe_ids: ['toast'] })));
    const toast = await row('Invented toast');
    // The run is over and its status gone: on to the review.
    await waitFor(() =>
      expect(screen.getByRole('heading', { name: 'To review (3)' })).toHaveFocus(),
    );
    // Without scrolling: the cook may be reading an earlier batch's rows further down.
    expect(focused).toHaveBeenLastCalledWith({ preventScroll: true });
    focused.mockRestore();

    // × goes to the next tag, then to the list of others.
    const curd = await row('Invented curd');
    press(within(curd).getByRole('button', { name: 'Remove Curds' }));
    expect(within(curd).getByRole('button', { name: 'Remove Breads' })).toHaveFocus();
    press(within(curd).getByRole('button', { name: 'Remove Breads' }));
    expect(within(curd).getByRole('combobox')).toHaveFocus();
    fireEvent.change(within(curd).getByRole('combobox'), { target: { value: 'fillings' } });

    // Skip goes to the next recipe's.
    press(within(await row('Invented mystery')).getByRole('button', { name: 'Skip' }));
    expect(within(toast).getByRole('button', { name: 'Skip' })).toHaveFocus();

    // "Tick all" goes when all are ticked; Add is what is left to press.
    press(screen.getByRole('button', { name: 'Tick all 1 with tags' }));
    const add = screen.getByRole('button', { name: 'Add tags to 2 recipes' });
    expect(add).toHaveFocus();
    press(add);
    await waitFor(() =>
      expect(screen.getByRole('heading', { name: 'To review (1)' })).toHaveFocus(),
    );
    // The last one: nothing is left to review, so to the top of the page.
    press(within(curd).getByRole('button', { name: 'Dismiss' }));
    expect(screen.getByRole('heading', { name: 'Suggest type tags' })).toHaveFocus();
  });

  it('is on the review the moment a run ends, not on the page', async () => {
    serve();
    renderApp('/suggest-tags');
    await start();
    expect(screen.getByText(/^Asking about/)).toHaveFocus();
    const review = () => screen.queryByRole('heading', { name: 'To review (3)' });
    const focused = await justAfter(
      () => review() !== null && screen.queryByText(/^Asking about/) === null,
      () => document.activeElement,
    );
    expect(focused).toBe(review());
  });

  it('leaves the focus where the cook moved it while tags were added', async () => {
    let answer: (value: Answer) => void = () => {};
    serve(
      {},
      {
        'POST /api/tag-suggestions/accept': () => new Promise<Answer>((done) => (answer = done)),
      },
    );
    renderApp('/suggest-tags');
    await start();
    await row('Invented toast');
    fireEvent.click(tick(await row('Invented curd')));
    fireEvent.click(screen.getByRole('button', { name: 'Add tags to 1 recipe' }));
    const back = screen.getByRole('link', { name: '← Recipes' });
    back.focus();
    act(() => answer(added({ recipes: [{ recipe_id: 'curd' }] })));
    await screen.findByText('Type tags added to 1 recipe.');
    expect(back).toHaveFocus();
  });

  it('makes no further call once the cap refuses one', async () => {
    const calls = serve(
      {},
      {
        'POST /api/tag-suggestions': () => [
          402,
          { code: 'over_budget', detail: 'this month $19.99 of $20.00 is spent' },
        ],
      },
    );
    renderApp('/suggest-tags');
    await start();
    await screen.findByText('This month $19.99 of $20.00 is spent.');
    expect(screen.getByRole('button', { name: 'Ask about the 3 left' })).toBeInTheDocument();
    expect(posts(calls, '/api/tag-suggestions')).toHaveLength(1);
  });

  it('stops after the batch under way when asked to', async () => {
    let answer: (value: Answer) => void = () => {};
    const calls = serve(
      {},
      { 'POST /api/tag-suggestions': () => new Promise<Answer>((done) => (answer = done)) },
    );
    renderApp('/suggest-tags');
    await start();
    fireEvent.click(await screen.findByRole('button', { name: 'Stop after these' }));
    act(() => answer(suggest({ recipe_ids: ['curd', 'mystery'] })));
    await row('Invented curd');
    expect(await screen.findByText(/1 recipe left to ask about/)).toBeInTheDocument();
    expect(posts(calls, '/api/tag-suggestions')).toHaveLength(1);
  });

  it.each([
    ['no model', { provider: null, model: null, local: null }, /No model is set up/],
    ['no type tags', { type_tags: 0 }, /no type tags to suggest from/],
    ['nothing untagged', { batches: [] }, /Every recipe has a type tag/],
  ])('with %s says so and offers no button', async (_, estimate, words) => {
    serve(estimate);
    renderApp('/suggest-tags');
    await screen.findByText(words);
    expect(screen.queryByRole('button', { name: /Suggest tags/ })).toBeNull();
  });

  it('with the cap reached says so and cannot start', async () => {
    serve({ over_cap: true });
    renderApp('/suggest-tags');
    await screen.findByText(/cap has no room for it/);
    expect(screen.getByRole('button', { name: 'Suggest tags with Claude' })).toBeDisabled();
  });

  it('with a local model says nothing leaves the PC, and names no cost', async () => {
    serve({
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
    serve();
    renderApp('/suggest-tags');
    const button = await screen.findByRole('button', { name: 'Suggest tags with Claude' });
    act(() => reportReachable(false));
    await waitFor(() => expect(button).toBeDisabled());
  });

  it('is not for a reader', async () => {
    setSession({
      auth_required: true,
      user: { id: 'u', username: 'Ezra', role: 'reader' },
      csrf_token: 'x',
    } as Parameters<typeof setSession>[0]);
    const calls = serve();
    renderApp('/suggest-tags');
    await screen.findByRole('heading', { name: 'For owners only' });
    expect(calls.some((call) => call.path.startsWith('/api/tag-suggestions'))).toBe(false);
  });
});

describe('choosing who suggests (#442)', () => {
  const claude = CLAUDE;
  const local = LOCAL;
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

  it('offers a button for each reader, as the import review does (#577)', async () => {
    const calls = serve(
      {},
      {
        'GET /api/readers': () => [200, { readers: [claude, local], installed: [] }],
        'GET /api/tag-suggestions/estimate': (_body, query) => [
          200,
          query.get('reader') === 'ollama' ? LOCAL_ESTIMATE : ESTIMATE,
        ],
      },
    );
    renderApp('/suggest-tags');
    // Both at once, each saying where the recipes go and what it costs: nothing to choose first.
    expect(await screen.findByRole('button', { name: 'Suggest tags with Claude' })).toBeEnabled();
    const here = await screen.findByRole('button', { name: 'Suggest tags with the local model' });
    expect(here).toBeEnabled();
    expect(screen.getByText(/to Anthropic for invented-model to read/)).toBeInTheDocument();
    expect(screen.getByText(/Runs on this PC \(gemma\)/)).toBeInTheDocument();
    expect(screen.getByText('About $0.03. This month: $1.50 of $20.00.')).toBeInTheDocument();
    expect(screen.queryByRole('radio')).toBeNull();

    fireEvent.click(here);
    await row('Invented toast');
    expect(posts(calls, '/api/tag-suggestions')).toEqual([
      { recipe_ids: ['curd', 'mystery'], reader: 'ollama' },
      { recipe_ids: ['toast'], reader: 'ollama' },
    ]);
  });

  it('asks for what is left with another model at the cost of what is left only, its button focused', async () => {
    serve(
      {},
      {
        'GET /api/readers': () => [200, { readers: [local, claude], installed: [] }],
        'GET /api/tag-suggestions/estimate': (_body, query) => [
          200,
          query.get('reader') === 'ollama' ? LOCAL_ESTIMATE : ESTIMATE,
        ],
        'POST /api/tag-suggestions': (body) => {
          const { recipe_ids } = body as { recipe_ids: string[] };
          return recipe_ids.includes('toast') ? UNUSABLE : suggest(body);
        },
      },
    );
    renderApp('/suggest-tags');
    fireEvent.click(
      await screen.findByRole('button', { name: 'Suggest tags with the local model' }),
    );
    await row('Invented curd');
    fireEvent.click(await screen.findByRole('button', { name: 'Use another model' }));
    // The curd and the mystery are listed already: only the toast's batch, $0.01, is left.
    const claudeButton = await screen.findByRole('button', { name: 'Suggest tags with Claude' });
    expect(screen.getByText('About $0.01. This month: $1.50 of $20.00.')).toBeInTheDocument();
    expect(screen.queryByText(/About \$0\.03/)).toBeNull();
    expect(screen.getByText('1 recipe has no type tag.')).toBeInTheDocument();
    await waitFor(() =>
      expect(
        screen.getByRole('button', { name: 'Suggest tags with the local model' }),
      ).toHaveFocus(),
    );
    expect(claudeButton).toBeEnabled();
  });

  it("offers a working model when another's estimate fails, saying so on that one's row only", async () => {
    const asked: (string | null)[] = [];
    serve(
      {},
      {
        'GET /api/readers': () => [200, { readers: [claude, local], installed: [] }],
        'GET /api/tag-suggestions/estimate': (_body, query) => {
          asked.push(query.get('reader'));
          return query.get('reader') === 'ollama'
            ? [200, LOCAL_ESTIMATE]
            : [500, { detail: 'broken' }];
        },
      },
    );
    renderApp('/suggest-tags');
    expect(
      await screen.findByRole('button', { name: 'Suggest tags with the local model' }),
    ).toBeEnabled();
    expect(screen.getByText('3 recipes have no type tag.')).toBeInTheDocument();
    expect(await screen.findByText(/Could not load what Claude would be sent/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Suggest tags with Claude' })).toBeNull();
    // Each reader's own estimate only: none for whichever is the default of the moment.
    expect(asked).not.toContain(null);
  });

  it('goes on with the local model when Claude fails and the cook says so, asking about nothing twice', async () => {
    const calls = serve(
      {},
      {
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
        'GET /api/tag-suggestions/estimate': (_body, query) => [
          200,
          query.get('reader') === 'ollama' ? LOCAL_ESTIMATE : ESTIMATE,
        ],
        'POST /api/tag-suggestions': (body) => {
          const { recipe_ids, reader } = body as { recipe_ids: string[]; reader?: string };
          return reader === 'ollama' || recipe_ids.includes('curd')
            ? suggest(body)
            : [502, { code: 'model_auth', detail: 'the account is out of credits' }];
        },
      },
    );
    renderApp('/suggest-tags');
    await start();
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('The account is out of credits.');
    expect(alert).toHaveTextContent('The model on this PC can do it instead, for free.');
    expect(posts(calls, '/api/tag-suggestions')).toHaveLength(2); // nothing went to the other by itself

    fireEvent.click(screen.getByRole('button', { name: 'Use another model' }));
    fireEvent.click(
      await screen.findByRole('button', { name: 'Suggest tags with the local model' }),
    );
    await row('Invented toast');
    expect(posts(calls, '/api/tag-suggestions').at(-1)).toEqual({
      recipe_ids: ['toast'],
      reader: 'ollama',
    });
    expect(posts(calls, '/api/tag-suggestions')).toHaveLength(3);
    expect(screen.getAllByRole('listitem', { name: 'Invented curd' })).toHaveLength(1);
  });

  it.each([
    ['ollama', 'anthropic', 'the local model'],
    ['anthropic', 'ollama', 'Claude'],
  ])(
    'asks %s as its button says, though the default becomes %s on the way',
    async (shown, later, name) => {
      let now = shown;
      let fail = true;
      const calls = serve(
        {},
        {
          // The list was read before the default changed for the first time, elsewhere.
          'GET /api/readers': () => [
            200,
            { readers: now === 'ollama' ? [claude, local] : [local, claude], installed: [] },
          ],
          'GET /api/tag-suggestions/estimate': (_body, query) => [
            200,
            (query.get('reader') ?? now) === 'ollama' ? LOCAL_ESTIMATE : ESTIMATE,
          ],
          'POST /api/tag-suggestions': (body) => {
            now = later; // changed in another tab, between two batches
            const { recipe_ids } = body as { recipe_ids: string[] };
            return recipe_ids.includes('toast') && fail ? UNUSABLE : suggest(body);
          },
        },
      );
      renderApp('/suggest-tags');
      const button = await screen.findByRole('button', { name: `Suggest tags with ${name}` });
      fireEvent.click(button);
      const rest = await screen.findByRole('button', { name: 'Ask about the 1 left' });
      await settled();
      fail = false;
      fireEvent.click(rest);
      await row('Invented toast');
      expect(posts(calls, '/api/tag-suggestions')).toEqual([
        { recipe_ids: ['curd', 'mystery'], reader: shown },
        { recipe_ids: ['toast'], reader: shown },
        { recipe_ids: ['toast'], reader: shown },
      ]);
    },
  );

  it('offers the local model without its model for pictures, which tags do not need', async () => {
    const text = {
      ...local,
      text_model: 'gemma',
      picture_problem: 'The model llava is not on this PC',
    };
    serve(
      {},
      {
        'GET /api/tag-suggestions/estimate': (_body, query) => [
          200,
          query.get('reader') === 'ollama' ? LOCAL_ESTIMATE : ESTIMATE,
        ],
        'GET /api/readers': () => [200, { readers: [text, claude], installed: [] }],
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
    const down = { ...claude, problem: 'No credentials for Claude' };
    serve(
      {},
      {
        'GET /api/readers': () => [
          200,
          { readers: [down, local], installed: [{ name: 'llava', size_gb: null }] },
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
