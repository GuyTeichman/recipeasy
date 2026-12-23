/** Starting and reshaping drafts (#106): the steps the pages share, on top of the store. */
import { useEffect, useState } from 'react';
import type { RecipeOut } from '../api/generated/recipeasy.schemas';
import type { FieldChange } from '../recipe-form/conflict';
import { draftFromRecipe, emptyDraft, type RecipeDraft, toRequest } from '../recipe-form/draft';
import { RECIPE_FIELDS, RECIPE_PATHS } from '../recipe-form/fields';
import {
  type DraftPhoto,
  draftOfRecipe,
  freshDraft,
  listDraftPhotos,
  listDrafts,
  type LocalDraft,
  newDraftId,
  putDraft,
  useDraftsVersion,
  usePhotosVersion,
} from './store';

/** Store a new recipe's draft, blank or as typed so far; returns its id. */
export async function startNewDraft(form: RecipeDraft = emptyDraft()): Promise<string> {
  const id = newDraftId();
  await putDraft(
    freshDraft({ id, kind: 'new', recipeId: null, baseRevision: null, base: null, form }),
  );
  return id;
}

/**
 * The draft of an edit of `recipe`. Opening one reopens the draft the device already has of it.
 * Keeping a `form` already typed always makes a new one: the device's other draft is left as it is,
 * never replaced, and the upload of either expects its own revision, so neither overwrites the
 * other unseen. `revision` is the one the edit started from.
 */
export async function startEditDraft(
  recipe: RecipeOut,
  { form, revision }: { form?: RecipeDraft; revision?: number } = {},
): Promise<string> {
  const existing = form === undefined ? await draftOfRecipe(recipe.id) : undefined;
  if (existing !== undefined) return existing.id;
  const id = newDraftId();
  await putDraft(
    freshDraft({
      id,
      kind: 'edit',
      recipeId: recipe.id,
      baseRevision: revision ?? recipe.revision,
      base: recipe,
      form: form ?? draftFromRecipe(recipe),
    }),
  );
  return id;
}

/**
 * Whether a new recipe's draft holds nothing typed yet. Its fields are looked at as typed: a request
 * has the same nothing for a number it cannot read ("abt 20") as for an empty field.
 */
export function isBlank(form: RecipeDraft): boolean {
  if (RECIPE_PATHS.some((path) => form[RECIPE_FIELDS[path].prop].trim() !== '')) return false;
  return JSON.stringify(toRequest(form)) === JSON.stringify(toRequest(emptyDraft()));
}

/** An edit draft whose recipe is gone, turned into a new recipe: its lines and steps lose their ids. */
export function asNewRecipe(draft: LocalDraft): LocalDraft {
  return {
    ...draft,
    kind: 'new',
    recipeId: null,
    base: null,
    baseRevision: null,
    yours: undefined,
    form: {
      ...draft.form,
      lines: draft.form.lines.map(({ id: _id, ...line }) => line),
      steps: draft.form.steps.map(({ id: _id, ...step }) => step),
    },
    state: 'unsent',
    problem: null,
    updatedAt: new Date().toISOString(),
  };
}

/** A conflicted draft reopened on the server's version, its own changes listed to copy in. */
export function onTopOf(draft: LocalDraft, current: RecipeOut, yours: FieldChange[]): LocalDraft {
  return {
    ...draft,
    base: current,
    baseRevision: current.revision,
    form: draftFromRecipe(current),
    yours,
    state: 'unsent',
    problem: null,
    updatedAt: new Date().toISOString(),
  };
}

/** A draft's photos, kept current; undefined while first read (or if they cannot be read). */
export function useDraftPhotos(draftId: string): DraftPhoto[] | undefined {
  const version = usePhotosVersion();
  const [photos, setPhotos] = useState<{ version: number; list: DraftPhoto[] }>();
  useEffect(() => {
    let current = true;
    listDraftPhotos(draftId).then(
      (list) => current && setPhotos({ version, list }),
      () => undefined,
    );
    return () => {
      current = false;
    };
  }, [draftId, version]);
  return photos?.list;
}

/**
 * Every draft on the device, kept current; undefined while first read, and null when the device's
 * storage cannot be read (never an empty list: that would say drafts that may exist are gone).
 */
export function useDrafts(): LocalDraft[] | null | undefined {
  const version = useDraftsVersion();
  const [drafts, setDrafts] = useState<{ version: number; list: LocalDraft[] | null }>();
  useEffect(() => {
    let current = true;
    listDrafts().then(
      (list) => current && setDrafts({ version, list }),
      () => current && setDrafts({ version, list: null }),
    );
    return () => {
      current = false;
    };
  }, [version]);
  return drafts?.list;
}
