import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type {
  TagNodeOut,
  TagSuggestionEstimate,
  TagSuggestionOut,
} from '../api/generated/recipeasy.schemas';
import { setSession } from '../auth/session';
import { reportReachable } from '../offline/connection';
import { type Answer, fakeApi, type Routes } from '../test/fakeApi';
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
};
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

function serve(estimate: Partial<TagSuggestionEstimate> = {}, extra: Routes = {}) {
  return fakeApi({
    'GET /api/tags': () => [200, TAGS],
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
const tick = (item: HTMLElement) =>
  within(item).getByRole('checkbox', { name: 'Add to this recipe' });

afterEach(() => {
  vi.restoreAllMocks();
});

describe('suggest type tags', () => {
  it('says what is sent and its cost, and sends nothing before the button', async () => {
    const calls = serve();
    renderApp('/suggest-tags');
    await screen.findByText(/3 recipes have no type tag\. Sends their titles and ingredient names/);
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
      { recipe_ids: ['curd', 'mystery'] },
      { recipe_ids: ['toast'] },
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
    expect(screen.getByText('2 recipes were not read. About $0.02.')).toBeInTheDocument();
    bad = false;
    fireEvent.click(screen.getByRole('button', { name: 'Ask about the 2 left' }));
    await row('Invented curd');
    expect(posts(calls, '/api/tag-suggestions').at(-1)).toEqual({
      recipe_ids: ['curd', 'mystery'],
    });
    expect(posts(calls, '/api/tag-suggestions')).toHaveLength(3);
    expect(await row('Invented toast')).toBeInTheDocument();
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
    expect(await screen.findByText(/1 recipe was not read/)).toBeInTheDocument();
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
