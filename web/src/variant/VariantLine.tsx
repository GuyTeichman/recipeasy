import { type ReactNode, useId, useState } from 'react';
import { Link } from 'react-router';
import { useGetDerivedTagGuide, useListVariants } from '../api/generated/recipeasy';
import type { DerivedTagsOut, VariantSummaryOut } from '../api/generated/recipeasy.schemas';
import { dietDifference } from '../diet/diet';
import { EditLink } from '../offline/OfflineParts';

const STATUS_LABELS = { ok: null, needs_review: 'needs review', unreadable: 'cannot be read' };

/**
 * One line saying which of a recipe's versions is shown and how many variants there are, opening in
 * place into the base and each variant to switch to. A recipe without variants has no line. An
 * unreadable variant (from a newer Recipeasy) is listed but cannot be opened, with why.
 */
export function VariantLine({
  recipeId,
  baseTitle,
  baseTags,
  current,
}: {
  recipeId: string;
  baseTitle: string;
  /** The base's own derived tags, which a variant's are compared to; null when not known. */
  baseTags: DerivedTagsOut | null;
  /** The variant shown; none for the base. */
  current?: { id: string; name: string };
}) {
  const [open, setOpen] = useState(false);
  const listId = useId();
  const variants = useListVariants(recipeId);
  const listed = Array.isArray(variants.data) ? variants.data : [];
  if (listed.length === 0 && current === undefined && !variants.isError) return null;
  return (
    <nav className="variant-line" aria-label="Base recipe and variants">
      <div className="variant-now">
        {current === undefined ? (
          <strong>Base recipe</strong>
        ) : (
          <span>
            <strong>
              <bdi>{current.name}</bdi>
            </strong>{' '}
            · a variant of{' '}
            <Link to={`/recipes/${recipeId}`} dir="auto">
              {baseTitle}
            </Link>
          </span>
        )}
        {listed.length > 0 && ' · '}
        {listed.length > 0 && (
          <button
            type="button"
            className="text-button"
            aria-expanded={open}
            aria-controls={open ? listId : undefined}
            onClick={() => setOpen(!open)}
          >
            {listed.length} {listed.length === 1 ? 'variant' : 'variants'}
            <span aria-hidden="true">{open ? ' ▴' : ' ▾'}</span>
          </button>
        )}
      </div>
      {variants.isError && (
        <p className="inline-error">Could not load the variants. Reload to try again.</p>
      )}
      {open && (
        <VariantRows
          id={listId}
          recipeId={recipeId}
          baseTags={baseTags}
          currentId={current?.id}
          variants={listed}
        />
      )}
    </nav>
  );
}

function VariantRows({
  id,
  recipeId,
  baseTags,
  currentId,
  variants,
}: {
  id: string;
  recipeId: string;
  baseTags: DerivedTagsOut | null;
  currentId: string | undefined;
  variants: readonly VariantSummaryOut[];
}) {
  const guide = useGetDerivedTagGuide({ query: { staleTime: 5 * 60_000 } }).data;
  const rows = variants.map((variant) => ({
    variant,
    ...(Array.isArray(guide?.tags)
      ? dietDifference(variant.derived_tags, baseTags, guide)
      : { gained: [], lost: [] }),
  }));
  return (
    <div id={id} className="variant-rows">
      <ul>
        <Row to={`/recipes/${recipeId}`} showing={currentId === undefined}>
          Base recipe
        </Row>
        {rows.map(({ variant, gained, lost }) => (
          <Row
            key={variant.id}
            to={
              variant.status === 'unreadable' ? null : `/recipes/${recipeId}/variants/${variant.id}`
            }
            showing={variant.id === currentId}
            status={STATUS_LABELS[variant.status]}
            detail={
              variant.status === 'unreadable'
                ? variant.unreadable_reason
                : [...gained, ...lost, changeCount(variant.change_count)]
                    .filter(Boolean)
                    .join(' · ')
            }
          >
            <bdi>{variant.name}</bdi>
          </Row>
        ))}
      </ul>
      {rows.some(({ gained }) => gained.length > 0) && (
        <p className="muted derived-note">Diet tags are with suitable products.</p>
      )}
      <EditLink to={`/recipes/${recipeId}/variants/new`} className="new-variant">
        New variant
      </EditLink>
    </div>
  );
}

/** "3 changes"; nothing for none, nor when the number is not known (an older copy kept offline). */
function changeCount(count: number | null | undefined): string | null {
  if (!count) return null;
  return `${count} ${count === 1 ? 'change' : 'changes'}`;
}

function Row({
  to,
  showing,
  status = null,
  detail = null,
  children,
}: {
  /** Null for one that cannot be opened. */
  to: string | null;
  showing: boolean;
  status?: string | null;
  detail?: string | null;
  children: ReactNode;
}) {
  const detailId = useId();
  const described = detail ? detailId : undefined;
  const name = (
    <>
      {children}
      {status && (
        <>
          {' '}
          <span className="variant-status">({status})</span>
        </>
      )}
    </>
  );
  return (
    <li className={showing ? 'showing' : undefined}>
      {showing ? (
        <span className="variant-row-name" aria-current="page" aria-describedby={described}>
          {name}
        </span>
      ) : to === null ? (
        <span className="variant-row-name muted" aria-disabled="true">
          {name}
        </span>
      ) : (
        <Link className="variant-row-name" to={to} aria-describedby={described}>
          {name}
        </Link>
      )}
      {showing && <span className="showing-badge">Showing</span>}
      {detail && (
        <span id={detailId} className="muted variant-detail">
          {detail}
        </span>
      )}
    </li>
  );
}
