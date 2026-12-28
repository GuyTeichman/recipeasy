import { describe, expect, it } from 'vitest';
import worded from '../../../backend/tests/fixtures/amounts/worded.json';
import {
  type Draft,
  DraftTagKind,
  type ImportSummaryOut,
  type ProposalProblemOut,
  type VariantProposalOut,
} from '../api/generated/recipeasy.schemas';
import {
  type BatchItem,
  batchBody,
  batchNeeds,
  detailRows,
  draftLineText,
  pairedWith,
  pairQuestions,
  NO_PAIRS,
  notExpressedText,
  pairChoices,
  pairsBody,
  movedPairs,
  problemText,
  restoredPairs,
  proposalRows,
  rePaired,
  type Pairs,
  proposalSignature,
  saveAsVariantBody,
  type StoredPair,
  storedPairs,
  tagsToCreate,
  variantsOf,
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
const VARIANTS = new Map([['v-lime', 'Lime']]);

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
    new_tags: [],
    complete: false,
    ...overrides,
  };
}

describe('a proposal as the review shows it', () => {
  it('names the variant of a recipe a line uses, and never the recipe alone when it cannot', () => {
    const curd = { text: '2 tbsp curd', quantity_text: '2 tbsp', sub_recipe_id: 'r-curd' };
    const text = (variant: string | null) =>
      draftLineText({ ...curd, sub_recipe_variant_id: variant }, NAMES, TITLES, VARIANTS);
    expect(text(null)).toBe('2 tbsp Invented lemon curd');
    expect(text('v-lime')).toBe('2 tbsp Invented lemon curd (Lime)');
    expect(text('v-gone')).toBe('2 tbsp Invented lemon curd (one of its variants)');
    // With the unit when only the unit field has it, as the base's line beside it (#429).
    const weighed = { ...curd, quantity_text: '300', quantity: 300, unit: 'g' };
    expect(
      draftLineText({ ...weighed, sub_recipe_variant_id: 'v-lime' }, NAMES, TITLES, VARIANTS),
    ).toBe('300 g Invented lemon curd (Lime)');
  });

  it('names each line and step as kept, changed, replaced, added or removed, beside the base', () => {
    const rows = proposalRows(cocoaProposal(), cocoaDraft(), NAMES, TITLES, VARIANTS);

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
        label: 'Kept from the original recipe',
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
        label: 'Kept from the original recipe',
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
      ['Kept from the original recipe', 'Cream the butter and sugar.', null, false],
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

    const rows = proposalRows(proposal, cocoaDraft(), NAMES, TITLES, VARIANTS).lines;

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

    const rows = proposalRows(proposal, draft, NAMES, TITLES, VARIANTS).lines;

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
    const rows = proposalRows(proposal, cocoaDraft(), NAMES, TITLES, VARIANTS).lines;
    expect(rows.map((row) => [row.label, row.before ?? row.after])).toEqual([
      ['Still to check in the original recipe', '1 jar of something'],
      ['Amount changed (×1.25)', '200 g Plain flour'],
      ['Not matched to your catalogue yet', '120 g plum puree'],
      ['Not matched to your catalogue yet', '80 g fig paste'],
      ['Added', '30 g Cocoa powder, sifted'],
      ['Kept from the original recipe', '100 g Butter'],
      ['Not matched to your catalogue yet', '9 g dust'],
      ['Kept from the original recipe', '150 g Caster sugar'],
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
      ['Nothing in the original recipe: a new one', false],
      ['1 jar of something (still to check in the original recipe)', true],
      ['200 g Plain flour', false],
      ['120 g plum puree (not matched to your catalogue yet)', true],
      ['80 g fig paste (not matched to your catalogue yet)', true],
      ['100 g Butter', false],
      ['9 g dust (not matched to your catalogue yet)', true],
      ['150 g Caster sugar', false],
    ]);
    expect(pairChoices(proposal, 'step').some((choice) => choice.disabled)).toBe(false);
  });
});

describe('fixing a pairing', () => {
  const cocoaIs = (id: string): Pairs => ({ lines: new Map([[1, id]]), steps: new Map() });

  it('offers each base line, nothing, or the proposal as it was', () => {
    expect(pairChoices(cocoaProposal(), 'line')).toEqual([
      { value: '', label: 'As proposed' },
      { value: 'none', label: 'Nothing in the original recipe: a new one' },
      { value: 'b-flour', label: '200 g Plain flour' },
      { value: 'b-butter', label: '100 g Butter' },
      { value: 'b-sugar', label: '150 g Caster sugar' },
    ]);
    expect(pairChoices(cocoaProposal(), 'step').map((choice) => choice.label)).toEqual([
      'As proposed',
      'Nothing in the original recipe: a new one',
      'Step 1: Cream the butter and sugar.',
      'Step 2: Bake for 30 minutes.',
    ]);
  });

  it('names the group of each base line, when the base has more than one, so that two alike differ (#471)', () => {
    const proposal = cocoaProposal();
    const grouped = {
      ...proposal,
      base_lines: [
        proposal.base_lines[0]!,
        { ...proposal.base_lines[1]!, group_label: 'Icing' },
        { ...proposal.base_lines[1]!, id: 'b-butter-2', group_label: 'Filling' },
      ],
    };
    expect(pairChoices(grouped, 'line').slice(2)).toEqual([
      { value: 'b-flour', label: '200 g Plain flour (in no group)' },
      { value: 'b-butter', label: '100 g Butter (in Icing)' },
      { value: 'b-butter-2', label: '100 g Butter (in Filling)' },
    ]);
  });

  it('sends what the cook chose, and takes a base line from the draft line that had it', () => {
    let stored: StoredPair[] = [];
    const pair = (kind: 'line' | 'step', index: number, choice: string) => {
      stored = rePaired(stored, cocoaDraft(), cocoaProposal(), kind, index, choice);
    };
    const body = () => pairsBody(restoredPairs(stored, cocoaDraft(), cocoaProposal()));
    pair('line', 1, 'b-butter');
    pair('line', 0, 'none');
    pair('step', 1, 'b-cream');
    expect(body()).toEqual({
      line_pairs: [
        { draft_line: 1, base_line_id: 'b-butter' },
        { draft_line: 0, base_line_id: null },
      ],
      step_pairs: [{ draft_step: 1, base_step_id: 'b-cream' }],
    });

    // The butter moves to line 0; line 1 is left to the proposal. Back to "as proposed" drops line 0's.
    pair('line', 0, 'b-butter');
    expect(body().line_pairs).toEqual([{ draft_line: 0, base_line_id: 'b-butter' }]);
    pair('line', 0, '');
    expect(body()).toEqual({
      line_pairs: [],
      step_pairs: [{ draft_step: 1, base_step_id: 'b-cream' }],
    });
  });
  it('leaves one that no longer applies to be answered for, unless it is that very line', () => {
    const lost: StoredPair = { kind: 'line', draft: 'a line since reworded', base: '["i-butter"]' };
    const gone: StoredPair = {
      ...storedPairs(cocoaIs('b-butter'), cocoaDraft(), cocoaProposal())[0]!,
      base: '["i-gone"]',
    };
    const pair = (index: number, choice: string) =>
      rePaired([lost, gone], cocoaDraft(), cocoaProposal(), 'line', index, choice);
    expect(pair(0, 'b-butter').slice(0, 2)).toEqual([lost, gone]);
    expect(pair(0, 'b-butter')).toHaveLength(3);
    expect(pair(1, 'none')).toEqual([lost, { ...gone, base: null }]);
    expect(pair(1, '')).toEqual([lost]);
  });

  it('gives a base line to one draft line only, the one paired last', () => {
    const [flour] = storedPairs(
      { lines: new Map([[0, 'b-butter']]), steps: new Map() },
      cocoaDraft(),
      cocoaProposal(),
    );
    const [cocoa] = storedPairs(cocoaIs('b-butter'), cocoaDraft(), cocoaProposal());
    const lines = (stored: StoredPair[]) =>
      restoredPairs(stored, cocoaDraft(), cocoaProposal()).lines;
    // The cocoa's was lost while the flour was paired, and is back.
    expect(lines([cocoa!, flour!])).toEqual(new Map([[0, 'b-butter']]));
    expect(lines([flour!, cocoa!])).toEqual(new Map([[1, 'b-butter']]));
    // The editor says the same of the two.
    const picked = (index: number) =>
      pairedWith([cocoa!, flour!], cocoaDraft(), cocoaProposal(), 'line', index);
    expect([picked(0), picked(1)]).toEqual(['b-butter', undefined]);
    // Two that are nothing of the base's do not collide.
    expect(
      lines([
        { ...cocoa!, base: null },
        { ...flour!, base: null },
      ]).size,
    ).toBe(2);
  });

  it('follows its line as an edit moves or rewords it, and goes with a line taken off', () => {
    const was = { draft: cocoaDraft(), keys: { lines: ['k0', 'k1', 'k2'], steps: ['s0', 's1'] } };
    const [cocoa] = storedPairs(cocoaIs('b-butter'), was.draft, cocoaProposal());
    const lost: StoredPair = { kind: 'step', draft: 'gone', base: null };
    // The cocoa first, another ingredient now; the base's sugar put after it.
    const [flour, line] = was.draft.lines!;
    const draft = {
      ...was.draft,
      lines: [
        { ...line!, ingredient_id: 'i-lemon' },
        { ...flour!, text: '', ingredient_id: 'i-sugar' },
      ],
    };
    const now = { draft, keys: { lines: ['k1', 'new'], steps: [] } };
    const added = new Map([['new', { kind: 'line' as const, base: '["i-sugar"]' }]]);
    expect(movedPairs([cocoa!, lost], was, now, added)).toEqual([
      { ...cocoa!, draft: JSON.stringify(['30g cocoa, sifted', 'i-lemon']) },
      lost,
      { kind: 'line', draft: JSON.stringify(['', 'i-sugar']), base: '["i-sugar"]' },
    ]);
    const without = {
      draft: { ...draft, lines: [draft.lines[1]!] },
      keys: { lines: ['new'], steps: [] },
    };
    expect(movedPairs([cocoa!, lost], was, without, new Map())).toEqual([lost]);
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
      'Not saved on the variant: the notes. A variant cannot change these yet; it keeps the original recipe’s.',
    );
    expect(notExpressedText(['yield', 'tin_size', 'line_order'])).toBe(
      'Not saved on the variant: the yield, the tin size and the order of the ingredients. A variant cannot change these yet; it keeps the original recipe’s.',
    );
  });
});

it('saves as a variant of the saved recipe, with the operations shown', () => {
  const saved = cocoaProposal();
  expect(saveAsVariantBody(saved, ' Cocoa sponge ')).toEqual({
    base_recipe_id: saved.base.recipe_id,
    name: 'Cocoa sponge',
    operations: saved.operations,
    updated_at: '2026-12-02T09:00:00Z',
    create_tags: [],
  });
});

describe('a base with its variants', () => {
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
    expect(variantsOf(imports, 'j-base')).toEqual([
      { id: 'j-lemon', title: 'Invented lemon sponge' },
      { id: 'j-cocoa', title: 'Untitled variant' },
    ]);
    expect(variantsOf(imports, 'j-other')).toEqual([]);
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
    open: 0,
    editing: false,
    ...extra,
  });

  it('can be saved when every ticked one has a proposal, a name of its own and no problem left unchecked', () => {
    const items = [ready('j-lemon', 'Lemon sponge'), ready('j-cocoa', 'Cocoa sponge')];
    expect(batchNeeds(items)).toEqual({});
  });

  it('says what each ticked variant still needs, and passes over unticked ones', () => {
    const items = [
      ready('a', 'One', { proposal: null }),
      ready('b', 'Two', { proposal: null, failed: 'changes' }),
      ready('c', 'Three', { proposal: cocoaProposal() }),
      ready('d', 'Four', { proposal: cocoaProposal(), acknowledged: true }),
      ready('e', '  '),
      ready('f', 'four '),
      ready('g', 'Seven', { proposal: cocoaProposal(), ticked: false }),
      ready('h', 'Eight', { dropped: 1 }),
      ready('i', 'Nine', { failed: 'draft' }),
      ready('j', 'Ten', { open: 1, proposal: cocoaProposal() }),
      ready('k', 'Invented layer cake, '.repeat(3)),
    ];

    expect(batchNeeds(items)).toEqual({
      a: 'working out its changes…',
      b: 'its changes could not be worked out: untick it, or reload',
      c: 'check 2 points',
      e: 'give it a name',
      f: 'another variant has this name',
      h: 'check 1 point',
      i: 'its draft could not be loaded: untick it, or reload',
      j: 'answer 1 question',
      k: 'shorten its name (at most 50 characters)',
    });
  });

  it('sends each ticked variant with its name and the operations shown, against the base as compared', () => {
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
          create_tags: [],
        },
      ],
      base_updated_at: '2026-12-01T10:00:00Z',
    });
  });
});

describe('the questions a proposal leaves open (#378)', () => {
  const guess = (
    basis: 'category' | 'cook' | null,
    base_line_id: string | null,
    certain: boolean,
  ) =>
    cocoaProposal({
      draft_holds: 'changes_only',
      lines: [
        {
          base_line_id: 'b-flour',
          draft_line: 0,
          change: 'rescale',
          certain: true,
          basis: 'ingredient',
        },
        {
          base_line_id,
          draft_line: 1,
          change: base_line_id ? 'swap' : 'add',
          certain,
          basis,
        },
      ],
      steps: [],
    });
  const plain = guess('category', 'b-butter', false);
  const pairs = (choice: string | null): Pairs => ({
    lines: new Map([[1, choice]]),
    steps: new Map(),
  });
  const asked = (proposal: VariantProposalOut, chosen: Pairs) =>
    pairQuestions(plain, proposal, chosen, cocoaDraft(), NAMES, TITLES, VARIANTS);

  it('asks only about a pairing that is a guess, in its two readings', () => {
    expect(asked(plain, NO_PAIRS)).toEqual([
      {
        kind: 'line',
        draftIndex: 1,
        baseId: 'b-butter',
        before: '100 g Butter',
        after: expect.stringContaining('30 g Cocoa powder'),
        where: null,
        stepNumber: null,
        answer: null,
      },
    ]);
  });

  it('says which group the base line is in, when the base has more than one (#471)', () => {
    const inGroups = (proposal: VariantProposalOut, groups: (string | null)[]) => ({
      ...proposal,
      base_lines: proposal.base_lines.map((line, i) => ({ ...line, group_label: groups[i]! })),
    });
    const icing = (groups: (string | null)[]) =>
      pairQuestions(
        inGroups(plain, groups),
        inGroups(plain, groups),
        NO_PAIRS,
        cocoaDraft(),
        NAMES,
        TITLES,
        VARIANTS,
      ).map((question) => question.where);
    expect(icing([null, 'Icing', 'Icing'])).toEqual(['in Icing']);
    expect(icing(['Icing', null, 'Icing'])).toEqual(['in no group']);
    // One group for all, named or not, tells no line apart.
    expect(icing(['Icing', ' ICING.', 'Icing'])).toEqual([null]);
    // A right-to-left name is set apart from the words around it.
    expect(icing([null, 'ציפוי', 'ציפוי'])).toEqual(['in \u2068ציפוי\u2069']);
  });

  it('keeps the question once answered, so that the answer can be changed', () => {
    const instead = asked(guess('cook', 'b-butter', true), pairs('b-butter'));
    expect(instead).toMatchObject([{ baseId: 'b-butter', answer: 'instead' }]);
    const asWell = asked(guess(null, null, true), pairs(null));
    expect(asWell).toMatchObject([
      { baseId: 'b-butter', before: '100 g Butter', answer: 'as-well' },
    ]);
  });

  it('asks nothing of one paired by hand with another line, nor where only its place is a guess', () => {
    expect(asked(guess('cook', 'b-sugar', true), pairs('b-sugar'))).toEqual([]);
    const place = guess(null, null, false);
    expect(pairQuestions(place, place, NO_PAIRS, cocoaDraft(), NAMES, TITLES, VARIANTS)).toEqual(
      [],
    );
  });

  it('asks nothing of a whole recipe: what it does not list is left out either way', () => {
    const whole = { ...plain, draft_holds: 'whole_recipe' as const };
    expect(pairQuestions(whole, whole, NO_PAIRS, cocoaDraft(), NAMES, TITLES, VARIANTS)).toEqual(
      [],
    );
  });
});

it('names the details a proposal sets, which its rows do not show', () => {
  const proposal = cocoaProposal({
    operations: [
      {
        op: 'set_meta',
        servings_low: 6,
        servings_high: 8,
        work_time_s: 1200,
        total_time_s: null,
      },
      { op: 'add_tag', tag_id: 't-1' },
    ],
  });
  const draft = { ...cocoaDraft(), tags: [{ name: 'cake', kind: DraftTagKind.type }] };
  expect(detailRows(proposal, draft).map((row) => row.text)).toEqual([
    'Work time: 20 min',
    'Total time: none',
    'Servings: 6–8',
    '1 tag added, of: cake',
  ]);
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

describe('draftLineText', () => {
  // The server's "Was:" is held to the same table (`entered_amount`, domain/display.py).
  it.each(worded)(
    'says $text in $unit as $words',
    ({ text, quantity, unit, in_brackets, words }) => {
      const line = {
        text: 'as written',
        quantity_text: text,
        quantity,
        unit,
        amount_in_brackets: in_brackets,
        ingredient_id: 'i-butter',
      };
      expect(draftLineText(line, NAMES, TITLES, VARIANTS)).toBe(`${words} Butter`.trim());
    },
  );
});

describe('new tags the cook asked to create (#448)', () => {
  const draft = {
    ...cocoaDraft(),
    tags: [
      { name: 'Citrus Thing', kind: 'other' as const },
      { name: 'Picnic', kind: 'occasion' as const },
    ],
  };

  it('are those still on the draft, by name key', () => {
    expect(tagsToCreate(['citrus  thing', 'Taken off since'], draft)).toEqual(['Citrus Thing']);
    expect(tagsToCreate(['Picnic'], null)).toEqual([]);
  });

  it('are said with the changes, and need the proposal checked again', () => {
    const plain = cocoaProposal();
    const asked = cocoaProposal({ new_tags: ['Citrus Thing'] });
    expect(detailRows(asked, draft).at(-1)?.text).toBe(
      '1 new tag, created when this is saved: Citrus Thing',
    );
    expect(detailRows(plain, draft).some((row) => row.key === 'new-tags')).toBe(false);
    expect(proposalSignature(asked)).not.toBe(proposalSignature(plain));
  });
});

describe('Hebrew inside the variants page’s English sentences (#546)', () => {
  // Invented lines. U+2068 … U+2069 keep each apart from the English words around it.
  const start = '\u2068';
  const end = '\u2069';

  it('keeps the words of a line with a problem apart', () => {
    const draft = { ...cocoaDraft() };
    draft.lines = [...draft.lines!];
    draft.lines[2] = { ...draft.lines[2]!, text: 'כף של משהו' };
    const [line] = cocoaProposal().problems as [ProposalProblemOut];
    expect(problemText(line, draft)).toBe(
      `Ingredient 3 (“${start}כף של משהו${end}”): the line could not be read: fill in its amount and ingredient.`,
    );
  });

  it('keeps each tag’s name apart, so a list of two keeps its order', () => {
    const proposal = cocoaProposal({
      operations: [
        { op: 'add_tag', tag_id: 't-1' },
        { op: 'add_tag', tag_id: 't-2' },
      ],
      new_tags: ['עוגות', 'קינוחים'],
    });
    const draft = {
      ...cocoaDraft(),
      tags: [
        { name: 'עוגות', kind: DraftTagKind.type },
        { name: 'קינוחים', kind: DraftTagKind.type },
      ],
    };
    expect(detailRows(proposal, draft).map((row) => row.text)).toEqual([
      `2 tags added, of: ${start}עוגות${end}, ${start}קינוחים${end}`,
      `2 new tags, created when this is saved: ${start}עוגות${end}, ${start}קינוחים${end}`,
    ]);
  });

  it('keeps a base step and a base line apart from the words of their choice', () => {
    const proposal = cocoaProposal();
    const hebrew = {
      ...proposal,
      base_lines: [
        { ...proposal.base_lines[0]!, text: '200 גרם קמח', group_label: 'בצק' },
        { ...proposal.base_lines[1]!, group_label: 'Icing' },
      ],
      base_steps: [{ id: 'b-mix', text: 'מערבבים הכול.' }],
    };
    expect(pairChoices(hebrew, 'line').slice(2)).toEqual([
      { value: 'b-flour', label: `${start}200 גרם קמח${end} (in ${start}בצק${end})` },
      { value: 'b-butter', label: '100 g Butter (in Icing)' },
    ]);
    expect(pairChoices(hebrew, 'step').at(-1)?.label).toBe(`Step 1: ${start}מערבבים הכול.${end}`);
  });
});
