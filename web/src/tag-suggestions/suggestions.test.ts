import { describe, expect, it } from 'vitest';
import type {
  PendingSuggestionOut,
  TagRunOut,
  TagSuggestionEstimate,
} from '../api/generated/recipeasy.schemas';
import {
  afterAdding,
  callFailure,
  canTick,
  endText,
  going,
  progressText,
  type Row,
  rowsFrom,
  sentText,
  stopLabel,
  toAdd,
  withKnownTags,
  withoutTag,
  withTag,
} from './suggestions';

const row = (fields: Partial<Row> = {}): Row => ({
  recipeId: 'r1',
  title: 'Invented curd',
  revision: 3,
  tagIds: ['curds'],
  ticked: false,
  edited: false,
  problem: null,
  lost: false,
  closed: false,
  changed: false,
  ...fields,
});
const pending = (fields: Partial<PendingSuggestionOut> = {}): PendingSuggestionOut => ({
  recipe_id: 'r1',
  title: 'Invented curd',
  revision: 3,
  tag_ids: ['curds'],
  changed: false,
  lost: false,
  ...fields,
});
const run = (fields: Partial<TagRunOut> = {}): TagRunOut => ({
  id: 'run-1',
  state: 'running',
  provider: 'anthropic',
  model: 'invented-model',
  local: false,
  batches: 5,
  recipes: 120,
  batches_done: 1,
  asking: 2,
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
const estimate = (fields: Partial<TagSuggestionEstimate> = {}): TagSuggestionEstimate => ({
  provider: 'anthropic',
  model: 'invented-model',
  local: false,
  type_tags: 50,
  batches: [
    { recipe_ids: ['a', 'b'], likely_usd: 0.02 },
    { recipe_ids: ['c'], likely_usd: 0.011 },
  ],
  likely_usd: 0.031,
  month_spent_usd: 0,
  monthly_cap_usd: 20,
  over_cap: false,
  ...fields,
});

describe('suggested type tags', () => {
  it('start unticked, as the server keeps them', () => {
    const waiting = [
      pending(),
      pending({ recipe_id: 'r2', title: 'Invented mystery', revision: 1, tag_ids: [] }),
    ];
    expect(rowsFrom(waiting, {})).toEqual([
      row(),
      row({ recipeId: 'r2', title: 'Invented mystery', revision: 1, tagIds: [] }),
    ]);
  });

  it("keep the cook's ticks and edits while the suggestion is the one they were made on", () => {
    const edited = row({ tagIds: ['fillings'], ticked: true, edited: true });
    expect(rowsFrom([pending()], { r1: edited })).toEqual([edited]);
    // Asked again since, it is a new suggestion: the old edits go.
    expect(rowsFrom([pending({ revision: 4 })], { r1: edited })).toEqual([row({ revision: 4 })]);
  });

  it('say a recipe changed since, which cannot be ticked, and a tag lost', () => {
    const [changed] = rowsFrom([pending({ changed: true })], { r1: row({ ticked: true }) });
    expect(changed).toEqual(row({ changed: true }));
    expect(canTick(changed!)).toBe(false);
    expect(rowsFrom([pending({ lost: true, tag_ids: [] })], {})).toEqual([
      row({ lost: true, tagIds: [] }),
    ]);
  });

  it('keep a row the server no longer has only while it says why its tags were not added', () => {
    const gone = row({
      recipeId: 'r9',
      problem: 'This recipe was deleted, so nothing was added.',
      closed: true,
    });
    expect(rowsFrom([pending()], { r9: gone, r8: row({ recipeId: 'r8', ticked: true }) })).toEqual([
      row(),
      gone,
    ]);
  });

  it('are ticked by choosing a tag and unticked by removing the last', () => {
    const chosen = withTag(row({ problem: 'refused' }), 'fillings');
    expect(chosen).toMatchObject({
      tagIds: ['curds', 'fillings'],
      ticked: true,
      edited: true,
      problem: null,
    });
    expect(withTag(chosen, 'curds')).toBe(chosen); // already there
    const one = withoutTag(chosen, 'curds');
    expect(one).toMatchObject({ tagIds: ['fillings'], ticked: true });
    expect(withoutTag(one, 'fillings')).toMatchObject({ tagIds: [], ticked: false });
    expect(canTick(row({ tagIds: [] }))).toBe(false);
  });

  it('lose a tag that is gone, saying so, until another is chosen', () => {
    const known = new Set(['curds', 'fillings']);
    const kept = row({ ticked: true });
    expect(withKnownTags(kept, known)).toBe(kept);
    const some = withKnownTags(row({ tagIds: ['gone', 'curds'], ticked: true }), known);
    expect(some).toMatchObject({ tagIds: ['curds'], ticked: true, lost: true });
    const none = withKnownTags(row({ tagIds: ['gone'], ticked: true }), known);
    expect(none).toMatchObject({ tagIds: [], ticked: false, lost: true });
    expect(canTick(none)).toBe(false);
    expect(withTag(none, 'fillings')).toMatchObject({
      tagIds: ['fillings'],
      ticked: true,
      lost: false,
    });
  });

  it('never hold more tags than the server takes', () => {
    const full = row({ tagIds: Array.from({ length: 10 }, (_, n) => `t${n}`) });
    expect(withTag(full, 'curds')).toBe(full);
  });

  it('are added only when ticked, and leave once added', () => {
    const rows = [
      row({ recipeId: 'a', ticked: true }),
      row({ recipeId: 'b', ticked: true }),
      row({ recipeId: 'c', ticked: true }),
      row({ recipeId: 'd' }),
      row({ recipeId: 'e', ticked: true, closed: true }),
      row({ recipeId: 'f', ticked: true, changed: true }),
    ];
    expect(toAdd(rows).map((r) => r.recipeId)).toEqual(['a', 'b', 'c']);
    const after = afterAdding(rows, [
      { recipe_id: 'a', status: 'added' },
      { recipe_id: 'b', status: 'changed' },
      { recipe_id: 'c', status: 'tag_gone' },
    ]);
    expect(after.map((r) => [r.recipeId, r.ticked, r.closed])).toEqual([
      ['b', false, true], // read again before it can be tagged
      ['c', false, false], // another tag can still be chosen
      ['d', false, false],
      ['e', true, true],
      ['f', true, false],
    ]);
    expect(after[0]!.problem).toMatch(/changed since the model read it/);
  });

  it('say what is sent, and to whom', () => {
    expect(sentText(estimate())).toBe(
      'Sends their titles and the names of their ingredients and sub-recipes, and the names of your 50 type tags, to Anthropic for invented-model to read. No notes, methods, sources or photos are sent.',
    );
    expect(sentText(estimate({ batches: [{ recipe_ids: ['a'], likely_usd: 0.01 }] }))).toMatch(
      /^Sends its title and the names of its ingredients and sub-recipes, and /,
    );
    expect(sentText(estimate({ local: true }))).toMatch(/^Runs on this PC .* Nothing leaves/);
  });

  it('say why a run was not started', () => {
    const error = (code: string, detail: string) => ({ info: { code, detail } });
    expect(callFailure(error('run_going_on', 'type tags are being suggested already'))).toEqual({
      message: 'Type tags are being suggested already.',
      code: 'run_going_on',
      busy: null,
    });
    expect(callFailure(new TypeError('failed'))).toEqual({
      message:
        'No answer from the server, though it may have started the run. Check that it is running, then reload this page.',
      code: null,
      busy: null,
    });
  });

  it('say what holds the model, and since when (#583), or what they always said', () => {
    const busy = {
      kind: 'import_reading',
      import_id: 'imp-1',
      title: 'Invented coconut sponge',
      elapsed_s: 2 * 60 + 30,
    } as const;
    const refused = (extra: object) => ({
      status: 409,
      info: { code: 'extraction_running', detail: 'another extraction is running', ...extra },
    });
    expect(callFailure(refused({ busy }))).toEqual({
      message:
        'The model is reading “Invented coconut sponge”, started 2 minutes ago. Try again when it is done.',
      code: 'extraction_running',
      busy,
    });
    expect(callFailure(refused({}))).toEqual({
      message: 'The model is reading something else. Try again when it is done.',
      code: 'extraction_running',
      busy: null,
    });
  });
});

describe('a run (#584)', () => {
  it('is going on while queued or running only', () => {
    expect(going(run())).toBe(true);
    expect(going(run({ state: 'queued', asking: null }))).toBe(true);
    for (const state of ['done', 'stopped', 'failed'] as const)
      expect(going(run({ state }))).toBe(false);
    expect(going(null)).toBe(false);
    expect(going(undefined)).toBe(false);
  });

  it('says the batch it asks about, and how long that can take', () => {
    expect(progressText(run())).toBe('Asking about batch 2 of 5… this can take a minute.');
    expect(progressText(run({ local: true }))).toBe(
      'Asking about batch 2 of 5… this can take several minutes.',
    );
    expect(progressText(run({ batches: 1, recipes: 3, asking: 1, batches_done: 0 }))).toBe(
      'Asking about 3 recipes… this can take a minute.',
    );
    expect(progressText(run({ state: 'queued', asking: null, batches_done: 0 }))).toBe('Starting…');
  });

  it('says it waits for the model, and for what, rather than that it asks', () => {
    const waiting = {
      kind: 'import_reading',
      import_id: 'imp-1',
      title: 'Invented card',
      elapsed_s: 30,
    } as const;
    expect(progressText(run({ waiting }))).toBe(
      'Waiting for the model before batch 2 of 5: it is reading “Invented card”, started just now.',
    );
    expect(progressText(run({ waiting, batches: 1, asking: 1, batches_done: 0 }))).toBe(
      'Waiting for the model: it is reading “Invented card”, started just now.',
    );
    // A stop asked for says so first.
    expect(progressText(run({ waiting, stop_requested: true, local: true }))).toBe('Stopping…');
  });

  it('says what a stop does with each reader', () => {
    expect(stopLabel(run())).toBe('Stop after this batch');
    expect(stopLabel(run({ local: true }))).toBe('Stop now');
    expect(progressText(run({ stop_requested: true }))).toBe(
      'Stopping after batch 2 of 5: it is paid for, so it is let finish and kept.',
    );
    expect(progressText(run({ stop_requested: true, local: true }))).toBe('Stopping…');
  });

  it('says how it ended, after how many batches', () => {
    expect(endText(run({ state: 'done', batches_done: 5, asking: null }))).toBe(
      'Done: all 5 batches asked about.',
    );
    expect(endText(run({ state: 'done', batches: 1, batches_done: 1, asking: null }))).toBe(
      'Done.',
    );
    expect(endText(run({ state: 'stopped', batches_done: 2, asking: null }))).toBe(
      'Stopped after 2 of 5 batches.',
    );
    const failed = { state: 'failed', asking: null, batches_done: 3 } as const;
    expect(endText(run({ ...failed, error_code: 'interrupted' }))).toBe(
      'Interrupted after 3 of 5 batches.',
    );
    expect(endText(run({ ...failed, error_code: 'over_budget' }))).toBe(
      'Ended after 3 of 5 batches.',
    );
    expect(endText(run({ ...failed, batches: 1, batches_done: 0, error_code: 'model_auth' }))).toBe(
      'Ended.',
    );
  });
});
