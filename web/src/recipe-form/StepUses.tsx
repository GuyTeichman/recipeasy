import { type ReactNode, useState } from 'react';
import type { UnitOut } from '../api/generated/recipeasy.schemas';
import { listed, plural } from '../text';
import type { StepDraft } from './draft';
import { type FormTools, inputId } from './formTools';
import { lineLabel } from './lineLabel';
import { Aside } from './Aside';
import { usesGroups } from './usage';

/** What the page shows first in a step's "Uses" (an import's suggestions, #484), and how many. */
export interface UsesHint {
  content: ReactNode;
  /** Suggestions still waiting: they open "Uses" when the step is first shown. */
  waiting: number;
  /** The lines and steps shown as suggestions, by key: not listed again below them. */
  shown: readonly string[];
}

/**
 * What a step uses, ticked from the ingredient lines and the earlier steps, and how much of each.
 * Grouped so the likely ones come first (#484): what the step uses, then what no step uses yet, and
 * the rest behind "Show all", each marked with the steps it is used in.
 */
export function StepUses({
  form,
  step,
  index,
  units,
  change,
  hint,
}: {
  form: FormTools;
  step: StepDraft;
  index: number;
  units: readonly UnitOut[];
  /** Change the step, clearing the errors of its `fields`. */
  change: (patch: Partial<StepDraft>, ...fields: string[]) => void;
  hint?: UsesHint;
}) {
  const { draft, errors, field, describedBy, errorFor } = form;
  const [showAll, setShowAll] = useState(false);
  const path = `steps.${step.key}`;
  const label = `step ${index + 1}`;
  const all = usesGroups(draft, index);
  const unshown = <T,>(keys: T[], key: (item: T) => string) =>
    keys.filter((item) => !hint?.shown.includes(key(item)));
  const same = (key: string) => key;
  const groups = {
    own: all.own,
    notYet: {
      lines: unshown(all.notYet.lines, same),
      steps: unshown(all.notYet.steps, same),
    },
    rest: {
      lines: unshown(all.rest.lines, (item) => item.key),
      steps: unshown(all.rest.steps, (item) => item.key),
    },
  };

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

  /** Where else an input is used, read with its name: "200 g oats, used in step 2". */
  const usedIn = (numbers: readonly number[]) =>
    numbers.length > 0 && (
      <Aside
        text={`used in ${numbers.length === 1 ? 'step' : 'steps'} ${listed(numbers.map(String))}`}
      />
    );

  const lineChoice = (key: string, numbers: readonly number[] = []) => {
    const lineIndex = draft.lines.findIndex((l) => l.key === key);
    const line = draft.lines[lineIndex];
    if (line === undefined) return null;
    const used = step.inputLineKeys.includes(key);
    const name = lineLabel(line, lineIndex, units);
    return (
      <div key={key} className="input-choice">
        <label className="check">
          <input
            type="checkbox"
            checked={used}
            onChange={(event) =>
              change(
                {
                  inputLineKeys: event.target.checked
                    ? [...step.inputLineKeys, key]
                    : step.inputLineKeys.filter((k) => k !== key),
                },
                'input_lines',
                `portion.${key}`,
              )
            }
          />
          {/* One flex item, so the name and where it is used wrap as a sentence. */}
          <span>
            <bdi>{name}</bdi>
            {usedIn(numbers)}
          </span>
        </label>
        {used && portionField(key, name)}
      </div>
    );
  };

  const stepChoice = (key: string, numbers: readonly number[] = []) => {
    const choice = draft.steps.find((s) => s.key === key);
    if (choice === undefined) return null;
    const number = draft.steps.indexOf(choice) + 1;
    const used = step.inputStepKeys.includes(key);
    return (
      <div key={key} className="input-choice">
        <label className="check">
          <input
            type="checkbox"
            checked={used}
            onChange={(event) =>
              change(
                {
                  inputStepKeys: event.target.checked
                    ? [...step.inputStepKeys, key]
                    : step.inputStepKeys.filter((k) => k !== key),
                },
                'input_steps',
                `portion.${key}`,
              )
            }
          />
          <span>
            {`Step ${number}`}
            {choice.text.trim() && (
              <span className="muted">
                : <bdi>{truncate(choice.text)}</bdi>
              </span>
            )}
            {usedIn(numbers)}
          </span>
        </label>
        {used && portionField(key, `step ${number}`)}
      </div>
    );
  };

  const ownCount = groups.own.lines.length + groups.own.steps.length;
  const notYetCount = groups.notYet.lines.length + groups.notYet.steps.length;
  const restCount = groups.rest.lines.length + groups.rest.steps.length;
  if (ownCount + notYetCount + restCount === 0 && !hint?.waiting) return null;
  const errorPaths = [`${path}.input_lines`, `${path}.input_steps`];
  const described = errorPaths.map(describedBy).filter(Boolean).join(' ');
  return (
    <StepInputs
      count={step.inputLineKeys.length + step.inputStepKeys.length}
      waiting={hint?.waiting ?? 0}
      hasError={Object.keys(errors).some(
        (p) => errorPaths.includes(p) || p.startsWith(`${path}.portion.`),
      )}
    >
      <fieldset
        id={inputId(`${path}.input_lines`)}
        className="uses-groups"
        aria-invalid={errorPaths.some((p) => p in errors) || undefined}
        aria-describedby={described || undefined}
      >
        <legend className="sr-only">What {label} uses</legend>
        {hint?.content}
        {ownCount > 0 && (
          <fieldset className="uses-group uses-own">
            <legend>In this step</legend>
            {groups.own.lines.map((key) => lineChoice(key))}
            {groups.own.steps.map((key) => stepChoice(key))}
          </fieldset>
        )}
        {notYetCount > 0 && (
          <fieldset className="uses-group">
            <legend>Ingredients not used yet</legend>
            {groups.notYet.lines.map((key) => lineChoice(key))}
            {groups.notYet.steps.map((key) => stepChoice(key))}
          </fieldset>
        )}
        {restCount > 0 && (
          <>
            <button
              type="button"
              className="link-button show-all-inputs"
              aria-expanded={showAll}
              onClick={() => setShowAll(!showAll)}
            >
              {showAllLabel(draft.lines.length, index)}
            </button>
            {showAll && (
              <fieldset className="uses-group">
                <legend className="sr-only">The other ingredients and earlier steps</legend>
                {groups.rest.lines.map(({ key, usedIn }) => lineChoice(key, usedIn))}
                {groups.rest.steps.map(({ key, usedIn }) => stepChoice(key, usedIn))}
              </fieldset>
            )}
          </>
        )}
      </fieldset>
      {errorFor(`${path}.input_lines`)}
      {errorFor(`${path}.input_steps`)}
    </StepInputs>
  );
}

/** "Show all 8 ingredients and 3 steps": every line, and every step before this one. */
function showAllLabel(lines: number, steps: number): string {
  const parts = [
    lines > 0 ? plural(lines, 'ingredient') : '',
    steps > 0 ? plural(steps, 'step') : '',
  ].filter(Boolean);
  return `Show all ${listed(parts)}`;
}

/**
 * A step's "Uses" disclosure. It opens on its own when the step uses something, has suggestions
 * waiting or an error, and otherwise stays as the user left it: unticking the last item does not
 * snap it shut.
 */
function StepInputs({
  count,
  waiting,
  hasError,
  children,
}: {
  count: number;
  waiting: number;
  hasError: boolean;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(count > 0 || waiting > 0);
  const said = [count > 0 ? String(count) : '', waiting > 0 ? `${waiting} suggested` : ''].filter(
    Boolean,
  );
  return (
    <details
      className="step-inputs"
      open={open || hasError}
      onToggle={(event) => setOpen(event.currentTarget.open)}
    >
      <summary>
        Uses
        {said.length > 0 && ` (${said.join(', ')})`}
      </summary>
      {children}
    </details>
  );
}

const truncate = (value: string) =>
  value.length > 40 ? `${value.slice(0, 40).trimEnd()}…` : value;
