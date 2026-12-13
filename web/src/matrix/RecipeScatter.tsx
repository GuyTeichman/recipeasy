import { useLayoutEffect, useRef, useState, type MouseEvent, type RefObject } from 'react';
import { useNavigate } from 'react-router';
import { formatDuration } from '../recipe/format';
import type { Plotted, TimeField } from './matrix';
import {
  complexityScale,
  estimateTextWidth,
  groupNearby,
  leaderEnd,
  placeLabels,
  QUADRANT_SPLITS,
  quadrantLayout,
  spreadCoincident,
  TIME_TICKS,
  timeScale,
  truncateLabel,
  type LabelPlacement,
} from './scatter';

const TIME_WORDS: Record<TimeField, { axis: string; short: string }> = {
  total_time_s: { axis: 'Total time', short: 'total' },
  work_time_s: { axis: 'Work time', short: 'work' },
};

const DOT_R = 5;
/** Neighbours spread off a shared spot sit this far apart: a dot, its ring and a hair. */
const SPREAD = 2 * DOT_R + 3;
const COMPLEXITIES = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10];

interface Point extends Plotted {
  x: number;
  y: number;
  label: string;
  shortLabel: string;
}

/** The rendered width of `ref`, kept current; 640 until measured (and in tests, with no layout). */
function useWidth(ref: RefObject<HTMLElement | null>): number {
  const [width, setWidth] = useState(640);
  useLayoutEffect(() => {
    const element = ref.current;
    if (!element || typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry) setWidth(Math.round(entry.contentRect.width));
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, [ref]);
  return width;
}

/**
 * Recipes as a labelled scatter plot: complexity up, time across on a doubling scale, every point
 * a link carrying its title. Points that share a spot are spread apart, and the plot is split into
 * four named quadrants ("quick & easy" … "project bakes").
 */
export function RecipeScatter({
  plotted,
  timeField,
}: {
  plotted: Plotted[];
  timeField: TimeField;
}) {
  const wrapRef = useRef<HTMLDivElement>(null);
  const width = useWidth(wrapRef);
  const navigate = useNavigate();
  const [active, setActive] = useState<string | null>(null);
  const words = TIME_WORDS[timeField];

  // Sized in real pixels (no viewBox scaling), so text stays 12–13 px on a phone.
  const compact = width < 520;
  const fontSize = compact ? 12 : 13;
  const labelHeight = fontSize + 4;
  const height = compact ? 460 : 520;
  const margin = { top: 28, right: 8, bottom: 44, left: 28 };
  const plot = {
    x: margin.left,
    y: margin.top,
    width: Math.max(0, width - margin.left - margin.right),
    height: height - margin.top - margin.bottom,
  };
  // Inset so a point spread off the 12 h+ edge stays inside the plot.
  const x = timeScale([plot.x + 2 * SPREAD, plot.x + plot.width - 2 * SPREAD]);
  // A whole step of room above 10 and below 1: the quadrant names live there, clear of points.
  const y = complexityScale([plot.y + plot.height, plot.y], 1);
  const step = plot.height / 11;

  // Left to right, then bottom to top: the tab order follows the reading order of the chart.
  const raw: Point[] = plotted
    .map((p) => ({
      ...p,
      x: x(p.seconds),
      y: y(p.complexity),
      label: truncateLabel(p.recipe.title, compact ? 16 : 30),
      shortLabel: truncateLabel(p.recipe.title, compact ? 9 : 14),
    }))
    .sort((a, b) => a.x - b.x || b.y - a.y);
  // Points too close to tell apart (the same spot, or 30 and 35 min on a phone, or anything past
  // 12 h) are grouped by plotted position and spread around their group's centre. The exact
  // values stay in the tooltip, the link's name and the table.
  const groups = groupNearby(
    raw.map((p) => ({ id: p.recipe.id, row: p.complexity, x: p.x })),
    // Twice the spacing: a spread pair reaches half a spacing out each side, so a neighbour any
    // nearer would still touch it.
    2 * SPREAD,
  );
  const points: Point[] = spreadCoincident(
    groups.map((g, i) => ({ id: g.id, key: g.key, x: g.x, y: raw[i]!.y })),
    SPREAD,
  ).map((moved, i) => ({ ...raw[i]!, x: moved.x, y: moved.y }));

  const split = QUADRANT_SPLITS[timeField];
  const quadrants = quadrantLayout({
    plot,
    splitX: x(split.seconds),
    splitY: y(split.complexity),
    fontSize: fontSize - 1,
    // What is left of the outer step once a dot (and a spread neighbour) takes its share.
    band: step - DOT_R - SPREAD / 2,
  });
  const placements = placeLabels(
    points.map((p) => ({
      id: p.recipe.id,
      x: p.x,
      y: p.y,
      width: estimateTextWidth(p.label, fontSize) + 4,
      shortWidth:
        p.shortLabel === p.label ? undefined : estimateTextWidth(p.shortLabel, fontSize) + 4,
      height: labelHeight,
    })),
    {
      bounds: plot,
      pointRadius: DOT_R,
      gap: 3,
      padding: 1,
      obstacles: quadrants.names.map((q) => q.box),
      leaders: true,
      // Short leader lines on a phone: a long one is harder to follow than a shortened title.
      leaderSteps: compact ? [10, 20, 32] : undefined,
      fallback: 'overlap',
    },
  );

  function details(p: Plotted): string {
    return `complexity ${p.complexity}, ${words.short} ${formatDuration(p.seconds)}`;
  }

  function follow(event: MouseEvent, id: string) {
    // Keep ctrl/cmd/middle-click opening a new tab; a plain click stays in the app.
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) {
      return;
    }
    event.preventDefault();
    void navigate(`/recipes/${id}`);
  }

  const activePoint = points.find((p) => p.recipe.id === active);

  return (
    <figure className="scatter-figure">
      <figcaption className="muted">
        Recipes by complexity (1 easiest, 10 hardest, up) and {words.axis.toLowerCase()} (across, on
        a doubling scale)
      </figcaption>
      <div className="scatter-wrap" ref={wrapRef}>
        <svg
          className="scatter"
          width={width}
          height={height}
          role="group"
          aria-label={`Recipe scatter plot: complexity against ${words.axis.toLowerCase()}`}
        >
          <rect className="scatter-plot" {...plot} rx={6} />
          {quadrants.shaded.map((area) => (
            <rect key={`${area.x},${area.y}`} className="scatter-quadrant" {...area} />
          ))}
          <g className="scatter-grid" aria-hidden="true">
            {TIME_TICKS.map((tick) => (
              <line
                key={tick.label}
                x1={x(tick.seconds)}
                x2={x(tick.seconds)}
                y1={plot.y}
                y2={plot.y + plot.height}
              />
            ))}
            {COMPLEXITIES.map((c) => (
              <line key={c} x1={plot.x} x2={plot.x + plot.width} y1={y(c)} y2={y(c)} />
            ))}
          </g>
          <g className="scatter-axis" aria-hidden="true" fontSize={fontSize - 1}>
            {TIME_TICKS.map((tick, i) => (
              <text
                key={tick.label}
                x={x(tick.seconds)}
                y={plot.y + plot.height + fontSize + 4}
                textAnchor={i === TIME_TICKS.length - 1 ? 'end' : 'middle'}
              >
                {tick.label}
              </text>
            ))}
            {COMPLEXITIES.map((c) => (
              <text key={c} x={plot.x - 6} y={y(c) + 4} textAnchor="end">
                {c}
              </text>
            ))}
            <text className="scatter-axis-title" x={0} y={fontSize + 2} fontSize={fontSize}>
              Complexity ↑
            </text>
            <text
              className="scatter-axis-title"
              x={plot.x + plot.width / 2}
              y={height - 6}
              textAnchor="middle"
              fontSize={fontSize}
            >
              {words.axis} →
            </text>
          </g>
          <g className="scatter-quadrant-names" aria-hidden="true" fontSize={fontSize - 1}>
            {quadrants.names.map((q) => (
              <text
                key={q.name}
                x={q.anchor === 'end' ? q.box.x + q.box.width - 3 : q.box.x + 3}
                y={q.box.y + fontSize - 1}
                textAnchor={q.anchor}
              >
                {q.name}
              </text>
            ))}
          </g>
          <g className="scatter-leaders" aria-hidden="true">
            {points.map((p) => {
              const placed = placements.get(p.recipe.id);
              if (!placed?.leader) return null;
              const end = leaderEnd(p, placed.box);
              return <line key={p.recipe.id} x1={p.x} y1={p.y} x2={end.x} y2={end.y} />;
            })}
          </g>
          {points.map((p) => {
            const id = p.recipe.id;
            const placement = placements.get(id) ?? null;
            return (
              <a
                key={id}
                href={`/recipes/${id}`}
                className="scatter-point"
                aria-label={`${p.recipe.title}, ${details(p)}`}
                onClick={(event) => follow(event, id)}
                onMouseEnter={() => setActive(id)}
                onMouseLeave={() => setActive(null)}
                onFocus={() => setActive(id)}
                onBlur={() => setActive(null)}
              >
                {/* A hit area well beyond the dot: a bare 10 px dot is hard to tap. */}
                <circle className="scatter-hit" cx={p.x} cy={p.y} r={14} />
                <Label
                  placement={placement}
                  text={placement?.short ? p.shortLabel : p.label}
                  fontSize={fontSize}
                />
              </a>
            );
          })}
          {/* The dots again, over every label: a later point's label halo must never hide a dot. */}
          <g className="scatter-dots-top" aria-hidden="true">
            {points.map((p) => (
              <circle
                key={p.recipe.id}
                className={p.recipe.id === active ? 'scatter-dot active' : 'scatter-dot'}
                cx={p.x}
                cy={p.y}
                r={DOT_R}
              />
            ))}
          </g>
        </svg>
        {activePoint && (
          // The full title too: the label may be shortened.
          <div
            className="scatter-tooltip"
            role="presentation"
            style={{
              left: activePoint.x,
              top: activePoint.y,
              transform: `translate(${activePoint.x > width / 2 ? '-100%' : '0'}, calc(-100% - 12px))`,
            }}
          >
            <strong>
              {formatDuration(activePoint.seconds)} {words.short} · complexity{' '}
              {activePoint.complexity}
            </strong>
            <span>{activePoint.recipe.title}</span>
          </div>
        )}
      </div>
      <details className="scatter-table">
        <summary>Show as a table</summary>
        <table>
          <caption className="sr-only">
            Plotted recipes by complexity, then {words.short} time
          </caption>
          <thead>
            <tr>
              <th scope="col">Recipe</th>
              <th scope="col">Complexity</th>
              <th scope="col">{words.axis}</th>
            </tr>
          </thead>
          <tbody>
            {[...plotted]
              .sort((a, b) => a.complexity - b.complexity || a.seconds - b.seconds)
              .map((p) => (
                <tr key={p.recipe.id}>
                  <td>
                    <a
                      href={`/recipes/${p.recipe.id}`}
                      onClick={(event) => follow(event, p.recipe.id)}
                    >
                      {p.recipe.title}
                    </a>
                  </td>
                  <td>{p.complexity}</td>
                  <td>{formatDuration(p.seconds)}</td>
                </tr>
              ))}
          </tbody>
        </table>
      </details>
    </figure>
  );
}

function Label({
  placement,
  text,
  fontSize,
}: {
  placement: LabelPlacement | null;
  text: string;
  fontSize: number;
}) {
  if (placement === null) return null;
  const { box } = placement;
  return (
    <g className="scatter-label" aria-hidden="true">
      <rect
        className="scatter-label-bg"
        x={box.x}
        y={box.y}
        width={box.width}
        height={box.height}
        rx={3}
      />
      <text x={box.x + 2} y={box.y + box.height - 4.5} fontSize={fontSize}>
        {text}
      </text>
    </g>
  );
}
