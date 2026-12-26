import { useLayoutEffect, useRef } from 'react';
import type { StepSuggestion } from './review';

/**
 * A step's suggested inputs as chips: tap one to make its line, or the earlier step a model read it
 * as using (#230), an input of the step (with the fraction the text says, if any), or × to drop it.
 * A name several lines answer to offers each of them; nothing is used until the cook taps it.
 */
export function StepSuggestions({
  stepNumber,
  suggestions,
  lineLabel,
  stepLabel,
  confirm,
  drop,
}: {
  stepNumber: number;
  suggestions: StepSuggestion[];
  lineLabel: (lineKey: string) => string;
  stepLabel: (stepKey: string) => string;
  confirm: (key: string, inputKey: string, portion: string | null, kind: 'line' | 'step') => void;
  drop: (key: string) => void;
}) {
  // A tapped chip goes: focus moves to the next one left, else to the step's "Uses" list (where a
  // confirmed line now is), never to the page. The wrapper stays, empty, to find the step by.
  const wrapper = useRef<HTMLDivElement>(null);
  const acted = useRef(false);
  useLayoutEffect(() => {
    if (!acted.current) return;
    acted.current = false;
    const next =
      wrapper.current?.querySelector('button') ??
      wrapper.current?.closest('li')?.querySelector('summary');
    next?.focus();
  });
  const act = (action: () => void) => () => {
    acted.current = true;
    action();
  };
  const amount = (portion: string | null, name: string) =>
    portion === null ? name : `${portion} of ${name}`;
  if (suggestions.length === 0) return <div ref={wrapper} hidden />;
  return (
    <div ref={wrapper} className="step-suggestions">
      <p className="muted small">Suggested from the text:</p>
      <ul className="chips" aria-label={`Suggested inputs for step ${stepNumber}`}>
        {suggestions.map((suggestion) => {
          const { key, lineKeys, stepKeys, mention, portion, confidence, reason } = suggestion;
          const kind = stepKeys.length > 0 ? 'step' : 'line';
          const inputKeys = kind === 'step' ? stepKeys : lineKeys;
          const label = kind === 'step' ? stepLabel : lineLabel;
          const only = inputKeys.length === 1 ? inputKeys[0] : undefined;
          // What a sighted cook reads on the chip, spoken too: how loosely it was named. A step the
          // order of the steps suggests (#484) is named by no words: it says nothing of them.
          const how =
            mention === ''
              ? ''
              : confidence === 'medium'
                ? ` (named loosely, as “${mention}”)`
                : confidence === 'low'
                  ? ` for “${mention}”`
                  : '';
          const use = (inputKey: string) => (
            <button
              key={inputKey}
              type="button"
              className="chip-use"
              aria-label={`Use ${amount(portion, label(inputKey))}${how} in step ${stepNumber}`}
              title={reason ?? undefined}
              onClick={act(() => confirm(key, inputKey, portion, kind))}
            >
              + {amount(portion, label(inputKey))}
              {confidence === 'medium' && mention !== '' && (
                <span className="muted"> (as “{mention}”)</span>
              )}
            </button>
          );
          return (
            <li key={key} className={confidence === 'high' ? 'suggestion' : 'suggestion unsure'}>
              {only !== undefined ? (
                use(only)
              ) : (
                <>
                  <span className="suggestion-question">“{mention}”: which one?</span>
                  {inputKeys.map(use)}
                </>
              )}
              <button
                type="button"
                className="chip-remove"
                aria-label={`Drop the suggestion “${mention || inputKeys.map(label).join(', ')}” from step ${stepNumber}`}
                onClick={act(() => drop(key))}
              >
                ×
              </button>
            </li>
          );
        })}
      </ul>
    </div>
  );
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
      Under each step are the ingredients and earlier steps it seems to use. None is used until you
      confirm it: tap one to use it, or × to drop it.{' '}
      <button type="button" className="link-button" onClick={skip}>
        Skip all suggestions
      </button>
    </p>
  );
}
