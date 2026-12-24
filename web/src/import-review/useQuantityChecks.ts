import { useEffect, useState } from 'react';
import { checkQuantities } from '../api/generated/recipeasy';
import type { QuantityCheckIn, QuantityHintOut } from '../api/generated/recipeasy.schemas';
import type { RecipeDraft } from '../recipe-form/draft';
import {
  CHECK_DELAY_MS,
  checkRequest,
  type CheckState,
  checkSummary,
  currentLines,
  dismissKey,
  openHints,
  uncheckedSummary,
  unweighedLines,
} from './quantityChecks';

export interface QuantityChecks {
  /** Amounts to look at again, less those the cook said look right. */
  hints: QuantityHintOut[];
  /** The keys of lines whose amount has no weight to check. */
  unweighed: string[];
  summary: ReturnType<typeof checkSummary>;
  /** Of the summary, only the amounts that were not checked. */
  unchecked: string | null;
  dismiss: (hint: QuantityHintOut) => void;
  /** Whether the cook said that a hint on this line looks right. */
  dismissed: (lineKey: string) => boolean;
  /** Take that back: the hints on this line are shown again. */
  askAgain: (lineKey: string) => void;
}

/** Unusual amounts (#143): checked by the server as the cook edits, shown as hints, never applied. */
export function useQuantityChecks(current: RecipeDraft): QuantityChecks {
  const [quantityCheck, setQuantityCheck] = useState<CheckState | 'failed' | null>(null);
  // Each by what it was dismissed for, with the lines it is on.
  const [dismissedHints, setDismissedHints] = useState<ReadonlyMap<string, readonly string[]>>(
    new Map(),
  );
  const checkBody = JSON.stringify(checkRequest(current));
  useEffect(() => {
    let live = true;
    const timer = setTimeout(() => {
      const sent = JSON.parse(checkBody) as QuantityCheckIn;
      checkQuantities(sent).then(
        (result) => live && setQuantityCheck({ sent, result }),
        () => live && setQuantityCheck('failed'),
      );
    }, CHECK_DELAY_MS);
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [checkBody]);
  const checkState = quantityCheck === 'failed' ? null : quantityCheck;
  const hints = openHints(checkState, current, dismissedHints);
  const unweighed = unweighedLines(checkState, current);
  const result = checkState?.result ?? null;
  const failed = quantityCheck === 'failed' ? 'Amounts not checked: the check failed.' : null;
  const summary = failed ?? checkSummary(result, hints, unweighed.length);
  const unchecked = failed ?? uncheckedSummary(result, unweighed.length);
  const dismiss = (hint: QuantityHintOut) => {
    const key = dismissKey(hint, currentLines(current));
    setDismissedHints((was) => new Map(was).set(key, hint.keys));
  };
  const dismissed = (lineKey: string) =>
    [...dismissedHints.values()].some((keys) => keys.includes(lineKey));
  const askAgain = (lineKey: string) =>
    setDismissedHints((was) => new Map([...was].filter(([, keys]) => !keys.includes(lineKey))));
  return { hints, unweighed, summary, unchecked, dismiss, dismissed, askAgain };
}
