import type { LineView, PortionView, StepView } from '../api/generated/recipeasy.schemas';

/**
 * The recipe flow chart (Cooking for Engineers style), laid out as a table: ingredients are rows,
 * each step a cell spanning the rows of everything it combines, to the right of the steps it uses.
 *
 * The steps and their inputs form a forest: each line and each step's output belongs to the first
 * step that uses it, and that step's cell spans its rows. A later step using the rest (or another
 * portion) of an input another step already took gets a row of its own for it, so every step still
 * spans one unbroken block of rows.
 */

/** A row of the chart: what goes in its first (header) column. */
export type FlowRow =
  | {
      kind: 'line';
      key: string;
      depth: number;
      line: LineView;
      /** How much of the line the step that takes it uses; null for all of it, or what is left. */
      portion: PortionView | null;
      /** The later steps that take some of it too: then this step does not take all of it. */
      alsoIn: number[];
      /** A sub-recipe line, which can open into its own chart. */
      expandable: boolean;
      expanded: boolean;
    }
  | { kind: 'line-ref'; key: string; depth: number; line: LineView; portion: PortionView | null }
  | {
      kind: 'step-ref';
      key: string;
      depth: number;
      step: StepView;
      stepNumber: number;
      /** The sub-recipe the step is in, or null for the recipe's own. */
      recipe: string | null;
      portion: PortionView | null;
    }
  /** The row of a step with no inputs ("Preheat the oven"): no ingredient. */
  | { kind: 'none'; key: string; depth: number };

/** Where a cell sits: from `row`, `rowSpan` rows down, in step column `col` (0 is the leftmost). */
interface Placed {
  key: string;
  /** The sub-recipe the cell belongs to, or null for the recipe's own. */
  recipe: string | null;
  depth: number;
  row: number;
  col: number;
  rowSpan: number;
}

/** A step's cell. */
export interface FlowStepCell extends Placed {
  kind: 'step';
  step: StepView;
  /** The step's number in its own recipe's method. */
  number: number;
  /**
   * The earlier steps it spans that it takes only part of: a portion ("½ of step 2"), or none
   * while later steps (`alsoIn`) take some too.
   */
  parts: { stepNumber: number; portion: PortionView | null; alsoIn: number[] }[];
}

/** The written method of an opened sub-recipe whose steps record no inputs, beside its lines. */
export interface FlowMethodCell extends Placed {
  kind: 'method';
  steps: StepView[];
}

export type FlowCell = FlowStepCell | FlowMethodCell;

export interface FlowChart {
  /** How many step columns the chart has, besides the ingredient column. */
  width: number;
  rows: FlowRow[];
  cells: FlowCell[];
  /** Whether any step records an input: without, there is nothing to chart but the written method. */
  charted: boolean;
}

/** A row before it is placed, which gives it its depth. */
type WithoutDepth<T> = T extends unknown ? Omit<T, 'depth'> : never;

/** One step and what it combines, or a row that combines nothing further. */
type Node =
  | {
      kind: 'step';
      step: StepView;
      number: number;
      children: Node[];
      width: number;
      first: number;
      parts: FlowStepCell['parts'];
    }
  | { kind: 'row'; row: WithoutDepth<FlowRow>; sub: FlowChart | null; width: number };

/**
 * Lays out a recipe's lines and steps as a flow chart. `expanded` holds the keys of the sub-recipe
 * rows to open; a row's key is its line's id, under its parent rows' keys for a nested one ("a/b").
 */
export function layoutFlowChart(
  lines: LineView[],
  steps: StepView[],
  expanded: ReadonlySet<string> = new Set(),
): FlowChart {
  return layout(lines, steps, expanded, '', 0, null);
}

function layout(
  lines: LineView[],
  steps: StepView[],
  expanded: ReadonlySet<string>,
  prefix: string,
  depth: number,
  recipe: string | null,
): FlowChart {
  const linePosition = new Map(lines.map((line, index) => [line.id, index]));
  const stepPosition = new Map(steps.map((step, index) => [step.id, index]));
  // The inputs each step can actually use: known lines, and steps that come before it.
  const lineInputs = steps.map((step) =>
    unique(step.input_line_ids).filter((id) => linePosition.has(id)),
  );
  const stepInputs = steps.map((step, index) =>
    unique(step.input_step_ids).filter((id) => (stepPosition.get(id) ?? index) < index),
  );
  const charted = steps.some(
    (_, index) => lineInputs[index]!.length + stepInputs[index]!.length > 0,
  );

  // Each line and step output belongs to the first step to use it.
  const lineOwner = new Map<string, number>();
  const stepOwner = new Map<string, number>();
  // The numbers of the steps using each line and step output, in order.
  const usedBy = new Map<string, number[]>();
  steps.forEach((_, index) => {
    for (const id of lineInputs[index]!) if (!lineOwner.has(id)) lineOwner.set(id, index);
    for (const id of stepInputs[index]!) if (!stepOwner.has(id)) stepOwner.set(id, index);
    for (const id of [...lineInputs[index]!, ...stepInputs[index]!]) {
      usedBy.set(id, [...(usedBy.get(id) ?? []), index + 1]);
    }
  });
  /** The steps after the first that use a line or step output. */
  const laterUses = (id: string) => usedBy.get(id)?.slice(1) ?? [];

  const lineRow = (line: LineView, portion: PortionView | null): Node => {
    const key = prefix + line.id;
    const isOpen = line.sub_recipe !== null && expanded.has(key);
    const sub =
      isOpen && line.sub_recipe
        ? layout(
            line.sub_recipe.lines,
            line.sub_recipe.steps,
            expanded,
            `${key}/`,
            depth + 1,
            line.display_name ?? line.sub_recipe.title, // with the variant used, if any
          )
        : null;
    return {
      kind: 'row',
      row: {
        kind: 'line',
        key,
        line,
        portion,
        alsoIn: laterUses(line.id),
        expandable: line.sub_recipe !== null,
        expanded: isOpen,
      },
      sub,
      width: sub?.width ?? 0,
    };
  };

  // Built in step order, so every input step's node exists before the step that uses it.
  const nodes: Extract<Node, { kind: 'step' }>[] = [];
  steps.forEach((step, index) => {
    const portionOf = (id: string) => step.portions[id] ?? null;
    const owned: Node[] = [];
    const refs: Node[] = [];
    const parts: FlowStepCell['parts'] = [];
    for (const id of stepInputs[index]!) {
      const input = stepPosition.get(id)!;
      if (stepOwner.get(id) === index) {
        owned.push(nodes[input]!);
        const portion = portionOf(id);
        const alsoIn = laterUses(id);
        if (portion !== null || alsoIn.length > 0) {
          parts.push({ stepNumber: input + 1, portion, alsoIn });
        }
      } else {
        refs.push({
          kind: 'row',
          row: {
            kind: 'step-ref',
            key: `${prefix}${step.id}<${id}`,
            step: steps[input]!,
            stepNumber: input + 1,
            recipe,
            portion: portionOf(id),
          },
          sub: null,
          // Its step sits further left, so this step stays to the right of every step it uses.
          width: nodes[input]!.width,
        });
      }
    }
    // Earlier work first (the step used soonest), then what this step adds, in list order.
    owned.sort((a, b) => first(a) - first(b));
    refs.sort((a, b) => refNumber(a) - refNumber(b));
    const added = [...lineInputs[index]!]
      .sort((a, b) => linePosition.get(a)! - linePosition.get(b)!)
      .map((id): Node => {
        const line = lines[linePosition.get(id)!]!;
        if (lineOwner.get(id) === index) return lineRow(line, portionOf(id));
        return {
          kind: 'row',
          row: { kind: 'line-ref', key: `${prefix}${step.id}<${id}`, line, portion: portionOf(id) },
          sub: null,
          width: 0,
        };
      });
    const children = [...owned, ...refs, ...added];
    if (children.length === 0) {
      children.push({
        kind: 'row',
        row: { kind: 'none', key: `${prefix}${step.id}<` },
        sub: null,
        width: 0,
      });
    }
    nodes.push({
      kind: 'step',
      step,
      number: index + 1,
      children,
      width: 1 + Math.max(...children.map((child) => child.width)),
      first: Math.min(index, ...owned.map(first)),
      parts: parts.sort((a, b) => a.stepNumber - b.stepNumber),
    });
  });

  // The chart's trees, the one whose work starts first on top; then the lines no step uses. An
  // opened sub-recipe with nothing to chart shows its lines, with its written method beside them.
  const methodOnly = !charted && depth > 0 && steps.length > 0;
  const roots: Node[] = methodOnly ? [] : nodes.filter((node) => !stepOwner.has(node.step.id));
  roots.sort((a, b) => first(a) - first(b));
  for (const line of lines) if (!lineOwner.has(line.id)) roots.push(lineRow(line, null));
  if (methodOnly && roots.length === 0) {
    // Steps but no lines: the method still needs a row to sit in.
    roots.push({
      kind: 'row',
      row: { kind: 'none', key: `${prefix}method<` },
      sub: null,
      width: 0,
    });
  }
  const treeWidth = Math.max(0, ...roots.map((root) => root.width));

  const chart: FlowChart = {
    width: methodOnly ? treeWidth + 1 : treeWidth,
    rows: [],
    cells: [],
    charted,
  };
  /** Adds a node's rows and cells, returning how many rows it took. */
  const place = (node: Node): number => {
    if (node.kind === 'row') {
      const start = chart.rows.length;
      chart.rows.push({ ...node.row, depth } as FlowRow);
      if (node.sub !== null) {
        const offset = chart.rows.length;
        chart.rows.push(...node.sub.rows);
        chart.cells.push(...node.sub.cells.map((cell) => ({ ...cell, row: cell.row + offset })));
      }
      return chart.rows.length - start;
    }
    const cell: FlowStepCell = {
      kind: 'step',
      key: prefix + node.step.id,
      step: node.step,
      number: node.number,
      recipe,
      depth,
      row: chart.rows.length,
      col: node.width - 1,
      rowSpan: 0,
      parts: node.parts,
    };
    chart.cells.push(cell);
    for (const child of node.children) cell.rowSpan += place(child);
    return cell.rowSpan;
  };
  for (const root of roots) place(root);
  if (methodOnly) {
    chart.cells.push({
      kind: 'method',
      key: `${prefix}method`,
      steps,
      recipe,
      depth,
      row: 0,
      col: treeWidth,
      rowSpan: chart.rows.length,
    });
  }
  // Cells in reading order: top to bottom, then left to right.
  chart.cells.sort((a, b) => a.row - b.row || a.col - b.col);
  return chart;
}

/** The position of the earliest step in a node's tree; a row sorts after every step. */
function first(node: Node): number {
  return node.kind === 'step' ? node.first : Infinity;
}

function refNumber(node: Node): number {
  return node.kind === 'row' && node.row.kind === 'step-ref' ? node.row.stepNumber : 0;
}

function unique(ids: string[]): string[] {
  return [...new Set(ids)];
}
