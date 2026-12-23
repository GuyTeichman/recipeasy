import { describe, expect, it } from 'vitest';
import type { TagNodeOut, TagSuggestionEstimate } from '../api/generated/recipeasy.schemas';
import {
  afterAdding,
  callFailure,
  canTick,
  leftCost,
  type Row,
  rowsFrom,
  sentText,
  toAdd,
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
  closed: false,
  ...fields,
});
const TAGS: TagNodeOut[] = [
  { id: 'curds', name: 'Curds', kind: 'type', parents: [] },
  { id: 'french', name: 'French', kind: 'cuisine', parents: [] },
];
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
  it('start unticked, with type tags the page knows only', () => {
    const out = {
      suggestions: [
        { recipe_id: 'r1', title: 'Invented curd', revision: 3, tag_ids: ['curds', 'french', 'x'] },
        { recipe_id: 'r2', title: 'Invented mystery', revision: 1, tag_ids: [] },
      ],
      skipped: [],
    };
    expect(rowsFrom(out, TAGS)).toEqual([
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
      'Sends their titles and ingredient names, and the names of your 50 type tags, to Anthropic for invented-model to read. No notes, methods, sources or photos are sent.',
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
    });
    expect(callFailure(error('over_budget', 'this month is spent')).goOn).toBe(false);
    expect(callFailure(new TypeError('failed'))).toEqual({
      message: 'Could not ask: check that the server is running, then try again.',
      goOn: false,
    });
  });
});
