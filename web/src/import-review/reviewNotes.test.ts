import { describe, expect, it } from 'vitest';
import { reviewFromImport } from './review';
import { questionNotes } from './reviewNotes';

describe('the region the import inferred', () => {
  it('keeps each Hebrew clue apart, so a list of two keeps its order (#546)', () => {
    // An invented import whose region was inferred from two Hebrew words.
    const { draft, review } = reviewFromImport(
      {
        title: 'Invented scones',
        region: 'us',
        region_inferred: true,
        region_clues: ['כוסות', 'פרנהייט'],
        lines: [],
      },
      new Map(),
    );
    const facts = {
      review,
      initial: draft,
      checked: new Set<string>(),
      hints: [],
      known: new Map(),
    };
    expect(questionNotes(draft, facts, false, () => {}).region?.text).toBe(
      'Inferred by the import from: \u2068כוסות\u2069, \u2068פרנהייט\u2069.',
    );
  });
});
