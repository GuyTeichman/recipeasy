import { useLayoutEffect, useRef, useState } from 'react';
import { Aside } from '../recipe-form/Aside';
import { plural } from '../text';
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
 * it is left out. A name several lines answer to asks which one; nothing is used until it is picked.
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
  /** Use these inputs, and drop the suggestions by `keys` (those taken, and those unticked). */
  accept: (picks: Pick[], keys: string[]) => void;
  /** Drop the suggestions by `keys`, using none. */
  drop: (keys: string[]) => void;
}) {
  // Once acted on, focus goes to what is left to settle, else to what the step now uses, else to its
  // "Uses", never to the page. The wrapper stays, empty, to find the step by.
  const wrapper = useRef<HTMLDivElement>(null);
  const acted = useRef(false);
  useLayoutEffect(() => {
    if (!acted.current) return;
    acted.current = false;
    const step = wrapper.current?.closest('li');
    const next =
      wrapper.current?.querySelector<HTMLElement>('input, button') ??
      step?.querySelector<HTMLElement>('.uses-own input') ??
      step?.querySelector<HTMLElement>('summary');
    next?.focus();
  });
  const act = (action: () => void) => () => {
    acted.current = true;
    action();
  };
  // The suggestions the cook unticked, by key: left out of "Accept".
  const [unticked, setUnticked] = useState<ReadonlySet<string>>(new Set());

  const inputsOf = (suggestion: StepSuggestion) =>
    suggestion.stepKeys.length > 0 ? suggestion.stepKeys : suggestion.lineKeys;
  const pick = (suggestion: StepSuggestion, inputKey: string): Pick => ({
    inputKey,
    portion: suggestion.portion,
    kind: suggestion.stepKeys.length > 0 ? 'step' : 'line',
  });
  const nameOf = (suggestion: StepSuggestion, inputKey: string) => {
    const name = (suggestion.stepKeys.length > 0 ? stepLabel : lineLabel)(inputKey);
    return suggestion.portion === null ? name : `${suggestion.portion} of ${name}`;
  };

  if (suggestions.length === 0) return <div ref={wrapper} hidden />;
  const single = suggestions.filter((s) => inputsOf(s).length === 1);
  const choices = suggestions.filter((s) => inputsOf(s).length > 1);
  const ticked = single.filter((s) => !unticked.has(s.key));
  return (
    <div ref={wrapper} className="step-suggestions">
      <fieldset className="uses-group">
        <legend>
          Suggested <span className="muted">· not used until you accept</span>
        </legend>
        {single.map((suggestion) => {
          const why = reasonOf(suggestion);
          return (
            <label
              key={suggestion.key}
              className={
                suggestion.confidence === 'high' ? 'check suggested' : 'check suggested unsure'
              }
            >
              <input
                type="checkbox"
                checked={!unticked.has(suggestion.key)}
                onChange={(event) => {
                  const now = new Set(unticked);
                  if (event.target.checked) now.delete(suggestion.key);
                  else now.add(suggestion.key);
                  setUnticked(now);
                }}
              />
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
                    “{mention}”: which one?
                    {why && <span className="muted"> ({why})</span>}
                  </span>
                  {inputsOf(suggestion).map((inputKey) => (
                    <button
                      key={inputKey}
                      type="button"
                      className="chip-use"
                      aria-label={`Use ${nameOf(suggestion, inputKey)} for “${mention}” in step ${stepNumber}`}
                      onClick={act(() => accept([pick(suggestion, inputKey)], [key]))}
                    >
                      + {nameOf(suggestion, inputKey)}
                    </button>
                  ))}
                  <button
                    type="button"
                    className="chip-remove"
                    aria-label={`Drop the choice “${mention}” from step ${stepNumber}`}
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
          {ticked.length > 0 && (
            <button
              type="button"
              className="primary"
              aria-label={`Accept ${plural(ticked.length, 'suggestion')} for step ${stepNumber}`}
              onClick={act(() =>
                accept(
                  ticked.map((s) => pick(s, inputsOf(s)[0]!)),
                  single.map((s) => s.key),
                ),
              )}
            >
              {ticked.length === 1 ? 'Accept this one' : `Accept these ${ticked.length}`}
            </button>
          )}
          <button
            type="button"
            aria-label={`Clear the suggestions for step ${stepNumber}`}
            onClick={act(() => drop(suggestions.map((s) => s.key)))}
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
  const loose = mention !== '' && confidence !== 'high' ? `as “${mention}”` : '';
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
      until you press Accept: untick any that are wrong first.{' '}
      <button type="button" className="link-button" onClick={skip}>
        Skip all suggestions
      </button>
    </p>
  );
}
