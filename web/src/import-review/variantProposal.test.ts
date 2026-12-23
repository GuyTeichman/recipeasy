import { describe, expect, it } from 'vitest';
import type {
  Draft,
  ImportSummaryOut,
  ProposalProblemOut,
  VariantProposalOut,
} from '../api/generated/recipeasy.schemas';
import {
  type BatchItem,
  batchBody,
  batchCheck,
  NO_PAIRS,
  notExpressedText,
  pairChoices,
  pairsBody,
  problemText,
  readyText,
  restoredPairs,
  proposalRows,
  type Pairs,
  proposalSignature,
  proposalSummary,
  singleSave,
  storedPairs,
  variationsOf,
  withPair,
} from './variantProposal';

type Unread = VariantProposalOut['base']['unread_lines'][number];

const NAMES = new Map([
  ['i-flour', 'Plain flour'],
  ['i-butter', 'Butter'],
  ['i-sugar', 'Caster sugar'],
  ['i-cocoa', 'Cocoa powder'],
  ['i-lemon', 'Lemon'],
]);
const TITLES = new Map([['r-curd', 'Invented lemon curd']]);

/** The invented cocoa sponge, read as its changes only beside the invented sponge. */
function cocoaDraft(): Draft {
  return {
    title: 'Invented cocoa sponge',
    variant_of_import: 'j-base',
    lines: [
      {
        text: '250 g flour',
        quantity_text: '250 g',
        quantity: 250,
        unit: 'g',
        name: 'flour',
        ingredient_id: 'i-flour',
      },
      {
        text: '30g cocoa, sifted',
        quantity_text: '30 g',
        quantity: 30,
        unit: 'g',
        name: 'cocoa',
        ingredient_id: 'i-cocoa',
        prep_note: 'sifted',
      },
      { text: '1 spoon of something', status: 'unparsed' },
    ],
    steps: [{ text: 'Sift the cocoa with the flour.' }, { text: 'Bake for 35 minutes.' }],
  };
}

/** What the server proposes for it against the base import's stand-in (ids b-…). */
function cocoaProposal(overrides: Partial<VariantProposalOut> = {}): VariantProposalOut {
  return {
    base: {
      kind: 'import',
      recipe_id: 'r-stand-in',
      title: 'Invented sponge',
      import_id: 'j-base',
      import_updated_at: '2026-12-01T10:00:00Z',
      problems: [],
      unread_lines: [],
    },
    base_lines: [
      {
        id: 'b-flour',
        text: '200 g Plain flour',
        group_label: null,
        ingredient_id: 'i-flour',
        sub_recipe_id: null,
      },
      {
        id: 'b-butter',
        text: '100 g Butter',
        group_label: null,
        ingredient_id: 'i-butter',
        sub_recipe_id: null,
      },
      {
        id: 'b-sugar',
        text: '150 g Caster sugar',
        group_label: null,
        ingredient_id: 'i-sugar',
        sub_recipe_id: null,
      },
    ],
    base_steps: [
      { id: 'b-cream', text: 'Cream the butter and sugar.' },
      { id: 'b-bake', text: 'Bake for 30 minutes.' },
    ],
    draft_updated_at: '2026-12-02T09:00:00Z',
    draft_holds: 'changes_only',
    name: 'Invented cocoa sponge',
    operations: [
      { op: 'rescale_line', line_id: 'b-flour', factor: 1.25 },
      {
        op: 'add_line',
        after_line_id: 'b-flour',
        line: {
          id: 'n-cocoa',
          quantity_text: '30 g',
          quantity: 30,
          unit: 'g',
          ingredient_id: 'i-cocoa',
        },
      },
      {
        op: 'add_step',
        after_step_id: 'b-bake',
        step: { id: 'n-sift', text: 'Sift the cocoa with the flour.' },
      },
      { op: 'replace_step', step_id: 'b-bake', step: { text: 'Bake for 35 minutes.' } },
    ],
    lines: [
      {
        base_line_id: 'b-flour',
        draft_line: 0,
        change: 'rescale',
        certain: true,
        basis: 'ingredient',
      },
      { base_line_id: null, draft_line: 1, change: 'add', certain: true, basis: null },
      { base_line_id: 'b-butter', draft_line: null, change: 'kept', certain: true, basis: null },
      { base_line_id: 'b-sugar', draft_line: null, change: 'kept', certain: false, basis: 'name' },
    ],
    steps: [
      { base_step_id: null, draft_step: 0, change: 'add', certain: false, basis: null },
      { base_step_id: 'b-bake', draft_step: 1, change: 'replace', certain: false, basis: 'place' },
      { base_step_id: 'b-cream', draft_step: null, change: 'kept', certain: true, basis: null },
    ],
    problems: [
      {
        part: 'line',
        index: 2,
        reason: 'unparsed',
        message: 'the line could not be read: fill in its amount and ingredient',
        field: null,
      },
      {
        part: 'recipe',
        index: null,
        reason: 'changes_text',
        message: 'the source says "Add cocoa": check the proposal does this',
        field: 'variant_changes',
      },
    ],
    not_expressed: ['yield', 'notes'],
    complete: false,
    ...overrides,
  };
}

describe('a proposal as the review shows it', () => {
  it('names each line and step as kept, changed, replaced, added or removed, beside the base', () => {
    const rows = proposalRows(cocoaProposal(), cocoaDraft(), NAMES, TITLES);

    expect(rows.lines).toEqual([
      {
        key: 'line-d0',
        status: 'changed',
        label: 'Amount changed (×1.25)',
        before: '200 g Plain flour',
        after: '250 g Plain flour',
        guess: false,
        byCook: false,
        draftIndex: 0,
        baseId: 'b-flour',
      },
      {
        key: 'line-d1',
        status: 'added',
        label: 'Added',
        before: null,
        after: '30 g Cocoa powder, sifted',
        guess: false,
        byCook: false,
        draftIndex: 1,
        baseId: null,
      },
      {
        key: 'line-b-butter',
        status: 'kept',
        label: 'Kept from the base',
        before: '100 g Butter',
        after: null,
        guess: false,
        byCook: false,
        draftIndex: null,
        baseId: 'b-butter',
      },
      {
        key: 'line-b-sugar',
        status: 'kept',
        label: 'Kept from the base',
        before: '150 g Caster sugar',
        after: null,
        guess: true,
        byCook: false,
        draftIndex: null,
        baseId: 'b-sugar',
      },
    ]);
    expect(rows.steps.map((row) => [row.label, row.before, row.after, row.guess])).toEqual([
      ['Added', null, 'Sift the cocoa with the flour.', true],
      ['Changed', 'Bake for 30 minutes.', 'Bake for 35 minutes.', true],
      ['Kept from the base', 'Cream the butter and sugar.', null, false],
    ]);
  });

  it('calls a swap replaced, an unchanged pair the same, a removal removed, and a pairing the cook made by them', () => {
    const proposal = cocoaProposal({
      draft_holds: 'whole_recipe',
      lines: [
        {
          base_line_id: 'b-flour',
          draft_line: 0,
          change: 'same',
          certain: true,
          basis: 'ingredient',
        },
        { base_line_id: 'b-butter', draft_line: 1, change: 'swap', certain: true, basis: 'cook' },
        { base_line_id: 'b-sugar', draft_line: null, change: 'remove', certain: true, basis: null },
      ],
    });

    const rows = proposalRows(proposal, cocoaDraft(), NAMES, TITLES).lines;

    expect(rows.map((row) => [row.status, row.label, row.before, row.after, row.byCook])).toEqual([
      ['kept', 'Same', '200 g Plain flour', '250 g Plain flour', false],
      ['replaced', 'Replaced', '100 g Butter', '30 g Cocoa powder, sifted', true],
      ['removed', 'Removed', '150 g Caster sugar', null, false],
    ]);
  });

  it('names a draft line by its sub-recipe, else its name as read, else its text', () => {
    const draft: Draft = {
      title: 'Invented lemon sponge',
      lines: [
        { text: '2 tbsp curd', quantity_text: '2 tbsp', name: 'curd', sub_recipe_id: 'r-curd' },
        { text: '1 lemon zest', quantity_text: '1', name: 'lemon zest' },
        { text: 'a pinch of salt' },
        { text: 'butter', name: 'butter', ingredient_id: 'i-butter', optional: true },
      ],
      steps: [],
    };
    const proposal = cocoaProposal({
      lines: [0, 1, 2, 3].map((index) => ({
        base_line_id: null,
        draft_line: index,
        change: 'add' as const,
        certain: true,
        basis: null,
      })),
      steps: [],
    });

    const rows = proposalRows(proposal, draft, NAMES, TITLES).lines;

    expect(rows.map((row) => row.after)).toEqual([
      '2 tbsp Invented lemon curd',
      '1 lemon zest',
      'a pinch of salt',
      'Butter (optional)',
    ]);
  });
});

describe('base ingredients that could not be compared yet (#318)', () => {
  const unread = (index: number, text: string, reason: string, after: string | null) =>
    ({ index, text, reason, after_line_id: after }) as Unread;
  const base = {
    ...cocoaProposal().base,
    unread_lines: [
      unread(0, '1 jar of something', 'unparsed', null),
      unread(2, '120 g plum puree', 'no_ingredient', 'b-flour'),
      unread(3, '80 g fig paste', 'no_ingredient', 'b-flour'),
      unread(5, '9 g dust', 'no_ingredient', 'b-butter'),
    ],
  };
  const proposal = cocoaProposal({ base });

  it('lists each in its place in the base, with why, as no change of any kind', () => {
    const rows = proposalRows(proposal, cocoaDraft(), NAMES, TITLES).lines;
    expect(rows.map((row) => [row.label, row.before ?? row.after])).toEqual([
      ['Still to check in the base', '1 jar of something'],
      ['Amount changed (×1.25)', '200 g Plain flour'],
      ['Not matched to your catalogue yet', '120 g plum puree'],
      ['Not matched to your catalogue yet', '80 g fig paste'],
      ['Added', '30 g Cocoa powder, sifted'],
      ['Kept from the base', '100 g Butter'],
      ['Not matched to your catalogue yet', '9 g dust'],
      ['Kept from the base', '150 g Caster sugar'],
    ]);
    expect(rows[2]).toMatchObject({
      status: 'unread',
      after: null,
      guess: false,
      draftIndex: null,
    });
    expect(new Set(rows.map((row) => row.key)).size).toBe(8);
  });

  it('shows them among the lines to pair with, but none can be picked', () => {
    const choices = pairChoices(proposal, 'line');
    expect(choices.map((choice) => [choice.label, choice.disabled ?? false])).toEqual([
      ['As proposed', false],
      ['Nothing in the base: a new one', false],
      ['1 jar of something (still to check in the base)', true],
      ['200 g Plain flour', false],
      ['120 g plum puree (not matched to your catalogue yet)', true],
      ['80 g fig paste (not matched to your catalogue yet)', true],
      ['100 g Butter', false],
      ['9 g dust (not matched to your catalogue yet)', true],
      ['150 g Caster sugar', false],
    ]);
    expect(pairChoices(proposal, 'step').some((choice) => choice.disabled)).toBe(false);
  });

  it('never calls the variation ready while there are any', () => {
    const one = cocoaProposal({
      base: { ...base, unread_lines: base.unread_lines.slice(1, 2) },
      steps: [],
      problems: [],
      not_expressed: [],
    });
    expect(readyText(one, true)).toBe(
      'Changes 2 ingredients. Not compared yet with 1 ingredient of the base.',
    );
  });
});

describe('fixing a pairing', () => {
  it('offers each base line, nothing, or the proposal as it was', () => {
    expect(pairChoices(cocoaProposal(), 'line')).toEqual([
      { value: '', label: 'As proposed' },
      { value: 'none', label: 'Nothing in the base: a new one' },
      { value: 'b-flour', label: '200 g Plain flour' },
      { value: 'b-butter', label: '100 g Butter' },
      { value: 'b-sugar', label: '150 g Caster sugar' },
    ]);
    expect(pairChoices(cocoaProposal(), 'step').map((choice) => choice.label)).toEqual([
      'As proposed',
      'Nothing in the base: a new one',
      'Step 1: Cream the butter and sugar.',
      'Step 2: Bake for 30 minutes.',
    ]);
  });

  it('sends what the cook chose, and takes a base line from the draft line that had it', () => {
    let pairs = withPair(NO_PAIRS, 'line', 1, 'b-butter');
    pairs = withPair(pairs, 'line', 0, 'none');
    pairs = withPair(pairs, 'step', 1, 'b-cream');
    expect(pairsBody(pairs)).toEqual({
      line_pairs: [
        { draft_line: 1, base_line_id: 'b-butter' },
        { draft_line: 0, base_line_id: null },
      ],
      step_pairs: [{ draft_step: 1, base_step_id: 'b-cream' }],
    });

    // The butter moves to line 0; line 1 is left to the proposal. Back to "as proposed" drops line 0's.
    pairs = withPair(pairs, 'line', 0, 'b-butter');
    expect(pairsBody(pairs).line_pairs).toEqual([{ draft_line: 0, base_line_id: 'b-butter' }]);
    pairs = withPair(pairs, 'line', 0, '');
    expect(pairsBody(pairs)).toEqual({
      line_pairs: [],
      step_pairs: [{ draft_step: 1, base_step_id: 'b-cream' }],
    });
  });
});

describe('what the variant will not hold', () => {
  it('says where each problem is, in the draft’s own words', () => {
    const [line, recipe] = cocoaProposal().problems as [ProposalProblemOut, ProposalProblemOut];
    expect(problemText(line, cocoaDraft())).toBe(
      'Ingredient 3 (“1 spoon of something”): the line could not be read: fill in its amount and ingredient.',
    );
    expect(problemText(recipe, cocoaDraft())).toBe(
      'The source says "Add cocoa": check the proposal does this.',
    );
    expect(
      problemText(
        { part: 'step', index: 1, reason: 'no_text', message: 'the step has no text', field: null },
        cocoaDraft(),
      ),
    ).toBe('Step 2: the step has no text.');
  });

  it('lists what the patch cannot store, as kept from the base', () => {
    expect(notExpressedText([])).toBeNull();
    expect(notExpressedText(['notes'])).toBe(
      'Not saved on the variant: the notes. A variant cannot change these yet; it keeps the base’s.',
    );
    expect(notExpressedText(['yield', 'tin_size', 'line_order'])).toBe(
      'Not saved on the variant: the yield, the tin size and the order of the ingredients. A variant cannot change these yet; it keeps the base’s.',
    );
  });
});

describe('saving one variation', () => {
  it('saves with its base while the base is in review, else as a variant of the saved recipe', () => {
    expect(singleSave(cocoaProposal(), '  Cocoa sponge ')).toEqual({
      kind: 'with-base',
      body: {
        base_import_id: 'j-base',
        name: 'Cocoa sponge',
        operations: cocoaProposal().operations,
        base_updated_at: '2026-12-01T10:00:00Z',
        updated_at: '2026-12-02T09:00:00Z',
      },
    });
    const saved = cocoaProposal({
      base: {
        kind: 'recipe',
        recipe_id: 'r-sponge',
        title: 'Invented sponge',
        import_id: null,
        import_updated_at: null,
        problems: [],
        unread_lines: [],
      },
    });
    expect(singleSave(saved, 'Cocoa sponge')).toEqual({
      kind: 'as-variant',
      body: {
        base_recipe_id: 'r-sponge',
        name: 'Cocoa sponge',
        operations: saved.operations,
        updated_at: '2026-12-02T09:00:00Z',
      },
    });
  });
});

describe('a base with its variations', () => {
  const imports: ImportSummaryOut[] = [
    {
      id: 'j-base',
      source_kind: 'file',
      title: 'Invented sponge',
      created_at: '',
      duplicates: 0,
      variant_of_import: null,
    },
    {
      id: 'j-lemon',
      source_kind: 'file',
      title: 'Invented lemon sponge',
      created_at: '',
      duplicates: 0,
      variant_of_import: 'j-base',
    },
    {
      id: 'j-other',
      source_kind: 'url',
      title: 'Invented scones',
      created_at: '',
      duplicates: 0,
      variant_of_import: null,
    },
    {
      id: 'j-cocoa',
      source_kind: 'file',
      title: null,
      created_at: '',
      duplicates: 0,
      variant_of_import: 'j-base',
    },
    {
      id: 'j-deep',
      source_kind: 'file',
      title: 'Invented lemon-lime sponge',
      created_at: '',
      duplicates: 0,
      variant_of_import: 'j-lemon',
    },
  ];

  it('are the imports read beside it, in the order listed', () => {
    expect(variationsOf(imports, 'j-base')).toEqual([
      { id: 'j-lemon', title: 'Invented lemon sponge' },
      { id: 'j-cocoa', title: 'Untitled variation' },
    ]);
    expect(variationsOf(imports, 'j-other')).toEqual([]);
  });

  const ready = (id: string, name: string, extra: Partial<BatchItem> = {}): BatchItem => ({
    id,
    title: name,
    ticked: true,
    name,
    proposal: cocoaProposal({ problems: [], complete: true }),
    failed: null,
    dropped: 0,
    acknowledged: false,
    ...extra,
  });

  it('can be saved when every ticked one has a proposal, a name of its own and no problem left unchecked', () => {
    const items = [ready('j-lemon', 'Lemon sponge'), ready('j-cocoa', 'Cocoa sponge')];
    expect(batchCheck(items)).toEqual({ ready: true, count: 2, notes: {} });
  });

  it('flags each ticked variation that needs the cook, and passes over unticked ones', () => {
    const items = [
      ready('a', 'One', { proposal: null }),
      ready('b', 'Two', { proposal: null, failed: 'changes' }),
      ready('c', 'Three', { proposal: cocoaProposal() }),
      ready('d', 'Four', { proposal: cocoaProposal(), acknowledged: true }),
      ready('e', '  '),
      ready('f', 'four '),
      ready('g', 'Seven', { proposal: cocoaProposal(), ticked: false }),
    ];

    expect(batchCheck(items)).toEqual({
      ready: false,
      count: 6,
      notes: {
        a: 'Still working out its changes…',
        b: 'Its changes could not be worked out: untick it, or reload to try again.',
        c: 'Still to do: check 2 points in “Its changes”. Or untick it.',
        e: 'Give it a name.',
        f: 'Another variation has this name.',
      },
    });
    // A pairing of the cook's that was dropped, alone or beside the rest; a draft that did not load.
    const more = [
      ready('h', 'Eight', { dropped: 1 }),
      ready('i', 'Nine', { dropped: 2, proposal: cocoaProposal() }),
      ready('j', 'Ten', { failed: 'draft' }),
      ready('k', 'Invented layer cake, '.repeat(3)),
    ];
    expect(batchCheck(more).notes).toEqual({
      h: 'A pairing you chose no longer applies: check “Its changes”. Or untick it.',
      i: '2 pairings you chose no longer apply: check “Its changes”. Still to do: check 2 points in “Its changes”. Or untick it.',
      j: 'Its draft could not be loaded: untick it, or reload to try again.',
      k: 'Its name is too long (at most 50 characters): shorten it under “Its changes”.',
    });
    expect(batchCheck([ready('a', 'One', { ticked: false })])).toEqual({
      ready: false,
      count: 0,
      notes: {},
    });
  });

  it('sends each ticked variation with its name and the operations shown, against the base as compared', () => {
    const items = [
      ready('j-lemon', ' Lemon sponge '),
      ready('j-cocoa', 'Cocoa sponge', { ticked: false }),
    ];

    expect(batchBody(items)).toEqual({
      variations: [
        {
          import_id: 'j-lemon',
          name: 'Lemon sponge',
          operations: cocoaProposal().operations,
          updated_at: '2026-12-02T09:00:00Z',
        },
      ],
      base_updated_at: '2026-12-01T10:00:00Z',
    });
  });
});

describe('a proposal in a line (#320)', () => {
  const line = (change: 'same' | 'swap' | 'add' | 'remove' | 'kept', certain = true) => ({
    base_line_id: null,
    draft_line: null,
    change,
    certain,
    basis: null,
  });
  const step = (change: 'same' | 'replace' | 'remove') => ({
    base_step_id: null,
    draft_step: null,
    change,
    certain: true,
    basis: null,
  });
  const said = (overrides: Partial<VariantProposalOut>) =>
    proposalSummary(cocoaProposal({ lines: [], steps: [], ...overrides }));

  it('counts what is removed apart from what is changed', () => {
    const lines = [line('same'), line('swap', false), line('add'), line('remove'), line('remove')];
    expect(said({ lines, steps: [step('replace'), step('remove')] })).toBe(
      'Changes 2 ingredients and 1 step; removes 2 ingredients and 1 step.',
    );
    expect(said({ lines: [line('same'), line('remove')] })).toBe('Removes 1 ingredient.');
  });

  it('says when there is nothing to save', () => {
    expect(said({ lines: [line('same'), line('kept')] })).toBe('No changes to save.');
  });

  it('says ready once no guess is left, or the cook has checked them (#323)', () => {
    const lines = [line('swap', false), line('add')];
    const proposal = cocoaProposal({ lines, steps: [], problems: [], not_expressed: [] });
    expect(readyText(proposal, false)).toBe('Changes 2 ingredients; 1 guess to check.');
    expect(readyText(proposal, true)).toBe('Ready. Changes 2 ingredients.');
    const sure = cocoaProposal({
      lines: [line('add')],
      steps: [],
      problems: [],
      not_expressed: [],
    });
    expect(readyText(sure, false)).toBe('Ready. Changes 1 ingredient.');
  });

  it('names everything the variant will not hold (#323)', () => {
    const problem = (part: 'line' | 'step' | 'tag', index: number | null, reason: string) =>
      ({ part, index, reason, message: '', field: null }) as ProposalProblemOut;
    const proposal = cocoaProposal({
      lines: [line('add')],
      steps: [],
      problems: [
        problem('line', 1, 'no_ingredient'),
        problem('line', 2, 'unparsed'),
        problem('step', 0, 'no_text'),
        problem('tag', null, 'new_tag'),
      ],
      not_expressed: ['yield', 'notes'],
    });
    expect(readyText(proposal, true)).toBe(
      'Ready. Changes 1 ingredient. Not saved: 2 ingredients, 1 empty step, 1 new tag, the yield, the notes.',
    );
  });

  it('never calls a variation without changes ready (#323)', () => {
    const lines = [line('same'), line('kept')];
    const none = { lines, steps: [], operations: [], problems: [] };
    expect(readyText(cocoaProposal({ ...none, not_expressed: ['yield'] }), true)).toBe(
      'No changes to save. Not saved: the yield.',
    );
    const meta = { ...none, operations: [{ op: 'set_meta' as const, servings_low: 6 }] };
    expect(readyText(cocoaProposal({ ...meta, not_expressed: [] }), false)).toBe(
      'Ready. Changes its times, servings or tags.',
    );
  });
});

describe('the cook’s pairings, kept while drafts change (#323)', () => {
  const kept = (pairs: Pairs, draft = cocoaDraft(), proposal = cocoaProposal()) =>
    storedPairs(pairs, draft, proposal);
  const cocoaIsButter: Pairs = { lines: new Map([[1, 'b-butter']]), steps: new Map() };

  it('are never given to another base line that names no ingredient yet', () => {
    const [flour, butter, ...rest] = cocoaProposal().base_lines;
    const unmatched = { ingredient_id: null, sub_recipe_id: null };
    const before = cocoaProposal({ base_lines: [flour!, { ...butter!, ...unmatched }, ...rest] });
    const after = cocoaProposal({ base_lines: [{ ...flour!, ...unmatched }, butter!, ...rest] });
    const stored = storedPairs(
      { lines: new Map([[1, butter!.id]]), steps: new Map() },
      cocoaDraft(),
      before,
    );
    expect(stored).toHaveLength(1);
    expect(restoredPairs(stored, cocoaDraft(), before).lines).toEqual(new Map([[1, butter!.id]]));
    expect(restoredPairs(stored, cocoaDraft(), after).lines).toEqual(new Map());
  });

  it('follows a line moved in the draft, and a base line whose id is another’s now', () => {
    const moved = cocoaDraft();
    moved.lines!.reverse(); // the unread line, cocoa, flour
    // Ids of a base in review go by place: a line put before the butter takes its id.
    const base_lines = [
      {
        id: 'b-flour',
        text: '200 g Plain flour',
        group_label: null,
        ingredient_id: 'i-flour',
        sub_recipe_id: null,
      },
      {
        id: 'b-butter',
        text: '5 g Salt',
        group_label: null,
        ingredient_id: 'i-salt',
        sub_recipe_id: null,
      },
      {
        id: 'b-sugar',
        text: '100 g Butter',
        group_label: null,
        ingredient_id: 'i-butter',
        sub_recipe_id: null,
      },
    ];
    expect(restoredPairs(kept(cocoaIsButter), moved, cocoaProposal({ base_lines })).lines).toEqual(
      new Map([[1, 'b-sugar']]),
    );
  });

  it('keeps it when only the amount of the draft’s line changes', () => {
    const edited = cocoaDraft();
    edited.lines![1] = { ...edited.lines![1]!, quantity_text: '40 g', quantity: 40 };
    expect(restoredPairs(kept(cocoaIsButter), edited, cocoaProposal()).lines).toEqual(
      new Map([[1, 'b-butter']]),
    );
  });

  it('keeps it when only the amount of the base’s line changes', () => {
    const base_lines = cocoaProposal().base_lines.map((base) =>
      base.id === 'b-butter' ? { ...base, text: '110 g Butter' } : base,
    );
    expect(
      restoredPairs(kept(cocoaIsButter), cocoaDraft(), cocoaProposal({ base_lines })).lines,
    ).toEqual(new Map([[1, 'b-butter']]));
  });

  it('drops one whose line is gone, is another ingredient, or can no longer be told apart', () => {
    const stored = kept(cocoaIsButter);
    const none = new Map();
    const butterGone = cocoaProposal({
      base_lines: [
        {
          id: 'b-butter',
          text: '5 g Salt',
          group_label: null,
          ingredient_id: 'i-salt',
          sub_recipe_id: null,
        },
      ],
    });
    expect(restoredPairs(stored, cocoaDraft(), butterGone).lines).toEqual(none);
    const swapped = cocoaDraft();
    swapped.lines![1] = { ...swapped.lines![1]!, ingredient_id: 'i-lemon' };
    expect(restoredPairs(stored, swapped, cocoaProposal()).lines).toEqual(none);
    const twice = cocoaDraft();
    twice.lines!.push(twice.lines![1]!);
    expect(restoredPairs(stored, twice, cocoaProposal()).lines).toEqual(none);
    // A line the server could not read this time cannot be paired: it is in no pairing.
    const unread = cocoaProposal({ lines: [] });
    expect(restoredPairs(stored, cocoaDraft(), unread).lines).toEqual(none);
  });

  it('knows a proposal made again as the same, whatever ids it minted, and any other as new', () => {
    const again = JSON.parse(
      JSON.stringify(cocoaProposal()).replaceAll('n-cocoa', 'n-1').replaceAll('n-sift', 'n-2'),
    ) as VariantProposalOut;
    again.draft_updated_at = '2026-12-03T09:00:00Z';
    expect(proposalSignature(again)).toBe(proposalSignature(cocoaProposal()));
    const other = cocoaProposal({ not_expressed: ['yield'] });
    expect(proposalSignature(other)).not.toBe(proposalSignature(cocoaProposal()));
  });
});
