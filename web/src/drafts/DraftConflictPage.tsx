import { useQueryClient } from '@tanstack/react-query';
import { type ReactNode, useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router';
import { updateRecipe } from '../api/generated/recipeasy';
import { useOffline } from '../offline/connection';
import {
  changedFields,
  droppedPhotos,
  overwriteRequest,
  revisionConflict,
} from '../recipe-form/conflict';
import { ConflictView } from '../recipe-form/ConflictView';
import { draftFromRecipe } from '../recipe-form/draft';
import { useItemNames } from '../recipe-form/useItemNames';
import { onTopOf } from './start';
import { deleteDraft, DRAFT_FORMAT, getDraft, type LocalDraft, putDraft } from './store';
import { conflictCurrent, hasErrors } from './upload';

const KEEP_QUESTION = 'Keep the server’s version? This draft is deleted from this device.';

/**
 * /drafts/:draftId/conflict: an uploaded edit met a newer version of its recipe. The three
 * versions side by side, and the cook's choice; nothing is merged on its own.
 */
export function DraftConflictPage() {
  const { draftId = '' } = useParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const offline = useOffline();
  const [draft, setDraft] = useState<LocalDraft | null | undefined>(undefined);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ReactNode>(null);
  const { names, loading, failed: namesFailed } = useItemNames();

  useEffect(() => {
    let current = true;
    getDraft(draftId).then(
      (found) => current && setDraft(found ?? null),
      () => current && setDraft(null),
    );
    return () => {
      current = false;
    };
  }, [draftId]);

  if (draft === undefined) return <p role="status">Loading draft…</p>;
  const current = draft === null ? null : conflictCurrent(draft);
  if (draft === null || draft.format !== DRAFT_FORMAT || current === null || draft.base === null) {
    return (
      <>
        <h1>Nothing to compare</h1>
        <p>
          This draft has no conflict now. <Link to="/drafts">All drafts</Link>
        </p>
      </>
    );
  }
  if (loading) return <p role="status">Loading the comparison…</p>;
  const changes = changedFields(
    draftFromRecipe(draft.base),
    draft.form,
    draftFromRecipe(current),
    names,
  );

  const opened = async (recipeId: string) => {
    await queryClient.invalidateQueries();
    navigate(`/recipes/${recipeId}`);
  };

  return (
    <ConflictView
      title={`${current.title} changed since this draft began`}
      intro="It was saved on the server after you started this draft, so the draft was not uploaded. Compare the versions and choose what to keep."
      mineLabel="Your draft"
      changes={changes}
      namesFailed={namesFailed}
      busy={busy}
      error={error ?? (offline ? 'Saving yours over it needs the server.' : null)}
      onKeepServer={async () => {
        if (!window.confirm(KEEP_QUESTION)) return;
        await deleteDraft(draft.id);
        navigate('/drafts');
      }}
      onEditOnTop={async () => {
        await putDraft(
          onTopOf(
            draft,
            current,
            changes.filter((change) => change.mineChanged),
          ),
        );
        navigate(`/drafts/${draft.id}`);
      }}
      onUseMine={async () => {
        // It may have been changed since its upload was refused.
        if (hasErrors(draft.form)) {
          setError(
            <>
              Your draft has something to fix first.{' '}
              <Link to={`/drafts/${draft.id}`}>Open the draft</Link>
            </>,
          );
          return;
        }
        const photos = droppedPhotos(draft.form, current);
        if (
          photos > 0 &&
          !window.confirm(
            `Your draft leaves out steps the server's version has, with ${photos === 1 ? 'a photo' : `${photos} photos`}. Saving yours deletes ${photos === 1 ? 'it' : 'them'}. Save anyway?`,
          )
        ) {
          return;
        }
        setBusy(true);
        setError(null);
        try {
          const saved = await updateRecipe(current.id, overwriteRequest(draft.form, current));
          await deleteDraft(draft.id);
          await opened(saved.id);
        } catch (failure) {
          const newer = revisionConflict(failure);
          if (newer !== null) {
            // Saved yet again meanwhile: compare with that one.
            const next: LocalDraft = {
              ...draft,
              problem: {
                status: 409,
                detail: (failure as { info?: unknown }).info,
              },
              updatedAt: new Date().toISOString(),
            };
            await putDraft(next);
            setDraft(next);
          } else {
            const status = (failure as { status?: number }).status;
            setError(
              status === undefined
                ? 'Could not reach the server: the draft is kept.'
                : 'The server refused your version as it now stands. Edit on top of the server’s version instead.',
            );
          }
        } finally {
          setBusy(false);
        }
      }}
    />
  );
}
