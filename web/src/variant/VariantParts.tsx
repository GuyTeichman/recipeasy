import { useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { useNavigate } from 'react-router';
import { apiError, checkServer, describeError } from '../api/errors';
import { deleteVariant } from '../api/generated/recipeasy';
import type { StaleOperationOut } from '../api/generated/recipeasy.schemas';
import { EditLink } from '../offline/OfflineParts';
import { useOffline } from '../offline/connection';
import { describeStale } from './changes';
import { useNames } from './useNames';

/**
 * The "needs review" banner: each operation the base no longer lets apply, in plain words, with a
 * way to fix them in the editor. Derived diet and allergen tags stay hidden until then.
 */
export function NeedsReview({
  stale,
  editPath,
}: {
  stale: readonly StaleOperationOut[];
  editPath: string;
}) {
  const names = useNames();
  return (
    <section className="needs-review notice notice-warning" aria-labelledby="needs-review-heading">
      <h2 id="needs-review-heading">Needs review</h2>
      <p>
        The original recipe has changed since this variant was saved, so{' '}
        {stale.length === 1
          ? 'one of its changes no longer applies'
          : 'some of its changes no longer apply'}
        :
      </p>
      <ul>
        {stale.map((item) => (
          <li key={item.index}>{describeStale(item, names)}</li>
        ))}
      </ul>
      <p>
        <EditLink to={editPath} className="button">
          Fix in the editor
        </EditLink>
      </p>
    </section>
  );
}

/** Delete a variant after asking; a refusal (a recipe line uses it) is shown as the server says it. */
export function DeleteVariant({
  recipeId,
  variantId,
  name,
}: {
  recipeId: string;
  variantId: string;
  name: string;
}) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const [deleting, setDeleting] = useState(false);
  const offline = useOffline();

  const remove = async () => {
    if (!window.confirm(`Delete the variant “${name}”? This cannot be undone.`)) return;
    setDeleting(true);
    setError(null);
    try {
      await deleteVariant(recipeId, variantId);
      await queryClient.invalidateQueries();
      navigate(`/recipes/${recipeId}`);
    } catch (caught) {
      // Used by another recipe: the server names it.
      setError(
        apiError(caught).status === 409
          ? describeError(caught, { action: 'delete the variant', refused: 'delete it' })
          : checkServer('Could not delete the variant'),
      );
      setDeleting(false);
    }
  };

  return (
    <section className="delete-variant" aria-label="Delete variant">
      <button
        type="button"
        className="button danger"
        onClick={remove}
        disabled={deleting || offline}
      >
        {deleting ? 'Deleting…' : 'Delete variant'}
      </button>
      {error && (
        <p role="alert" className="notice notice-error">
          {error}
        </p>
      )}
    </section>
  );
}
