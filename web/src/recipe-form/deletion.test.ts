import { describe, expect, it } from 'vitest';
import type { RecipeDeletionOut } from '../api/generated/recipeasy.schemas';
import { deletionQuestion } from './deletion';

const NOTHING: RecipeDeletionOut = {
  revision: 1,
  fingerprint: 'f1',
  photo: false,
  step_photos: 0,
  imports: [],
  originals: 0,
  originals_kept: 0,
  refusal: null,
};

describe('the question before deleting a recipe (#340)', () => {
  it('names nothing more when nothing more goes', () => {
    expect(deletionQuestion('Oat bake', NOTHING, false)).toBe(
      'Delete “Oat bake”? This cannot be undone.',
    );
  });

  it('names its photo, step photos, import and stored original, and a draft that stays', () => {
    const found: RecipeDeletionOut = {
      ...NOTHING,
      photo: true,
      step_photos: 3,
      imports: [{ source_kind: 'file', name: 'oat bake.pdf' }],
      originals: 1,
    };
    expect(deletionQuestion('Oat bake', found, true)).toBe(
      [
        'Delete “Oat bake”? This cannot be undone.',
        '',
        'Deleted with it:',
        '• its photo',
        '• 3 step photos',
        '• its import (oat bake.pdf)',
        '• the import’s stored original',
        '',
        'The draft of it on this device stays.',
      ].join('\n'),
    );
  });

  it('says that an original another import uses stays', () => {
    const found: RecipeDeletionOut = {
      ...NOTHING,
      step_photos: 1,
      imports: [{ source_kind: 'text', name: null }],
      originals_kept: 1,
    };
    expect(deletionQuestion('Oat bake', found, false)).toBe(
      [
        'Delete “Oat bake”? This cannot be undone.',
        '',
        'Deleted with it:',
        '• 1 step photo',
        '• its import (typed text)',
        '',
        'The import’s stored original stays: another import uses it too.',
      ].join('\n'),
    );
  });

  it('calls a file that came without a name a file', () => {
    const imports: RecipeDeletionOut['imports'] = [{ source_kind: 'file', name: null }];
    expect(deletionQuestion('Oat bake', { ...NOTHING, imports, originals: 1 }, false)).toContain(
      '• its import (a file)',
    );
  });

  it('counts several imports, of the recipe and of variants it had, and their originals', () => {
    const imports: RecipeDeletionOut['imports'] = [
      { source_kind: 'url', name: 'example.com' },
      { source_kind: 'file', name: 'card.jpg' },
    ];
    const asked = deletionQuestion('Oat bake', { ...NOTHING, imports, originals: 2 }, false);
    expect(asked).toContain('• its 2 imports (example.com, card.jpg)\n• 2 stored originals');
    // Both read from one document: one original.
    const one = deletionQuestion('Oat bake', { ...NOTHING, imports, originals: 1 }, false);
    expect(one).toContain('• the imports’ stored original');
    const kept = deletionQuestion(
      'Oat bake',
      { ...NOTHING, imports, originals: 1, originals_kept: 1 },
      false,
    );
    expect(kept).toContain('• 1 of the imports’ stored originals');
    expect(kept).toContain('The other stays: another import uses it too.');
    const all = deletionQuestion('Oat bake', { ...NOTHING, imports, originals_kept: 2 }, false);
    expect(all).toContain('Their 2 stored originals stay: other imports use them too.');
  });
});
