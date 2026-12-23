import { type ReactNode, useState } from 'react';
import type { UnitOut } from '../api/generated/recipeasy.schemas';
import type { StepDraft } from './draft';
import { type FormTools, inputId } from './formTools';
import { lineLabel } from './lineLabel';

/** What a step uses, ticked from the ingredient lines and the earlier steps, and how much of each. */
export function StepUses({
  form,
  step,
  index,
  units,
  change,
}: {
  form: FormTools;
  step: StepDraft;
  index: number;
  units: readonly UnitOut[];
  /** Change the step, clearing the errors of its `fields`. */
  change: (patch: Partial<StepDraft>, ...fields: string[]) => void;
}) {
  const { draft, errors, field, describedBy, errorFor } = form;
  const path = `steps.${step.key}`;
  const label = `step ${index + 1}`;
  const earlier = draft.steps.slice(0, index);
  // A chosen step that is no longer earlier stays listed, so it can be unticked.
  const stepChoices = [
    ...earlier,
    ...draft.steps.filter((s, i) => i >= index && step.inputStepKeys.includes(s.key)),
  ];

  /** The "how much" field beside an input the step uses; blank is the whole. */
  const portionField = (inputKey: string, name: string) => {
    const path = `steps.${step.key}.portion.${inputKey}`;
    return (
      <span className="portion">
        <input
          type="text"
          {...field(path)}
          aria-label={`How much of ${name}`}
          placeholder="how much?"
          value={step.portions[inputKey] ?? ''}
          onChange={(event) =>
            change(
              { portions: { ...step.portions, [inputKey]: event.target.value } },
              `portion.${inputKey}`,
            )
          }
        />
        {errorFor(path)}
      </span>
    );
  };

  if (draft.lines.length === 0 && stepChoices.length === 0) return null;
  return (
    <StepInputs
      count={step.inputLineKeys.length + step.inputStepKeys.length}
      hasError={Object.keys(errors).some(
        (p) =>
          p === `${path}.input_lines` ||
          p === `${path}.input_steps` ||
          p.startsWith(`${path}.portion.`),
      )}
    >
      <fieldset
        id={inputId(`${path}.input_lines`)}
        aria-invalid={`${path}.input_lines` in errors || undefined}
        aria-describedby={describedBy(`${path}.input_lines`)}
      >
        <legend className="sr-only">Ingredients {label} uses</legend>
        {draft.lines.map((line, lineIndex) => {
          const used = step.inputLineKeys.includes(line.key);
          const name = lineLabel(line, lineIndex, units);
          return (
            <div key={line.key} className="input-choice">
              <label className="check">
                <input
                  type="checkbox"
                  checked={used}
                  onChange={(event) =>
                    change(
                      {
                        inputLineKeys: event.target.checked
                          ? [...step.inputLineKeys, line.key]
                          : step.inputLineKeys.filter((k) => k !== line.key),
                      },
                      'input_lines',
                      `portion.${line.key}`,
                    )
                  }
                />
                <bdi>{name}</bdi>
              </label>
              {used && portionField(line.key, name)}
            </div>
          );
        })}
      </fieldset>
      {errorFor(`${path}.input_lines`)}
      {stepChoices.length > 0 && (
        <fieldset
          id={inputId(`${path}.input_steps`)}
          aria-invalid={`${path}.input_steps` in errors || undefined}
          aria-describedby={describedBy(`${path}.input_steps`)}
        >
          <legend className="sr-only">Earlier steps {label} uses</legend>
          {stepChoices.map((choice) => {
            const number = draft.steps.indexOf(choice) + 1;
            const used = step.inputStepKeys.includes(choice.key);
            return (
              <div key={choice.key} className="input-choice">
                <label className="check">
                  <input
                    type="checkbox"
                    checked={used}
                    onChange={(event) =>
                      change(
                        {
                          inputStepKeys: event.target.checked
                            ? [...step.inputStepKeys, choice.key]
                            : step.inputStepKeys.filter((k) => k !== choice.key),
                        },
                        'input_steps',
                        `portion.${choice.key}`,
                      )
                    }
                  />
                  {/* One flex item, so "Step 1: text" wraps as a sentence. */}
                  <span>
                    {`Step ${number}`}
                    {choice.text.trim() && (
                      <span className="muted">
                        : <bdi>{truncate(choice.text)}</bdi>
                      </span>
                    )}
                  </span>
                </label>
                {used && portionField(choice.key, `step ${number}`)}
              </div>
            );
          })}
        </fieldset>
      )}
      {errorFor(`${path}.input_steps`)}
    </StepInputs>
  );
}

/**
 * A step's "Uses" disclosure. It opens on its own when the step uses something or has an error, and
 * otherwise stays as the user left it: unticking the last item does not snap it shut.
 */
function StepInputs({
  count,
  hasError,
  children,
}: {
  count: number;
  hasError: boolean;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(count > 0);
  return (
    <details
      className="step-inputs"
      open={open || hasError}
      onToggle={(event) => setOpen(event.currentTarget.open)}
    >
      <summary>
        Uses
        {count > 0 && ` (${count})`}
      </summary>
      {children}
    </details>
  );
}

const truncate = (value: string) =>
  value.length > 40 ? `${value.slice(0, 40).trimEnd()}…` : value;
