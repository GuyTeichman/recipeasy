import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { Link } from 'react-router';
import {
  addStepPhoto,
  createRecipe,
  getRecipe,
  putRecipePhoto,
  updateRecipe,
} from '../api/generated/recipeasy';
import { useOffline } from '../offline/connection';
import { asNewRecipe, useDraftPhotos, useDrafts } from './start';
import { deleteDraft, DRAFT_FORMAT, type LocalDraft, putDraft } from './store';
import {
  draftRefusal,
  isUploading,
  needsFixing,
  retryPhotos,
  type UploadApi,
  uploadDraft,
} from './upload';
import { isolated } from '../text';

const API: UploadApi = {
  create: (body) => createRecipe(body),
  replace: (recipeId, body) => updateRecipe(recipeId, body),
  get: (recipeId) => getRecipe(recipeId),
  putPhoto: (recipeId, file, revision) =>
    putRecipePhoto(recipeId, { file }, { expected_revision: revision }),
  addStepPhoto: (recipeId, stepId, file, caption) =>
    addStepPhoto(recipeId, stepId, { file, caption }),
};

const FORGET_PHOTOS_QUESTION =
  'Forget the photos not uploaded? The recipe is saved; they are deleted from this device.';

const DISCARD_QUESTION = 'Discard this draft? It is deleted from this device, and not uploaded.';

// A newer version's draft may hold its form otherwise, or not at all.
const titleOf = (draft: LocalDraft) => draft.form?.title?.trim() || 'Untitled recipe';

/** What a draft is and where it stands, in words. */
function stateText(draft: LocalDraft): string {
  switch (draft.state) {
    case 'unsent':
      return 'Not uploaded yet.';
    case 'uploading':
      return isUploading(draft.id)
        ? 'Uploading…'
        : 'An upload was cut off: upload it again (it cannot be saved twice).';
    case 'photos_pending':
      return 'Saved, but some photos are not uploaded yet.';
    case 'conflict':
      return 'The recipe was saved elsewhere since this edit began: compare and choose what to keep.';
    case 'refused':
      if (needsFixing(draft))
        return 'Not uploaded: open it to see what to fix, then upload it again.';
      if (draft.problem?.status === 404) return 'Its recipe has been deleted from the server.';
      if (draft.problem?.status === 422)
        return 'The server refused it: open it to see what to fix, then upload again.';
      return `The server refused it${reason(draft)}.`;
  }
}

function reason(draft: LocalDraft): string {
  const detail = draftRefusal(draft)?.detail ?? null;
  return detail !== null ? `: ${detail}` : '';
}

const when = (iso: string) =>
  new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });

/**
 * /drafts: the recipe drafts kept on this device, each with where it stands. Nothing is uploaded on
 * its own: each draft has its own Upload button, enabled while the server answers.
 */
export function DraftsPage() {
  const drafts = useDrafts();
  const offline = useOffline();
  const queryClient = useQueryClient();
  const [uploaded, setUploaded] = useState<{ id: string; title: string } | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [persisted, setPersisted] = useState(true);

  useEffect(() => {
    let current = true;
    void navigator.storage
      ?.persisted?.()
      .then((kept) => current && setPersisted(kept))
      .catch(() => undefined);
    return () => {
      current = false;
    };
  }, []);

  const upload = async (draft: LocalDraft) => {
    setUploaded(null);
    setFailed(null);
    const outcome = await uploadDraft(draft.id, API);
    if (outcome.kind === 'sent') {
      await queryClient.invalidateQueries();
      setUploaded({ id: outcome.recipe.id, title: outcome.recipe.title });
    } else if (outcome.kind === 'kept' && outcome.draft.state === 'unsent') {
      setFailed('Could not reach the server: the draft is kept. Try again when it answers.');
    }
  };

  const discard = async (draft: LocalDraft) => {
    const question = draft.state === 'photos_pending' ? FORGET_PHOTOS_QUESTION : DISCARD_QUESTION;
    if (window.confirm(question)) await deleteDraft(draft.id);
  };

  return (
    <>
      <h1>Drafts on this device</h1>
      <p className="muted">
        Recipes written or edited here while the server was out of reach. They are not saved to the
        server until you upload them.
      </p>
      {!persisted && drafts != null && drafts.length > 0 && (
        <p className="offline-lock-note notice notice-info">
          This browser may clear drafts when the device runs low on storage: upload them when you
          can.
        </p>
      )}
      {offline && drafts != null && drafts.length > 0 && (
        <p className="offline-lock-note notice notice-info" role="status">
          The server is out of reach: drafts can be opened and edited, and uploaded once it answers.
        </p>
      )}
      <p role="status" className="live-status">
        {uploaded && (
          <>
            Uploaded:{' '}
            <Link to={`/recipes/${uploaded.id}`} dir="auto">
              {uploaded.title}
            </Link>
          </>
        )}
      </p>
      {failed !== null && (
        <p role="alert" className="notice notice-error">
          {failed}
        </p>
      )}
      {drafts === undefined ? (
        <p role="status">Loading drafts…</p>
      ) : drafts === null ? (
        <p role="alert" className="notice notice-error">
          Could not read the drafts on this device. They are not deleted: reload the page to try
          again.
        </p>
      ) : drafts.length === 0 ? (
        <p>No drafts on this device.</p>
      ) : (
        <ul className="draft-list">
          {drafts.map((draft) => (
            <DraftItem
              key={draft.id}
              draft={draft}
              offline={offline}
              onUpload={() => void upload(draft)}
              onDiscard={() => void discard(draft)}
            />
          ))}
        </ul>
      )}
    </>
  );
}

function DraftItem({
  draft,
  offline,
  onUpload,
  onDiscard,
}: {
  draft: LocalDraft;
  offline: boolean;
  onUpload: () => void;
  onDiscard: () => void;
}) {
  const readable = draft.format === DRAFT_FORMAT;
  const gone = draft.state === 'refused' && draft.problem?.status === 404;
  const title = titleOf(draft);
  if (readable && draft.state === 'photos_pending' && draft.saved !== undefined) {
    return (
      <PhotosItem
        draft={draft}
        saved={draft.saved}
        offline={offline}
        onUpload={onUpload}
        onDiscard={onDiscard}
      />
    );
  }
  return (
    <li className={`draft-item draft-${draft.state}`}>
      <h2 dir="auto">{readable ? <Link to={`/drafts/${draft.id}`}>{title}</Link> : title}</h2>
      {/* Missing from a newer version's draft, perhaps. */}
      {draft.kind && draft.updatedAt && (
        <p className="muted">
          {draft.kind === 'new'
            ? 'New recipe'
            : `Edit of ${isolated(draft.base?.title ?? 'a recipe')}`}{' '}
          · changed {when(draft.updatedAt)}
        </p>
      )}
      <p>
        {readable
          ? stateText(draft)
          : 'Kept by a newer version of the app: update the app to open or upload it.'}
      </p>
      {readable && (
        <div className="draft-actions">
          {draft.state === 'conflict' ? (
            <Link to={`/drafts/${draft.id}/conflict`} className="button primary">
              Compare
            </Link>
          ) : gone ? (
            <button
              type="button"
              className="button primary"
              onClick={() => void putDraft(asNewRecipe(draft))}
            >
              Keep it as a new recipe
            </button>
          ) : (
            <button
              type="button"
              className="button primary"
              disabled={offline || isUploading(draft.id)}
              onClick={onUpload}
              aria-label={`Upload ${title}`}
            >
              {isUploading(draft.id) ? 'Uploading…' : 'Upload'}
            </button>
          )}
          <Link to={`/drafts/${draft.id}`} className="button" aria-label={`Open ${title}`}>
            Open
          </Link>
          <button
            className="button"
            type="button"
            onClick={onDiscard}
            aria-label={`Discard ${title}`}
          >
            Discard
          </button>
        </div>
      )}
      {offline && readable && !gone && draft.state !== 'conflict' && (
        <p className="muted hint">Upload needs the server.</p>
      )}
    </li>
  );
}

/** A saved draft whose photos are not all on the server yet. */
function PhotosItem({
  draft,
  saved,
  offline,
  onUpload,
  onDiscard,
}: {
  draft: LocalDraft;
  saved: NonNullable<LocalDraft['saved']>;
  offline: boolean;
  onUpload: () => void;
  onDiscard: () => void;
}) {
  const photos = useDraftPhotos(draft.id) ?? [];
  const refused = photos.filter((photo) => photo.problem);
  const waiting = photos.length - refused.length;
  const stepNumber = new Map(draft.form.steps.map((step, index) => [step.key, index + 1]));
  const where = (photo: (typeof photos)[number]) =>
    photo.target.kind === 'recipe'
      ? 'The recipe photo'
      : `A photo of step ${stepNumber.get(photo.target.stepKey) ?? '?'}`;
  return (
    <li className="draft-item draft-photos_pending">
      <h2>
        <Link to={`/recipes/${saved.recipeId}`} dir="auto">
          {saved.title}
        </Link>
      </h2>
      <p>
        Saved to the server.{' '}
        {waiting > 0 &&
          `${waiting === 1 ? 'A photo is' : `${waiting} photos are`} not uploaded yet. `}
        {refused.length > 0 &&
          `The server refused ${refused.length === 1 ? 'a photo' : `${refused.length} photos`}.`}
      </p>
      {refused.length > 0 && (
        <ul className="draft-photo-problems">
          {refused.map((photo) => (
            <li key={photo.id}>
              {where(photo)}: {photo.problem}
            </li>
          ))}
        </ul>
      )}
      <div className="draft-actions">
        {waiting > 0 && (
          <button
            type="button"
            className="button primary"
            disabled={offline || isUploading(draft.id)}
            onClick={onUpload}
            aria-label={`Upload the photos of ${saved.title}`}
          >
            {isUploading(draft.id) ? 'Uploading…' : 'Upload the photos'}
          </button>
        )}
        {refused.length > 0 && (
          <button
            className="button"
            type="button"
            disabled={offline || isUploading(draft.id)}
            onClick={() => void retryPhotos(draft.id).then(onUpload)}
            aria-label={`Try the refused photos of ${saved.title} again`}
          >
            Try again
          </button>
        )}
        <button
          className="button"
          type="button"
          onClick={onDiscard}
          aria-label={`Forget the photos of ${saved.title}`}
        >
          {waiting > 0 ? 'Forget them' : 'Done'}
        </button>
      </div>
    </li>
  );
}
