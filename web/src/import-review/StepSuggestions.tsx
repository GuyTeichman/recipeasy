import { useLayoutEffect, useRef } from 'react';
import { Aside } from '../recipe-form/Aside';
import { isolated, plural } from '../text';
import type { StepSuggestion } from './review';

/** A suggested input the cook takes: its line, or the earlier step (#230), and the fraction read. */
export interface Pick {
  inputKey: string;
  portion: string | null;
  kind: 'line' | 'step';
}

/**
 * A step's suggested inputs, first in its "Uses" (#484): each one line or step, ticked but dashed,
 * since none is used until the cook presses "Accept these N", with why it was suggested. Unticked,
 * it is dropped at once, after "Save draft" it would otherwise come back ticked; the line or
 * step is still there to tick below. A name several lines answer to asks which one; nothing is used until it is picked.
 */
export function StepSuggestions({
  stepNumber,
  suggestions,
  lineLabel,
  stepLabel,
  accept,
  drop,
}: {
  stepNumber: number;
  suggestions: StepSuggestion[];
  lineLabel: (lineKey: string) => string;
  stepLabel: (stepKey: string) => string;
  /** Use these inputs, and drop the suggestions by `keys`. */
  accept: (picks: Pick[], keys: string[]) => void;
  /**
   * Drop the suggestions by `keys`, using none; `settle` when they are all dealt with ("Clear"),
   * so the step's "Uses" groups are worked out again. One unticked leaves them be.
   */
  drop: (keys: string[], settle?: boolean) => void;
}) {
  // Once acted on, focus goes to what is left to settle, else to what the step now uses, else to its
  // "Uses", never to the page. The wrapper stays, empty, to find the step by.
  const wrapper = useRef<HTMLDivElement>(null);
  const acted = useRef(false);
  // The place of a suggestion just unticked: the one after it takes the focus.
  const untickedAt = useRef<number | null>(null);
  useLayoutEffect(() => {
    if (!acted.current) return;
    acted.current = false;
    const at = untickedAt.current;
    untickedAt.current = null;
    const step = wrapper.current?.closest('li');
    const boxes = wrapper.current?.querySelectorAll<HTMLElement>('.suggested input') ?? [];
    const next =
      (at === null ? undefined : boxes[Math.min(at, boxes.length - 1)]) ??
      wrapper.current?.querySelector<HTMLElement>('input, button') ??
      step?.querySelector<HTMLElement>('.uses-own input') ??
      step?.querySelector<HTMLElement>('summary');
    next?.focus();
  });
  const act = (action: () => void) => () => {
    acted.current = true;
    action();
  };
  const untick = (at: number, key: string) => {
    untickedAt.current = at;
    acted.current = true;
    drop([key]);
  };

  const inputsOf = (suggestion: StepSuggestion) =>
    suggestion.stepKeys.length > 0 ? suggestion.stepKeys : suggestion.lineKeys;
  const pick = (suggestion: StepSuggestion, inputKey: string): Pick => ({
    inputKey,
    portion: suggestion.portion,
    kind: suggestion.stepKeys.length > 0 ? 'step' : 'line',
  });
  const nameOf = (suggestion: StepSuggestion, inputKey: string) => {
    const name = (suggestion.stepKeys.length > 0 ? stepLabel : lineLabel)(inputKey);
    return suggestion.portion === null ? name : `${isolated(suggestion.portion)} of ${name}`;
  };

  if (suggestions.length === 0) return <div ref={wrapper} hidden />;
  const single = suggestions.filter((s) => inputsOf(s).length === 1);
  const choices = suggestions.filter((s) => inputsOf(s).length > 1);
  return (
    <div ref={wrapper} className="step-suggestions">
      <fieldset className="uses-group">
        <legend>
          Suggested <span className="muted">· not used until you accept</span>
        </legend>
        {single.map((suggestion, at) => {
          const why = reasonOf(suggestion);
          return (
            <label
              key={suggestion.key}
              className={
                suggestion.confidence === 'high' ? 'check suggested' : 'check suggested unsure'
              }
            >
              <input type="checkbox" checked onChange={() => untick(at, suggestion.key)} />
              <span>
                <strong>
                  <bdi>{nameOf(suggestion, inputsOf(suggestion)[0]!)}</bdi>
                </strong>
                {why && <Aside text={why} />}
              </span>
            </label>
          );
        })}
        {choices.length > 0 && (
          <ul className="chips" aria-label={`Choices for step ${stepNumber}`}>
            {choices.map((suggestion) => {
              const { key, mention } = suggestion;
              const why = reasonOf(suggestion);
              return (
                <li key={key} className="suggestion unsure">
                  <span className="suggestion-question">
                    “<bdi>{mention}</bdi>”: which one?
                    {why && <span className="muted"> ({why})</span>}
                  </span>
                  {inputsOf(suggestion).map((inputKey) => (
                    <button
                      key={inputKey}
                      type="button"
                      className="button chip-use"
                      aria-label={`Use ${nameOf(suggestion, inputKey)} for “${isolated(mention)}” in step ${stepNumber}`}
                      onClick={act(() => accept([pick(suggestion, inputKey)], [key]))}
                    >
                      {/* One child: the button may be a flex box, which drops the spaces between its children. */}
                      <span>
                        + <bdi>{nameOf(suggestion, inputKey)}</bdi>
                      </span>
                    </button>
                  ))}
                  <button
                    type="button"
                    className="button chip-remove"
                    aria-label={`Drop the choice “${isolated(mention)}” from step ${stepNumber}`}
                    onClick={act(() => drop([key]))}
                  >
                    ×
                  </button>
                </li>
              );
            })}
          </ul>
        )}
        <div className="suggestion-actions">
          {single.length > 0 && (
            <button
              type="button"
              className="button primary"
              aria-label={`Accept ${plural(single.length, 'suggestion')} for step ${stepNumber}`}
              onClick={act(() =>
                accept(
                  single.map((s) => pick(s, inputsOf(s)[0]!)),
                  single.map((s) => s.key),
                ),
              )}
            >
              {single.length === 1 ? 'Accept this one' : `Accept these ${single.length}`}
            </button>
          )}
          <button
            className="button"
            type="button"
            aria-label={`Clear the suggestions for step ${stepNumber}`}
            onClick={act(() =>
              drop(
                suggestions.map((s) => s.key),
                true,
              ),
            )}
          >
            Clear
          </button>
        </div>
      </fieldset>
    </div>
  );
}

/**
 * Why a suggestion was made, in the app's words ("named", "follows on from step 3"), with the words
 * that named it when they did so loosely; empty if nothing says.
 */
function reasonOf({ reason, mention, confidence }: StepSuggestion): string {
  const loose = mention !== '' && confidence !== 'high' ? `as “${isolated(mention)}”` : '';
  return [reason ?? '', loose].filter(Boolean).join(', ') || (mention !== '' ? 'named' : '');
}

/**
 * The Method section's note on suggested inputs, with "Skip all suggestions". Once skipped, it says
 * so, and takes the focus from the button that is gone.
 */
export function SuggestionsNote({ skipped, skip }: { skipped: boolean; skip: () => void }) {
  const status = useRef<HTMLParagraphElement>(null);
  useLayoutEffect(() => {
    if (skipped) status.current?.focus();
  }, [skipped]);
  return skipped ? (
    <p ref={status} tabIndex={-1} role="status" className="suggestions-note">
      Suggestions skipped: each step uses only what you tick under Uses.
    </p>
  ) : (
    <p className="suggestions-note">
      Each step suggests the ingredients and earlier steps it seems to use, ticked but not used
      until you press Accept: untick any that are wrong to drop them first.{' '}
      <button type="button" className="button quiet" onClick={skip}>
        Skip all suggestions
      </button>
    </p>
  );
}
