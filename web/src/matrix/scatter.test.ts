import { describe, expect, it } from 'vitest';
import {
  complexityScale,
  leaderEnd,
  placeLabels,
  QUADRANT_SPLITS,
  quadrantLayout,
  spreadCoincident,
  groupNearby,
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

  it('has readable ticks ending in an open-ended 12 h+', () => {
    expect(TIME_TICKS.map((tick) => tick.label)).toEqual([
      '15 min',
      '30 min',
      '1 h',
      '2 h',
      '4 h',
      '12 h+',
    ]);
    expect(x(TIME_TICKS.at(-1)!.seconds)).toBeCloseTo(600);
  });
});

describe('complexityScale', () => {
  // SVG y grows downward, so the range runs bottom (400) to top (0); half a step of padding each end.
  const y = complexityScale([400, 0]);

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
});

describe('placeLabels', () => {
  const bounds: Box = { x: 0, y: 0, width: 300, height: 200 };
  const base = { bounds, pointRadius: 5, gap: 3, padding: 0 };
  const label = { width: 50, height: 10 };

  it('puts a lone label to the right of its point, vertically centred', () => {
    const placed = placeLabels([{ id: 'a', x: 100, y: 100, ...label }], {
      ...base,
      leaders: false,
      fallback: 'drop',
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
      leaders: false,
      fallback: 'drop',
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
      { ...base, leaders: false, fallback: 'drop' },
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
      { ...base, leaders: false, fallback: 'drop' },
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
      leaders: true,
      fallback: 'drop',
    });
    expect(placed.get('a')).toEqual({
      box: { x: 152, y: 95, width: 50, height: 10 },
      leader: true,
    });
  });

  it('drops a label with no free spot when asked to', () => {
    const placed = placeLabels([{ id: 'a', x: 100, y: 100, ...label }], {
      ...base,
      obstacles: [{ x: 0, y: 0, width: 300, height: 200 }],
      leaders: false,
      fallback: 'drop',
    });
    expect(placed.get('a')).toBeNull();
  });

  it('otherwise takes the spot with the least overlap', () => {
    // Obstacle 0–150 wide: the right spot (108–158) overlaps 42 × 10, the top-right (105.6–155.6)
    // 44.4 × 10, the rest a full 50 × 10.
    const placed = placeLabels([{ id: 'a', x: 100, y: 100, ...label }], {
      ...base,
      obstacles: [{ x: 0, y: 0, width: 150, height: 200 }],
      leaders: false,
      fallback: 'overlap',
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

describe('spreadCoincident', () => {
  it('leaves a point alone when nothing shares its coordinates', () => {
    expect(spreadCoincident([{ id: 'c', key: 'k2', x: 200, y: 50 }], 12)).toEqual([
      { id: 'c', x: 200, y: 50 },
    ]);
  });

  it('spreads two identical points side by side, a dot spacing apart', () => {
    const spread = spreadCoincident(
      [
        { id: 'a', key: 'k1', x: 100, y: 100 },
        { id: 'b', key: 'k1', x: 100, y: 100 },
        { id: 'c', key: 'k2', x: 200, y: 50 },
      ],
      12,
    );
    // Circle radius = 12 / (2 sin(π/2)) = 6, starting at the left.
    expect(spread[0]!.x).toBeCloseTo(94);
    expect(spread[0]!.y).toBeCloseTo(100);
    expect(spread[1]!.x).toBeCloseTo(106);
    expect(spread[1]!.y).toBeCloseTo(100);
    expect(spread[2]).toEqual({ id: 'c', x: 200, y: 50 });
  });

  it('spreads three around a circle so neighbours stay a dot spacing apart', () => {
    const spread = spreadCoincident(
      ['a', 'b', 'c'].map((id) => ({ id, key: 'k', x: 100, y: 100 })),
      12,
    );
    // radius = 12 / (2 sin 60°) = 6.928; angles 180°, 300°, 60°.
    expect(spread[0]!.x).toBeCloseTo(93.072);
    expect(spread[0]!.y).toBeCloseTo(100);
    expect(spread[1]!.x).toBeCloseTo(103.464);
    expect(spread[1]!.y).toBeCloseTo(94);
    expect(spread[2]!.x).toBeCloseTo(103.464);
    expect(spread[2]!.y).toBeCloseTo(106);
  });
});

describe('placeLabels, phone helpers', () => {
  const bounds: Box = { x: 0, y: 0, width: 300, height: 200 };
  const base = { bounds, pointRadius: 5, gap: 3, padding: 0 };

  it('takes custom leader rings, so a phone can keep leader lines short', () => {
    const request = { id: 'a', x: 100, y: 100, width: 50, height: 10 };
    const obstacles = [{ x: 60, y: 60, width: 80, height: 80 }];
    // Only a ring 8 + 14 = 22 px out: still inside the obstacle, so nothing fits.
    const short = placeLabels([request], {
      ...base,
      obstacles,
      leaders: true,
      leaderSteps: [14],
      fallback: 'drop',
    });
    expect(short.get('a')).toBeNull();
    // A ring 8 + 44 = 52 px out clears it on the right (152–202).
    const far = placeLabels([request], {
      ...base,
      obstacles,
      leaders: true,
      leaderSteps: [44],
      fallback: 'drop',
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
        leaders: false,
        fallback: 'overlap',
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

describe('groupNearby', () => {
  it('groups points on one row closer than the distance, at their mean x', () => {
    // 100 and 106 are 6 apart (< 13): one group at 103. 120 is 14 from the nearest one.
    expect(
      groupNearby(
        [
          { id: 'a', row: 2, x: 100 },
          { id: 'b', row: 2, x: 106 },
          { id: 'c', row: 2, x: 120 },
          { id: 'd', row: 3, x: 101 },
        ],
        13,
      ),
    ).toEqual([
      { id: 'a', key: '2|0', x: 103 },
      { id: 'b', key: '2|0', x: 103 },
      { id: 'c', key: '2|1', x: 120 },
      { id: 'd', key: '3|0', x: 101 },
    ]);
  });

  it('groups regardless of input order, keeping it', () => {
    expect(
      groupNearby(
        [
          { id: 'b', row: 1, x: 106 },
          { id: 'a', row: 1, x: 100 },
        ],
        13,
      ),
    ).toEqual([
      { id: 'b', key: '1|0', x: 103 },
      { id: 'a', key: '1|0', x: 103 },
    ]);
  });
});

describe('groupNearby, chains', () => {
  it('keeps growing a group while each next point is close to the last', () => {
    // 100 → 110 → 120: each step is 10 (< 13), so all three form one group at 110.
    expect(
      groupNearby(
        [100, 110, 120].map((x, i) => ({ id: `p${i}`, row: 1, x })),
        13,
      ).map((p) => [p.key, p.x]),
    ).toEqual([
      ['1|0', 110],
      ['1|0', 110],
      ['1|0', 110],
    ]);
  });
});
