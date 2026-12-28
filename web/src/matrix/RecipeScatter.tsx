import { useLayoutEffect, useMemo, useRef, useState, type MouseEvent, type RefObject } from 'react';
import { useNavigate } from 'react-router';
import { formatDuration } from '../recipe/format';
import { TIME_WORDS, type Plotted, type TimeField } from './matrix';
import {
  complexityScale,
  estimateTextWidth,
  hitRadii,
  leaderEnd,
  packPoints,
  placeLabels,
  QUADRANT_SPLITS,
  quadrantLayout,
  TIME_TICKS,
  timeScale,
  truncateLabel,
  type LabelPlacement,
} from './scatter';

const DOT_R = 5;
/** The least distance between two dot centres: a dot, its ring and a hair. */
const SPACING = 2 * DOT_R + 3;
/** A dot's tap target, where it has room: well beyond the 10 px dot. */
const HIT_R = 14;
const COMPLEXITIES = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10];

interface Point extends Plotted {
  x: number;
  y: number;
  label: string;
  shortLabel: string;
}

/**
 * The rendered width of `ref`, kept current. Read synchronously before the first paint, so a
 * phone never sees a frame laid out for 640 px; 640 only where there is no layout (tests).
 */
function useWidth(ref: RefObject<HTMLElement | null>): number {
  const [width, setWidth] = useState(640);
  useLayoutEffect(() => {
    const element = ref.current;
    if (!element) return;
    if (element.clientWidth > 0) setWidth(element.clientWidth);
    if (typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry) setWidth(Math.round(entry.contentRect.width));
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, [ref]);
  return width;
}

/**
 * Everything the chart draws, from the recipes, the axis and the width alone: scales, packed
 * points, quadrants, label placements and hit areas. Kept apart from hover and focus state, so
 * moving the mouse never recomputes it (label placement is quadratic in the number of points).
 */
function layoutScatter(plotted: Plotted[], timeField: TimeField, width: number) {
  // Sized in real pixels (no viewBox scaling), so text stays 12–13 px on a phone.
  const compact = width < 520;
  const fontSize = compact ? 12 : 13;
  const height = compact ? 480 : 540;
  const margin = { top: 28, right: 8, bottom: 44, left: 28 };
  const plot = {
    x: margin.left,
    y: margin.top,
    width: Math.max(0, width - margin.left - margin.right),
    height: height - margin.top - margin.bottom,
  };
  // Inset so the edge columns (≤10 min, 12 h+) have room to pack a few points on both sides.
  const x = timeScale([plot.x + 2 * SPACING, plot.x + plot.width - 2 * SPACING]);
  // A whole step of room above 10 and below 1: the quadrant names live there, clear of points.
  const y = complexityScale([plot.y + plot.height, plot.y], 1);
  const step = plot.height / 11;
  // Points move less than half a row up or down, so none reads as another complexity.
  const maxDy = step / 2 - DOT_R - 1;
  const split = QUADRANT_SPLITS[timeField];
  const splitX = x(split.seconds);

  // Left to right, then bottom to top: the tab order follows the reading order of the chart.
  const raw = plotted
    .map((p) => ({
      ...p,
      x: x(p.seconds),
      y: y(p.complexity),
      label: truncateLabel(p.recipe.title, compact ? 16 : 30),
      shortLabel: truncateLabel(p.recipe.title, compact ? 9 : 14),
    }))
    .sort((a, b) => a.x - b.x || b.y - a.y);
  // Points too close to tell apart move apart, as little as needed, never across a quadrant line.
  // The exact values stay in the tooltip, the link's name and the table.
  const packed = packPoints(
    raw.map((p) => ({ id: p.recipe.id, x: p.x, y: p.y })),
    {
      spacing: SPACING,
      maxDy,
      minX: plot.x + DOT_R + 1,
      maxX: plot.x + plot.width - DOT_R - 1,
      splitX,
      margin: DOT_R + 1,
    },
  );
  const points: Point[] = packed.map((moved, i) => ({ ...raw[i]!, x: moved.x, y: moved.y }));

  const quadrants = quadrantLayout({
    plot,
    splitX,
    splitY: y(split.complexity),
    fontSize: fontSize - 1,
    // What is left of the outer step once a dot, moved as far as it may, takes its share.
    band: step - maxDy - DOT_R - 1,
  });
  const placements = placeLabels(
    points.map((p) => ({
      id: p.recipe.id,
      x: p.x,
      y: p.y,
      width: estimateTextWidth(p.label, fontSize) + 4,
      shortWidth:
        p.shortLabel === p.label ? undefined : estimateTextWidth(p.shortLabel, fontSize) + 4,
      height: fontSize + 4,
    })),
    {
      bounds: plot,
      pointRadius: DOT_R,
      gap: 3,
      padding: 1,
      obstacles: quadrants.names.map((q) => q.box),
      // Short leader lines on a phone: a long one is harder to follow than a shortened title.
      leaderSteps: compact ? [10, 20, 32] : undefined,
    },
  );
  return {
    compact,
    fontSize,
    height,
    plot,
    x,
    y,
    points,
    quadrants,
    placements,
    hit: hitRadii(packed, HIT_R),
  };
}

/**
 * Recipes as a labelled scatter plot: complexity up, time across on a doubling scale, every point
 * a link carrying its title. Points too close to tell apart are moved apart, and the plot is split
 * into four named quadrants ("quick & easy" … "project bakes").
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
  // Tracked apart, so the mouse passing over the chart never takes a keyboard user's tooltip away.
  const [hovered, setHovered] = useState<string | null>(null);
  const [focused, setFocused] = useState<string | null>(null);
  const words = TIME_WORDS[timeField];
  const layout = useMemo(
    () => layoutScatter(plotted, timeField, width),
    [plotted, timeField, width],
  );
  const { compact, fontSize, height, plot, x, y, points, quadrants, placements, hit } = layout;
  const ticks = TIME_TICKS.filter((tick) => !compact || !tick.wideOnly);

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

  const shownId = hovered ?? focused;
  const activePoint = points.find((p) => p.recipe.id === shownId);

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
            {ticks.map((tick) => (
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
            {ticks.map((tick, i) => (
              <text
                key={tick.label}
                x={x(tick.seconds)}
                y={plot.y + plot.height + fontSize + 4}
                textAnchor={i === ticks.length - 1 ? 'end' : 'middle'}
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
          {/* The labelled links: the keyboard path and accessible names, one per recipe. */}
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
                onMouseEnter={() => setHovered(id)}
                onMouseLeave={() => setHovered(null)}
                onFocus={() => setFocused(id)}
                onBlur={() => setFocused(null)}
              >
                <Label
                  placement={placement}
                  text={placement?.short ? p.shortLabel : p.label}
                  fontSize={fontSize}
                />
              </a>
            );
          })}
          {/*
            The dots, over every label: each its own link (out of the tab order, which the labelled
            link above already covers), with a tap target that never reaches another dot's centre.
          */}
          <g className="scatter-dots">
            {points.map((p) => {
              const id = p.recipe.id;
              const ring = id === focused ? ' focused' : id === hovered ? ' active' : '';
              return (
                <a
                  key={id}
                  href={`/recipes/${id}`}
                  tabIndex={-1}
                  aria-hidden="true"
                  onClick={(event) => follow(event, id)}
                  onMouseEnter={() => setHovered(id)}
                  onMouseLeave={() => setHovered(null)}
                >
                  <circle className="scatter-hit" cx={p.x} cy={p.y} r={hit.get(id)} />
                  <circle className={`scatter-dot${ring}`} cx={p.x} cy={p.y} r={DOT_R} />
                </a>
              );
            })}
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
            <span dir="auto">{activePoint.recipe.title}</span>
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
                  {/* A cell holding a named link, no control: the rule takes a table cell for one. */}
                  {/* oxlint-disable-next-line jsx-a11y/control-has-associated-label */}
                  <td>
                    <a
                      href={`/recipes/${p.recipe.id}`}
                      onClick={(event) => follow(event, p.recipe.id)}
                    >
                      <bdi>{p.recipe.title}</bdi>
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
