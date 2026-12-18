/**
 * Uploading a draft (#106): through the recipe API, so every check a save makes applies. Only when
 * the cook presses Upload; nothing here runs on its own.
 */
import type { RecipeCreate, RecipeOut, RecipeReplace } from '../api/generated/recipeasy.schemas';
import { revisionConflict } from '../recipe-form/conflict';
import { draftFromRecipe, type RecipeDraft, toRequest } from '../recipe-form/draft';
import { deleteDraft, DRAFT_FORMAT, getDraft, type LocalDraft, putDraft } from './store';

/** The API calls an upload makes; the page passes the generated client's. */
export interface UploadApi {
  create: (body: RecipeCreate) => Promise<RecipeOut>;
  replace: (recipeId: string, body: RecipeReplace) => Promise<RecipeOut>;
  get: (recipeId: string) => Promise<RecipeOut>;
}

export type UploadOutcome =
  /** Saved: the draft is gone. */
  | { kind: 'sent'; recipe: RecipeOut }
  /** The draft is in state `conflict`, `refused` (with its problem), or back to `unsent`. */
  | { kind: 'kept'; draft: LocalDraft }
  /** Already on its way, or not found. */
  | { kind: 'busy' };

/** Drafts whose upload is running in this page. */
const inFlight = new Set<string>();

/**
 * Whether this page is uploading the draft now. A draft stored as `uploading` that is not was cut
 * off (the app closed mid-upload); uploading it again is safe: a new recipe's id cannot be stored
 * twice, and an edit expects its revision.
 */
export function isUploading(id: string): boolean {
  return inFlight.has(id);
}

const failure = (error: unknown) =>
  (error ?? {}) as { status?: number; info?: { code?: unknown; detail?: unknown } };

/**
 * Mark the draft with what happened, on the draft as stored now: typing kept by an editor while the
 * upload ran is not overwritten with the form it started from, and a draft discarded meanwhile is
 * not brought back.
 */
async function keep(draft: LocalDraft, changes: Partial<LocalDraft>): Promise<UploadOutcome> {
  const stored = await getDraft(draft.id);
  if (stored === undefined) return { kind: 'kept', draft: { ...draft, ...changes } };
  const next = { ...stored, ...changes, updatedAt: new Date().toISOString() };
  await putDraft(next);
  return { kind: 'kept', draft: next };
}

/**
 * What a form saves, as the request body says it, less what the server gives a save of its own:
 * line and step ids (a new draft's have none yet; order and every other field still count), the
 * quantity it reads from the text, and the region when it is the server's to infer.
 */
function savedBody(form: RecipeDraft, inferRegion: boolean): unknown {
  const body = toRequest(form);
  return {
    ...body,
    ...(inferRegion && { region: null, region_inferred: true }),
    lines: body.lines.map(({ id: _id, quantity: _quantity, ...line }) => line),
    steps: body.steps.map(({ id: _id, ...step }) => step),
    tags: body.tags.map((tag) => JSON.stringify(tag)).sort(),
  };
}

/**
 * Whether the server's recipe already is exactly what the draft sends (an earlier upload whose
 * answer was lost). Compared on the whole request body, not the conflict view's diff: a draft
 * judged saved is deleted, so any difference at all must keep it.
 */
function alreadySaved(draft: LocalDraft, current: RecipeOut): boolean {
  const infer = draft.form.region === null || draft.form.regionInferred;
  const mine = savedBody(draft.form, infer);
  const server = savedBody(draftFromRecipe(current), infer);
  return JSON.stringify(mine) === JSON.stringify(server);
}

/**
 * Upload the draft `id`: a new recipe is created under the draft's id, an edit replaces its recipe
 * expecting the revision the edit started from. Saved, the draft is deleted. Otherwise it is kept,
 * marked with what happened: `conflict`, `refused` with the server's answer, or `unsent` again when
 * the server could not be reached.
 */
export async function uploadDraft(id: string, api: UploadApi): Promise<UploadOutcome> {
  if (inFlight.has(id)) return { kind: 'busy' };
  inFlight.add(id);
  try {
    const found = await getDraft(id);
    if (found === undefined) return { kind: 'busy' };
    // Never sent: a draft this version cannot read, or an edit that lost the revision it expects
    // (sent without one, the save would overwrite whatever the server has).
    if (found.format !== DRAFT_FORMAT) return { kind: 'busy' };
    if (found.kind === 'edit' && (found.baseRevision === null || found.recipeId === null)) {
      return keep(found, { state: 'refused', problem: { status: 0, detail: null } });
    }
    // Marked before the request, so the list shows it on its way; this page's `inFlight` stops a
    // second tap (another tab's upload is caught by the id or the revision).
    const draft = { ...found, state: 'uploading' as const };
    await putDraft(draft);
    try {
      const saved =
        draft.kind === 'new'
          ? await api.create({ ...toRequest(draft.form), id: draft.id })
          : await api.replace(draft.recipeId!, {
              ...toRequest(draft.form),
              expected_revision: draft.baseRevision!,
            });
      await deleteDraft(id);
      return { kind: 'sent', recipe: saved };
    } catch (error) {
      return await refused(draft, error, api);
    }
  } finally {
    inFlight.delete(id);
  }
}

async function refused(draft: LocalDraft, error: unknown, api: UploadApi): Promise<UploadOutcome> {
  const { status, info } = failure(error);
  if (status === undefined) return keep(draft, { state: 'unsent' }); // never reached the server
  if (status === 409 && info?.code === 'id_taken') {
    // A first upload saved it and its answer was lost: the recipe under the draft's id is this one.
    let stored: RecipeOut;
    try {
      stored = await api.get(draft.id);
    } catch (lookup) {
      if (failure(lookup).status === undefined) return keep(draft, { state: 'unsent' });
      return keep(draft, { state: 'refused', problem: { status, detail: info } });
    }
    if (alreadySaved(draft, stored)) {
      await deleteDraft(draft.id);
      return { kind: 'sent', recipe: stored };
    }
    // Saved, then the draft was changed again (or the recipe was, elsewhere): it is now an edit of
    // that recipe, and the cook compares the two, as after any conflict.
    return keep(draft, {
      kind: 'edit',
      recipeId: draft.id,
      base: stored,
      baseRevision: stored.revision,
      state: 'conflict',
      problem: {
        status,
        detail: { detail: 'already saved', code: 'revision_changed', current: stored },
      },
    });
  }
  const current = revisionConflict(error);
  if (current !== null) {
    if (alreadySaved(draft, current)) {
      await deleteDraft(draft.id);
      return { kind: 'sent', recipe: current };
    }
    return keep(draft, { state: 'conflict', problem: { status, detail: info } });
  }
  return keep(draft, { state: 'refused', problem: { status, detail: info ?? null } });
}

/** The server's recipe a draft in conflict met. */
export function conflictCurrent(draft: LocalDraft): RecipeOut | null {
  if (draft.state !== 'conflict' || draft.problem === null) return null;
  return revisionConflict({ status: draft.problem.status, info: draft.problem.detail });
}
