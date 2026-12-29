import { describe, expect, it } from 'vitest';
import type { BusyOut } from '../api/generated/recipeasy.schemas';
import { busyImport, busyOf, busyText, startedAgo, waitingText } from './busy';

const busy = (fields: Partial<BusyOut> = {}): BusyOut => ({
  kind: 'import_reading',
  import_id: 'imp-1',
  title: 'Invented coconut sponge',
  elapsed_s: 150,
  ...fields,
});
const refused = (info: unknown) => Object.assign(new Error(), { status: 409, info });

describe('startedAgo', () => {
  it('says how long ago, in whole minutes, then hours', () => {
    expect(startedAgo(0)).toBe('started just now');
    expect(startedAgo(59)).toBe('started just now');
    expect(startedAgo(60)).toBe('started 1 minute ago');
    expect(startedAgo(4 * 60 + 59)).toBe('started 4 minutes ago');
    expect(startedAgo(59 * 60 + 59)).toBe('started 59 minutes ago');
    expect(startedAgo(60 * 60)).toBe('started 1 hour ago');
    expect(startedAgo(3 * 60 * 60 + 10 * 60)).toBe('started 3 hours ago');
  });
});

describe('busyText (#583)', () => {
  it('names the import being read, by its title, and since when', () => {
    expect(busyText(busy())).toBe(
      'The model is reading “Invented coconut sponge”, started 2 minutes ago. Try again when it is done.',
    );
  });

  it('says another import when it has no title, and this one on its own page', () => {
    expect(busyText(busy({ title: null, elapsed_s: 30 }))).toBe(
      'The model is reading another import, started just now. Try again when it is done.',
    );
    expect(busyText(busy(), 'imp-1')).toBe(
      'The model is reading this import, started 2 minutes ago. Try again when it is done.',
    );
  });

  it('says tags are being suggested', () => {
    const tags = busy({ kind: 'tag_suggestions', import_id: null, title: null, elapsed_s: 4 * 60 });
    expect(busyText(tags)).toBe(
      'The model is suggesting tags, started 4 minutes ago. Try again when it is done.',
    );
  });

  it('names the batch of a tag run in the background (#584)', () => {
    const run = busy({
      kind: 'tag_suggestions',
      import_id: null,
      title: null,
      elapsed_s: 60,
      batch: 2,
      batches: 5,
    });
    expect(busyText(run)).toBe(
      'The model is suggesting type tags, batch 2 of 5, started 1 minute ago. Try again when it is done.',
    );
    // A run of one batch has no batch to name.
    expect(busyText({ ...run, batch: 1, batches: 1 })).toBe(
      'The model is suggesting type tags, started 1 minute ago. Try again when it is done.',
    );
    // Without its count, or from a server that does not say it, as before.
    expect(busyText({ ...run, batches: null })).toBe(
      'The model is suggesting tags, started 1 minute ago. Try again when it is done.',
    );
  });

  it('says a batch import or another program on this PC, the start left out when not known', () => {
    const batch = busy({ kind: 'batch_import', import_id: null, title: null, elapsed_s: 7 * 60 });
    expect(busyText(batch)).toBe(
      'A batch import on this PC is using the model, started 7 minutes ago. Try again when it is done.',
    );
    const other = busy({ kind: 'other_process', import_id: null, title: null, elapsed_s: null });
    expect(busyText(other)).toBe(
      'Another program on this PC is using the model. Try again when it is done.',
    );
  });

  it('keeps a title as the text it is: nothing in it is read as markup', () => {
    expect(busyText(busy({ title: '<b>Invented</b> & co' }))).toContain('“<b>Invented</b> & co”');
  });
});

describe('busyOf', () => {
  it('reads what holds the model from a 409 extraction_running', () => {
    expect(busyOf(refused({ code: 'extraction_running', detail: 'x', busy: busy() }))).toEqual(
      busy(),
    );
  });

  it('is null from an older server, another refusal, or a busy it cannot read', () => {
    expect(busyOf(refused({ code: 'extraction_running', detail: 'x' }))).toBeNull();
    expect(busyOf(refused({ code: 'extraction_running', detail: 'x', busy: null }))).toBeNull();
    expect(busyOf(refused({ code: 'has_draft', detail: 'x', busy: busy() }))).toBeNull();
    expect(
      busyOf(refused({ code: 'extraction_running', busy: { ...busy(), kind: 'a_new_kind' } })),
    ).toBeNull();
    expect(
      busyOf(refused({ code: 'extraction_running', busy: { ...busy(), elapsed_s: '150' } })),
    ).toBeNull();
    expect(busyOf(new TypeError('failed'))).toBeNull();
  });
});

describe('busyImport', () => {
  it('is the import to go to: another one being read, never the page it is on', () => {
    expect(busyImport(busy())).toBe('imp-1');
    expect(busyImport(busy(), 'imp-1')).toBeNull();
    expect(busyImport(busy({ kind: 'tag_suggestions', import_id: null }))).toBeNull();
    expect(busyImport(null)).toBeNull();
  });
});

describe('waitingText (#584)', () => {
  it('says what a tag run waits for, in the words of a refusal but with nothing to try again', () => {
    expect(waitingText(busy())).toBe(
      'Waiting for the model: it is reading “Invented coconut sponge”, started 2 minutes ago.',
    );
    expect(waitingText(busy({ title: '  ', elapsed_s: null }))).toBe(
      'Waiting for the model: it is reading another import.',
    );
    const batch = busy({ kind: 'batch_import', import_id: null, title: null, elapsed_s: 7 * 60 });
    expect(waitingText(batch)).toBe(
      'Waiting for the model: a batch import on this PC is using it, started 7 minutes ago.',
    );
    const other = busy({ kind: 'other_process', import_id: null, title: null, elapsed_s: null });
    expect(waitingText(other)).toBe(
      'Waiting for the model: another program on this PC is using it.',
    );
    // Before which batch, when the run says.
    expect(waitingText(other, ' before batch 3 of 5')).toBe(
      'Waiting for the model before batch 3 of 5: another program on this PC is using it.',
    );
  });
});
