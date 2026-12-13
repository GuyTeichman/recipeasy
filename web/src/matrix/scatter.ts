import type { TimeField } from './matrix';

// Geometry for the recipe matrix scatter plot: scales, quadrants, label placement, packing of
// points too close to tell apart, and hit areas. Pure functions in pixel space, so they are tested
// without rendering (and without measuring text: widths are estimated).

const MIN = 60;
const HOUR = 60 * MIN;

/**
 * The time axis runs from 10 min to 12 h; anything shorter sits at the left edge ("≤10 min") and
 * anything longer at the right edge ("12 h+").
 */
export const TIME_DOMAIN = { min: 10 * MIN, max: 12 * HOUR } as const;

/**
 * Time ticks the way cooks plan: roughly doubling, open-ended at both edges. `wideOnly` ticks are
 * too close to a neighbour to label on a phone.
 */
export const TIME_TICKS: readonly { seconds: number; label: string; wideOnly?: true }[] = [
  { seconds: 10 * MIN, label: '≤10 min' },
  { seconds: 15 * MIN, label: '15 min', wideOnly: true },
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
  padding: number,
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

/** The user-perceived characters of a text, so an emoji (even a joined one) counts as one. */
function characters(text: string): string[] {
  const segmenter = new Intl.Segmenter(undefined, { granularity: 'grapheme' });
  return Array.from(segmenter.segment(text), (part) => part.segment);
}

/** A rough rendered width for a label in the system sans; errs wide so estimates don't collide. */
export function estimateTextWidth(text: string, fontSize: number): number {
  return characters(text).length * fontSize * 0.53;
}

/** The title cut to `maxChars` characters with an ellipsis, trailing space dropped; whole if it fits. */
export function truncateLabel(text: string, maxChars: number): string {
  const chars = characters(text);
  if (chars.length <= maxChars) return text;
  return `${chars
    .slice(0, maxChars - 1)
    .join('')
    .trimEnd()}…`;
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
  /** How far beyond the near ring each leader ring sits; shorter on a phone. */
  leaderSteps?: readonly number[];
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
  const { bounds, pointRadius, gap, padding } = options;
  const dot = (p: LabelRequest): Box => {
    const half = pointRadius + 1;
    return { x: p.x - half, y: p.y - half, width: 2 * half, height: 2 * half };
  };
  const placed: Box[] = [];
  const result = new Map<string, LabelPlacement | null>();
  const near = pointRadius + gap;
  const steps = options.leaderSteps ?? LEADER_STEPS;
  const rings = [near, ...steps.map((step) => near + step)];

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
    // No free spot anywhere: the least overlap still beats an unlabelled point.
    const chosen = best;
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

export interface PackOptions {
  /** The least distance between two dot centres. */
  spacing: number;
  /** How far a point may move up or down: less than half a row, so it never reads as another complexity. */
  maxDy: number;
  /** The plot's usable x range. */
  minX: number;
  maxX: number;
  /** The quadrant split: a point on one side never moves to the other (on the split counts as left). */
  splitX: number;
  /** How far from the split a point must stay. */
  margin: number;
}

/** Spots around a point on a hex grid `spacing` apart, within `maxDy` up or down, nearest first. */
function hexOffsets(spacing: number, maxDy: number, reach: number): { dx: number; dy: number }[] {
  const rowHeight = (spacing * Math.sqrt(3)) / 2;
  const rows = Math.floor(maxDy / rowHeight);
  const columns = Math.ceil(reach / spacing);
  const offsets: { dx: number; dy: number }[] = [];
  for (let j = -rows; j <= rows; j++) {
    for (let i = -columns; i <= columns; i++) {
      offsets.push({ dx: (i + (Math.abs(j) % 2) / 2) * spacing, dy: j * rowHeight });
    }
  }
  const length = (o: { dx: number; dy: number }) => Math.hypot(o.dx, o.dy);
  // Nearest first; ties go to the same row, then earlier in time (left).
  return offsets.sort(
    (a, b) =>
      Math.round((length(a) - length(b)) * 1e6) || Math.abs(a.dy) - Math.abs(b.dy) || a.dx - b.dx,
  );
}

/**
 * Points moved, as little as possible, so no two dots sit closer than `spacing`. In the order
 * given, each point stays where it is if that is free; otherwise it takes the nearest free spot on a
 * small hex grid around it, keeping to its row (`maxDy`), the plot and its side of the quadrant
 * split. Points with room are never moved, so a long row of recipes keeps its times; a pile of
 * identical ones packs into a tight hexagonal cluster. Deterministic, so nothing shuffles.
 */
export function packPoints(
  points: { id: string; x: number; y: number }[],
  { spacing, maxDy, minX, maxX, splitX, margin }: PackOptions,
): { id: string; x: number; y: number }[] {
  // Eight spacings is room for a pile of a few dozen identical points; past that, they may touch.
  const offsets = hexOffsets(spacing, maxDy, 8 * spacing);
  const placed: { id: string; x: number; y: number }[] = [];
  const free = (x: number, y: number) =>
    placed.every((p) => Math.hypot(p.x - x, p.y - y) >= spacing - 1e-9);
  for (const { id, x, y } of points) {
    const [lo, hi] = x <= splitX ? [minX, splitX - margin] : [splitX + margin, maxX];
    const homeX = Math.min(hi, Math.max(lo, x));
    let spot = { x: homeX, y };
    for (const { dx, dy } of offsets) {
      const cx = homeX + dx;
      if (cx < lo || cx > hi) continue;
      if (free(cx, y + dy)) {
        spot = { x: cx, y: y + dy };
        break;
      }
    }
    placed.push({ id, ...spot });
  }
  return placed;
}

/**
 * Each point's hit radius: `max`, or half the distance to its nearest neighbour if that is less,
 * so a tap on a dot can only ever open that dot's recipe.
 */
export function hitRadii(
  points: { id: string; x: number; y: number }[],
  max: number,
): Map<string, number> {
  return new Map(
    points.map((p) => {
      const nearest = points.reduce(
        (least, q) => (q === p ? least : Math.min(least, Math.hypot(p.x - q.x, p.y - q.y))),
        Infinity,
      );
      return [p.id, Math.min(max, nearest / 2)];
    }),
  );
}
