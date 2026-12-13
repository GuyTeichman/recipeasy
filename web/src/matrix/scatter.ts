import type { TimeField } from './matrix';

// Geometry for the recipe matrix scatter plot: scales, quadrants, label placement and the
// spreading of points that share coordinates. Pure functions in pixel space, so they are tested
// without rendering (and without measuring text: widths are estimated).

const MIN = 60;
const HOUR = 60 * MIN;

/** The time axis runs from 10 min to 12 h; anything longer sits at the right edge, "12 h+". */
export const TIME_DOMAIN = { min: 10 * MIN, max: 12 * HOUR } as const;

/** Time ticks the way cooks plan: roughly doubling, the last one open-ended. */
export const TIME_TICKS: readonly { seconds: number; label: string }[] = [
  { seconds: 15 * MIN, label: '15 min' },
  { seconds: 30 * MIN, label: '30 min' },
  { seconds: HOUR, label: '1 h' },
  { seconds: 2 * HOUR, label: '2 h' },
  { seconds: 4 * HOUR, label: '4 h' },
  { seconds: 12 * HOUR, label: '12 h+' },
];

/**
 * A log scale from seconds to pixels over [10 min, 12 h], clamped at both ends. Log, because the
 * difference between 15 and 30 min matters as much to a cook as the one between 4 and 8 h.
 */
export function timeScale([start, end]: [number, number]): (seconds: number) => number {
  const span = Math.log(TIME_DOMAIN.max / TIME_DOMAIN.min);
  return (seconds) => {
    // Whole minutes, so a point agrees with the time as shown.
    const shown = Math.round(seconds / 60) * 60;
    const clamped = Math.min(TIME_DOMAIN.max, Math.max(TIME_DOMAIN.min, shown));
    return start + ((end - start) * Math.log(clamped / TIME_DOMAIN.min)) / span;
  };
}

/** A linear scale from complexity 1–10 to pixels, with `padding` steps of room at each end. */
export function complexityScale(
  [bottom, top]: [number, number],
  padding = 0.5,
): (complexity: number) => number {
  return (complexity) => bottom + ((top - bottom) * (complexity - 1 + padding)) / (9 + 2 * padding);
}

/**
 * Where the quadrants split: a judgement call, not a rule. An hour of total time is roughly "an
 * evening"; hands-on work past half an hour already feels like a project, so work time splits
 * earlier. Complexity splits between 5 and 6, the middle of the 1–10 scale.
 */
export const QUADRANT_SPLITS: Record<TimeField, { seconds: number; complexity: number }> = {
  total_time_s: { seconds: HOUR, complexity: 5.5 },
  work_time_s: { seconds: 30 * MIN, complexity: 5.5 },
};

export interface QuadrantName {
  name: string;
  box: Box;
  anchor: 'start' | 'end';
}

/**
 * The shaded quadrants (quick & easy, bottom left; project bakes, top right) and each quadrant's
 * name in its outer corner of the plot. The caller keeps a band of `band` px free of points along
 * the top and bottom edges; the names sit in it, so they never meet a point, and are dropped
 * (all four, the shading stays) when the band is too thin or a name is wider than its quadrant.
 */
export function quadrantLayout({
  plot,
  splitX,
  splitY,
  fontSize,
  band,
}: {
  plot: Box;
  splitX: number;
  splitY: number;
  fontSize: number;
  band: number;
}): { shaded: Box[]; names: QuadrantName[] } {
  const right = plot.x + plot.width;
  const bottom = plot.y + plot.height;
  const shaded = [
    { x: plot.x, y: splitY, width: splitX - plot.x, height: bottom - splitY },
    { x: splitX, y: plot.y, width: right - splitX, height: splitY - plot.y },
  ];
  const height = fontSize + 4;
  const corners: [string, 'top' | 'bottom', 'left' | 'right'][] = [
    ['Quick & easy', 'bottom', 'left'],
    ['Short but fiddly', 'top', 'left'],
    ['Long but simple', 'bottom', 'right'],
    ['Project bakes', 'top', 'right'],
  ];
  let fits = height + 3 <= band;
  const names = corners.map(([name, edge, side]): QuadrantName => {
    const width = estimateTextWidth(name, fontSize) + 6;
    const room = side === 'left' ? splitX - plot.x : right - splitX;
    if (width + 8 > room) fits = false;
    return {
      name,
      box: {
        x: side === 'left' ? plot.x + 4 : right - 4 - width,
        y: edge === 'top' ? plot.y + 3 : bottom - 3 - height,
        width,
        height,
      },
      anchor: side === 'left' ? 'start' : 'end',
    };
  });
  return { shaded, names: fits ? names : [] };
}

/** A rough rendered width for a label in the system sans; errs wide so estimates don't collide. */
export function estimateTextWidth(text: string, fontSize: number): number {
  return text.length * fontSize * 0.53;
}

/** The title cut to `maxChars` with an ellipsis, trailing space dropped; whole if it fits. */
export function truncateLabel(text: string, maxChars: number): string {
  if (text.length <= maxChars) return text;
  return `${text.slice(0, maxChars - 1).trimEnd()}…`;
}

export interface Box {
  x: number;
  y: number;
  width: number;
  height: number;
}

/** The overlapping area of two boxes, each grown by `padding` (0 when they only touch). */
function overlapArea(a: Box, b: Box, padding: number): number {
  const w =
    Math.min(a.x + a.width + padding, b.x + b.width + padding) -
    Math.max(a.x - padding, b.x - padding);
  const h =
    Math.min(a.y + a.height + padding, b.y + b.height + padding) -
    Math.max(a.y - padding, b.y - padding);
  return w > 0 && h > 0 ? w * h : 0;
}

function inside(box: Box, bounds: Box): boolean {
  return (
    box.x >= bounds.x &&
    box.y >= bounds.y &&
    box.x + box.width <= bounds.x + bounds.width &&
    box.y + box.height <= bounds.y + bounds.height
  );
}

export interface LabelRequest {
  id: string;
  /** The point the label belongs to. */
  x: number;
  y: number;
  /** The label's size. */
  width: number;
  height: number;
  /** The width of a shortened label, tried before overlapping anything. */
  shortWidth?: number;
}

export interface LabelPlacement {
  box: Box;
  /** Placed away from its point, so it needs a line back to it. */
  leader: boolean;
  /** Only the shortened label found room. */
  short?: true;
}

export interface PlaceOptions {
  /** Labels stay inside this box. */
  bounds: Box;
  pointRadius: number;
  /** Space between a dot's edge and its label. */
  gap: number;
  /** Extra clearance kept between labels and other marks. */
  padding: number;
  /** Fixed things labels must avoid (quadrant names, say). */
  obstacles?: Box[];
  /** Try spots further out, joined by a leader line, before giving up. */
  leaders: boolean;
  /** How far beyond the near ring each leader ring sits; shorter on a phone. */
  leaderSteps?: readonly number[];
  /** With no free spot: drop the label (null) or take the spot that overlaps least. */
  fallback: 'drop' | 'overlap';
}

/** How far beyond the near ring the leader-line rings sit. */
const LEADER_STEPS: readonly number[] = [14, 28, 44, 64, 90];

/** The eight spots around a point at distance `d`: right, left, above, below, then diagonals. */
function candidates(p: LabelRequest, d: number, w: number): Box[] {
  const { height: h } = p;
  const k = d * 0.7;
  const spots: [number, number][] = [
    [p.x + d, p.y - h / 2],
    [p.x - d - w, p.y - h / 2],
    [p.x - w / 2, p.y - d - h],
    [p.x - w / 2, p.y + d],
    [p.x + k, p.y - k - h],
    [p.x + k, p.y + k],
    [p.x - k - w, p.y - k - h],
    [p.x - k - w, p.y + k],
  ];
  return spots.map(([x, y]) => ({ x, y, width: w, height: h }));
}

/**
 * Greedy label placement, in the order given: each label takes the first spot (near ring first,
 * then leader rings if allowed) that stays in bounds and clears every other point, every obstacle
 * and every label placed before it; failing that, the same at its short width. Simple and
 * predictable; good enough for tens of points.
 */
export function placeLabels(
  requests: LabelRequest[],
  options: PlaceOptions,
): Map<string, LabelPlacement | null> {
  const { bounds, pointRadius, gap, padding, leaders, fallback } = options;
  const dot = (p: LabelRequest): Box => {
    const half = pointRadius + 1;
    return { x: p.x - half, y: p.y - half, width: 2 * half, height: 2 * half };
  };
  const placed: Box[] = [];
  const result = new Map<string, LabelPlacement | null>();
  const near = pointRadius + gap;
  const steps = options.leaderSteps ?? LEADER_STEPS;
  const rings = [near, ...(leaders ? steps.map((step) => near + step) : [])];

  for (const request of requests) {
    const blockers = [
      ...requests.filter((other) => other !== request).map(dot),
      ...(options.obstacles ?? []),
      ...placed,
    ];
    type Spot = { box: Box; leader: boolean; short: boolean; overlap: number };
    let best: Spot | null = null;
    const widths: [number, boolean][] = [[request.width, false]];
    if (request.shortWidth !== undefined) widths.push([request.shortWidth, true]);
    search: for (const [width, short] of widths) {
      for (const [ring, d] of rings.entries()) {
        for (const box of candidates(request, d, width)) {
          if (!inside(box, bounds)) continue;
          const overlap = blockers.reduce((sum, b) => sum + overlapArea(box, b, padding), 0);
          if (best === null || overlap < best.overlap) {
            best = { box, leader: ring > 0, short, overlap };
          }
          if (overlap === 0) break search;
        }
      }
    }
    const chosen = best && (best.overlap === 0 || fallback === 'overlap') ? best : null;
    result.set(
      request.id,
      chosen && { box: chosen.box, leader: chosen.leader, ...(chosen.short && { short: true }) },
    );
    if (chosen) placed.push(chosen.box);
  }
  return result;
}

/** Where a leader line from a point meets its label: the box's nearest point to it. */
export function leaderEnd(point: { x: number; y: number }, box: Box): { x: number; y: number } {
  return {
    x: Math.min(box.x + box.width, Math.max(box.x, point.x)),
    y: Math.min(box.y + box.height, Math.max(box.y, point.y)),
  };
}

/**
 * Points sharing a `key` (the same recipe coordinates) set around a small circle, neighbours
 * `spacing` px apart, starting on the left; deterministic, so the chart doesn't shuffle on render.
 * Lone points stay put. The order of the input is kept.
 */
export function spreadCoincident(
  points: { id: string; key: string; x: number; y: number }[],
  spacing: number,
): { id: string; x: number; y: number }[] {
  const groups = new Map<string, number>();
  for (const p of points) groups.set(p.key, (groups.get(p.key) ?? 0) + 1);
  const seen = new Map<string, number>();
  return points.map(({ id, key, x, y }) => {
    const n = groups.get(key)!;
    if (n === 1) return { id, x, y };
    const k = seen.get(key) ?? 0;
    seen.set(key, k + 1);
    const radius = spacing / (2 * Math.sin(Math.PI / n));
    const angle = Math.PI + (2 * Math.PI * k) / n;
    return { id, x: x + radius * Math.cos(angle), y: y + radius * Math.sin(angle) };
  });
}

/**
 * Points on the same row (complexity) nearer each other than `distance` px, grouped so they can be
 * spread like coincident ones: each gets its group's key and mean x. Without this, 30 and 35 min
 * on a phone sit 6 px apart and the dots hide each other. A group grows left to right while
 * each next point is within `distance` of the last; the input order is kept.
 */
export function groupNearby(
  points: { id: string; row: number; x: number }[],
  distance: number,
): { id: string; key: string; x: number }[] {
  const byRow = new Map<number, { id: string; x: number }[]>();
  for (const p of points) byRow.set(p.row, [...(byRow.get(p.row) ?? []), p]);
  const grouped = new Map<string, { key: string; x: number }>();
  for (const [row, members] of byRow) {
    const sorted = [...members].sort((a, b) => a.x - b.x);
    let group: { id: string; x: number }[] = [];
    let index = 0;
    const close = () => {
      const mean = group.reduce((sum, p) => sum + p.x, 0) / group.length;
      for (const p of group) grouped.set(p.id, { key: `${row}|${index}`, x: mean });
      index += 1;
    };
    for (const p of sorted) {
      if (group.length > 0 && p.x - group.at(-1)!.x >= distance) {
        close();
        group = [];
      }
      group.push(p);
    }
    if (group.length > 0) close();
  }
  return points.map((p) => ({ id: p.id, ...grouped.get(p.id)! }));
}
