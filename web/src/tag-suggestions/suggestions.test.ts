import { describe, expect, it } from 'vitest';
import type { TagSuggestionEstimate } from '../api/generated/recipeasy.schemas';
import {
  afterAdding,
  callFailure,
  canTick,
  leftCost,
  type Row,
  rowsFrom,
  sentText,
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
  it('start unticked', () => {
    const out = {
      suggestions: [
        { recipe_id: 'r1', title: 'Invented curd', revision: 3, tag_ids: ['curds'] },
        { recipe_id: 'r2', title: 'Invented mystery', revision: 1, tag_ids: [] },
      ],
      skipped: [],
    };
    expect(rowsFrom(out)).toEqual([
      row(),
      row({ recipeId: 'r2', title: 'Invented mystery', revision: 1, tagIds: [] }),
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
    ]);
    expect(after[0]!.problem).toMatch(/changed since the model read it/);
  });

  it('say what is sent, to whom, and what is left to pay', () => {
    expect(sentText(estimate())).toBe(
      'Sends their titles and the names of their ingredients and sub-recipes, and the names of your 50 type tags, to Anthropic for invented-model to read. No notes, methods, sources or photos are sent.',
    );
    expect(sentText(estimate({ batches: [{ recipe_ids: ['a'], likely_usd: 0.01 }] }))).toMatch(
      /^Sends its title and the names of its ingredients and sub-recipes, and /,
    );
    expect(sentText(estimate({ local: true }))).toMatch(/^Runs on this PC .* Nothing leaves/);
    expect(leftCost(estimate().batches)).toBe(' About $0.04.'); // 3.1 cents, rounded up
    expect(leftCost([{ recipe_ids: ['a'], likely_usd: 0.004 }])).toBe(' Under $0.01.');
    expect(leftCost([{ recipe_ids: ['a'], likely_usd: null }])).toBe('');
  });

  it('go on after an unusable reply only', () => {
    const error = (code: string, detail: string) => ({ info: { code, detail } });
    expect(callFailure(error('unusable_reply', "the model's answer could not be read"))).toEqual({
      message: "The model's answer could not be read.",
      goOn: true,
      code: 'unusable_reply',
      busy: null,
    });
    expect(callFailure(error('over_budget', 'this month is spent')).goOn).toBe(false);
    // The server may have asked the model, and paid, before the answer was lost.
    expect(callFailure(new TypeError('failed'))).toEqual({
      message:
        'No answer from the server, though it may have asked the model. Check that it is running before you ask again.',
      goOn: false,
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
      goOn: false,
      code: 'extraction_running',
      busy,
    });
    expect(callFailure(refused({}))).toEqual({
      message: 'The model is reading something else. Try again when it is done.',
      goOn: false,
      code: 'extraction_running',
      busy: null,
    });
  });
});
