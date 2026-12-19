import { describe, expect, it, vi } from 'vitest';
import type { RecipeOut } from '../api/generated/recipeasy.schemas';
import { draftFromRecipe, emptyDraft, type RecipeDraft } from '../recipe-form/draft';
import {
  closeDrafts,
  deleteDraft,
  type DraftPhoto,
  freshDraft,
  getDraft,
  listDrafts,
  putDraft,
} from './store';
import { conflictCurrent, type UploadApi, uploadDraft } from './upload';

const ID = '3f2b8c1e-7d4a-4e9b-a6c2-5b1d0e8f9a47';

/** An invented scone as the server stores it, at `revision`. */
function scone(revision = 1, overrides: Partial<RecipeOut> = {}): RecipeOut {
  return {
    id: 'r-scone',
    title: 'Cheese scone',
    description: null,
    yield_quantity: 8,
    yield_unit: 'scones',
    yield_label: null,
    work_time_s: null,
    total_time_s: null,
    complexity: null,
    tin_size: null,
    servings_low: null,
    servings_high: null,
    measured_weight_g: null,
    region: 'eu',
    region_inferred: false,
    photo_url: null,
    tags: [],
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    revision,
    source: null,
    warnings: [],
    notes: null,
    lines: [
      {
        id: 'l-flour',
        group_label: null,
        quantity_text: '225 g',
        quantity: 225,
        unit: 'g',
        item_size: null,
        ingredient_id: 'i-flour',
        ingredient_name: 'self-raising flour',
        sub_recipe_id: null,
        sub_recipe_variant_id: null,
        optional: false,
        prep_note: null,
        normalised_quantity: 225,
        normalised_unit: 'g',
        sub_recipe_factor: null,
        scaled_by: 1,
      },
    ],
    steps: [],
    ...overrides,
  };
}

const newForm = (): RecipeDraft => ({ ...emptyDraft(), title: 'Oat biscuits' });

async function storedNew() {
  const draft = freshDraft({
    id: ID,
    kind: 'new',
    recipeId: null,
    baseRevision: null,
    base: null,
    form: newForm(),
  });
  await putDraft(draft);
  return draft;
}

async function storedEdit(form: (base: RecipeDraft) => RecipeDraft) {
  const base = scone(1);
  const draft = freshDraft({
    id: ID,
    kind: 'edit',
    recipeId: base.id,
    baseRevision: 1,
    base,
    form: form(draftFromRecipe(base)),
  });
  await putDraft(draft);
  return draft;
}

const httpError = (status: number, info: unknown) =>
  Object.assign(new Error(`HTTP ${status}`), { status, info });

function api(overrides: Partial<UploadApi> = {}): UploadApi {
  return {
    create: vi.fn<UploadApi['create']>(async () => scone()),
    replace: vi.fn<UploadApi['replace']>(async () => scone(2)),
    get: vi.fn<UploadApi['get']>(async () => scone()),
    ...overrides,
  };
}

describe('the draft store', () => {
  it('keeps a draft and its photo bytes across a reload', async () => {
    const draft = await storedNew();
    const bytes = new Uint8Array([1, 2, 3, 250]);
    // Written straight into the photo store, as PR D will: the store must keep blobs as they are.
    const { openDB } = await import('idb');
    const raw = await openDB('recipeasy-drafts', 1);
    const photo: DraftPhoto = {
      id: 'ph-1',
      draftId: ID,
      target: { kind: 'recipe' },
      position: 0,
      caption: null,
      bytes: bytes.buffer,
      type: 'image/jpeg',
    };
    await raw.put('draft_photos', photo);
    raw.close();

    await closeDrafts(); // as a reload does: the next read opens the database afresh
    expect(await getDraft(ID)).toEqual(draft);
    const again = await openDB('recipeasy-drafts', 1);
    const kept = (await again.get('draft_photos', 'ph-1')) as DraftPhoto;
    again.close();
    expect(new Uint8Array(kept.bytes)).toEqual(bytes);
  });

  it('deletes a draft with its photos', async () => {
    await storedNew();
    const { openDB } = await import('idb');
    const raw = await openDB('recipeasy-drafts', 1);
    await raw.put('draft_photos', {
      id: 'ph-1',
      draftId: ID,
      target: { kind: 'recipe' },
      position: 0,
      caption: null,
      bytes: new Uint8Array([1]).buffer,
      type: 'image/jpeg',
    });
    raw.close();
    await deleteDraft(ID);
    expect(await listDrafts()).toEqual([]);
    const after = await openDB('recipeasy-drafts', 1);
    expect(await after.count('draft_photos')).toBe(0);
    after.close();
  });

  it('never writes a draft of another format', async () => {
    const draft = { ...(await storedNew()), format: 2 };
    await expect(putDraft(draft)).rejects.toThrow('format');
    expect((await getDraft(ID))?.format).toBe(1);
  });
});

describe('uploading a new recipe', () => {
  it('creates it under the draft’s id, then deletes the draft', async () => {
    await storedNew();
    const calls = api();
    const outcome = await uploadDraft(ID, calls);
    expect(outcome.kind).toBe('sent');
    expect(calls.create).toHaveBeenCalledWith(
      expect.objectContaining({ id: ID, title: 'Oat biscuits', lines: [], steps: [] }),
    );
    expect(await listDrafts()).toEqual([]);
  });

  it('marks it uploading before the request, and refuses a second upload meanwhile', async () => {
    await storedNew();
    let release: (recipe: RecipeOut) => void = () => undefined;
    const calls = api({
      create: vi.fn<UploadApi['create']>(() => new Promise<RecipeOut>((done) => (release = done))),
    });
    const first = uploadDraft(ID, calls);
    await vi.waitFor(() => expect(calls.create).toHaveBeenCalled());
    expect((await getDraft(ID))?.state).toBe('uploading');
    expect(await uploadDraft(ID, calls)).toEqual({ kind: 'busy' });
    release(scone());
    expect((await first).kind).toBe('sent');
    expect(calls.create).toHaveBeenCalledTimes(1);
  });

  it('a retry after a lost answer finds the recipe saved, and stores nothing twice', async () => {
    await storedNew();
    // The first POST was saved, but its answer never came: the draft is unsent again.
    const lost = api({
      create: vi.fn<UploadApi['create']>(async () => {
        throw new TypeError('Failed to fetch');
      }),
    });
    expect((await uploadDraft(ID, lost)).kind).toBe('kept');
    expect((await getDraft(ID))?.state).toBe('unsent');

    // Saved as typed; the region it left unknown, the server inferred.
    const onServer = scone(1, {
      id: ID,
      title: 'Oat biscuits',
      lines: [],
      yield_quantity: null,
      yield_unit: null,
      region: 'eu',
      region_inferred: true,
    });
    const retry = api({
      create: vi.fn<UploadApi['create']>(async () => {
        throw httpError(409, { detail: 'taken', code: 'id_taken' });
      }),
      get: vi.fn<UploadApi['get']>(async () => onServer),
    });
    const outcome = await uploadDraft(ID, retry);
    expect(outcome).toEqual({ kind: 'sent', recipe: onServer });
    expect(retry.get).toHaveBeenCalledWith(ID);
    expect(await listDrafts()).toEqual([]);
  });

  it('a draft changed after a lost upload becomes a conflict with the saved recipe', async () => {
    await storedNew();
    const older = scone(1, { id: ID, title: 'Oat biscuit', lines: [] });
    const outcome = await uploadDraft(
      ID,
      api({
        create: vi.fn<UploadApi['create']>(async () => {
          throw httpError(409, { detail: 'taken', code: 'id_taken' });
        }),
        get: vi.fn<UploadApi['get']>(async () => older),
      }),
    );
    expect(outcome.kind).toBe('kept');
    const kept = await getDraft(ID);
    expect([kept?.kind, kept?.recipeId, kept?.baseRevision, kept?.state]).toEqual([
      'edit',
      ID,
      1,
      'conflict',
    ]);
    expect(kept && conflictCurrent(kept)).toEqual(older);
  });

  it('a refusal (422) keeps the draft with the server’s answer', async () => {
    await storedNew();
    const detail = [
      { loc: ['body', 'lines', 0, 'quantity_text'], msg: 'unreadable', type: 'value_error' },
    ];
    await uploadDraft(
      ID,
      api({
        create: vi.fn<UploadApi['create']>(async () => {
          throw httpError(422, { detail });
        }),
      }),
    );
    const kept = await getDraft(ID);
    expect(kept?.state).toBe('refused');
    expect(kept?.problem).toEqual({ status: 422, detail: { detail } });
  });
});

describe('uploading an edit', () => {
  it('replaces the recipe expecting the revision it started from', async () => {
    await storedEdit((base) => ({ ...base, notes: 'Brush with milk.' }));
    const calls = api();
    expect((await uploadDraft(ID, calls)).kind).toBe('sent');
    expect(calls.replace).toHaveBeenCalledWith(
      'r-scone',
      expect.objectContaining({ expected_revision: 1, notes: 'Brush with milk.' }),
    );
    expect(await listDrafts()).toEqual([]);
  });

  it('a 409 keeps it as a conflict, with the server’s recipe', async () => {
    await storedEdit((base) => ({ ...base, notes: 'Brush with milk.' }));
    const current = scone(3, { title: 'Cheddar scone' });
    await uploadDraft(
      ID,
      api({
        replace: vi.fn<UploadApi['replace']>(async () => {
          throw httpError(409, { detail: 'changed', code: 'revision_changed', current });
        }),
      }),
    );
    const kept = await getDraft(ID);
    expect(kept?.state).toBe('conflict');
    expect(kept && conflictCurrent(kept)?.title).toBe('Cheddar scone');
  });

  it('a 409 whose server version already is the draft (a lost answer) counts as sent', async () => {
    await storedEdit((base) => ({ ...base, notes: 'Brush with milk.' }));
    const current = scone(2, { notes: 'Brush with milk.' });
    const outcome = await uploadDraft(
      ID,
      api({
        replace: vi.fn<UploadApi['replace']>(async () => {
          throw httpError(409, { detail: 'changed', code: 'revision_changed', current });
        }),
      }),
    );
    expect(outcome.kind).toBe('sent');
    expect(await listDrafts()).toEqual([]);
  });

  it('a 404 keeps it as refused, for the cook to save as new or discard', async () => {
    await storedEdit((base) => ({ ...base, notes: 'x' }));
    await uploadDraft(
      ID,
      api({
        replace: vi.fn<UploadApi['replace']>(async () => {
          throw httpError(404, { detail: 'no recipe with id r-scone' });
        }),
      }),
    );
    expect((await getDraft(ID))?.problem?.status).toBe(404);
  });
});

describe('telling a lost answer from a real difference', () => {
  const steps = [
    {
      id: 's-rub',
      text: 'Rub in the butter.',
      duration_s: null,
      temperature: null,
      temperature_unit: null,
      input_line_ids: ['l-flour'],
      input_step_ids: [],
      portions: {},
      photos: [],
    },
    {
      id: 's-bake',
      text: 'Bake.',
      duration_s: 900,
      temperature: 220,
      temperature_unit: 'C' as const,
      input_line_ids: [],
      input_step_ids: ['s-rub'],
      portions: {},
      photos: [],
    },
  ];

  it('a retried new recipe with lines and steps, found saved as sent, counts as sent', async () => {
    // The draft as typed on the phone: no ids yet. The server stored it with ids of its own.
    const typed = draftFromRecipe(scone(1, { steps }));
    const form = {
      ...typed,
      lines: typed.lines.map(({ id: _id, ...line }) => line),
      steps: typed.steps.map(({ id: _id, ...step }) => step),
    };
    await putDraft(
      freshDraft({ id: ID, kind: 'new', recipeId: null, baseRevision: null, base: null, form }),
    );
    const onServer = scone(1, { id: ID, steps });
    const outcome = await uploadDraft(
      ID,
      api({
        create: vi.fn<UploadApi['create']>(async () => {
          throw httpError(409, { detail: 'taken', code: 'id_taken' });
        }),
        get: vi.fn<UploadApi['get']>(async () => onServer),
      }),
    );
    expect(outcome.kind).toBe('sent');
    expect(await listDrafts()).toEqual([]);
  });

  it('an edit that only reorders steps is kept as a conflict, never taken as saved', async () => {
    const base = scone(1, { steps });
    const opened = draftFromRecipe(base);
    await putDraft(
      freshDraft({
        id: ID,
        kind: 'edit',
        recipeId: base.id,
        baseRevision: 1,
        base,
        form: { ...opened, steps: [...opened.steps].reverse() },
      }),
    );
    // Only a photo was added on the PC meanwhile: same fields, a newer revision.
    const current = scone(2, { steps });
    const outcome = await uploadDraft(
      ID,
      api({
        replace: vi.fn<UploadApi['replace']>(async () => {
          throw httpError(409, { detail: 'changed', code: 'revision_changed', current });
        }),
      }),
    );
    expect(outcome.kind).toBe('kept');
    expect((await getDraft(ID))?.state).toBe('conflict');
  });

  it('never sends an edit that has lost the revision it expects', async () => {
    const draft = await storedEdit((base) => ({ ...base, notes: 'x' }));
    await putDraft({ ...draft, baseRevision: null });
    const calls = api();
    await uploadDraft(ID, calls);
    expect(calls.replace).not.toHaveBeenCalled();
    expect((await getDraft(ID))?.state).toBe('refused');
  });
});
