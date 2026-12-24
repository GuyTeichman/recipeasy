import { useQueryClient } from '@tanstack/react-query';
import { useId, useState } from 'react';
import { useNavigate } from 'react-router';
import { apiError, checkServer, describeError } from '../api/errors';
import {
  deleteRecipe,
  getGetRecipeDeletionQueryOptions,
  useGetRecipeDeletion,
} from '../api/generated/recipeasy';
import type { DeletedNotice } from '../pages/RecipeListPage';
import { useOffline } from '../offline/connection';
import { stopped } from '../text';
import { deletionQuestion } from './deletion';

/**
 * Delete a recipe after asking, naming what goes with it as the server lists it just before the
 * question. Off while the server would refuse (a variant, or a recipe using it), with its reason.
 */
export function DeleteRecipe({
  recipeId,
  title,
  draftKept,
  allowLeaving,
}: {
  recipeId: string;
  title: string;
  /** Whether this device has a local draft of it, which stays. */
  draftKept: boolean;
  /** Called just before leaving, so the form's unsaved changes are not asked about. */
  allowLeaving: () => void;
}) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const offline = useOffline();
  const refusal = useGetRecipeDeletion(recipeId).data?.refusal ?? null;
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const hintId = useId();

  /** Ask, then delete; false when the cook said no. */
  const remove = async (): Promise<boolean> => {
    // Read afresh: a photo or a variant may have been added since the page opened.
    const found = await queryClient.fetchQuery({
      ...getGetRecipeDeletionQueryOptions(recipeId),
      staleTime: 0,
    });
    // Its reason shows under the button, which is off now.
    if (found.refusal !== null) return false;
    if (!window.confirm(deletionQuestion(title, found, draftKept))) return false;
    // Only what was just listed: the server refuses if the recipe has changed since.
    await deleteRecipe(recipeId, { expected_revision: found.revision });
    return true;
  };

  const onDelete = async () => {
    setBusy(true);
    setError(null);
    try {
      if (!(await remove())) return setBusy(false);
    } catch (caught) {
      const { code, status } = apiError(caught);
      setError(
        code === 'revision_changed'
          ? 'Not deleted: the recipe was changed just now. Look at it again before deleting it.'
          : status === 404
            ? 'This recipe is already deleted.'
            : status === 409
              ? describeError(caught, { action: 'delete the recipe', refused: 'delete it' })
              : checkServer('Could not delete the recipe'),
      );
      return setBusy(false);
    }
    // The lists on screen next are read again first, so none still shows it.
    await queryClient.invalidateQueries();
    allowLeaving();
    const state: DeletedNotice = { deleted: title };
    void navigate('/', { state });
  };

  const hint = offline
    ? 'Needs a connection.'
    : refusal !== null
      ? `It can’t be deleted now: ${stopped(refusal)}`
      : null;
  return (
    <section className="delete-variant" aria-label="Delete recipe">
      <button
        type="button"
        className="danger"
        onClick={() => void onDelete()}
        disabled={busy || offline || refusal !== null}
        aria-describedby={hint === null ? undefined : hintId}
      >
        {busy ? 'Deleting…' : 'Delete recipe'}
      </button>
      <p id={hintId} role="status" className="field-hint">
        {hint}
      </p>
      {error && (
        <p role="alert" className="inline-error">
          {error}
        </p>
      )}
    </section>
  );
}
