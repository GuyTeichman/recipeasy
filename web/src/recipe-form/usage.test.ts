import { describe, expect, it } from 'vitest';
import { emptyLine, emptyStep, type LineDraft, type StepDraft } from './draft';
import { unusedInputs, usageNotes, usesGroups } from './usage';

const line = (key: string): LineDraft => ({ ...emptyLine(), key });
const step = (key: string, lines: string[] = [], steps: string[] = []): StepDraft => ({
  ...emptyStep(),
  key,
  inputLineKeys: lines,
  inputStepKeys: steps,
});

/**
 * An invented lemon cake. Lines: butter, sugar, eggs, flour, icing sugar, juice. Steps: s1 creams
 * butter and sugar; s2 beats in the eggs (and s1); s3 folds in the flour (and s2); s4 warms the
 * icing sugar; s5 bakes (nothing ticked yet).
 */
const cake = {
  lines: ['butter', 'sugar', 'eggs', 'flour', 'icing', 'juice'].map(line),
  steps: [
    step('s1', ['butter', 'sugar']),
    step('s2', ['eggs'], ['s1']),
    step('s3', ['flour'], ['s2']),
    step('s4', ['icing']),
    step('s5'),
  ],
};

describe('usesGroups', () => {
  it("puts the step's own inputs first, then what no step uses, then the rest", () => {
    // Step 3 (index 2): flour and step 2 are its own. Juice is used by no step: not used yet. Step 3's
    // previous step is its own, so none is "not used yet". The rest: lines other steps use, and step 1.
    expect(usesGroups(cake, 2)).toEqual({
      own: { lines: ['flour'], steps: ['s2'] },
      notYet: { lines: ['juice'], steps: [] },
      rest: {
        lines: [
          { key: 'butter', usedIn: [1] },
          { key: 'sugar', usedIn: [1] },
          { key: 'eggs', usedIn: [2] },
          { key: 'icing', usedIn: [4] },
        ],
        steps: [{ key: 's1', usedIn: [2] }],
      },
    });
  });

  it('offers the previous step as not used yet while no step uses it', () => {
    // Step 5 (index 4): step 4 is used by nothing, so it is offered first; steps 1-3 wait under "all".
    const groups = usesGroups(cake, 4);
    expect(groups.own).toEqual({ lines: [], steps: [] });
    expect(groups.notYet).toEqual({ lines: ['juice'], steps: ['s4'] });
    expect(groups.rest.steps).toEqual([
      { key: 's1', usedIn: [2] },
      { key: 's2', usedIn: [3] },
      { key: 's3', usedIn: [] },
    ]);
  });

  it('keeps the previous step under "all" once another step uses it', () => {
    // Step 4 (index 3): step 3 is used by nothing yet, so it is "not used yet" here too.
    expect(usesGroups(cake, 3).notYet.steps).toEqual(['s3']);
    const used = {
      ...cake,
      steps: cake.steps.map((s) => (s.key === 's5' ? step('s5', [], ['s3']) : s)),
    };
    expect(usesGroups(used, 3).notYet.steps).toEqual([]);
    expect(usesGroups(used, 3).rest.steps).toContainEqual({ key: 's3', usedIn: [5] });
  });

  it('names every step a line is used in, a later one too', () => {
    // Half the butter in step 1, half in step 4: from step 2 both are named.
    const halves = {
      ...cake,
      steps: cake.steps.map((s) => (s.key === 's4' ? step('s4', ['icing', 'butter']) : s)),
    };
    expect(usesGroups(halves, 1).rest.lines[0]).toEqual({ key: 'butter', usedIn: [1, 4] });
  });

  it('lists a later step the step uses with its own, to be unticked', () => {
    const wrong = { ...cake, steps: [step('s1', [], ['s2']), step('s2')] };
    expect(usesGroups(wrong, 0).own.steps).toEqual(['s2']);
    expect(usesGroups(wrong, 0).rest.steps).toEqual([]);
  });

  it('keeps the lines in their order, whatever order they were ticked in', () => {
    const ticked = { ...cake, steps: [step('s1', ['sugar', 'butter'])] };
    expect(usesGroups(ticked, 0).own.lines).toEqual(['butter', 'sugar']);
  });
});

describe('unusedInputs', () => {
  it('names the lines no step uses, and the steps but the last whose result nothing uses', () => {
    // Juice: no step. Step 3 (s3) and step 4 (s4): nothing uses them. Step 5 is the last.
    expect(unusedInputs(cake)).toEqual({ lines: ['juice'], steps: ['s3', 's4'] });
  });

  it('counts a line as used by any step, and the last step as never unused', () => {
    const done = {
      lines: [line('a'), line('b')],
      steps: [step('s1', ['a']), step('s2', ['b'], ['s1'])],
    };
    expect(unusedInputs(done)).toEqual({ lines: [], steps: [] });
  });

  it('has nothing to say of a recipe with no steps', () => {
    expect(unusedInputs({ lines: [line('a')], steps: [] })).toEqual({ lines: [], steps: [] });
  });
});

describe('usageNotes', () => {
  const portioned = (
    key: string,
    lines: Record<string, string>,
    steps: Record<string, string> = {},
  ): StepDraft => ({
    ...step(key, Object.keys(lines), Object.keys(steps)),
    portions: Object.fromEntries(
      Object.entries({ ...lines, ...steps }).filter(([, portion]) => portion !== ''),
    ),
  });
  // Each line by its key; the blank one has no name at all.
  const names = (key: string) => (key === 'blank' ? null : key);

  it('names what is unused, used whole twice, used whole and in part, or only partly used', () => {
    // Worked out by hand, as the server reads portions: a blank one is the whole, or what is left
    // beside other uses. Butter: blank in steps 1 and 3, with no part: whole twice. Sugar: only ½
    // (step 1). Milk: blank in step 2 beside "1 tbsp" in step 4: the rest, fine. Flour: only ½ (step 4). Juice: ½ + ¾, more than all. Cream:
    // "100 ml" only, which says nothing of how much is left. Zest: no step. Icing: optional, unused.
    // Blank: nothing to name. Step 1 used whole by step 2; step 2 by ⅓ + ⅔, all of it; step 3 by
    // nothing; step 4 is the last.
    const draft = {
      lines: [
        ...['butter', 'sugar', 'eggs', 'milk', 'flour', 'juice', 'cream', 'zest'].map(line),
        { ...line('icing'), optional: true },
        line('blank'),
      ],
      steps: [
        portioned('s1', { butter: '', sugar: '½', juice: '½' }),
        portioned('s2', { eggs: '', milk: '' }, { s1: '' }),
        portioned('s3', { butter: '' }, { s2: '1/3' }),
        portioned('s4', { milk: '1 tbsp', flour: '½', juice: '¾', cream: '100 ml' }, { s2: '⅔' }),
      ],
    };
    expect(usageNotes(draft, names)).toEqual([
      '1 ingredient no step uses yet: zest.',
      'No later step uses step 3.',
      'butter is used whole by steps 1 and 3.',
      'Only ½ of sugar is used.',
      'Only ½ of flour is used.',
      'More than all of juice is used: ½ in step 1 and ¾ in step 4.',
    ]);
  });

  it('reads a blank portion beside a part as what is left, as the server does', () => {
    // "Half the flour" in step 1, "the remaining flour" in step 2: all of it, once.
    const halfAndRest = {
      lines: [line('flour')],
      steps: [portioned('s1', { flour: '½' }), portioned('s2', { flour: '' }, { s1: '' })],
    };
    expect(usageNotes(halfAndRest, names)).toEqual([]);
    // A whole typed out as 1, beside a part, is more than there is.
    const wholeAndHalf = {
      lines: [line('flour')],
      steps: [portioned('s1', { flour: '1' }), portioned('s2', { flour: '½' }, { s1: '' })],
    };
    expect(usageNotes(wholeAndHalf, names)).toEqual([
      'flour is used whole by step 1 and in part by step 2.',
    ]);
    // Parts over the whole are too much even with a blank one beside them; with a blank, never short.
    const over = {
      lines: [line('flour')],
      steps: [
        portioned('s1', { flour: '¾' }),
        portioned('s2', { flour: '½' }, { s1: '' }),
        portioned('s3', { flour: '' }, { s2: '' }),
      ],
    };
    expect(usageNotes(over, names)).toEqual([
      'More than all of flour is used: ¾ in step 1 and ½ in step 2.',
    ]);
  });

  it('claims no shortfall for decimals that round to the whole', () => {
    // 0.333 × 3 = 0.999 and 0.33 × 3 = 0.99: within 2 %, a third each. 0.3 × 3 = 0.9 is short.
    const thirds = (portion: string) => ({
      lines: [line('a')],
      steps: [
        portioned('s1', { a: portion }),
        portioned('s2', { a: portion }, { s1: '' }),
        portioned('s3', { a: portion }, { s2: '' }),
      ],
    });
    expect(usageNotes(thirds('0.333'), names)).toEqual([]);
    expect(usageNotes(thirds('0.33'), names)).toEqual([]);
    expect(usageNotes(thirds('0.3'), names)).toEqual(['Only 9/10 of a is used.']);
  });

  it('tells apart unused lines with the same name', () => {
    const salts = { lines: [line('a'), line('b'), line('c')], steps: [step('s1', ['c'])] };
    expect(usageNotes(salts, () => 'salt')).toEqual([
      '2 ingredients no step uses yet: salt, twice.',
    ]);
  });

  it('says the same of an earlier step, and nothing of a recipe used as it should be', () => {
    const twice = {
      lines: [line('a')],
      steps: [step('s1', ['a']), step('s2', [], ['s1']), step('s3', [], ['s1'])],
    };
    expect(usageNotes(twice, names)).toEqual([
      'No later step uses step 2.',
      'Step 1 is used whole by steps 2 and 3.',
    ]);
    const halves = {
      lines: [line('a')],
      steps: [
        portioned('s1', { a: '½' }),
        portioned('s2', { a: '1/2' }),
        step('s3', [], ['s1', 's2']),
      ],
    };
    expect(usageNotes(halves, names)).toEqual([]);
  });
});
