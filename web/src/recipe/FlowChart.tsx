import { type ReactNode, useId, useState } from 'react';
import { Link } from 'react-router';
import type { LineView, PortionView, StepView } from '../api/generated/recipeasy.schemas';
import { Flags } from './Flags';
import { type FlowCell, type FlowRow, layoutFlowChart } from './flowLayout';
import { formatDuration, formatTemperature, itemSizeLabel, REGION_LABELS } from './format';

/**
 * The recipe as a flow chart: ingredients down the side, each step spanning what it combines, the
 * steps that follow to its right. A real table, so a screen reader announces each step with the
 * ingredients it spans. Lines and steps come from the recipe view, already scaled and in the chosen
 * units. A recipe whose steps record no inputs has nothing to chart: `children` (the written
 * recipe) shows instead.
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
  const stepsId = `${id}-steps`;
  const rowId = (row: number) => `${id}-row-${row}`;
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
      {/* Focusable, so the keyboard can scroll it sideways on a narrow screen. */}
      <div className="flow-scroll" tabIndex={0} role="group" aria-labelledby={headingId}>
        <table className="flow-chart">
          <caption className="sr-only">
            Ingredients down the side; each step spans the ingredients it combines, and the steps
            after it sit to its right.
          </caption>
          <thead>
            <tr>
              <th scope="col">Ingredients</th>
              <th scope="colgroup" colSpan={chart.width} id={stepsId}>
                Steps
              </th>
            </tr>
          </thead>
          <tbody>
            {chart.rows.map((row, r) => (
              <tr key={row.key} className={row.depth > 0 ? 'flow-nested' : undefined}>
                <th scope="row" id={rowId(r)} style={indent(row.depth)}>
                  <RowHeader row={row} onToggle={() => toggle(row.key)} />
                </th>
                {Array.from({ length: chart.width }, (_, col) => {
                  const slot = `${r}:${col}`;
                  if (covered.has(slot)) return null;
                  const cell = starts.get(slot);
                  if (cell === undefined) return <td key={col} className="flow-empty" />;
                  const spanned = Array.from({ length: cell.rowSpan }, (_, i) => rowId(r + i));
                  return (
                    <StepCell key={col} cell={cell} headers={[stepsId, ...spanned].join(' ')} />
                  );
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
    return <span className="flow-ref">{portionOf(row.portion, `step ${row.stepNumber}`)}</span>;
  }
  if (row.kind === 'line-ref') {
    return <span className="flow-ref">{portionOf(row.portion, lineName(row.line))}</span>;
  }
  const { line } = row;
  const name = lineName(line);
  return (
    <>
      <LineLabel line={line} />
      {row.portion && <span className="line-note">{usesText(row.portion)}</span>}
      <Flags flags={line.flags} />
      {row.expandable && (
        <button
          type="button"
          className="sub-recipe-toggle"
          aria-expanded={row.expanded}
          onClick={onToggle}
        >
          <span aria-hidden="true">{row.expanded ? '▾ ' : '▸ '}</span>
          {row.expanded ? 'Hide steps' : 'Show steps'} <span className="sr-only">of {name}</span>
        </button>
      )}
    </>
  );
}

/** "2 large Egg (100 g), beaten": the line as the ingredient list shows it, in short. */
function LineLabel({ line }: { line: LineView }) {
  const translation = line.translation;
  const amount = translation ? `≈ ${translation.count}` : (line.text ?? line.quantity_text);
  const size = itemSizeLabel(translation ? translation.item_size : line.item_size);
  const tag = line.region_tag && `(${REGION_LABELS[line.region_tag]})`;
  const sized = [size, tag].filter(Boolean).join(' ');
  const weight = translation ? translation.weight_text : line.weight_text;
  const name = lineName(line);
  return (
    <span className="flow-line">
      {amount && <span className="amount">{amount}</span>} {sized && `${sized} `}
      {line.sub_recipe_id ? <Link to={`/recipes/${line.sub_recipe_id}`}>{name}</Link> : name}
      {weight && ` (${weight})`}
      {line.prep_note && <span className="muted">, {line.prep_note}</span>}
      {line.optional && <span className="optional"> (optional)</span>}
    </span>
  );
}

function StepCell({ cell, headers }: { cell: FlowCell; headers: string }) {
  const classes = ['flow-step', cell.depth > 0 && 'flow-sub'];
  if (cell.kind === 'method') {
    // A sub-recipe with nothing to chart: its method as written, beside all its lines.
    return (
      <td rowSpan={cell.rowSpan} headers={headers} className={classes.filter(Boolean).join(' ')}>
        <span className="flow-step-number">{cell.recipe}, method</span>
        <ol className="flow-method">
          {cell.steps.map((step) => (
            <li key={step.id}>
              {step.text}
              <Oven step={step} />
              <Flags flags={step.flags} />
            </li>
          ))}
        </ol>
      </td>
    );
  }
  const { step } = cell;
  // Part of an earlier step's output ("½ of step 2"); a line's part shows on its own row.
  const parts = cell.parts.map(({ stepNumber, portion }) =>
    usesText(portion, `step ${stepNumber}`),
  );
  return (
    <td rowSpan={cell.rowSpan} headers={headers} className={classes.filter(Boolean).join(' ')}>
      <span className="flow-step-number">
        {cell.recipe === null ? `Step ${cell.number}` : `${cell.recipe}, step ${cell.number}`}
      </span>
      <span className="flow-step-text">{step.text}</span>
      <Oven step={step} />
      {parts.map((part) => (
        <span key={part} className="line-note">
          {part}
        </span>
      ))}
      <Flags flags={step.flags} />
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

function lineName(line: LineView): string {
  return line.name ?? 'Unnamed';
}

/** "½ cup Milk", "½ of the filling (≈ 200 g)", or "the rest of Milk" for no portion. */
function portionOf(portion: PortionView | null, name: string): string {
  if (portion === null) return `The rest of ${name}`;
  if (portion.kind === 'amount') return `${portion.text} ${name}`;
  return `${portion.text} of ${name}${portion.amount_text ? ` (≈ ${portion.amount_text})` : ''}`;
}

/** What a step takes of an input: "uses ½ cup", "uses ½ of step 2 (≈ 200 g)". */
function usesText(portion: PortionView, of?: string): string {
  const amount = portion.amount_text ? ` (≈ ${portion.amount_text})` : '';
  if (portion.kind === 'amount') return `Uses ${portion.text}${of ? ` of ${of}` : ''}`;
  return `Uses ${portion.text}${of ? ` of ${of}` : ''}${amount}`;
}
