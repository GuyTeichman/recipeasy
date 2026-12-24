import { describe, expect, it, vi } from 'vitest';
import type { RecipeOut } from '../api/generated/recipeasy.schemas';
import { draftFromRecipe, emptyDraft, type RecipeDraft } from '../recipe-form/draft';
import {
  closeDrafts,
  deleteDraft,
  type DraftPhoto,
  freshDraft,
  getDraft,
  listDraftPhotos,
  listDrafts,
  putDraft,
  putDraftPhoto,
} from './store';
import { conflictCurrent, needsFixing, retryPhotos, type UploadApi, uploadDraft } from './upload';
import { lineOut, recipeOut, stepOut } from '../test/builders';

const ID = '3f2b8c1e-7d4a-4e9b-a6c2-5b1d0e8f9a47';

/** An invented scone as the server stores it, at `revision`. */
function scone(revision = 1, overrides: Partial<RecipeOut> = {}): RecipeOut {
  return recipeOut({
    id: 'r-scone',
    title: 'Cheese scone',
    yield_quantity: 8,
    yield_unit: 'scones',
    region: 'eu',
    revision,
    lines: [
      lineOut({
        id: 'l-flour',
        quantity_text: '225 g',
        quantity: 225,
        unit: 'g',
        ingredient_id: 'i-flour',
        ingredient_name: 'self-raising flour',
        normalised_quantity: 225,
        normalised_unit: 'g',
      }),
    ],
    ...overrides,
  });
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
    putPhoto: vi.fn<UploadApi['putPhoto']>(async () => scone(2)),
    addStepPhoto: vi.fn<UploadApi['addStepPhoto']>(async () => scone(2)),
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

describe('a draft the form would not save', () => {
  it.each([
    ['a time', { workTime: 'abt 20' }],
    ['a yield', { yieldQuantity: 'a dozen', yieldUnit: 'biscuits' }],
    ['a thousands or decimal separator', { measuredWeight: '1,200' }],
    ['no title', { title: '  ' }],
  ])('is never sent, and stays as typed: %s', async (_, typed) => {
    const draft = await storedNew();
    await putDraft({ ...draft, form: { ...draft.form, ...typed } });
    const calls = api();
    const outcome = await uploadDraft(ID, calls);
    expect(outcome.kind).toBe('kept');
    expect(calls.create).not.toHaveBeenCalled();
    const kept = (await getDraft(ID))!;
    expect(kept.state).toBe('refused');
    expect(needsFixing(kept)).toBe(true);
    expect(kept.form).toEqual({ ...draft.form, ...typed });
  });

  it('is never sent as an edit either', async () => {
    await storedEdit((base) => ({ ...base, yieldQuantity: '8-ish' }));
    const calls = api();
    await uploadDraft(ID, calls);
    expect(calls.replace).not.toHaveBeenCalled();
    expect((await getDraft(ID))?.form.yieldQuantity).toBe('8-ish');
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
    stepOut({
      id: 's-rub',
      text: 'Rub in the butter.',
      input_line_ids: ['l-flour'],
    }),
    stepOut({
      id: 's-bake',
      text: 'Bake.',
      duration_s: 900,
      temperature: 220,
      temperature_unit: 'C' as const,
      input_step_ids: ['s-rub'],
    }),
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
    // Neither uses the other, so either order can be saved.
    const apart = steps.map((step) => ({ ...step, input_step_ids: [] }));
    const base = scone(1, { steps: apart });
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
    const current = scone(2, { steps: apart });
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

describe('a draft’s photos', () => {
  const twoSteps = [
    stepOut({
      id: 's-rub',
      text: 'Rub in.',
    }),
    stepOut({
      id: 's-bake',
      text: 'Bake.',
    }),
  ];

  /** A new draft with two steps typed (keys new-a, new-b) and photos on the recipe and step 2. */
  async function withPhotos() {
    const form = {
      ...emptyDraft(),
      title: 'Oat biscuits',
      steps: [
        {
          ...draftFromRecipe(scone(1, { steps: twoSteps })).steps[0]!,
          id: undefined,
          key: 'new-a',
        },
        {
          ...draftFromRecipe(scone(1, { steps: twoSteps })).steps[1]!,
          id: undefined,
          key: 'new-b',
        },
      ],
    };
    await putDraft(
      freshDraft({ id: ID, kind: 'new', recipeId: null, baseRevision: null, base: null, form }),
    );
    const photo = (id: string, target: DraftPhoto['target'], position: number, byte: number) =>
      putDraftPhoto({
        id,
        draftId: ID,
        target,
        position,
        caption: null,
        bytes: new Uint8Array([byte]).buffer,
        type: 'image/jpeg',
      });
    await photo('ph-top', { kind: 'recipe' }, 0, 1);
    await photo('ph-b1', { kind: 'step', stepKey: 'new-b' }, 0, 2);
    await photo('ph-b2', { kind: 'step', stepKey: 'new-b' }, 1, 3);
  }

  const created = () => scone(1, { id: ID, title: 'Oat biscuits', steps: twoSteps });
  const bytesOf = async (file: Blob) => [...new Uint8Array(await file.arrayBuffer())];

  it('go after the recipe, each to its place, and the draft goes once they are in', async () => {
    await withPhotos();
    const calls = api({
      create: vi.fn<UploadApi['create']>(async () => created()),
      // The photo moves the recipe from revision 1 to 2; step photos add without a revision.
      putPhoto: vi.fn<UploadApi['putPhoto']>(async () => scone(2, { id: ID })),
      addStepPhoto: vi.fn<UploadApi['addStepPhoto']>(async () => scone(3, { id: ID })),
    });
    expect((await uploadDraft(ID, calls)).kind).toBe('sent');

    const put = vi.mocked(calls.putPhoto).mock.calls;
    expect(put.map(([recipeId, , revision]) => [recipeId, revision])).toEqual([[ID, 1]]);
    expect(await bytesOf(put[0]![1])).toEqual([1]);
    const added = vi.mocked(calls.addStepPhoto).mock.calls;
    expect(added.map(([recipeId, stepId]) => [recipeId, stepId])).toEqual([
      [ID, 's-bake'],
      [ID, 's-bake'],
    ]);
    expect(await Promise.all(added.map(([, , file]) => bytesOf(file)))).toEqual([[2], [3]]);
    expect(await listDrafts()).toEqual([]);
    expect(await listDraftPhotos(ID)).toEqual([]);
  });

  it('a lost connection keeps the rest; the retry sends only them, not the recipe again', async () => {
    await withPhotos();
    let reachable = true;
    const calls = api({
      create: vi.fn<UploadApi['create']>(async () => created()),
      putPhoto: vi.fn<UploadApi['putPhoto']>(async () => scone(2, { id: ID })),
      addStepPhoto: vi.fn<UploadApi['addStepPhoto']>(async () => {
        if (!reachable) throw new TypeError('Failed to fetch');
        return scone(3, { id: ID });
      }),
    });
    reachable = false;
    const first = await uploadDraft(ID, calls);
    expect(first.kind).toBe('kept');
    const kept = (await getDraft(ID))!;
    expect([kept.state, kept.saved?.recipeId, kept.saved?.revision]).toEqual([
      'photos_pending',
      ID,
      2,
    ]);
    expect((await listDraftPhotos(ID)).map((photo) => photo.id)).toEqual(['ph-b1', 'ph-b2']);

    reachable = true;
    expect((await uploadDraft(ID, calls)).kind).toBe('sent');
    expect(calls.create).toHaveBeenCalledTimes(1);
    expect(calls.putPhoto).toHaveBeenCalledTimes(1);
    expect(await listDrafts()).toEqual([]);
  });

  it('a photo the server refuses keeps its reason, is not sent again, and the rest go', async () => {
    await withPhotos();
    const calls = api({
      create: vi.fn<UploadApi['create']>(async () => created()),
      putPhoto: vi.fn<UploadApi['putPhoto']>(async () => {
        throw httpError(415, { detail: 'not a JPEG, PNG or WebP image' });
      }),
      addStepPhoto: vi.fn<UploadApi['addStepPhoto']>(async () => scone(2, { id: ID })),
    });
    expect((await uploadDraft(ID, calls)).kind).toBe('kept');
    const left = await listDraftPhotos(ID);
    expect(left.map((photo) => [photo.id, photo.problem])).toEqual([
      ['ph-top', 'Could not upload the photo: not a JPEG, PNG or WebP image.'],
    ]);
    expect((await getDraft(ID))?.state).toBe('photos_pending');

    await uploadDraft(ID, calls);
    expect(calls.putPhoto).toHaveBeenCalledTimes(1);
  });
});

describe('a draft’s photos, when things go wrong', () => {
  const steps = [
    stepOut({
      id: 's-bake',
      text: 'Bake.',
    }),
  ];

  async function savedWithPhoto(target: DraftPhoto['target'], extra: Partial<DraftPhoto> = {}) {
    const form = { ...draftFromRecipe(scone(1, { steps })), id: undefined };
    await putDraft({
      ...freshDraft({ id: ID, kind: 'new', recipeId: null, baseRevision: null, base: null, form }),
      state: 'photos_pending',
      saved: { recipeId: ID, title: 'Cheese scone', revision: 1, stepIds: { 's-bake': 's-bake' } },
    });
    await putDraftPhoto({
      id: 'ph-1',
      draftId: ID,
      target,
      position: 0,
      caption: null,
      bytes: new Uint8Array([7]).buffer,
      type: 'image/jpeg',
      ...extra,
    });
  }

  it('a 502 from the proxy while the server is down is no refusal: the photo waits', async () => {
    await savedWithPhoto({ kind: 'recipe' });
    const calls = api({
      putPhoto: vi.fn<UploadApi['putPhoto']>(async () => {
        throw httpError(502, 'Bad Gateway');
      }),
    });
    expect((await uploadDraft(ID, calls)).kind).toBe('kept');
    const [photo] = await listDraftPhotos(ID);
    expect([photo?.problem ?? null, photo?.sending]).toEqual([null, false]);
  });

  it('a photo whose upload was cut off is not sent again unasked; Try again sends it', async () => {
    await savedWithPhoto({ kind: 'step', stepKey: 's-bake' }, { sending: true });
    const calls = api();
    await uploadDraft(ID, calls);
    expect(calls.addStepPhoto).not.toHaveBeenCalled();
    expect((await listDraftPhotos(ID))[0]?.problem).toMatch(/may already be on the server/);

    await retryPhotos(ID);
    expect((await uploadDraft(ID, calls)).kind).toBe('sent');
    expect(calls.addStepPhoto).toHaveBeenCalledTimes(1);
  });

  it('a photo whose step is no longer in the draft is kept and listed, never dropped', async () => {
    await savedWithPhoto({ kind: 'step', stepKey: 'new-7' });
    const calls = api();
    expect((await uploadDraft(ID, calls)).kind).toBe('kept');
    expect(calls.addStepPhoto).not.toHaveBeenCalled();
    expect((await listDraftPhotos(ID))[0]?.problem).toBe('Its step is no longer in this draft.');
  });

  /** A server whose recipe is `current`, refusing a photo sent for any other revision. */
  const photoServer = (current: { recipe: RecipeOut }) =>
    api({
      putPhoto: vi.fn<UploadApi['putPhoto']>(async (_id, _file, revision) => {
        if (revision !== current.recipe.revision) {
          throw httpError(409, {
            detail: 'changed',
            code: 'revision_changed',
            current: current.recipe,
          });
        }
        return scone(revision + 1, { id: ID, photo_url: '/photo?v=mine' });
      }),
    });
  const revisionsSent = (calls: UploadApi) =>
    vi.mocked(calls.putPhoto).mock.calls.map(([, , revision]) => revision);

  it('the recipe’s photo goes to the recipe as it is now, when only its text moved on (#404)', async () => {
    await savedWithPhoto({ kind: 'recipe' });
    const calls = photoServer({ recipe: scone(4, { id: ID, notes: 'Typed elsewhere.' }) });
    expect((await uploadDraft(ID, calls)).kind).toBe('sent');
    expect(revisionsSent(calls)).toEqual([1, 4]);
    expect(calls.replace).not.toHaveBeenCalled(); // the text saved elsewhere is not touched
    expect(await listDraftPhotos(ID)).toEqual([]);
  });

  it('a photo stuck by an earlier version goes when tried again (#404)', async () => {
    await savedWithPhoto(
      { kind: 'recipe' },
      { problem: 'The recipe was saved elsewhere meanwhile.' },
    );
    const calls = photoServer({ recipe: scone(4, { id: ID }) });
    await retryPhotos(ID);
    expect((await uploadDraft(ID, calls)).kind).toBe('sent');
  });

  it('never replaces a photo set elsewhere meanwhile, until the cook is told and tries again', async () => {
    await savedWithPhoto({ kind: 'recipe' });
    const current = { recipe: scone(4, { id: ID, photo_url: '/photo?v=theirs' }) };
    const calls = photoServer(current);
    expect((await uploadDraft(ID, calls)).kind).toBe('kept');
    expect(revisionsSent(calls)).toEqual([1]);
    expect((await listDraftPhotos(ID))[0]?.problem).toBe(
      'The recipe has another photo now, perhaps this one from an earlier try. Try again to replace it with this one.',
    );

    // A third photo since: the cook has not been told of that one either.
    current.recipe = scone(6, { id: ID, photo_url: '/photo?v=third' });
    await retryPhotos(ID);
    expect((await uploadDraft(ID, calls)).kind).toBe('kept');
    expect(revisionsSent(calls)).toEqual([1, 4]);

    await retryPhotos(ID);
    expect((await uploadDraft(ID, calls)).kind).toBe('sent');
    expect(revisionsSent(calls)).toEqual([1, 4, 6]);
  });

  it('replaces the photo the edit started from, as the cook meant to', async () => {
    const theirs = { id: ID, photo_url: '/photo?v=old' };
    await savedWithPhoto({ kind: 'recipe' });
    const stored = (await getDraft(ID))!;
    await putDraft({
      ...stored,
      kind: 'edit',
      recipeId: ID,
      baseRevision: 1,
      base: scone(1, theirs),
    });
    const calls = photoServer({ recipe: scone(4, theirs) });
    expect((await uploadDraft(ID, calls)).kind).toBe('sent');
    expect(revisionsSent(calls)).toEqual([1, 4]);
  });

  it('reads the revision again once only: a recipe that keeps changing leaves the photo to try again', async () => {
    await savedWithPhoto({ kind: 'recipe' });
    let revision = 4;
    const calls = api({
      putPhoto: vi.fn<UploadApi['putPhoto']>(async () => {
        throw httpError(409, {
          detail: 'changed',
          code: 'revision_changed',
          current: scone(revision++, { id: ID }),
        });
      }),
    });
    expect((await uploadDraft(ID, calls)).kind).toBe('kept');
    expect(revisionsSent(calls)).toEqual([1, 4]);
    expect((await listDraftPhotos(ID))[0]?.problem).toMatch(/keeps being saved elsewhere/);
    expect((await getDraft(ID))?.saved?.revision).toBe(5);
  });

  /** A server with a recipe others change, keeping the rules of revisions; `replaced` lists the photos lost. */
  function liveServer(start: RecipeOut) {
    const state = { recipe: start, replaced: [] as string[], stepPhotosDown: false };
    const calls = api({
      create: vi.fn<UploadApi['create']>(async () => {
        throw httpError(409, { detail: 'taken', code: 'id_taken' });
      }),
      get: vi.fn<UploadApi['get']>(async () => state.recipe),
      putPhoto: vi.fn<UploadApi['putPhoto']>(async (_id, _file, revision) => {
        const { recipe } = state;
        if (revision !== recipe.revision) {
          throw httpError(409, { detail: 'c', code: 'revision_changed', current: recipe });
        }
        if (recipe.photo_url !== null) state.replaced.push(recipe.photo_url);
        state.recipe = { ...recipe, revision: revision + 1, photo_url: '/photo?v=mine' };
        return state.recipe;
      }),
      addStepPhoto: vi.fn<UploadApi['addStepPhoto']>(async () => {
        if (state.stepPhotosDown) throw httpError(502, 'Bad Gateway');
        state.recipe = { ...state.recipe, revision: state.recipe.revision + 1 };
        return state.recipe;
      }),
    });
    return { state, calls };
  }
  const recipeProblem = async () =>
    (await listDraftPhotos(ID)).find((photo) => photo.target.kind === 'recipe')?.problem;
  const alsoStepPhoto = () =>
    putDraftPhoto({
      id: 'ph-2',
      draftId: ID,
      target: { kind: 'step', stepKey: 's-bake' },
      position: 0,
      caption: null,
      bytes: new Uint8Array([8]).buffer,
      type: 'image/jpeg',
    });

  it('tells of a photo set elsewhere after a create whose answer was lost', async () => {
    await savedWithPhoto({ kind: 'recipe' });
    const { saved: _saved, ...stored } = (await getDraft(ID))!;
    await putDraft({ ...stored, state: 'unsent' });
    const { state, calls } = liveServer(scone(3, { id: ID, steps, photo_url: '/photo?v=theirs' }));
    expect((await uploadDraft(ID, calls)).kind).toBe('kept');
    expect(state.replaced).toEqual([]);
    expect(await recipeProblem()).toMatch(/has another photo now/);

    await retryPhotos(ID);
    expect((await uploadDraft(ID, calls)).kind).toBe('sent');
    expect(state.replaced).toEqual(['/photo?v=theirs']);
  });

  it('a step photo sent after a cut-off one does not hide a photo set elsewhere', async () => {
    await savedWithPhoto({ kind: 'recipe' }, { sending: true });
    await alsoStepPhoto();
    const { state, calls } = liveServer(scone(4, { id: ID, steps, photo_url: '/photo?v=theirs' }));
    await uploadDraft(ID, calls);
    expect(await recipeProblem()).toMatch(/may already be on the server/);

    await retryPhotos(ID);
    expect((await uploadDraft(ID, calls)).kind).toBe('kept');
    expect(state.replaced).toEqual([]);
    expect(await recipeProblem()).toMatch(/has another photo now/);
  });

  it('having told of one photo is not leave to replace the next, whatever was sent between', async () => {
    await savedWithPhoto({ kind: 'recipe' });
    await alsoStepPhoto();
    const { state, calls } = liveServer(scone(4, { id: ID, steps, photo_url: '/photo?v=second' }));
    state.stepPhotosDown = true;
    await uploadDraft(ID, calls);
    expect(await recipeProblem()).toMatch(/has another photo now/);

    state.recipe = { ...state.recipe, revision: 6, photo_url: '/photo?v=third' };
    state.stepPhotosDown = false;
    await uploadDraft(ID, calls); // the step's photo goes
    await retryPhotos(ID);
    expect((await uploadDraft(ID, calls)).kind).toBe('kept');
    expect(state.replaced).toEqual([]);

    // Told of the third; then only the text moves on, which is nothing to tell again.
    state.recipe = { ...state.recipe, revision: 9 };
    await retryPhotos(ID);
    expect((await uploadDraft(ID, calls)).kind).toBe('sent');
    expect(state.replaced).toEqual(['/photo?v=third']);
  });
});
