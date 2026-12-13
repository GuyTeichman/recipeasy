import { describe, expect, it } from 'vitest';
import {
  complexityScale,
  leaderEnd,
  placeLabels,
  QUADRANT_SPLITS,
  quadrantLayout,
  hitRadii,
  packPoints,
  TIME_TICKS,
  timeScale,
  truncateLabel,
  type Box,
} from './scatter';

const MIN = 60;
const HOUR = 3600;

describe('timeScale', () => {
  const x = timeScale([0, 600]);

  it('maps the domain ends, 10 min and 12 h, to the range ends', () => {
    expect(x(10 * MIN)).toBeCloseTo(0);
    expect(x(12 * HOUR)).toBeCloseTo(600);
  });

  it('is logarithmic: 20 min sits at ln 2 / ln 72 of the width', () => {
    // 12 h / 10 min = 72; 600 × 0.693147 / 4.276666 = 97.24
    expect(x(20 * MIN)).toBeCloseTo(97.24, 1);
    // Each doubling is the same distance, so 15→30 min spans as much as 2→4 h.
    expect(x(30 * MIN) - x(15 * MIN)).toBeCloseTo(x(4 * HOUR) - x(2 * HOUR));
  });

  it('clamps times outside the domain to the edges', () => {
    expect(x(5 * MIN)).toBeCloseTo(0);
    expect(x(36 * HOUR)).toBeCloseTo(600);
  });

  it('works on whole minutes, like the time as shown', () => {
    expect(x(1499)).toBeCloseTo(x(25 * MIN));
  });

  it('has readable ticks, open-ended at both edges: ≤10 min and 12 h+', () => {
    expect(TIME_TICKS.map((tick) => tick.label)).toEqual([
      '≤10 min',
      '15 min',
      '30 min',
      '1 h',
      '2 h',
      '4 h',
      '12 h+',
    ]);
    expect(x(TIME_TICKS.at(-1)!.seconds)).toBeCloseTo(600);
    expect(x(TIME_TICKS[0]!.seconds)).toBeCloseTo(0);
    // 15 min sits only ~30 px from the left edge on a phone, so it is shown on wide charts only.
    expect(TIME_TICKS.filter((tick) => tick.wideOnly).map((tick) => tick.label)).toEqual([
      '15 min',
    ]);
  });
});

describe('complexityScale', () => {
  // SVG y grows downward, so the range runs bottom (400) to top (0); half a step of padding each end.
  const y = complexityScale([400, 0], 0.5);

  it('puts 1 near the bottom, 10 near the top, with half a step of padding', () => {
    expect(y(1)).toBeCloseTo(380);
    expect(y(10)).toBeCloseTo(20);
    expect(y(5.5)).toBeCloseTo(200);
  });

  it('can pad a whole step each end, leaving a free band for the quadrant names', () => {
    // Domain 0–11 over 440 px: 40 px a step.
    const padded = complexityScale([440, 0], 1);
    expect(padded(1)).toBeCloseTo(400);
    expect(padded(10)).toBeCloseTo(40);
  });
});

describe('truncateLabel', () => {
  it('keeps a short title whole', () => {
    expect(truncateLabel('Oat cookies', 20)).toBe('Oat cookies');
  });

  it('cuts a long one at a word-friendly point with an ellipsis, within the limit', () => {
    expect(truncateLabel('Hazelnut opera cake', 10)).toBe('Hazelnut…');
  });

  it('counts and cuts whole characters, so an emoji is never split', () => {
    // 🍰 is two UTF-16 units and 👩‍🍳 five (woman, joiner, cook): each counts as one character.
    expect(truncateLabel('🍰 cake', 6)).toBe('🍰 cake');
    expect(truncateLabel('Tea 👩‍🍳 time', 6)).toBe('Tea 👩‍🍳…');
  });
});

describe('placeLabels', () => {
  const bounds: Box = { x: 0, y: 0, width: 300, height: 200 };
  const base = { bounds, pointRadius: 5, gap: 3, padding: 0 };
  const label = { width: 50, height: 10 };

  it('puts a lone label to the right of its point, vertically centred', () => {
    const placed = placeLabels([{ id: 'a', x: 100, y: 100, ...label }], {
      ...base,
    });
    // offset = radius 5 + gap 3 = 8
    expect(placed.get('a')).toEqual({
      box: { x: 108, y: 95, width: 50, height: 10 },
      leader: false,
    });
  });

  it('flips to the left when the right would leave the plot', () => {
    const placed = placeLabels([{ id: 'a', x: 290, y: 100, ...label }], {
      ...base,
    });
    expect(placed.get('a')!.box).toEqual({ x: 232, y: 95, width: 50, height: 10 });
  });

  it('keeps a label off a neighbouring point', () => {
    // A's right-hand label (108–158) would cover B's dot (124–136), so it goes left (42–92).
    const placed = placeLabels(
      [
        { id: 'a', x: 100, y: 100, ...label },
        { id: 'b', x: 130, y: 100, ...label },
      ],
      base,
    );
    expect(placed.get('a')!.box.x).toBe(42);
    expect(placed.get('b')!.box.x).toBe(138);
  });

  it('keeps a label off labels placed before it', () => {
    const placed = placeLabels(
      [
        { id: 'a', x: 100, y: 100, ...label },
        { id: 'b', x: 100, y: 100, ...label },
      ],
      base,
    );
    expect(placed.get('a')!.box.x).toBe(108);
    expect(placed.get('b')!.box.x).toBe(42);
  });

  it('moves further out on a leader line when every near spot is taken', () => {
    // The obstacle (60–140 both ways) covers all eight spots at 8 px and every one at 22 and 36 px;
    // at 52 px the right-hand spot (152–202) is clear.
    const placed = placeLabels([{ id: 'a', x: 100, y: 100, ...label }], {
      ...base,
      obstacles: [{ x: 60, y: 60, width: 80, height: 80 }],
    });
    expect(placed.get('a')).toEqual({
      box: { x: 152, y: 95, width: 50, height: 10 },
      leader: true,
    });
  });

  it('takes the spot with the least overlap when none is free', () => {
    // In a plot 160 wide, obstacle 0–150: the right spot (108–158) overlaps 42 × 10, the top-right
    // (105.6–155.6) 44.4 × 10, the rest a full 50 × 10; every leader ring leaves the plot or overlaps
    // in full.
    const placed = placeLabels([{ id: 'a', x: 100, y: 100, ...label }], {
      ...base,
      bounds: { x: 0, y: 0, width: 160, height: 200 },
      obstacles: [{ x: 0, y: 0, width: 150, height: 200 }],
    });
    expect(placed.get('a')).toEqual({
      box: { x: 108, y: 95, width: 50, height: 10 },
      leader: false,
    });
  });
});

describe('leaderEnd', () => {
  it('is the point of the label box nearest the dot', () => {
    expect(leaderEnd({ x: 100, y: 100 }, { x: 152, y: 95, width: 50, height: 10 })).toEqual({
      x: 152,
      y: 100,
    });
    expect(leaderEnd({ x: 100, y: 100 }, { x: 130, y: 60, width: 50, height: 10 })).toEqual({
      x: 130,
      y: 70,
    });
  });
});

describe('placeLabels, phone helpers', () => {
  const bounds: Box = { x: 0, y: 0, width: 300, height: 200 };
  const base = { bounds, pointRadius: 5, gap: 3, padding: 0 };

  it('takes custom leader rings, so a phone can keep leader lines short', () => {
    const request = { id: 'a', x: 100, y: 100, width: 50, height: 10 };
    const obstacles = [{ x: 60, y: 60, width: 80, height: 80 }];
    // Only a ring 8 + 14 = 22 px out: nothing is free, but the label stays within 22 px.
    const short = placeLabels([request], {
      ...base,
      obstacles,
      leaderSteps: [14],
    });
    const box = short.get('a')!.box;
    expect(box.x).toBeGreaterThanOrEqual(100 - 22 - 50);
    expect(box.x + box.width).toBeLessThanOrEqual(100 + 22 + 50);
    // A ring 8 + 44 = 52 px out clears it on the right (152–202).
    const far = placeLabels([request], {
      ...base,
      obstacles,
      leaderSteps: [44],
    });
    expect(far.get('a')!.box.x).toBe(152);
  });

  it('falls back to the shorter label before overlapping anything', () => {
    // Obstacles leave a 22 px gap right of the dot (108–130) and nothing a 50 px label fits in.
    const placed = placeLabels(
      [{ id: 'a', x: 100, y: 100, width: 50, height: 10, shortWidth: 20 }],
      {
        ...base,
        obstacles: [
          { x: 0, y: 0, width: 85, height: 200 },
          { x: 130, y: 0, width: 170, height: 200 },
        ],
      },
    );
    expect(placed.get('a')).toEqual({
      box: { x: 108, y: 95, width: 20, height: 10 },
      leader: false,
      short: true,
    });
  });
});

describe('QUADRANT_SPLITS', () => {
  it('splits total time at 1 h and work time at 30 min, complexity between 5 and 6', () => {
    expect(QUADRANT_SPLITS.total_time_s).toEqual({ seconds: 3600, complexity: 5.5 });
    expect(QUADRANT_SPLITS.work_time_s).toEqual({ seconds: 1800, complexity: 5.5 });
  });
});

describe('quadrantLayout', () => {
  const plot: Box = { x: 0, y: 0, width: 600, height: 220 };

  it('shades the quick-and-easy and project quadrants', () => {
    const { shaded } = quadrantLayout({ plot, splitX: 300, splitY: 110, fontSize: 10, band: 40 });
    expect(shaded).toEqual([
      { x: 0, y: 110, width: 300, height: 110 },
      { x: 300, y: 0, width: 300, height: 110 },
    ]);
  });

  it('names each quadrant in its outer corner', () => {
    const { names } = quadrantLayout({ plot, splitX: 300, splitY: 110, fontSize: 10, band: 40 });
    expect(names.map((n) => [n.name, n.anchor])).toEqual([
      ['Quick & easy', 'start'],
      ['Short but fiddly', 'start'],
      ['Long but simple', 'end'],
      ['Project bakes', 'end'],
    ]);
    // 'Quick & easy': 12 chars × 10 × 0.53 + 6 = 69.6 wide, 14 high, 4 in from the left, 3 up from the bottom.
    const quick = names[0]!.box;
    expect(quick.x).toBe(4);
    expect(quick.y).toBe(203);
    expect(quick.width).toBeCloseTo(69.6);
    expect(quick.height).toBe(14);
    // 'Project bakes': 13 × 5.3 + 6 = 74.9 wide, ending 4 in from the right, 3 down from the top.
    const project = names[3]!.box;
    expect(project.x).toBeCloseTo(600 - 4 - 74.9);
    expect(project.y).toBe(3);
  });

  it('drops the names, keeping the shading, when one would not fit its quadrant', () => {
    // 'Short but fiddly' needs 16 × 5.3 + 6 + 8 = 98.8 px; the left quadrants are 90 wide.
    const layout = quadrantLayout({ plot, splitX: 90, splitY: 110, fontSize: 10, band: 40 });
    expect(layout.names).toEqual([]);
    expect(layout.shaded).toHaveLength(2);
  });

  it('drops the names when the band free of points is too thin for them', () => {
    // A name is 14 high plus 3 of margin: 17 does not fit a 16 px band.
    expect(
      quadrantLayout({ plot, splitX: 300, splitY: 110, fontSize: 10, band: 16 }).names,
    ).toEqual([]);
  });
});

/** A small deterministic pseudo-random generator, so the property tests are repeatable. */
function lcg(seed: number): () => number {
  let state = seed;
  return () => {
    state = (state * 1664525 + 1013904223) % 2 ** 32;
    return state / 2 ** 32;
  };
}

describe('packPoints', () => {
  const opts = { spacing: 13, maxDy: 12, minX: 20, maxX: 380, splitX: 200, margin: 6 };
  const distance = (a: { x: number; y: number }, b: { x: number; y: number }) =>
    Math.hypot(a.x - b.x, a.y - b.y);

  it('keeps a point with room where it is', () => {
    expect(packPoints([{ id: 'a', x: 100, y: 100 }], opts)).toEqual([{ id: 'a', x: 100, y: 100 }]);
  });

  it('moves an identical second point one spacing along its row', () => {
    expect(
      packPoints(
        [
          { id: 'a', x: 100, y: 100 },
          { id: 'b', x: 100, y: 100 },
        ],
        opts,
      ),
    ).toEqual([
      { id: 'a', x: 100, y: 100 },
      { id: 'b', x: 87, y: 100 },
    ]);
  });

  it('pulls a point on the split, or past an edge, onto its own side', () => {
    // On the split counts as the quick side (≤ 1 h): 200 → 194. Past the right edge: 390 → 380.
    expect(
      packPoints(
        [
          { id: 'split', x: 200, y: 100 },
          { id: 'edge', x: 390, y: 100 },
        ],
        opts,
      ),
    ).toEqual([
      { id: 'split', x: 194, y: 100 },
      { id: 'edge', x: 380, y: 100 },
    ]);
  });

  it('leaves a long chain of points with room between them alone', () => {
    // 20 px apart is more than a spacing: nothing collides, so nothing moves (no collapsing to a mean).
    const chain = Array.from({ length: 9 }, (_, i) => ({ id: `p${i}`, x: 30 + 20 * i, y: 100 }));
    expect(packPoints(chain, opts)).toEqual(chain);
  });

  it('packs a dense chain within two spacings of home, every pair a spacing apart', () => {
    // 12 points 5 px apart cannot all stay: they spread over the row's three hex lines, never far.
    const chain = Array.from({ length: 12 }, (_, i) => ({ id: `p${i}`, x: 40 + 5 * i, y: 100 }));
    const packed = packPoints(chain, opts);
    for (const [i, p] of packed.entries()) {
      expect(distance(p, chain[i]!)).toBeLessThanOrEqual(26);
      for (const q of packed.slice(i + 1)) expect(distance(p, q)).toBeGreaterThanOrEqual(13 - 1e-9);
    }
  });

  it('keeps 12 points at 12 h+ inside the plot, a spacing apart, within their row', () => {
    const edge = Array.from({ length: 12 }, (_, i) => ({ id: `e${i}`, x: 380, y: 100 }));
    const packed = packPoints(edge, opts);
    for (const [i, p] of packed.entries()) {
      expect(p.x).toBeLessThanOrEqual(380);
      expect(p.x).toBeGreaterThan(200);
      expect(Math.abs(p.y - 100)).toBeLessThanOrEqual(12);
      for (const q of packed.slice(i + 1)) expect(distance(p, q)).toBeGreaterThanOrEqual(13 - 1e-9);
    }
  });

  it('never moves a point across the split, out of the plot or off its row', () => {
    const random = lcg(92);
    const cloud = Array.from({ length: 200 }, (_, i) => ({
      id: `r${i}`,
      x: 20 + random() * 360,
      y: 35 * (1 + Math.floor(random() * 10)),
    }));
    const packed = packPoints(cloud, opts);
    for (const [i, p] of packed.entries()) {
      const before = cloud[i]!;
      expect(p.x <= 200).toBe(before.x <= 200);
      expect(p.x).toBeGreaterThanOrEqual(20);
      expect(p.x).toBeLessThanOrEqual(380);
      expect(Math.abs(p.y - before.y)).toBeLessThanOrEqual(12);
    }
  });
});

describe('hitRadii', () => {
  it('gives a lone point the full radius', () => {
    expect(hitRadii([{ id: 'a', x: 100, y: 100 }], 14).get('a')).toBe(14);
  });

  it('halves the gap between close neighbours, so neither covers the other', () => {
    const radii = hitRadii(
      [
        { id: 'a', x: 100, y: 100 },
        { id: 'b', x: 113, y: 100 },
        { id: 'c', x: 200, y: 100 },
      ],
      14,
    );
    expect(radii.get('a')).toBe(6.5);
    expect(radii.get('b')).toBe(6.5);
    expect(radii.get('c')).toBe(14);
  });

  it('puts every dot centre in its own hit area only', () => {
    const random = lcg(7);
    const points = packPoints(
      Array.from({ length: 150 }, (_, i) => ({
        id: `r${i}`,
        x: 20 + random() * 360,
        y: 35 * (1 + Math.floor(random() * 10)),
      })),
      { spacing: 13, maxDy: 12, minX: 20, maxX: 380, splitX: 200, margin: 6 },
    );
    const radii = hitRadii(points, 14);
    for (const p of points) {
      for (const q of points) {
        if (p === q) continue;
        expect(Math.hypot(p.x - q.x, p.y - q.y)).toBeGreaterThan(radii.get(p.id)!);
      }
    }
  });
});
