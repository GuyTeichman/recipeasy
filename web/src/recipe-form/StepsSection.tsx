import type { ReactNode } from 'react';
import { removeStep, type StepDraft } from './draft';
import { type FormTools, inputId } from './formTools';
import { ItemActions } from './ItemActions';
import { lineLabel } from './lineLabel';
import type { RecipeFormProps } from './RecipeForm';
import { StepUses } from './StepUses';

type StepParts = Pick<
  RecipeFormProps,
  'units' | 'stepPhotos' | 'confirmRemoveStep' | 'stepHint' | 'writtenName'
> & {
  /** Insert an empty step at `index` (the step count adds it last) and focus its text. */
  onInsert: (index: number) => void;
};

/** The method's steps, and adding one. */
export function StepsSection({
  form,
  note,
  ...parts
}: { form: FormTools; note: ReactNode } & StepParts) {
  const { draft } = form;
  return (
    <section className="form-section" aria-labelledby="method-heading">
      <h2 id="method-heading">Method</h2>
      {note}
      {/* An import's photos (#310) on no step: shown here, by the steps they can be moved to. */}
      {form.noteFor('step_photos')}
      {form.errors.step_photos && (
        <span className="field-error item-error" tabIndex={-1}>
          {form.errors.step_photos}
        </span>
      )}
      {draft.steps.length === 0 && <p className="muted">No steps yet.</p>}
      <ol className="edit-list step-list">
        {draft.steps.map((step, index) => (
          <StepEditor key={step.key} form={form} step={step} index={index} {...parts} />
        ))}
      </ol>
      <button
        type="button"
        id="add-steps"
        className="button"
        onClick={() => parts.onInsert(draft.steps.length)}
      >
        Add step
      </button>
    </section>
  );
}

/** One step in the list: inserting one before it, its inputs, and moving or removing it. */
function StepEditor({
  confirmRemoveStep,
  onInsert,
  ...fields
}: { form: FormTools; step: StepDraft; index: number } & StepParts) {
  const { form, step, index } = fields;
  const { draft, removeItem, move } = form;
  return (
    <li className="edit-item" aria-label={`Step ${index + 1}`}>
      {/* Sits in the gap above the step; first in the item, so it is tabbed to first. */}
      <InsertStep index={index} onInsert={onInsert} />
      <StepFields {...fields} />
      <ItemActions
        idBase={inputId(`steps.${step.key}`)}
        label={`step ${index + 1}`}
        index={index}
        count={draft.steps.length}
        onMove={(delta) => move('steps', index, delta, step.key)}
        onRemove={() => {
          if (confirmRemoveStep?.(step, index + 1) === false) return;
          removeItem('steps', index, removeStep(draft, step.key));
        }}
      />
    </li>
  );
}

/** The place between two steps: a press puts an empty step there, before the one at `index`. */
export function InsertStep({
  index,
  onInsert,
}: {
  index: number;
  onInsert: (index: number) => void;
}) {
  return (
    <button
      type="button"
      className="button insert-step"
      aria-label={`Insert step before step ${index + 1}`}
      onClick={() => onInsert(index)}
    >
      <span aria-hidden="true">+</span> Insert step
    </button>
  );
}

/** A step's inputs: its text, time and temperature, and what it uses. */
export function StepFields({
  form,
  step,
  index,
  units,
  stepPhotos,
  stepHint,
  writtenName,
}: { form: FormTools; step: StepDraft; index: number } & Pick<
  RecipeFormProps,
  'units' | 'stepPhotos' | 'stepHint' | 'writtenName'
>) {
  const { draft, update, field, errorFor, itemErrors } = form;
  const path = `steps.${step.key}`;
  const label = `step ${index + 1}`;

  const change = (patch: Partial<StepDraft>, ...fields: string[]) =>
    update(
      {
        ...draft,
        steps: draft.steps.map((other) =>
          other.key === step.key ? { ...other, ...patch } : other,
        ),
      },
      ...fields.map((f) => `${path}.${f}`),
    );

  return (
    <>
      <div className="field">
        <label htmlFor={inputId(`${path}.text`)}>Step {index + 1}</label>
        <textarea
          {...field(`${path}.text`)}
          rows={3}
          value={step.text}
          onChange={(event) => change({ text: event.target.value }, 'text')}
        />
        {errorFor(`${path}.text`)}
      </div>
      <div className="field-row">
        <div className="field">
          <label htmlFor={inputId(`${path}.duration_s`)}>Time (min)</label>
          <input
            type="text"
            inputMode="decimal"
            className="narrow"
            {...field(`${path}.duration_s`)}
            value={step.duration}
            onChange={(event) => change({ duration: event.target.value }, 'duration_s')}
          />
          {errorFor(`${path}.duration_s`)}
        </div>
        <div className="field">
          <label htmlFor={inputId(`${path}.temperature`)}>Temperature</label>
          <span className="inline-inputs">
            <input
              type="text"
              inputMode="decimal"
              className="narrow"
              {...field(`${path}.temperature`)}
              value={step.temperature}
              onChange={(event) => change({ temperature: event.target.value }, 'temperature')}
            />
            <select
              aria-label={`Temperature unit of ${label}`}
              value={step.temperatureUnit}
              onChange={(event) =>
                change({ temperatureUnit: event.target.value as 'C' | 'F' }, 'temperature')
              }
            >
              <option value="C">°C</option>
              <option value="F">°F</option>
            </select>
          </span>
          {errorFor(`${path}.temperature`)}
        </div>
      </div>
      <StepUses
        form={form}
        step={step}
        index={index}
        units={units}
        change={change}
        writtenName={writtenName}
        hint={stepHint?.(step, index + 1, {
          change: (patch) => change(patch, 'input_lines', 'input_steps'),
          lineLabel: (lineKey) => {
            const lineIndex = draft.lines.findIndex((l) => l.key === lineKey);
            const line = draft.lines[lineIndex];
            return line === undefined
              ? ''
              : lineLabel(line, lineIndex, units, writtenName?.(lineKey));
          },
        })}
      />
      {stepPhotos?.(step, index + 1)}
      {itemErrors('steps', step.key)}
    </>
  );
}
