import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useId, useRef, useState } from 'react';
import { useNavigate } from 'react-router';
import { apiError, checkServer, describeError } from '../api/errors';
import {
  deleteRecipe,
  getGetRecipeDeletionQueryOptions,
  getGetRecipeQueryKey,
  getRecipeDeletion,
  useGetRecipeDeletion,
} from '../api/generated/recipeasy';
import { sayLate } from '../lateNotice';
import type { DeletedNotice } from '../pages/RecipeListPage';
import { useOffline } from '../offline/connection';
import { isolated, stopped } from '../text';
import { deletionQuestion } from './deletion';

/**
 * How a delete whose answer did not come (or was a failure of the server's, which can follow the
 * delete itself) ended: null if the recipe is gone, else what to tell the cook. Asked of an address
 * the offline copy never answers for.
 */
async function withoutAnswer(recipeId: string): Promise<string | null> {
  try {
    await getRecipeDeletion(recipeId);
    return checkServer('The server did not confirm the delete, and the recipe is still there');
  } catch (error) {
    if (apiError(error).status === 404) return null;
    return 'The server did not answer, so the recipe may already be deleted. Look for it in Recipes before trying again.';
  }
}

/** Delete, only what was asked about; null once the recipe is gone, else why it is not. */
async function sendDelete(recipeId: string, fingerprint: string): Promise<string | null> {
  try {
    await deleteRecipe(recipeId, { expected_fingerprint: fingerprint });
    return null;
  } catch (caught) {
    const { code, status } = apiError(caught);
    if (status === 404) return null;
    if (status === undefined || status >= 500) return withoutAnswer(recipeId);
    if (code === 'deletion_changed') {
      return 'Not deleted: what goes with the recipe changed just now. Delete it again to see what.';
    }
    return describeError(caught, { action: 'delete the recipe', refused: 'delete it' });
  }
}

/**
 * Delete a recipe after asking, naming what goes with it as the server lists it just before the
 * question. Off while the server would refuse (a variant, or a recipe using it), with its reason.
 */
export function DeleteRecipe({
  recipeId,
  title,
  shownRevision,
  draftKept,
  allowLeaving,
  onChanged,
}: {
  recipeId: string;
  title: string;
  /** The revision the form shows, asked at the click: only that one is deleted. */
  shownRevision: () => number;
  /** Whether this device has a local draft of it, which stays. */
  draftKept: boolean;
  /** Called just before leaving, so the form's unsaved changes are not asked about. */
  allowLeaving: () => void;
  /** The recipe was saved elsewhere since the form opened: show it as it is now, and say so. */
  onChanged: () => Promise<void>;
}) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const offline = useOffline();
  const refusal = useGetRecipeDeletion(recipeId).data?.refusal ?? null;
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<'checking' | 'deleting' | null>(null);
  const hintId = useId();
  const hint = useRef<HTMLParagraphElement>(null);

  /** Drop what is cached of the recipe, so Back finds it gone; a page still showing it reads it again. */
  const forget = () => {
    const path = getGetRecipeQueryKey(recipeId)[0];
    queryClient.removeQueries({
      type: 'inactive',
      predicate: ({ queryKey: [key] }) =>
        typeof key === 'string' && (key === path || key.startsWith(`${path}/`)),
    });
  };

  // Whether the cook is still on this page: once not, nothing is asked, and nothing moves them.
  const here = useRef(true);
  const deleted = useRef(false);
  const sent = useRef(false);
  useEffect(() => {
    here.current = true;
    return () => {
      here.current = false;
      // Not before the page is left, or its form would go while it is still shown.
      if (deleted.current) forget();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once: the recipe of a page never changes
  }, []);

  /** Ask, then delete; what went wrong, if anything did. */
  const remove = async (): Promise<string | null> => {
    let found;
    try {
      // Read afresh: a photo or a variant may have been added since the page opened.
      found = await queryClient.fetchQuery({
        ...getGetRecipeDeletionQueryOptions(recipeId),
        staleTime: 0,
      });
    } catch (caught) {
      return apiError(caught).status === 404
        ? 'This recipe is already deleted.'
        : checkServer('Not deleted: could not read what goes with the recipe');
    }
    if (!here.current) return null;
    // Its reason shows under the button, which is off now.
    if (found.refusal !== null) {
      hint.current?.focus();
      return null;
    }
    if (found.revision !== shownRevision()) {
      try {
        await onChanged();
        return null;
      } catch {
        return checkServer('Not deleted: the recipe has changed, and could not be read again');
      }
    }
    if (!window.confirm(deletionQuestion(title, found, draftKept))) return null;
    setBusy('deleting');
    sent.current = true;
    const failed = await sendDelete(recipeId, found.fingerprint);
    if (failed === null) await finish();
    return failed;
  };

  const finish = async () => {
    deleted.current = true;
    if (!here.current) forget();
    // The lists on screen next are read again first, so none still shows it.
    await queryClient.invalidateQueries();
    if (!here.current) return sayLate(`Deleted ${isolated(title)}.`);
    allowLeaving();
    const state: DeletedNotice = { deleted: title };
    // In place of the form, which Back must not open again.
    void navigate('/', { state, replace: true });
  };

  const onDelete = async () => {
    // Not `disabled` while busy: that would take the keyboard focus away from the button.
    if (busy !== null) return;
    setBusy('checking');
    sent.current = false;
    setError(null);
    const failed = await remove();
    if (deleted.current) return;
    if (!here.current) {
      // Left before the question: nothing was asked for in the end, so there is nothing to say.
      if (failed !== null && sent.current) sayLate(`${isolated(title)}: ${failed}`);
      return;
    }
    setError(failed);
    setBusy(null);
  };

  const why = offline
    ? 'Needs a connection.'
    : refusal !== null
      ? `It can’t be deleted now: ${stopped(refusal)}`
      : null;
  return (
    <section className="delete-variant" aria-label="Delete recipe">
      <button
        type="button"
        className="button danger"
        onClick={() => void onDelete()}
        disabled={offline || refusal !== null}
        aria-disabled={busy !== null || undefined}
        aria-describedby={why === null ? undefined : hintId}
      >
        {busy === 'checking' ? 'Checking…' : busy === 'deleting' ? 'Deleting…' : 'Delete recipe'}
      </button>
      <p id={hintId} role="status" className="field-hint" tabIndex={-1} ref={hint}>
        {why}
      </p>
      {error && (
        <p role="alert" className="notice notice-error">
          {error}
        </p>
      )}
    </section>
  );
}
