import { useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { Link, useNavigate } from 'react-router';
import { deleteVariant, useListVariants } from '../api/generated/recipeasy';
import type { StaleOperationOut } from '../api/generated/recipeasy.schemas';
import { EditLink } from '../offline/OfflineParts';
import { useOffline } from '../offline/connection';
import { describeStale } from './changes';
import { isolated } from '../text';
import { useNames } from './useNames';

const STATUS_LABELS = { ok: null, needs_review: 'needs review', unreadable: 'cannot be read' };

/**
 * The base recipe and its variants, each with its status, to switch between; the current one is
 * marked. An unreadable variant (from a newer Recipeasy) is listed but cannot be opened, with why.
 */
export function VariantSwitcher({
  recipeId,
  currentVariantId,
}: {
  recipeId: string;
  currentVariantId?: string;
}) {
  const variants = useListVariants(recipeId);
  const listed = variants.data ?? [];
  return (
    <nav className="variant-switcher" aria-label="Base recipe and variants">
      <ul>
        <li>
          <Link
            to={`/recipes/${recipeId}`}
            aria-current={currentVariantId === undefined ? 'page' : undefined}
          >
            Base recipe
          </Link>
        </li>
        {listed.map((variant) => {
          const status = STATUS_LABELS[variant.status];
          if (variant.status === 'unreadable') {
            return (
              <li key={variant.id}>
                <span className="variant-disabled" aria-disabled="true">
                  {isolated(variant.name)} <span className="variant-status">({status})</span>
                </span>
                <span className="muted variant-reason">{variant.unreadable_reason}</span>
              </li>
            );
          }
          return (
            <li key={variant.id}>
              <Link
                to={`/recipes/${recipeId}/variants/${variant.id}`}
                aria-current={variant.id === currentVariantId ? 'page' : undefined}
              >
                <bdi>{variant.name}</bdi>
                {status && (
                  <>
                    {' '}
                    <span className="variant-status">({status})</span>
                  </>
                )}
              </Link>
            </li>
          );
        })}
        <li>
          <EditLink to={`/recipes/${recipeId}/variants/new`} className="new-variant">
            New variant
          </EditLink>
        </li>
      </ul>
      {variants.isError && (
        <p className="inline-error">Could not load the variants. Reload to try again.</p>
      )}
    </nav>
  );
}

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
    <section className="needs-review" aria-labelledby="needs-review-heading">
      <h2 id="needs-review-heading">Needs review</h2>
      <p>
        The base recipe has changed since this variant was saved, so{' '}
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
        <EditLink to={editPath} className="button-link">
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
      const { status, info } = (caught ?? {}) as { status?: number; info?: { detail?: unknown } };
      const detail = info?.detail;
      setError(
        status === 409 && typeof detail === 'string'
          ? `Could not delete it: ${detail.replace(/\.$/, '')}.`
          : 'Could not delete the variant. Check that the server is running, then try again.',
      );
      setDeleting(false);
    }
  };

  return (
    <section className="delete-variant" aria-label="Delete variant">
      <button type="button" className="danger" onClick={remove} disabled={deleting || offline}>
        {deleting ? 'Deleting…' : 'Delete variant'}
      </button>
      {error && (
        <p role="alert" className="inline-error">
          {error}
        </p>
      )}
    </section>
  );
}
