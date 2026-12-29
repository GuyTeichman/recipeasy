import { useQueryClient } from '@tanstack/react-query';
import { useRef, useState } from 'react';
import { describeError } from '../api/errors';
import { getGetVariantQueryKey, keepOwnDetails, updateVariant } from '../api/generated/recipeasy';
import type { BaseChangeOut, VariantOut } from '../api/generated/recipeasy.schemas';
import { useCanWrite } from '../auth/session';
import { useOffline } from '../offline/connection';
import { plural } from '../text';
import {
  alsoGivenBack,
  DETAIL_LABELS,
  givenBack,
  isNone,
  type OwnDetail,
  ownValue,
} from './baseChanges';

type Action = 'keep' | 'give-back';

/** What giving back a yield takes with it, said beside its button: the cook's own, or their own none. */
const GOES_WITH: Partial<Record<OwnDetail, { some: string; none: string }>> = {
  main_yield: {
    some: 'Your other yields go back with it.',
    none: 'Your “no other yields” goes back with it: the original’s other yields apply again.',
  },
  extra_yields: {
    some: 'Your yield goes back with them.',
    none: 'Your “no yield” goes back with them: the original’s yield applies again.',
  },
};

const YIELDS: ReadonlySet<OwnDetail> = new Set(['main_yield', 'extra_yields']);

/**
 * The warning on a variant's page that its base changed a detail the variant set for itself (#287
 * Q4): each such detail opens to compare the variant's own value with the base's then and now, to
 * keep the variant's ("Keep mine": the server records the base's value now) or take the base's
 * ("Use the original's": the variant saved without its own). Nothing changes by itself.
 */
export function BaseChanged({
  recipeId,
  baseTitle,
  changes,
  variant,
  scaled,
  onAllResolved,
}: {
  recipeId: string;
  baseTitle: string;
  /** The view's `base_changes`, in its order; the banner is only shown when there are some. */
  changes: readonly BaseChangeOut[];
  /** The variant as stored, for its own values and to save it; undefined while it loads. */
  variant: VariantOut | undefined;
  /** Whether the page is scaled: the banner's yields are not, and it says so. */
  scaled: boolean;
  /** Called once the last detail is resolved and the banner goes: the page moves focus on. */
  onAllResolved: () => void;
}) {
  const queryClient = useQueryClient();
  const writable = useCanWrite();
  const offline = useOffline();
  const [busy, setBusy] = useState<{ detail: OwnDetail; action: Action } | null>(null);
  const [errors, setErrors] = useState<Partial<Record<OwnDetail, string>>>({});
  const heading = useRef<HTMLHeadingElement>(null);
  const details = useRef(new Map<OwnDetail, HTMLDetailsElement>());

  const act = async (detail: OwnDetail, action: Action) => {
    if (variant === undefined) return;
    const also = action === 'give-back' ? alsoGivenBack(variant.operations, detail) : null;
    const gone = also === null ? [detail] : [detail, also];
    // As listed when pressed: where focus goes next is worked out from what the cook saw.
    const order = changes.map((change) => change.field);
    setBusy({ detail, action });
    setErrors((current) => ({ ...current, [detail]: undefined }));
    try {
      const saved =
        action === 'keep'
          ? await keepOwnDetails(recipeId, variant.id, { details: [detail] })
          : // The stored patch less this detail; the source left out, so the server keeps it.
            await updateVariant(recipeId, variant.id, {
              name: variant.name,
              operations: givenBack(variant.operations, detail),
            });
      // What the server saved, at once: should the refetch fail, the next action still starts from it,
      // never from the copy this one changed.
      queryClient.setQueryData(getGetVariantQueryKey(recipeId, variant.id), saved);
    } catch (error) {
      const what = action === 'keep' ? 'keep yours' : 'use the original’s';
      setErrors((current) => ({ ...current, [detail]: describeError(error, { action: what }) }));
      setBusy(null);
      return;
    }
    await queryClient.invalidateQueries();
    setBusy(null);
    const left = order.filter((field) => !gone.includes(field));
    if (left.length === 0) return onAllResolved();
    const next = order.slice(order.indexOf(detail) + 1).find((field) => left.includes(field));
    const element = next === undefined ? undefined : details.current.get(next);
    if (element === undefined) return heading.current?.focus();
    element.open = true;
    element.querySelector('summary')?.focus();
  };

  if (changes.length === 0) return null;
  return (
    <section className="base-changed notice notice-warning" aria-labelledby="base-changed-heading">
      <h2 id="base-changed-heading" tabIndex={-1} ref={heading}>
        <bdi>{baseTitle}</bdi> changed {plural(changes.length, 'detail')} you set for this variant
      </h2>
      <p>
        Your own versions are still shown. Check each one.
        {scaled &&
          changes.some((change) => YIELDS.has(change.field)) &&
          ' Yields here are unscaled.'}
      </p>
      {changes.map((change, index) => {
        const field = change.field;
        // What else of the cook's own goes back with it, its own none included.
        const also = variant === undefined ? null : alsoGivenBack(variant.operations, field);
        const alsoOwn =
          also === null || variant === undefined ? undefined : ownValue(variant.operations, also);
        const goesWith =
          alsoOwn === undefined ? undefined : GOES_WITH[field]?.[isNone(alsoOwn) ? 'none' : 'some'];
        const error = errors[field];
        const mine = busy?.detail === field ? busy.action : null;
        return (
          <details
            key={field}
            open={index === 0 || undefined}
            ref={(element) => {
              if (element === null) details.current.delete(field);
              else details.current.set(field, element);
            }}
          >
            <summary>{DETAIL_LABELS[field]}</summary>
            <dl className="base-compare">
              <dt>Yours</dt>
              <Value field={field} lines={change.own_shown} />
              <dt>Original then</dt>
              <Value field={field} lines={change.then_shown} />
              <dt>Original now</dt>
              <Value field={field} lines={change.now_shown} />
            </dl>
            {writable && (
              <>
                <div className="base-changed-actions">
                  <button
                    type="button"
                    className="button primary"
                    disabled={busy !== null || offline || variant === undefined}
                    onClick={() => void act(field, 'keep')}
                  >
                    {mine === 'keep' ? 'Keeping…' : 'Keep mine'}
                  </button>
                  <button
                    type="button"
                    className="button"
                    disabled={busy !== null || offline || variant === undefined}
                    onClick={() => void act(field, 'give-back')}
                  >
                    {mine === 'give-back' ? 'Saving…' : 'Use the original’s'}
                  </button>
                </div>
                {goesWith && <p className="base-changed-note">{goesWith}</p>}
                {offline && <p className="base-changed-note">Needs a connection.</p>}
              </>
            )}
            {error && (
              <p role="alert" className="notice notice-error">
                {error}
              </p>
            )}
          </details>
        );
      })}
    </section>
  );
}

/**
 * One side of the comparison, as the server words it for the page (`own_shown`, …): a text as it is,
 * a list for extra yields, "None" for none.
 */
function Value({ field, lines }: { field: OwnDetail; lines: readonly string[] }) {
  if (lines.length === 0) return <dd className="muted">None</dd>;
  if (field === 'extra_yields') {
    return (
      <dd>
        <ul>
          {lines.map((line, index) => (
            <li key={index} dir="auto">
              {line}
            </li>
          ))}
        </ul>
      </dd>
    );
  }
  return <dd dir="auto">{lines[0]}</dd>;
}
