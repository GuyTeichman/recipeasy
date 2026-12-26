import { describe, expect, it } from 'vitest';
import { emptyLine, emptyStep, type LineDraft, type StepDraft } from './draft';
import { unusedInputs, usesGroups } from './usage';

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
