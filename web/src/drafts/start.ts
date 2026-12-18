/** Starting and reshaping drafts (#106): the steps the pages share, on top of the store. */
import { useEffect, useState } from 'react';
import type { RecipeOut } from '../api/generated/recipeasy.schemas';
import type { FieldChange } from '../recipe-form/conflict';
import { draftFromRecipe, emptyDraft, type RecipeDraft, toRequest } from '../recipe-form/draft';
import {
  draftOfRecipe,
  freshDraft,
  listDrafts,
  type LocalDraft,
  newDraftId,
  putDraft,
  useDraftsVersion,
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
 * The draft of an edit of `recipe`: the one the device already has (one recipe, one draft), else a
 * new one starting from `form` (the recipe as stored, unless typed already). `revision` is the one
 * the edit started from; the upload expects it.
 */
export async function startEditDraft(
  recipe: RecipeOut,
  { form, revision }: { form?: RecipeDraft; revision?: number } = {},
): Promise<string> {
  const existing = await draftOfRecipe(recipe.id);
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

/** Whether a new recipe's draft holds nothing typed yet. */
export function isBlank(form: RecipeDraft): boolean {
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

/** Every draft on the device, kept current; undefined while first read. */
export function useDrafts(): LocalDraft[] | undefined {
  const version = useDraftsVersion();
  const [drafts, setDrafts] = useState<{ version: number; list: LocalDraft[] }>();
  useEffect(() => {
    let current = true;
    listDrafts().then(
      (list) => current && setDrafts({ version, list }),
      () => current && setDrafts({ version, list: [] }),
    );
    return () => {
      current = false;
    };
  }, [version]);
  return drafts?.list;
}
