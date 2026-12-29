import { useQueryClient } from '@tanstack/react-query';
import { useRef, useState } from 'react';
import { describeError } from '../api/errors';
import { keepOwnDetails, updateVariant } from '../api/generated/recipeasy';
import type { BaseChangeOut, VariantOut } from '../api/generated/recipeasy.schemas';
import { useCanWrite } from '../auth/session';
import { useOffline } from '../offline/connection';
import { plural } from '../text';
import {
  alsoGivenBack,
  DETAIL_LABELS,
  type DetailValue,
  detailTexts,
  givenBack,
  type OwnDetail,
  ownValue,
} from './baseChanges';

type Action = 'keep' | 'give-back';

/** What giving back a yield takes with it, said beside its button. */
const GOES_WITH: Partial<Record<OwnDetail, string>> = {
  main_yield: 'Your other yields go back with it.',
  extra_yields: 'Your yield goes back with them.',
};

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
  onAllResolved,
}: {
  recipeId: string;
  baseTitle: string;
  /** The view's `base_changes`, in its order; the banner is only shown when there are some. */
  changes: readonly BaseChangeOut[];
  /** The variant as stored, for its own values and to save it; undefined while it loads. */
  variant: VariantOut | undefined;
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
      if (action === 'keep') {
        await keepOwnDetails(recipeId, variant.id, { details: [detail] });
      } else {
        // The stored patch less this detail; the source left out, so the server keeps it.
        await updateVariant(recipeId, variant.id, {
          name: variant.name,
          operations: givenBack(variant.operations, detail),
        });
      }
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
      <p>Your own versions are still shown. Check each one.</p>
      {changes.map((change, index) => {
        const field = change.field;
        const own = variant === undefined ? undefined : ownValue(variant.operations, field);
        // Said only when something of the cook's own goes too: no own extra yields, nothing to say.
        const also = variant === undefined ? null : alsoGivenBack(variant.operations, field);
        const goesWith =
          variant !== undefined &&
          also !== null &&
          detailTexts(ownValue(variant.operations, also)).length > 0
            ? GOES_WITH[field]
            : undefined;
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
              <Value field={field} value={own} loading={variant === undefined} />
              <dt>Original then</dt>
              <Value field={field} value={change.base_then} />
              <dt>Original now</dt>
              <Value field={field} value={change.base_now} />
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

/** One side of the comparison: a text as it is, a list for extra yields, "None" for none. */
function Value({
  field,
  value,
  loading = false,
}: {
  field: OwnDetail;
  value: DetailValue | undefined;
  loading?: boolean;
}) {
  if (loading) return <dd className="muted">Loading…</dd>;
  const texts = detailTexts(value);
  if (texts.length === 0) return <dd className="muted">None</dd>;
  if (field === 'extra_yields') {
    return (
      <dd>
        <ul>
          {texts.map((text, index) => (
            <li key={index} dir="auto">
              {text}
            </li>
          ))}
        </ul>
      </dd>
    );
  }
  return <dd dir="auto">{texts[0]}</dd>;
}
