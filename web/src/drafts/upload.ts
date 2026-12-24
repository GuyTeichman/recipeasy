/**
 * Uploading a draft (#106): through the recipe API, so every check a save makes applies. Only when
 * the cook presses Upload; nothing here runs on its own.
 */
import { ApiError, apiError } from '../api/errors';
import type { RecipeCreate, RecipeOut, RecipeReplace } from '../api/generated/recipeasy.schemas';
import { revisionConflict } from '../recipe-form/conflict';
import { draftFromRecipe, type RecipeDraft, toRequest, validateDraft } from '../recipe-form/draft';
import { photoErrorText } from '../recipe-form/photoChanges';
import {
  deleteDraft,
  deleteDraftPhoto,
  DRAFT_FORMAT,
  type DraftProblem,
  getDraft,
  listDraftPhotos,
  type LocalDraft,
  putDraft,
  putDraftPhoto,
} from './store';

/** The API calls an upload makes; the page passes the generated client's. */
export interface UploadApi {
  create: (body: RecipeCreate) => Promise<RecipeOut>;
  replace: (recipeId: string, body: RecipeReplace) => Promise<RecipeOut>;
  get: (recipeId: string) => Promise<RecipeOut>;
  /** Set the recipe's photo, if it is still at `revision`. */
  putPhoto: (recipeId: string, file: Blob, revision: number) => Promise<RecipeOut>;
  /** Add a photo to a step: adding replaces nothing, so it needs no revision. */
  addStepPhoto: (
    recipeId: string,
    stepId: string,
    file: Blob,
    caption: string | null,
  ) => Promise<RecipeOut>;
}

export type UploadOutcome =
  /** Saved: the draft is gone. */
  | { kind: 'sent'; recipe: RecipeOut }
  /**
   * The draft is in state `conflict`, `refused` (with its problem: the server's, or `NEEDS_FIXING`
   * when it was not sent), or back to `unsent`; or the recipe is saved and some photos are not
   * (`photos_pending`: a lost connection, or refused).
   */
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

/** The problem of a draft held back by the form's own checks: it was never sent. */
const NEEDS_FIXING: DraftProblem = { status: 0, detail: { code: 'needs_fixing' } };

/** Whether the draft was held back by the form's own checks, for the cook to fix. */
export function needsFixing(draft: LocalDraft): boolean {
  return draft.state === 'refused' && draftRefusal(draft)?.code === 'needs_fixing';
}

/** The server's refusal a draft was kept with, to read as any other. */
export function draftRefusal({ problem }: LocalDraft): ApiError | null {
  // Absent, perhaps, from a newer version's draft.
  return problem == null ? null : new ApiError({ status: problem.status, info: problem.detail });
}

/** Whether the form would refuse to save this. Its request would send a number it cannot read as none. */
export function hasErrors(form: RecipeDraft): boolean {
  return Object.keys(validateDraft(form)).length > 0;
}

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
function savedBody(
  form: RecipeDraft,
  inferRegion: boolean,
  keepsExtraYields = false,
  keepsAliases = false,
): unknown {
  const { extra_yields: extraYields, aliases, ...body } = toRequest(form);
  return {
    ...body,
    // A draft from before extra yields sends none, so the server's are kept: they cannot differ.
    ...(!keepsExtraYields && { extra_yields: extraYields }),
    // Likewise a draft from before aliases (#268).
    ...(!keepsAliases && { aliases }),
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
  const keeps = draft.form.extraYields === undefined;
  const keepsAliases = draft.form.aliases === undefined;
  const mine = savedBody(draft.form, infer, keeps, keepsAliases);
  const server = savedBody(draftFromRecipe(current), infer, keeps, keepsAliases);
  return JSON.stringify(mine) === JSON.stringify(server);
}

/**
 * Upload the draft `id`: a new recipe is created under the draft's id, an edit replaces its recipe
 * expecting the revision the edit started from. Saved, the draft is deleted. Otherwise it is kept,
 * marked with what happened: `conflict`, `refused` with the server's answer (or not sent at all, when
 * the form would not save it), or `unsent` again when the server could not be reached.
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
    // Saved already, with photos to go: only those are sent.
    if (found.state === 'photos_pending' && found.saved !== undefined) {
      return await sendPhotos(found, found.saved, api, null);
    }
    // The checks a save in the form makes; a draft is kept without them (it may be unfinished).
    if (hasErrors(found.form)) return keep(found, { state: 'refused', problem: NEEDS_FIXING });
    // Marked before the request, so the list shows it on its way; this page's `inFlight` stops a
    // second tap (another tab's upload is caught by the id or the revision).
    const draft = { ...found, state: 'uploading' as const };
    await putDraft(draft);
    let saved: RecipeOut;
    try {
      saved =
        draft.kind === 'new'
          ? await api.create({ ...toRequest(draft.form), id: draft.id })
          : await api.replace(draft.recipeId!, {
              ...toRequest(draft.form),
              expected_revision: draft.baseRevision!,
            });
    } catch (error) {
      return await refused(draft, error, api);
    }
    return await afterSave(draft, saved, api);
  } finally {
    inFlight.delete(id);
  }
}

async function refused(draft: LocalDraft, error: unknown, api: UploadApi): Promise<UploadOutcome> {
  const { status, info, code } = apiError(error);
  if (status === undefined) return keep(draft, { state: 'unsent' }); // never reached the server
  if (status === 409 && code === 'id_taken') {
    // A first upload saved it and its answer was lost: the recipe under the draft's id is this one.
    let stored: RecipeOut;
    try {
      stored = await api.get(draft.id);
    } catch (lookup) {
      if (apiError(lookup).status === undefined) return keep(draft, { state: 'unsent' });
      return keep(draft, { state: 'refused', problem: { status, detail: info } });
    }
    if (alreadySaved(draft, stored)) return afterSave(draft, stored, api);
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
    if (alreadySaved(draft, current)) return afterSave(draft, current, api);
    return keep(draft, { state: 'conflict', problem: { status, detail: info } });
  }
  return keep(draft, { state: 'refused', problem: { status, detail: info ?? null } });
}

/**
 * The recipe is saved: the draft is deleted, unless it has photos, which go next. Each form step's
 * key is matched to the saved step in its place (the server keeps their order).
 */
async function afterSave(draft: LocalDraft, recipe: RecipeOut, api: UploadApi) {
  const photos = await listDraftPhotos(draft.id);
  if (photos.length === 0) {
    await deleteDraft(draft.id);
    return { kind: 'sent', recipe } as const;
  }
  const stepIds = Object.fromEntries(
    draft.form.steps.flatMap((step, index) => {
      const id = recipe.steps[index]?.id;
      return id === undefined ? [] : [[step.key, id]];
    }),
  );
  // Found saved already, it may have been given a photo elsewhere since: then the photo is sent for the
  // revision this draft knew (a new recipe's first is 1), which the server refuses, and the cook is told.
  const revision = knownPhoto(draft, recipe, undefined)
    ? recipe.revision
    : (draft.baseRevision ?? 1);
  const saved = { recipeId: recipe.id, title: recipe.title, revision, stepIds };
  const next = await keep(draft, { state: 'photos_pending', problem: null, saved });
  if (next.kind !== 'kept') return next;
  return sendPhotos(next.draft, saved, api, recipe);
}

/**
 * Send a saved draft's photos, one at a time, each deleted from the device once the server has it.
 * A photo the server refuses keeps its reason and is skipped; no answer stops, to retry later.
 * When none is left, the draft is deleted.
 */
async function sendPhotos(
  draft: LocalDraft,
  saved: NonNullable<LocalDraft['saved']>,
  api: UploadApi,
  recipe: RecipeOut | null,
): Promise<UploadOutcome> {
  let latest = recipe;
  let revision = saved.revision;
  let told = saved.toldPhoto;
  const known = (current: RecipeOut) => knownPhoto(draft, current, told);
  for (const photo of await listDraftPhotos(draft.id)) {
    if (photo.problem) continue;
    // Sent before, with no answer kept (the app closed, or the answer was lost): the server may
    // have it, and sending again would add it twice. The cook checks the recipe and chooses.
    if (photo.sending) {
      await putDraftPhoto({ ...photo, sending: false, problem: MAYBE_SENT });
      continue;
    }
    const stepId = photo.target.kind === 'step' ? saved.stepIds[photo.target.stepKey] : null;
    // Its step is no longer in the draft (its form was replaced by the server's, after a conflict):
    // kept, and listed, rather than put on another step or dropped.
    if (stepId === undefined) {
      await putDraftPhoto({ ...photo, problem: NO_STEP });
      continue;
    }
    await putDraftPhoto({ ...photo, sending: true });
    const file = new Blob([photo.bytes], { type: photo.type });
    try {
      latest =
        stepId === null
          ? await setRecipePhoto(saved.recipeId, file, revision, known, api)
          : await api.addStepPhoto(saved.recipeId, stepId, file, photo.caption);
      // Not past a photo the cook does not know of: a step's photo is added whatever the recipe's is.
      if (stepId === null || known(latest)) revision = latest.revision;
      await deleteDraftPhoto(photo.id);
    } catch (error) {
      if (unanswered(error)) {
        // Never reached the server, or the server is down behind its proxy: not sent, try later.
        await putDraftPhoto({ ...photo, sending: false });
        break;
      }
      const current = revisionConflict(error);
      const another = current !== null && !known(current);
      await putDraftPhoto({
        ...photo,
        sending: false,
        problem: another ? ANOTHER_PHOTO : photoProblem(error),
      });
      // Told of that photo now, the cook may replace it by trying again.
      if (another) told = current.photo_url ?? undefined;
      revision = current?.revision ?? revision;
    }
  }
  const left = await listDraftPhotos(draft.id);
  if (left.length === 0) {
    await deleteDraft(draft.id);
    return { kind: 'sent', recipe: latest ?? (await api.get(saved.recipeId)) };
  }
  return keep(draft, { state: 'photos_pending', saved: { ...saved, revision, toldPhoto: told } });
}

/**
 * Whether the cook knows of the photo the recipe has now: it has none, or the one it had when the
 * draft was started, or one set elsewhere that the cook was told of. Only such a one is replaced.
 */
const knownPhoto = (draft: LocalDraft, recipe: RecipeOut, told: string | undefined) =>
  recipe.photo_url === null ||
  recipe.photo_url === (draft.base?.photo_url ?? null) ||
  recipe.photo_url === told;

/**
 * Set the recipe's photo. A recipe that has moved on since (its text saved, or a tag of it renamed)
 * gets it at its revision now, once: a photo overwrites no text (#404). A photo the cook does not
 * know of is never replaced: that conflict is thrown on, for the cook to decide.
 */
async function setRecipePhoto(
  recipeId: string,
  file: Blob,
  revision: number,
  known: (current: RecipeOut) => boolean,
  api: UploadApi,
): Promise<RecipeOut> {
  try {
    return await api.putPhoto(recipeId, file, revision);
  } catch (error) {
    const current = revisionConflict(error);
    if (current === null || !known(current)) throw error;
    return await api.putPhoto(recipeId, file, current.revision);
  }
}

const MAYBE_SENT =
  'Its upload was cut off, so it may already be on the server: check the recipe, then try again or forget it.';
const ANOTHER_PHOTO =
  'The recipe has another photo now, perhaps this one from an earlier try. Try again to replace it with this one.';
const NO_STEP = 'Its step is no longer in this draft.';

/**
 * An error that says nothing about the photo: no answer, or one from a proxy or a server that is
 * down, busy or timing out. The photo is tried again later, never marked refused.
 */
function unanswered(error: unknown): boolean {
  const { status } = apiError(error);
  return status === undefined || status >= 500 || status === 408 || status === 429;
}

/** Clear the refusals of a draft's photos, to send them again (Try again). */
export async function retryPhotos(draftId: string): Promise<void> {
  for (const photo of await listDraftPhotos(draftId)) {
    if (photo.problem) await putDraftPhoto({ ...photo, problem: null });
  }
}

function photoProblem(error: unknown): string {
  if (revisionConflict(error) !== null) {
    return 'The recipe keeps being saved elsewhere, so this photo was not set. Try again.';
  }
  return photoErrorText('upload', error);
}

/** The server's recipe a draft in conflict met. */
export function conflictCurrent(draft: LocalDraft): RecipeOut | null {
  if (draft.state !== 'conflict') return null;
  return revisionConflict(draftRefusal(draft));
}
