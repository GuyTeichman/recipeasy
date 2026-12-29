import { type ReactNode, useRef, useState } from 'react';
import type { UnitOut } from '../api/generated/recipeasy.schemas';
import { listed, plural } from '../text';
import { Aside } from './Aside';
import type { StepDraft } from './draft';
import { type FormTools, inputId } from './formTools';
import { lineLabel } from './lineLabel';
import { type Place, placesOf, stepUsers, usesGroups } from './usage';

/** What the page shows first in a step's "Uses" (an import's suggestions, #484), and how many. */
export interface UsesHint {
  content: ReactNode;
  /**
   * Suggestions still waiting: they open "Uses" when the step is first shown, and again whenever
   * more are waiting than before (one comes back as a step moves back above it). "Uses" is
   * otherwise closed at first (#576).
   */
  waiting: number;
  /** The lines and steps shown as suggestions, by key: not listed again below them. */
  shown: readonly string[];
  /** Grows each time the suggestions are accepted or cleared: the groups are worked out again. */
  settled: number;
}

/**
 * What a step uses, ticked from the ingredient lines and the earlier steps, and how much of each.
 * Grouped so the likely ones come first (#484): what the step uses, then what no step uses yet, and
 * the rest behind "Show the other…", each marked with the other steps it is used in.
 *
 * Each box keeps the group it was in when "Uses" was opened: a tick never moves it, so the focus
 * stays on it and an unticked one never hides behind "Show the other…". The groups are worked out
 * again when "Uses" is opened, and when suggestions are accepted or cleared.
 */
export function StepUses({
  form,
  step,
  index,
  units,
  change,
  hint,
  writtenName,
}: {
  form: FormTools;
  step: StepDraft;
  index: number;
  units: readonly UnitOut[];
  /** Change the step, clearing the errors of its `fields`. */
  change: (patch: Partial<StepDraft>, ...fields: string[]) => void;
  hint?: UsesHint;
  /** An import's line as the original names it, for a line with no ingredient picked. */
  writtenName?: (lineKey: string) => string | null;
}) {
  const { draft, errors, field, describedBy, errorFor } = form;
  const path = `steps.${step.key}`;
  const label = `step ${index + 1}`;
  const waiting = hint?.waiting ?? 0;
  const live = placesOf(usesGroups(draft, index));
  const [frozen, setFrozen] = useState(live);
  const [showAll, setShowAll] = useState(false);
  // Suggestions accepted or cleared: what they settled is now the step's own, or not used yet.
  const settled = hint?.settled ?? 0;
  const [seenSettled, setSeenSettled] = useState(settled);
  if (settled !== seenSettled) {
    setSeenSettled(settled);
    setFrozen(live);
  }
  const reopened = () => {
    setFrozen(live);
    setShowAll(false);
  };
  const users = stepUsers(draft);
  const otherSteps = (key: string) => (users.get(key) ?? []).filter((n) => n !== index + 1);
  const shown = (key: string) => hint?.shown.includes(key) ?? false;
  /** A choice's group: as it was when the groups were last worked out, else as it is now. */
  const placeOf = (key: string): Place | undefined =>
    live.has(key) ? (frozen.get(key) ?? live.get(key)) : undefined;
  const group = (place: Place) => ({
    lines: draft.lines.filter((l) => placeOf(l.key) === place && !shown(l.key)),
    steps: draft.steps.filter((s) => placeOf(s.key) === place && !shown(s.key)),
  });
  const own = group('own');
  const notYet = group('notYet');
  const rest = group('rest');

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
  const usedIn = (key: string) => {
    const numbers = otherSteps(key);
    return (
      numbers.length > 0 && (
        <Aside
          text={`used in ${numbers.length === 1 ? 'step' : 'steps'} ${listed(numbers.map(String))}`}
        />
      )
    );
  };

  const lineChoice = (key: string) => {
    const lineIndex = draft.lines.findIndex((l) => l.key === key);
    const line = draft.lines[lineIndex];
    if (line === undefined) return null;
    const used = step.inputLineKeys.includes(key);
    const name = lineLabel(line, lineIndex, units, writtenName?.(key));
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
            {usedIn(key)}
          </span>
        </label>
        {used && portionField(key, name)}
      </div>
    );
  };

  const stepChoice = (choice: StepDraft) => {
    const { key } = choice;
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
            {usedIn(key)}
          </span>
        </label>
        {used && portionField(key, `step ${number}`)}
      </div>
    );
  };

  const count = (g: typeof own) => g.lines.length + g.steps.length;
  if (live.size === 0 && waiting === 0) return null;
  const errorPaths = [`${path}.input_lines`, `${path}.input_steps`];
  const described = errorPaths.map(describedBy).filter(Boolean).join(' ');
  return (
    <StepInputs
      count={step.inputLineKeys.length + step.inputStepKeys.length}
      waiting={waiting}
      hasError={Object.keys(errors).some(
        (p) => errorPaths.includes(p) || p.startsWith(`${path}.portion.`),
      )}
      onOpen={reopened}
    >
      <fieldset
        id={inputId(`${path}.input_lines`)}
        className="uses-groups"
        aria-invalid={errorPaths.some((p) => p in errors) || undefined}
        aria-describedby={described || undefined}
      >
        <legend className="sr-only">What {label} uses</legend>
        {hint?.content}
        {count(own) > 0 && (
          <fieldset className="uses-group uses-own">
            <legend>In this step</legend>
            {own.lines.map((l) => lineChoice(l.key))}
            {own.steps.map(stepChoice)}
          </fieldset>
        )}
        {count(notYet) > 0 && (
          <fieldset className="uses-group">
            <legend>{notYet.steps.length > 0 ? 'Not used yet' : 'Ingredients not used yet'}</legend>
            {notYet.lines.map((l) => lineChoice(l.key))}
            {notYet.steps.map(stepChoice)}
          </fieldset>
        )}
        {count(rest) > 0 && (
          <>
            <button
              type="button"
              className="button quiet show-all-inputs"
              aria-expanded={showAll}
              onClick={() => setShowAll(!showAll)}
            >
              {showOtherLabel(rest.lines.length, rest.steps.length)}
            </button>
            {showAll && (
              <fieldset className="uses-group">
                <legend className="sr-only">The other ingredients and earlier steps</legend>
                {rest.lines.map((l) => lineChoice(l.key))}
                {rest.steps.map(stepChoice)}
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

/** "Show the other 5 ingredients and 2 steps": what it reveals. */
function showOtherLabel(lines: number, steps: number): string {
  const parts = [
    lines > 0 ? plural(lines, 'ingredient') : '',
    steps > 0 ? plural(steps, 'step') : '',
  ].filter(Boolean);
  return `Show the other ${listed(parts)}`;
}

/**
 * A step's "Uses" disclosure. It starts closed, its summary counting what the step uses, so a saved
 * recipe's steps stay short (#576): every step of one uses something. It opens on its own when the
 * step has suggestions waiting (an import's review; again when more are waiting) or an error, and
 * otherwise stays as the cook left it: unticking the last item does not snap it shut. `onOpen` is
 * called each time it opens, by the cook or on its own.
 */
function StepInputs({
  count,
  waiting,
  hasError,
  onOpen,
  children,
}: {
  count: number;
  waiting: number;
  hasError: boolean;
  onOpen: () => void;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(waiting > 0);
  // More suggestions waiting than before (one back as a step moves back above): opened for them.
  const [seenWaiting, setSeenWaiting] = useState(waiting);
  if (waiting !== seenWaiting) {
    setSeenWaiting(waiting);
    if (waiting > seenWaiting) setOpen(true);
  }
  // Whether the page shows it open: opened on its own, the state is already open by its toggle.
  const shown = useRef(false);
  const said = [count > 0 ? String(count) : '', waiting > 0 ? `${waiting} suggested` : ''].filter(
    Boolean,
  );
  return (
    <details
      className="step-inputs"
      open={open || hasError}
      onToggle={(event) => {
        const now = event.currentTarget.open;
        if (now && !shown.current) onOpen();
        shown.current = now;
        setOpen(now);
      }}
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
