import { type ReactNode, useId, useState } from 'react';
import { Link } from 'react-router';
import type {
  LineView,
  PortionView,
  StepView,
  SubRecipeView,
} from '../api/generated/recipeasy.schemas';
import { Flags } from './Flags';
import { useRecipeSays } from './RecipeSays';
import { SubRecipeIssues } from './SubRecipeIssues';
import { type FlowCell, type FlowRow, layoutFlowChart } from './flowLayout';
import {
  formatDuration,
  formatTemperature,
  fractionAmount,
  itemSizeLabel,
  NOTE_LABELS,
  portionText,
  REGION_LABELS,
  subRecipePath,
} from './format';
import { isolated, listed } from '../text';

/**
 * The recipe as a flow chart: ingredients down the side, each step spanning what it combines, the
 * steps that follow to its right. A real table, with ingredient row headers. Lines and steps come
 * from the recipe view, already scaled and in the chosen units. A recipe whose steps record no
 * inputs has nothing to chart: `children` (the written recipe) shows instead.
 */
export function FlowChart({
  lines,
  steps,
  children,
}: {
  lines: LineView[];
  steps: StepView[];
  children: ReactNode;
}) {
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(new Set());
  const id = useId();
  const chart = layoutFlowChart(lines, steps, expanded);
  if (!chart.charted) {
    return (
      <>
        <p className="muted flow-none">
          The steps don&apos;t record which ingredients they use, so there is no chart: here is the
          written recipe.
        </p>
        {children}
      </>
    );
  }
  const toggle = (key: string) => {
    const next = new Set(expanded);
    if (!next.delete(key)) next.add(key);
    setExpanded(next);
  };
  const headingId = `${id}-heading`;
  const describedId = `${id}-how`;
  const stepsId = `${id}-steps`;
  // Where each cell starts, and which slots a cell from a row above already covers.
  const starts = new Map(chart.cells.map((cell) => [`${cell.row}:${cell.col}`, cell]));
  const covered = new Set(
    chart.cells.flatMap((cell) =>
      Array.from({ length: cell.rowSpan - 1 }, (_, i) => `${cell.row + i + 1}:${cell.col}`),
    ),
  );
  return (
    <section className="flow" aria-labelledby={headingId}>
      <h2 id={headingId}>Flow chart</h2>
      <p id={describedId} className="sr-only">
        Ingredients down the side; each step spans the ingredients it combines, and the steps after
        it sit to its right.
      </p>
      {/* Focusable, so the keyboard can scroll it sideways on a narrow screen (WCAG 2.1.1). */}
      {/* oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
      <div className="flow-scroll" tabIndex={0} role="group" aria-label="Scrollable chart">
        <table className="flow-chart" aria-labelledby={headingId} aria-describedby={describedId}>
          <thead>
            <tr>
              <th scope="col">Ingredients</th>
              <th scope="col" colSpan={chart.width} id={stepsId}>
                Steps
              </th>
            </tr>
          </thead>
          <tbody>
            {chart.rows.map((row, r) => (
              <tr key={row.key} className={row.depth > 0 ? 'flow-nested' : undefined}>
                <th scope="row" style={indent(row.depth)}>
                  <div className="flow-cell">
                    <RowHeader row={row} onToggle={() => toggle(row.key)} />
                  </div>
                </th>
                {Array.from({ length: chart.width }, (_, col) => {
                  const slot = `${r}:${col}`;
                  if (covered.has(slot)) return null;
                  const cell = starts.get(slot);
                  // An empty cell, no control: the rule takes a table cell for one.
                  // oxlint-disable-next-line jsx-a11y/control-has-associated-label
                  if (cell === undefined) return <td key={col} className="flow-empty" />;
                  // Only the Steps header: every row a late step spans would be read out at length.
                  return <StepCell key={col} cell={cell} headers={stepsId} />;
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

/** A nested row's header steps in by its depth, so a sub-recipe's lines read as part of it. */
function indent(depth: number) {
  return depth > 0 ? { paddingInlineStart: `${0.5 + depth}rem` } : undefined;
}

function RowHeader({ row, onToggle }: { row: FlowRow; onToggle: () => void }) {
  if (row.kind === 'none') return <span className="sr-only">No ingredients</span>;
  if (row.kind === 'step-ref') {
    return (
      <span className="flow-ref">
        {portionOf(row.portion, stepName(row.stepNumber, row.recipe))}
      </span>
    );
  }
  if (row.kind === 'line-ref') {
    return <span className="flow-ref">{portionOf(row.portion, lineName(row.line))}</span>;
  }
  const { line } = row;
  const sub = line.sub_recipe;
  return (
    <>
      <LineLabel line={line} />
      {line.note && <span className="line-note">{NOTE_LABELS[line.note]}</span>}
      {(row.portion || row.alsoIn.length > 0) && (
        <span className="line-note">{sharedText(row.portion, row.alsoIn)}</span>
      )}
      <Flags flags={line.flags} />
      {sub && row.expanded && <SubRecipeFacts sub={sub} />}
      {sub && !row.expanded && <SubRecipeIssues line={line} />}
      {sub && (
        <button
          type="button"
          className="sub-recipe-toggle"
          aria-expanded={row.expanded}
          onClick={onToggle}
        >
          <span aria-hidden="true">{row.expanded ? '▾ ' : '▸ '}</span>
          {row.expanded ? 'Hide' : 'Show'} {sub.steps.length > 0 ? 'steps' : 'ingredients'}{' '}
          <span className="sr-only">of {lineName(line)}</span>
        </button>
      )}
    </>
  );
}

/** An opened sub-recipe's share and yield, its tin, and what needs checking in it as a whole. */
function SubRecipeFacts({ sub }: { sub: SubRecipeView }) {
  const made =
    sub.factor_text === null
      ? `Shown as written${sub.yield_text ? `: makes ${isolated(sub.yield_text)}` : ''}`
      : [sub.yield_text && `Makes ${isolated(sub.yield_text)}`, `${sub.factor_text} the recipe`]
          .filter(Boolean)
          .join(' · ');
  return (
    <>
      <span className="line-note">{made}</span>
      {sub.tin_size && <span className="line-note">Tin: {isolated(sub.tin_size)}</span>}
      <Flags flags={sub.flags} />
    </>
  );
}

/** "2 large Egg (100 g), beaten": the line as the ingredient list shows it, in short. */
function LineLabel({ line }: { line: LineView }) {
  const translation = line.translation;
  // In the kitchen's own eggs, the amount is the list's button for what the recipe says (#345).
  const says = useRecipeSays(line);
  const amount = line.text ?? line.quantity_text;
  const tag = line.region_tag && `(${REGION_LABELS[line.region_tag]})`;
  const sized = [itemSizeLabel(line.item_size), tag].filter(Boolean).join(' ');
  const weight = translation ? translation.weight_text : line.weight_text;
  // A translated count names its own number of items: "≈ 1 medium egg" for "2 small eggs".
  const name = translation ? translation.display_name : lineName(line);
  return (
    <>
      <span className="flow-line" dir="auto">
        {says ? (
          says.amount
        ) : (
          <>
            {amount && <bdi className="amount">{amount}</bdi>} {sized && <bdi>{sized}</bdi>}
            {sized && ' '}
          </>
        )}
        {line.sub_recipe_id ? <Link to={subRecipePath(line)}>{name}</Link> : name}
        {weight && (
          <>
            {' '}
            <bdi>({weight})</bdi>
          </>
        )}
        {line.prep_note && (
          <span className="muted">
            , <bdi>{line.prep_note}</bdi>
          </span>
        )}
        {line.optional && (
          <>
            {' '}
            <bdi className="optional">(optional)</bdi>
          </>
        )}
      </span>
      {says?.note}
    </>
  );
}

function StepCell({ cell, headers }: { cell: FlowCell; headers: string }) {
  const classes = ['flow-step', cell.depth > 0 && 'flow-sub'].filter(Boolean).join(' ');
  if (cell.kind === 'method') {
    // A sub-recipe with nothing to chart: its method as written, beside all its lines.
    return (
      // A cell of text, no control: the rule takes a table cell for one.
      // oxlint-disable-next-line jsx-a11y/control-has-associated-label
      <td rowSpan={cell.rowSpan} headers={headers} className={classes}>
        <div className="flow-cell">
          <span className="flow-step-number">
            <bdi>{cell.recipe}</bdi>, method
          </span>
          <ol className="flow-method">
            {cell.steps.map((step) => (
              <li key={step.id}>
                <bdi>{step.text}</bdi>
                <Oven step={step} />
                <Flags flags={step.flags} />
              </li>
            ))}
          </ol>
        </div>
      </td>
    );
  }
  const { step } = cell;
  return (
    <td rowSpan={cell.rowSpan} headers={headers} className={classes}>
      <div className="flow-cell">
        <span className="flow-step-number">
          {cell.recipe === null
            ? `Step ${cell.number}`
            : `${isolated(cell.recipe)}, step ${cell.number}`}
        </span>
        <span className="flow-step-text" dir="auto">
          {step.text}
        </span>
        <Oven step={step} />
        {/* Part of an earlier step's output ("½ of step 2"); a line's part shows on its own row. */}
        {cell.parts.map(({ stepNumber, portion, alsoIn }) => (
          <span key={stepNumber} className="line-note">
            {sharedText(portion, alsoIn, stepName(stepNumber, cell.recipe))}
          </span>
        ))}
        <Flags flags={step.flags} />
      </div>
    </td>
  );
}

/** A step's time and oven temperature, from its own fields: "25 min · 160 °C". */
function Oven({ step }: { step: StepView }) {
  const oven = [
    step.duration_s !== null ? formatDuration(step.duration_s) : null,
    step.temperature !== null ? formatTemperature(step.temperature, step.temperature_unit) : null,
  ].filter((detail) => detail !== null);
  return oven.length > 0 && <span className="flow-oven">{oven.join(' · ')}</span>;
}

/** The name as the line shows it: "3 duck eggs", "200 g butter" (#124); a sub-recipe's title as is, with its variant. */
function lineName(line: LineView): string {
  return line.display_name ?? line.name ?? 'Unnamed';
}

/** "step 2", or "step 2 of Caramel" inside an opened sub-recipe. */
function stepName(number: number, recipe: string | null): string {
  return recipe === null ? `step ${number}` : `step ${number} of ${isolated(recipe)}`;
}

/** "½ cup Milk", "½ of the filling (≈ 200 g)", or "The rest of Milk" for no portion. */
function portionOf(portion: PortionView | null, name: string): string {
  if (portion === null) return `The rest of ${isolated(name)}`;
  // The portion names its input as its amount reads ("1 egg"), as the list does (#124).
  return portionText(portion, portion.display_name ?? name);
}

/**
 * How much of an input a step takes when not plainly all of it: "Uses ½ cup", "Uses ½ of step 2
 * (≈ 200 g)", "Uses part of step 1, step 3 takes some too". `of` names an earlier step.
 */
function sharedText(portion: PortionView | null, alsoIn: number[], of?: string): string {
  const target = of ? ` of ${of}` : '';
  const used =
    portion === null
      ? `Uses part${target}`
      : portion.kind === 'amount'
        ? `Uses ${isolated(portion.text)}${target}${portion.weight_text ? ` (${portion.weight_text})` : ''}`
        : `Uses ${isolated(portion.text)}${target}${fractionAmount(portion)}`;
  if (alsoIn.length === 0) return used;
  const later =
    alsoIn.length === 1 ? `step ${alsoIn[0]} takes` : `steps ${listed(alsoIn.map(String))} take`;
  return `${used}; ${later} some too`;
}
