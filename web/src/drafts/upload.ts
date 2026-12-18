/**
 * Uploading a draft (#106): through the recipe API, so every check a save makes applies. Only when
 * the cook presses Upload; nothing here runs on its own.
 */
import type { RecipeCreate, RecipeOut, RecipeReplace } from '../api/generated/recipeasy.schemas';
import { changedFields, revisionConflict } from '../recipe-form/conflict';
import { draftFromRecipe, toRequest } from '../recipe-form/draft';
import { deleteDraft, getDraft, type LocalDraft, putDraft } from './store';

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

async function keep(draft: LocalDraft, changes: Partial<LocalDraft>): Promise<UploadOutcome> {
  const next = { ...draft, ...changes, updatedAt: new Date().toISOString() };
  await putDraft(next);
  return { kind: 'kept', draft: next };
}

/** Whether the server's recipe already is what the draft says (an earlier upload whose answer was lost). */
function alreadySaved(draft: LocalDraft, current: RecipeOut): boolean {
  const server = draftFromRecipe(current);
  // A draft with no region asked the server to infer one, so whatever it inferred is no difference.
  const mine =
    draft.form.region === null
      ? { ...draft.form, region: server.region, regionInferred: server.regionInferred }
      : draft.form;
  return changedFields(server, mine, server).length === 0;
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
    // Marked before the request: a second tap, or another tab, sees it on its way.
    const draft = { ...found, state: 'uploading' as const };
    await putDraft(draft);
    try {
      const saved =
        draft.kind === 'new'
          ? await api.create({ ...toRequest(draft.form), id: draft.id })
          : await api.replace(draft.recipeId ?? '', {
              ...toRequest(draft.form),
              expected_revision: draft.baseRevision ?? undefined,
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
